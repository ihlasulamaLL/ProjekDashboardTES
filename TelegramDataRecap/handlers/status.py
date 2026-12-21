"""Handler untuk perintah dan pilihan status pengerjaan lapangan."""

from telegram import InlineKeyboardButton, InlineKeyboardMarkup, Update
from telegram.ext import ContextTypes
from telegram.helpers import escape_markdown

DAFTAR_STATUS = {
    "status_belum": "🔴 Belum di Proses",
    "status_proses": "🟡 Sedang Proses",
    "status_selesai": "🟢 Selesai",
}


async def kirim_opsi_status(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """Tampilkan tombol inline untuk memilih status pengerjaan lapangan."""
    message = update.effective_message
    if message is None:
        return

    keyboard = [
        [InlineKeyboardButton("🔴 Belum Proses", callback_data="status_belum")],
        [InlineKeyboardButton("🟡 Sedang Proses", callback_data="status_proses")],
        [InlineKeyboardButton("🟢 Selesai", callback_data="status_selesai")],
    ]
    reply_markup = InlineKeyboardMarkup(keyboard)

    await message.reply_text(
        "Silakan perbarui status pengerjaan lapangan:",
        reply_markup=reply_markup,
    )


async def tangani_pilihan_status(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """Tangani callback saat petugas menekan salah satu tombol status."""
    query = update.callback_query
    if query is None:
        return

    await query.answer()

    status_terpilih = DAFTAR_STATUS.get(query.data, "Tidak diketahui")
    nama_petugas = (
        query.from_user.first_name
        if query.from_user and query.from_user.first_name
        else "Tidak diketahui"
    )
    nama_petugas_aman = escape_markdown(nama_petugas, version=1)

    await query.edit_message_text(
        text=(
            f"Status diperbarui menjadi: *{status_terpilih}*\n"
            f"Oleh petugas: {nama_petugas_aman}"
        ),
        parse_mode="Markdown",
    )

    print(f"[LOG] Petugas {nama_petugas} memilih: {status_terpilih}")
