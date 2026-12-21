from telegram import InlineKeyboardButton, InlineKeyboardMarkup, Update
from telegram.ext import ApplicationBuilder, CallbackQueryHandler, CommandHandler, ContextTypes

# Ganti dengan token BARU dari @BotFather (pastikan tetap di dalam tanda kutip)
TOKEN = "YOUR_TELEGRAM_BOT_TOKEN_HERE"

# 1. Fungsi menampilkan tombol opsi status untuk petugas
async def kirim_opsi_status(update: Update, context: ContextTypes.DEFAULT_TYPE):
    keyboard = [
        [InlineKeyboardButton("🔴 Belum di Proses", callback_data="status_belum")],
        [InlineKeyboardButton("🟡 Sedang di Proses", callback_data="status_proses")],
        [InlineKeyboardButton("🟢 Selesai", callback_data="status_selesai")],
    ]
    reply_markup = InlineKeyboardMarkup(keyboard)
    
    await update.message.reply_text(
        "Silakan perbarui status pengerjaan lapangan:",
        reply_markup=reply_markup
    )

# 2. Fungsi menangani saat salah satu tombol ditekan petugas
async def tangani_pilihan_status(update: Update, context: ContextTypes.DEFAULT_TYPE):
    query = update.callback_query
    await query.answer()

    daftar_status = {
        "status_belum": "🔴 Belum di Proses",
        "status_proses": "🟡 Sedang Proses",
        "status_selesai": "🟢 Selesai",
    }

    status_terpilih = daftar_status.get(query.data, "Tidak diketahui")
    nama_petugas = query.from_user.first_name

    await query.edit_message_text(
        text=f"Status diperbarui menjadi: *{status_terpilih}*\nOleh petugas: {nama_petugas}",
        parse_mode="Markdown"
    )

    print(f"[LOG] Petugas {nama_petugas} memilih: {status_terpilih}")

import logging

# Menampilkan log detail aktivitas bot di terminal
logging.basicConfig(
    format="%(asctime)s - %(name)s - %(levelname)s - %(message)s",
    level=logging.INFO
)

# 3. Bagian utama untuk menjalankan bot (POSISINYA DI PALING BAWAH)
if __name__ == "__main__":
    app = ApplicationBuilder().token(TOKEN).build()

    app.add_handler(CommandHandler("start", kirim_opsi_status))
    app.add_handler(CommandHandler("status", kirim_opsi_status))
    app.add_handler(CallbackQueryHandler(tangani_pilihan_status, pattern="^status_"))

    print("Bot berjalan... Tekan Ctrl+C untuk berhenti.")
    app.run_polling(drop_pending_updates=True)

