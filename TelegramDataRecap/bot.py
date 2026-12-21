import asyncio
import json
import mimetypes
import os
import re
from datetime import datetime, timezone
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
from services.cloud_storage import (
    get_group_prefix,
    list_object_keys,
    safe_folder_name,
    test_r2_connection,
    upload_file_to_r2,
)
from services.database import (
    init_db,
    log_sync_failure,
    save_photo_metadata,
    session_scope,
    test_db_connection,
)


# ==========================================
# 1. KONFIGURASI
# ==========================================

PROJECT_DIR = Path(__file__).resolve().parent
FALLBACK_SYNC_FILE = PROJECT_DIR / "sync_failures_fallback.jsonl"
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
# 2. MEMBUAT PREFIX FOLDER DOKUMENTASI
# ==========================================

async def create_folder_prefix(caption, group_prefix):
    """Tentukan (folder_name, r2_folder_prefix) berdasarkan caption atau tanpa caption."""
    if caption and caption.strip():
        folder_name = safe_folder_name(caption)
        return folder_name, f"{group_prefix}/{folder_name}"

    # Tanpa caption: cari nomor tertinggi yang sudah ada di R2.
    # Nama yang masih dalam proses juga dihitung agar tidak bentrok.
    async with folder_lock:
        prefix = f"{group_prefix}/tanpacaption"
        existing_keys = await asyncio.to_thread(list_object_keys, prefix)

        used_numbers = set()
        for key in existing_keys:
            relative = key[len(group_prefix) + 1:]
            existing_folder = relative.split("/", 1)[0]
            match = re.fullmatch(r"tanpacaption(\d+)", existing_folder)
            if match:
                used_numbers.add(int(match.group(1)))

        reserved = reserved_no_caption_folders.setdefault(group_prefix, set())
        for existing_folder in reserved:
            match = re.fullmatch(r"tanpacaption(\d+)", existing_folder)
            if match:
                used_numbers.add(int(match.group(1)))

        number = 1
        while number in used_numbers:
            number += 1

        folder_name = f"tanpacaption{number}"
        reserved.add(folder_name)
        folder_prefix = f"{group_prefix}/{folder_name}"

        print(f"[INFO] Prefix folder baru di R2: {folder_prefix}")
        return folder_name, folder_prefix


# ==========================================
# 3. MENENTUKAN NOMOR FOTO BERIKUTNYA DI R2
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
# 4. MENGUNDUH, UPLOAD KE R2, DAN SIMPAN KE DB
# ==========================================

def _write_fallback_sync_log(payload: dict, error_message: str) -> None:
    """Fallback terakhir jika DB tidak bisa diakses saat mencatat sync failure."""
    entry = {
        "timestamp": datetime.now(timezone.utc).isoformat(),
        "error": error_message,
        "payload": payload,
    }
    with FALLBACK_SYNC_FILE.open("a", encoding="utf-8") as fp:
        fp.write(json.dumps(entry, ensure_ascii=False, default=str) + "\n")


async def save_photo(
    photo,
    chat_id: int,
    group_name: str,
    group_prefix: str,
    folder_name: str,
    folder_prefix: str,
    content_type: str = "image/jpeg",
    original_file_name=None,
    telegram_message_id=None,
    media_group_id=None,
    uploaded_by_telegram_id=None,
    uploaded_by_name=None,
):
    filename = None
    object_key = None
    telegram_file_id = getattr(photo, "file_id", None)

    try:
        # Satu lock untuk penomoran + upload agar foto yang masuk bersamaan
        # ke folder yang sama tidak memakai nomor urut yang sama.
        async with save_lock:
            telegram_file = await photo.get_file()

            source_name = original_file_name or telegram_file.file_path or ""
            extension = Path(source_name).suffix.lower()
            if not extension:
                extension = mimetypes.guess_extension(content_type or "") or ".jpg"

            number = await get_next_photo_number(folder_prefix)
            filename = f"foto_{number:03d}{extension}"
            object_key = f"{folder_prefix}/{filename}"

            file_bytes = await telegram_file.download_as_bytearray()

            await asyncio.to_thread(
                upload_file_to_r2,
                bytes(file_bytes),
                object_key,
                content_type or "application/octet-stream",
            )
            print(f"[BERHASIL][R2] Foto tersimpan di R2: {object_key}")

    except Exception as error:
        print(f"[GAGAL][R2] Mengunduh/mengunggah foto ke R2: {error}")
        return None

    # Simpan metadata ke Supabase setelah upload R2 berhasil.
    metadata_payload = {
        "telegram_chat_id": chat_id,
        "group_name": group_name,
        "r2_prefix": group_prefix,
        "folder_name": folder_name,
        "r2_folder_prefix": folder_prefix,
        "file_name": filename,
        "object_key": object_key,
        "content_type": content_type or "image/jpeg",
        "telegram_message_id": telegram_message_id,
        "telegram_file_id": telegram_file_id,
        "media_group_id": media_group_id,
        "uploaded_by_telegram_id": uploaded_by_telegram_id,
        "uploaded_by_name": uploaded_by_name,
    }

    def _simpan_metadata_db():
        with session_scope() as db:
            save_photo_metadata(db=db, **metadata_payload)

    try:
        await asyncio.to_thread(_simpan_metadata_db)
        print(f"[BERHASIL][DB] Metadata foto tersimpan: {object_key}")
    except Exception as db_error:
        error_msg = str(db_error)
        print(f"[PERINGATAN][DB] Upload R2 berhasil, tetapi simpan metadata gagal: {error_msg}")

        def _catat_kegagalan():
            with session_scope() as db:
                log_sync_failure(
                    db=db,
                    telegram_chat_id=chat_id,
                    object_key=object_key,
                    payload=metadata_payload,
                    error_message=error_msg,
                )

        try:
            await asyncio.to_thread(_catat_kegagalan)
        except Exception as log_error:
            print(f"[PERINGATAN][FALLBACK] Gagal mencatat sync_failure ke DB: {log_error}")
            await asyncio.to_thread(_write_fallback_sync_log, metadata_payload, error_msg)

    return object_key


# ==========================================
# 5. MEMPROSES ALBUM FOTO
# ==========================================

async def finish_album_later(album_key, version):
    # Beri waktu agar semua pesan dalam album diterima.
    await asyncio.sleep(2.5)

    album = pending_albums.get(album_key)
    if album is None or album["version"] != version:
        return

    pending_albums.pop(album_key, None)

    folder_name, folder_prefix = await create_folder_prefix(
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
            photo=item["file"],
            chat_id=album["chat_id"],
            group_name=album["group_name"],
            group_prefix=album["group_prefix"],
            folder_name=folder_name,
            folder_prefix=folder_prefix,
            content_type=item["content_type"],
            original_file_name=item["original_file_name"],
            telegram_message_id=item["message_id"],
            media_group_id=album["media_group_id"],
            uploaded_by_telegram_id=item["sender_id"],
            uploaded_by_name=item["sender_name"],
        )


# ==========================================
# 6. MEMBACA PESAN TELEGRAM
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
    group_prefix = get_group_prefix(chat.id, group_name)

    if message.from_user:
        sender_id = message.from_user.id
        sender = message.from_user.full_name
    elif message.sender_chat:
        sender_id = message.sender_chat.id
        sender = message.sender_chat.title or "Chat"
    else:
        sender_id = None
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

    if photo_file is None:
        return

    media_group_id = message.media_group_id
    print(f"MEDIA GROUP: {media_group_id}")

    photo_item = {
        "file": photo_file,
        "content_type": content_type,
        "original_file_name": original_file_name,
        "message_id": message.message_id,
        "sender_id": sender_id,
        "sender_name": sender,
    }

    if media_group_id:
        album_key = f"{chat.id}:{media_group_id}"

        album = pending_albums.setdefault(
            album_key,
            {
                "photos": [],
                "caption": "",
                "version": 0,
                "chat_id": chat.id,
                "group_prefix": group_prefix,
                "group_name": group_name,
                "media_group_id": str(media_group_id),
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
        folder_name, folder_prefix = await create_folder_prefix(
            message.caption or "",
            group_prefix,
        )

        print(f"[INFO] Prefix folder tujuan: {folder_prefix}")

        await save_photo(
            photo=photo_file,
            chat_id=chat.id,
            group_name=group_name,
            group_prefix=group_prefix,
            folder_name=folder_name,
            folder_prefix=folder_prefix,
            content_type=content_type,
            original_file_name=original_file_name,
            telegram_message_id=message.message_id,
            media_group_id=None,
            uploaded_by_telegram_id=sender_id,
            uploaded_by_name=sender,
        )


# ==========================================
# 7. PENGATURAN BOT
# ==========================================

async def setup_bot(application):
    await application.bot.delete_webhook(drop_pending_updates=False)
    print("[INFO] Konfigurasi bot selesai.")

    is_r2_ready = await asyncio.to_thread(test_r2_connection)
    if not is_r2_ready:
        raise RuntimeError(
            "Bot dihentikan karena pemeriksaan Cloudflare R2 gagal. "
            "Periksa kredensial dan izin bucket R2."
        )

    is_db_ready = await asyncio.to_thread(test_db_connection)
    if not is_db_ready:
        raise RuntimeError(
            "Bot dihentikan karena koneksi Supabase PostgreSQL gagal. "
            "Periksa DATABASE_URL di file .env."
        )

    await asyncio.to_thread(init_db)


# ==========================================
# 8. MENJALANKAN BOT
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
    print("Database metadata: Supabase PostgreSQL")
    print("Menunggu pesan dari grup Telegram...")
    print("========================================\n")

    app.run_polling(
        allowed_updates=Update.ALL_TYPES,
        drop_pending_updates=False,
    )


if __name__ == "__main__":
    main()