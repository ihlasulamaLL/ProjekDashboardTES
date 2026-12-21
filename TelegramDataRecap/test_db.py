"""Skrip pengujian koneksi, pembuatan tabel, dan simulasi CRUD Supabase."""

import sys

from services.database import (
    Job,
    init_db,
    save_photo_metadata,
    session_scope,
    test_db_connection,
    update_job_field_status,
)

TEST_CHAT_ID = -1009999999999
TEST_GROUP_NAME = "Grup Uji Coba Makassar"
TEST_R2_PREFIX = f"telegram/{TEST_GROUP_NAME} ({TEST_CHAT_ID})"


def main():
    keep_data = "--keep" in sys.argv

    # 1. Uji koneksi ke Supabase
    print("[1] Menguji koneksi ke Supabase...")
    if not test_db_connection():
        raise SystemExit("[GAGAL] Koneksi database gagal. Periksa DATABASE_URL di .env.")

    # 2. Buat 5 tabel di Supabase jika belum ada
    print("\n[2] Menginisialisasi tabel di Supabase...")
    init_db()

    # 3. Simulasi alur kerja lapangan (status + metadata foto)
    print("\n[3] Menguji simpan data pekerjaan, status, dan metadata foto...")
    with session_scope() as db:
        # Pastikan tidak ada sisa data test sebelumnya
        old_job = db.query(Job).filter(Job.telegram_chat_id == TEST_CHAT_ID).first()
        if old_job is not None:
            db.delete(old_job)
            db.flush()

        # Simulasi petugas menekan tombol "Sedang Proses"
        job = update_job_field_status(
            db=db,
            telegram_chat_id=TEST_CHAT_ID,
            group_name=TEST_GROUP_NAME,
            r2_prefix=TEST_R2_PREFIX,
            status="sedang_proses",
            changed_by_telegram_id=123456789,
            changed_by_name="Petugas Uji",
            changed_by_username="petugas_uji",
        )

        # Simulasi petugas kirim 1 foto ODF Server
        save_photo_metadata(
            db=db,
            telegram_chat_id=TEST_CHAT_ID,
            group_name=TEST_GROUP_NAME,
            r2_prefix=TEST_R2_PREFIX,
            folder_name="ODF Server",
            r2_folder_prefix=f"{TEST_R2_PREFIX}/ODF Server",
            file_name="foto_001.jpg",
            object_key=f"{TEST_R2_PREFIX}/ODF Server/foto_001.jpg",
            telegram_message_id=101,
            media_group_id="album_test_1",
            uploaded_by_telegram_id=123456789,
            uploaded_by_name="Petugas Uji",
        )

        # Simulasi petugas kirim 2 foto ke folder JB A (pengiriman berulang ke folder sama)
        for idx in (1, 2):
            save_photo_metadata(
                db=db,
                telegram_chat_id=TEST_CHAT_ID,
                group_name=TEST_GROUP_NAME,
                r2_prefix=TEST_R2_PREFIX,
                folder_name="JB A",
                r2_folder_prefix=f"{TEST_R2_PREFIX}/JB A",
                file_name=f"foto_{idx:03d}.jpg",
                object_key=f"{TEST_R2_PREFIX}/JB A/foto_{idx:03d}.jpg",
                telegram_message_id=101 + idx,
                media_group_id="album_test_2",
                uploaded_by_telegram_id=123456789,
                uploaded_by_name="Petugas Uji",
            )

        # Verifikasi hasil baca ulang dari database
        db.refresh(job)
        print(f"  Job ID        : {job.id}")
        print(f"  Nama Grup     : {job.group_name}")
        print(f"  Status Lapangan: {job.field_status} (Tahap: {job.current_stage})")
        print(f"  Jumlah Riwayat: {len(job.status_history)}")
        print(f"  Jumlah Folder : {len(job.folders)}")
        for folder in job.folders:
            print(f"    - {folder.folder_name} (kategori: {folder.category}, foto: {len(folder.photos)})")

        assert job.field_status == "sedang_proses"
        assert job.stage_kerja_lapangan == "proses"
        assert len(job.status_history) == 1
        assert len(job.folders) == 2
        assert len(job.photos) == 3

        # Bersihkan data uji coba kecuali dijalankan dengan --keep
        if not keep_data:
            db.delete(job)
            print("\n[4] Data uji coba dibersihkan kembali (gunakan --keep jika ingin melihat datanya di Supabase).")
        else:
            print("\n[4] Data uji coba disimpan di Supabase (--keep aktif).")

    print("\n================================")
    print("SEMUA PENGUJIAN DATABASE BERHASIL")
    print("================================")


if __name__ == "__main__":
    main()