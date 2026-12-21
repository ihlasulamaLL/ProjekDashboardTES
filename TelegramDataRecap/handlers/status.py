"""Handler untuk perintah dan pilihan status pengerjaan lapangan."""

import asyncio
from datetime import datetime
from html import escape

from telegram import InlineKeyboardButton, InlineKeyboardMarkup, Update
from telegram.ext import ContextTypes

from services.cloud_storage import get_group_prefix
from services.database import session_scope, update_job_field_status

DAFTAR_STATUS = {
    "status_belum": "🔴 Belum di Proses",
    "status_proses": "🟡 Sedang di Proses",
    "status_selesai": "🟢 Selesai",
}

CALLBACK_TO_DB_STATUS = {
    "status_belum": "belum_proses",
    "status_proses": "sedang_proses",
    "status_selesai": "selesai",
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
    """Tangani callback tombol status dan simpan perubahannya ke Supabase."""
    query = update.callback_query
    chat = update.effective_chat
    if query is None or chat is None:
        return

    db_status = CALLBACK_TO_DB_STATUS.get(query.data)
    if db_status is None:
        await query.answer("Pilihan status tidak dikenali.", show_alert=True)
        return

    await query.answer()

    status_terpilih = DAFTAR_STATUS[query.data]
    group_name = chat.title or chat.username or f"chat_{chat.id}"
    r2_prefix = get_group_prefix(chat.id, group_name)

    user = query.from_user
    user_id = user.id if user else None
    nama_petugas = (
        (user.full_name or user.first_name)
        if user and (user.full_name or user.first_name)
        else "Tidak diketahui"
    )
    username = user.username if user else None

    def _simpan_status_ke_db():
        with session_scope() as db:
            update_job_field_status(
                db=db,
                telegram_chat_id=chat.id,
                group_name=group_name,
                r2_prefix=r2_prefix,
                status=db_status,
                changed_by_telegram_id=user_id,
                changed_by_name=nama_petugas,
                changed_by_username=username,
            )

    try:
        await asyncio.to_thread(_simpan_status_ke_db)
    except Exception as error:
        print(f"[GAGAL][DB] Gagal menyimpan status grup {chat.id}: {error}")
        await query.edit_message_text(
            text=(
                "❌ <b>Gagal menyimpan status ke database.</b>\n"
                "Silakan coba tekan tombol status beberapa saat lagi."
            ),
            parse_mode="HTML",
        )
        return

    waktu_lokal = datetime.now().astimezone().strftime("%d-%m-%Y %H:%M:%S")
    await query.edit_message_text(
        text=(
            f"Status diperbarui menjadi: <b>{escape(status_terpilih)}</b>\n"
            f"Oleh petugas: {escape(nama_petugas)}\n"
            f"Waktu: {waktu_lokal}"
        ),
        parse_mode="HTML",
    )

    print(f"[LOG][DB] Grup '{group_name}' ({chat.id}) -> {db_status} oleh {nama_petugas}")