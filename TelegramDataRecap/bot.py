
import os
import asyncio
import re
from pathlib import Path

from telegram import Update
from telegram.ext import (
    Application,
    MessageHandler,
    ContextTypes,
    filters
)


# ==========================================
# 1. KONFIGURASI
# ==========================================

TOKEN = os.getenv("TELEGRAM_BOT_TOKEN")

# Folder utama dokumentasi
OUTPUT_DIR = Path("hasil_dokumentasi")
OUTPUT_DIR.mkdir(exist_ok=True)

# Menampung album yang sedang diterima
pending_albums = {}

# Lock untuk mencegah nomor folder tanpa caption bertabrakan
folder_lock = asyncio.Lock()

# Lock untuk mencegah nama foto bertabrakan
save_lock = asyncio.Lock()


# ==========================================
# 2. MEMBERSIHKAN NAMA FOLDER
# ==========================================

def safe_folder_name(text, fallback="tanpa_nama"):

    text = (text or "").strip()

    # Menghapus karakter yang tidak diperbolehkan
    text = re.sub(
        r'[<>:"/\\|?*\x00-\x1f]+',
        "_",
        text
    )

    text = re.sub(r"\s+", " ", text)

    text = text.strip(" .")

    # Menghindari nama folder khusus Windows
    if text.upper() in {
        "CON", "PRN", "AUX", "NUL",
        "COM1", "COM2", "COM3", "COM4",
        "LPT1", "LPT2", "LPT3"
    }:
        text = "_" + text

    return text[:100] or fallback


# ==========================================
# 3. MENGAMBIL NAMA GRUP TELEGRAM
# ==========================================

def get_group_folder(chat):

    # Mengambil nama grup dari Telegram
    group_name = (
        chat.title
        or chat.username
        or f"chat_{chat.id}"
    )

    # Membersihkan nama grup
    folder_name = safe_folder_name(
        group_name,
        f"chat_{chat.id}"
    )

    # Membuat folder berdasarkan nama grup
    folder_path = OUTPUT_DIR / folder_name

    folder_path.mkdir(
        parents=True,
        exist_ok=True
    )

    return folder_path


# ==========================================
# 4. MEMBUAT FOLDER DOKUMENTASI
# ==========================================

async def create_folder_name(caption, group_folder):

    # Jika caption tersedia
    # Gunakan caption sebagai nama folder

    if caption and caption.strip():

        folder_name = safe_folder_name(caption)

        folder_path = group_folder / folder_name

        folder_path.mkdir(
            parents=True,
            exist_ok=True
        )

        return folder_path

    # Jika caption kosong
    # Buat folder tanpacaption secara berurutan

    async with folder_lock:

        number = 1

        while True:

            folder_name = f"tanpacaption{number}"

            folder_path = group_folder / folder_name

            if not folder_path.exists():

                folder_path.mkdir(
                    parents=True,
                    exist_ok=False
                )

                print(
                    f"[INFO] Folder baru: {folder_path}"
                )

                return folder_path

            number += 1


# ==========================================
# 5. MENENTUKAN NOMOR FOTO BERIKUTNYA
# ==========================================

def get_next_photo_number(folder):

    existing_photos = list(
        folder.glob("foto_*")
    )

    numbers = []

    for photo in existing_photos:

        match = re.search(
            r"foto_(\d+)",
            photo.stem
        )

        if match:

            numbers.append(
                int(match.group(1))
            )

    if numbers:

        return max(numbers) + 1

    return 1


# ==========================================
# 6. MENGUNDUH DAN MENYIMPAN FOTO
# ==========================================

async def save_photo(photo, folder):

    folder.mkdir(
        parents=True,
        exist_ok=True
    )

    try:

        # Mengunci proses penomoran dan penyimpanan
        async with save_lock:

            # Mengambil file dari Telegram
            telegram_file = await photo.get_file()

            # Mengambil ekstensi file
            extension = Path(
                telegram_file.file_path or ""
            ).suffix or ".jpg"

            # Menentukan nomor foto
            number = get_next_photo_number(folder)

            filename = f"foto_{number:03d}{extension}"

            destination = folder / filename

            # Mengunduh foto ke komputer
            await telegram_file.download_to_drive(
                custom_path=destination
            )

            print(
                f"[BERHASIL] Foto disimpan: {destination}"
            )

    except Exception as error:

        print(
            f"[GAGAL] Mengunduh foto: {error}"
        )


# ==========================================
# 7. MEMPROSES ALBUM FOTO
# ==========================================

async def finish_album_later(album_key, version):

    # Menunggu agar semua foto dalam album diterima
    await asyncio.sleep(2.5)

    album = pending_albums.get(album_key)

    # Memastikan tidak ada foto baru
    if album is None or album["version"] != version:

        return

    # Menghapus album dari penampungan
    pending_albums.pop(album_key)

    caption = album["caption"]

    group_folder = album["group_folder"]

    # Membuat satu folder untuk seluruh album
    folder = await create_folder_name(
        caption,
        group_folder
    )

    print("\n" + "=" * 55)
    print("[ALBUM SELESAI]")
    print(f"GRUP       : {album['group_name']}")
    print(f"CAPTION    : {caption or 'Tidak ada caption'}")
    print(f"JUMLAH FOTO: {len(album['photos'])}")
    print(f"FOLDER     : {folder}")
    print("=" * 55)

    # Mengunduh semua foto ke folder yang sama
    for photo in album["photos"]:

        await save_photo(
            photo,
            folder
        )


# ==========================================
# 8. MEMBACA PESAN TELEGRAM
# ==========================================

async def handle_message(
    update: Update,
    context: ContextTypes.DEFAULT_TYPE
):

    message = update.effective_message

    if message is None:

        return

    chat = update.effective_chat

    # ======================================
    # Mengambil informasi grup
    # ======================================

    group_name = (
        chat.title
        or chat.username
        or f"chat_{chat.id}"
    )

    # Membuat atau mengambil folder grup
    group_folder = get_group_folder(chat)

    # ======================================
    # Mengambil informasi pengirim
    # ======================================

    if message.from_user:

        sender = message.from_user.full_name

    elif message.sender_chat:

        sender = (
            message.sender_chat.title
            or "Chat"
        )

    else:

        sender = "Tidak diketahui"

    print("\n" + "=" * 55)

    print(f"NAMA GRUP  : {group_name}")
    print(f"CHAT ID    : {chat.id}")
    print(f"PENGIRIM   : {sender}")
    print(f"MESSAGE ID : {message.message_id}")

    print(
        "WAKTU      :",
        message.date.astimezone().strftime(
            "%d-%m-%Y %H:%M:%S"
        )
    )

    # ======================================
    # Membaca pesan teks
    # ======================================

    if message.text:

        print(f"TEKS       : {message.text}")

    # ======================================
    # Membaca caption
    # ======================================

    if message.caption:

        print(f"CAPTION    : {message.caption}")

    # ======================================
    # 9. MENGIDENTIFIKASI FOTO
    # ======================================

    photo_file = None

    # Jika pesan berisi foto biasa
    if message.photo:

        photo_file = message.photo[-1]

        print("JENIS      : FOTO")

    # Jika foto dikirim sebagai dokumen
    elif (
        message.document
        and (message.document.mime_type or "").startswith("image/")
    ):

        photo_file = message.document

        print("JENIS      : DOKUMEN GAMBAR")

        print(
            f"NAMA FILE  : {message.document.file_name}"
        )

    # ======================================
    # 10. MEMPROSES FOTO
    # ======================================

    if photo_file is not None:

        # Memeriksa apakah foto merupakan bagian album
        media_group_id = message.media_group_id

        print(f"MEDIA GROUP: {media_group_id}")

        # ==================================
        # Jika foto merupakan album
        # ==================================

        if media_group_id:

            album_key = (
                f"{chat.id}:{media_group_id}"
            )

            # Membuat penampungan album
            album = pending_albums.setdefault(
                album_key,
                {
                    "photos": [],
                    "caption": "",
                    "version": 0,
                    "group_folder": group_folder,
                    "group_name": group_name
                }
            )

            # Menambahkan foto ke album
            album["photos"].append(photo_file)

            # Mengambil caption jika tersedia
            if message.caption:

                album["caption"] = message.caption

            # Memperbarui versi album
            album["version"] += 1

            print(
                "[INFO] Foto ditambahkan ke album."
            )

            # Menjadwalkan pemeriksaan album
            asyncio.create_task(
                finish_album_later(
                    album_key,
                    album["version"]
                )
            )

        # ==================================
        # Jika hanya satu foto
        # ==================================

        else:

            caption = message.caption or ""

            # Membuat folder berdasarkan caption
            folder = await create_folder_name(
                caption,
                group_folder
            )

            print(
                f"[INFO] Folder tujuan: {folder}"
            )

            # Menyimpan foto
            await save_photo(
                photo_file,
                folder
            )


# ==========================================
# 11. PENGATURAN BOT
# ==========================================

async def setup_bot(application):

    await application.bot.delete_webhook(
        drop_pending_updates=False
    )

    print("[INFO] Konfigurasi bot selesai.")


# ==========================================
# 12. MENJALANKAN BOT
# ==========================================

def main():

    if not TOKEN:

        raise SystemExit(
            "Token tidak ditemukan. "
            "Atur TELEGRAM_BOT_TOKEN terlebih dahulu."
        )

    app = (
        Application.builder()
        .token(TOKEN)
        .post_init(setup_bot)
        .build()
    )

    # Menerima berbagai jenis pesan
    app.add_handler(
        MessageHandler(
            filters.ALL,
            handle_message
        )
    )

    print("\n========================================")
    print("BOT TELEGRAM BERHASIL DIJALANKAN")
    print("Menunggu pesan dari grup Telegram...")
    print("========================================\n")

    app.run_polling(
        allowed_updates=Update.ALL_TYPES,
        drop_pending_updates=False
    )


if __name__ == "__main__":

    main()
