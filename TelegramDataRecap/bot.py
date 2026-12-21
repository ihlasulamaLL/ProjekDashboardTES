import asyncio
import mimetypes
import os
import re
from pathlib import Path

from dotenv import load_dotenv
from telegram import Update
from telegram.ext import (
    Application,
    CallbackQueryHandler,
    CommandHandler,
    ContextTypes,
    MessageHandler,
    filters,
)

from handlers.status import kirim_opsi_status, tangani_pilihan_status
from services.cloud_storage import list_object_keys, upload_file_to_r2, test_r2_connection


# ==========================================
# 1. KONFIGURASI
# ==========================================

PROJECT_DIR = Path(__file__).resolve().parent
load_dotenv(PROJECT_DIR / ".env")
TOKEN = os.getenv("TELEGRAM_BOT_TOKEN")

# Album menunggu sampai semua foto pada satu media_group_id diterima.
pending_albums = {}

# Lock untuk menghindari nomor folder/foto yang sama ketika ada pesan bersamaan.
folder_lock = asyncio.Lock()
save_lock = asyncio.Lock()

# Menahan nama folder tanpa caption yang sudah dialokasikan tetapi belum
# sempat memiliki object di R2. Ini mencegah bentrok dalam satu proses bot.
reserved_no_caption_folders = {}


# ==========================================
# 2. MEMBERSIHKAN NAMA FOLDER
# ==========================================

def safe_folder_name(text, fallback="tanpa_nama"):
    text = (text or "").strip()
    text = re.sub(r'[<>:"/\\|?*\x00-\x1f]+', "_", text)
    text = re.sub(r"\s+", " ", text)
    text = text.strip(" .")

    if text.upper() in {
        "CON", "PRN", "AUX", "NUL",
        "COM1", "COM2", "COM3", "COM4",
        "LPT1", "LPT2", "LPT3",
    }:
        text = "_" + text

    return text[:100] or fallback


# ==========================================
# 3. MEMBUAT PREFIX GRUP DI R2
# ==========================================

def get_group_prefix(chat, group_name):
    """Buat prefix R2 berdasarkan nama grup dan ID Telegram."""
    group_slug = safe_folder_name(group_name, f"chat_{chat.id}")

    return f"telegram/{group_slug} ({chat.id})"


# ==========================================
# 4. MEMBUAT PREFIX FOLDER DOKUMENTASI
# ==========================================

async def create_folder_prefix(caption, group_prefix):
    # Caption yang sama akan masuk ke folder R2 yang sama.
    if caption and caption.strip():
        folder_name = safe_folder_name(caption)
        return f"{group_prefix}/{folder_name}"

    # Tanpa caption: cari nomor tertinggi yang sudah ada di R2.
    # Nama yang masih dalam proses juga dihitung agar tidak bentrok.
    async with folder_lock:
        prefix = f"{group_prefix}/tanpacaption"
        existing_keys = await asyncio.to_thread(list_object_keys, prefix)

        used_numbers = set()
        for key in existing_keys:
            relative = key[len(group_prefix) + 1:]
            folder_name = relative.split("/", 1)[0]
            match = re.fullmatch(r"tanpacaption(\d+)", folder_name)
            if match:
                used_numbers.add(int(match.group(1)))

        reserved = reserved_no_caption_folders.setdefault(group_prefix, set())
        for folder_name in reserved:
            match = re.fullmatch(r"tanpacaption(\d+)", folder_name)
            if match:
                used_numbers.add(int(match.group(1)))

        number = 1
        while number in used_numbers:
            number += 1

        folder_name = f"tanpacaption{number}"
        reserved.add(folder_name)
        folder_prefix = f"{group_prefix}/{folder_name}"

        print(f"[INFO] Prefix folder baru di R2: {folder_prefix}")
        return folder_prefix


# ==========================================
# 5. MENENTUKAN NOMOR FOTO BERIKUTNYA DI R2
# ==========================================

async def get_next_photo_number(folder_prefix):
    existing_keys = await asyncio.to_thread(
        list_object_keys,
        f"{folder_prefix}/",
    )

    numbers = []
    for key in existing_keys:
        filename = key.rsplit("/", 1)[-1]
        match = re.fullmatch(r"foto_(\d+)(?:\.[^.]+)?", filename, re.IGNORECASE)
        if match:
            numbers.append(int(match.group(1)))

    return max(numbers, default=0) + 1


# ==========================================
# 6. MENGUNDUH DARI TELEGRAM DAN UPLOAD KE R2
# ==========================================

async def save_photo(
    photo,
    folder_prefix,
    content_type="image/jpeg",
    original_file_name=None,
):
    try:
        # Satu lock untuk proses penomoran + upload agar foto yang masuk
        # bersamaan ke folder caption yang sama tidak memakai nomor sama.
        async with save_lock:
            telegram_file = await photo.get_file()

            source_name = original_file_name or telegram_file.file_path or ""
            extension = Path(source_name).suffix.lower()
            if not extension:
                extension = mimetypes.guess_extension(content_type or "") or ".jpg"

            number = await get_next_photo_number(folder_prefix)
            filename = f"foto_{number:03d}{extension}"
            object_key = f"{folder_prefix}/{filename}"

            # Download langsung ke memori; tidak membuat file foto di komputer.
            file_bytes = await telegram_file.download_as_bytearray()

            # boto3 bersifat synchronous, sehingga upload dijalankan di thread
            # terpisah agar event loop bot Telegram tidak tertahan.
            await asyncio.to_thread(
                upload_file_to_r2,
                bytes(file_bytes),
                object_key,
                content_type or "application/octet-stream",
            )

            print(f"[BERHASIL] Foto tersimpan di R2: {object_key}")
            return object_key

    except Exception as error:
        print(f"[GAGAL] Mengunduh/mengunggah foto ke R2: {error}")
        return None


# ==========================================
# 7. MEMPROSES ALBUM FOTO
# ==========================================

async def finish_album_later(album_key, version):
    # Beri waktu agar semua pesan dalam album diterima.
    await asyncio.sleep(2.5)

    album = pending_albums.get(album_key)
    if album is None or album["version"] != version:
        return

    pending_albums.pop(album_key, None)

    folder_prefix = await create_folder_prefix(
        album["caption"],
        album["group_prefix"],
    )

    print("\n" + "=" * 55)
    print("[ALBUM SELESAI]")
    print(f"GRUP       : {album['group_name']}")
    print(f"CAPTION    : {album['caption'] or 'Tidak ada caption'}")
    print(f"JUMLAH FOTO: {len(album['photos'])}")
    print(f"LOKASI R2  : {folder_prefix}")
    print("=" * 55)

    for item in album["photos"]:
        await save_photo(
            item["file"],
            folder_prefix,
            item["content_type"],
            item["original_file_name"],
        )


# ==========================================
# 8. MEMBACA PESAN TELEGRAM
# ==========================================

async def handle_message(update: Update, context: ContextTypes.DEFAULT_TYPE):
    message = update.effective_message
    chat = update.effective_chat

    if message is None or chat is None:
        return

    group_name = (
        chat.title
        or chat.username
        or f"chat_{chat.id}"
    )
    group_prefix = get_group_prefix(chat, group_name)

    # Informasi pengirim.
    if message.from_user:
        sender = message.from_user.full_name
    elif message.sender_chat:
        sender = message.sender_chat.title or "Chat"
    else:
        sender = "Tidak diketahui"

    print("\n" + "=" * 55)
    print(f"NAMA GRUP  : {group_name}")
    print(f"CHAT ID    : {chat.id}")
    print(f"PENGIRIM   : {sender}")
    print(f"MESSAGE ID : {message.message_id}")
    print(
        "WAKTU      :",
        message.date.astimezone().strftime("%d-%m-%Y %H:%M:%S"),
    )

    if message.text:
        print(f"TEKS       : {message.text}")
    if message.caption:
        print(f"CAPTION    : {message.caption}")

    # ======================================
    # 9. MENGIDENTIFIKASI FOTO
    # ======================================

    photo_file = None
    content_type = "image/jpeg"
    original_file_name = None

    if message.photo:
        photo_file = message.photo[-1]
        content_type = "image/jpeg"
        print("JENIS      : FOTO")

    elif (
        message.document
        and (message.document.mime_type or "").startswith("image/")
    ):
        photo_file = message.document
        content_type = message.document.mime_type or "application/octet-stream"
        original_file_name = message.document.file_name
        print("JENIS      : DOKUMEN GAMBAR")
        print(f"NAMA FILE  : {original_file_name or 'Tidak tersedia'}")

    # ======================================
    # 10. MEMPROSES FOTO
    # ======================================

    if photo_file is None:
        return

    media_group_id = message.media_group_id
    print(f"MEDIA GROUP: {media_group_id}")

    photo_item = {
        "file": photo_file,
        "content_type": content_type,
        "original_file_name": original_file_name,
    }

    if media_group_id:
        album_key = f"{chat.id}:{media_group_id}"

        album = pending_albums.setdefault(
            album_key,
            {
                "photos": [],
                "caption": "",
                "version": 0,
                "group_prefix": group_prefix,
                "group_name": group_name,
            },
        )

        album["photos"].append(photo_item)
        if message.caption:
            album["caption"] = message.caption

        album["version"] += 1
        print("[INFO] Foto ditambahkan ke album.")

        asyncio.create_task(
            finish_album_later(album_key, album["version"])
        )

    else:
        folder_prefix = await create_folder_prefix(
            message.caption or "",
            group_prefix,
        )

        print(f"[INFO] Prefix folder tujuan: {folder_prefix}")

        await save_photo(
            photo_file,
            folder_prefix,
            content_type,
            original_file_name,
        )


# ==========================================
# 11. PENGATURAN BOT
# ==========================================

async def setup_bot(application):
    await application.bot.delete_webhook(drop_pending_updates=False)
    print("[INFO] Konfigurasi bot selesai.")

    # Pastikan bucket dapat diakses dan izin list object tersedia.
    is_ready = await asyncio.to_thread(test_r2_connection)
    if not is_ready:
        raise RuntimeError(
            "Bot dihentikan karena pemeriksaan Cloudflare R2 gagal. "
            "Periksa kredensial dan izin bucket R2."
        )


# ==========================================
# 12. MENJALANKAN BOT
# ==========================================

def main():
    if not TOKEN:
        raise SystemExit(
            "Token tidak ditemukan. Atur TELEGRAM_BOT_TOKEN di file .env."
        )

    app = (
        Application.builder()
        .token(TOKEN)
        .post_init(setup_bot)
        .build()
    )

    app.add_handler(CommandHandler("start", kirim_opsi_status))
    app.add_handler(CommandHandler("status", kirim_opsi_status))
    app.add_handler(CallbackQueryHandler(tangani_pilihan_status, pattern="^status_"))
    app.add_handler(
        MessageHandler(filters.ALL, handle_message)
    )

    print("\n========================================")
    print("BOT TELEGRAM BERHASIL DIJALANKAN")
    print("Penyimpanan foto: Cloudflare R2")
    print("Menunggu pesan dari grup Telegram...")
    print("========================================\n")

    app.run_polling(
        allowed_updates=Update.ALL_TYPES,
        drop_pending_updates=False,
    )


if __name__ == "__main__":
    main()
