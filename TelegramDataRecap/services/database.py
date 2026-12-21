"""Helper koneksi Supabase (PostgreSQL), model ORM, dan operasi database."""

import json
import os
import re
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path
from typing import Optional

from dotenv import load_dotenv
from sqlalchemy import (
    BigInteger,
    Boolean,
    Column,
    DateTime,
    ForeignKey,
    Integer,
    String,
    Text,
    UniqueConstraint,
    create_engine,
    text,
)
from sqlalchemy.orm import DeclarativeBase, Session, relationship, sessionmaker


# ==========================================
# 1. KONFIGURASI KONEKSI DATABASE
# ==========================================

PROJECT_DIR = Path(__file__).resolve().parents[1]
load_dotenv(PROJECT_DIR / ".env")

RAW_DATABASE_URL = (os.getenv("DATABASE_URL") or "").strip()
if not RAW_DATABASE_URL:
    raise RuntimeError("DATABASE_URL belum diatur di file .env.")


def _normalize_database_url(url: str) -> str:
    """Pastikan skema memakai driver psycopg (v3) dan SSL aktif."""
    if url.startswith("postgres://"):
        url = "postgresql+psycopg://" + url[len("postgres://"):]
    elif url.startswith("postgresql://"):
        url = "postgresql+psycopg://" + url[len("postgresql://"):]

    if "sslmode=" not in url:
        separator = "&" if "?" in url else "?"
        url = f"{url}{separator}sslmode=require"
    return url


DATABASE_URL = _normalize_database_url(RAW_DATABASE_URL)

engine = create_engine(
    DATABASE_URL,
    pool_pre_ping=True,
    pool_size=5,
    max_overflow=10,
)

SessionLocal = sessionmaker(bind=engine, autoflush=False, autocommit=False)


class Base(DeclarativeBase):
    pass


def utc_now() -> datetime:
    return datetime.now(timezone.utc)


VALID_FIELD_STATUSES = {"belum_proses", "sedang_proses", "selesai"}
FIELD_TO_STAGE_STATUS = {
    "belum_proses": "belum",
    "sedang_proses": "proses",
    "selesai": "selesai",
}


# ==========================================
# 2. MODEL ORM (5 TABEL UTAMA)
# ==========================================

class Job(Base):
    """Representasi 1 grup Telegram = 1 pekerjaan."""

    __tablename__ = "jobs"

    id = Column(Integer, primary_key=True, index=True)
    telegram_chat_id = Column(BigInteger, unique=True, nullable=False, index=True)
    group_name = Column(String(255), nullable=False)
    r2_prefix = Column(String(500), nullable=False)

    # 5 Tahapan Bisnis Perusahaan ("belum", "proses", "selesai")
    current_stage = Column(String(50), nullable=False, default="prakerja")
    stage_prakerja = Column(String(30), nullable=False, default="belum")
    stage_kerja_lapangan = Column(String(30), nullable=False, default="belum")
    stage_administrasi = Column(String(30), nullable=False, default="belum")
    stage_penagihan = Column(String(30), nullable=False, default="belum")
    stage_pencairan = Column(String(30), nullable=False, default="belum")

    # Status Pekerjaan Lapangan dari Telegram Bot ("belum_proses", "sedang_proses", "selesai")
    field_status = Column(String(30), nullable=False, default="belum_proses")
    last_status_by_id = Column(BigInteger, nullable=True)
    last_status_by_name = Column(String(255), nullable=True)
    last_status_by_username = Column(String(255), nullable=True)
    last_status_at = Column(DateTime(timezone=True), nullable=True)

    created_at = Column(DateTime(timezone=True), nullable=False, default=utc_now)
    updated_at = Column(DateTime(timezone=True), nullable=False, default=utc_now, onupdate=utc_now)

    status_history = relationship(
        "JobStatusHistory",
        back_populates="job",
        cascade="all, delete-orphan",
        order_by="desc(JobStatusHistory.changed_at)",
    )
    folders = relationship(
        "DocumentationFolder",
        back_populates="job",
        cascade="all, delete-orphan",
    )
    photos = relationship(
        "DocumentationPhoto",
        back_populates="job",
        cascade="all, delete-orphan",
    )


class JobStatusHistory(Base):
    """Riwayat perubahan status pekerjaan lapangan oleh petugas."""

    __tablename__ = "job_status_history"

    id = Column(Integer, primary_key=True, index=True)
    job_id = Column(Integer, ForeignKey("jobs.id", ondelete="CASCADE"), nullable=False, index=True)

    status = Column(String(30), nullable=False)
    changed_by_telegram_id = Column(BigInteger, nullable=True)
    changed_by_name = Column(String(255), nullable=False)
    changed_by_username = Column(String(255), nullable=True)
    changed_at = Column(DateTime(timezone=True), nullable=False, default=utc_now, index=True)

    job = relationship("Job", back_populates="status_history")


class DocumentationFolder(Base):
    """Folder dokumentasi per pekerjaan (ODF Server, ODF User, JB, tanpa caption)."""

    __tablename__ = "documentation_folders"
    __table_args__ = (
        UniqueConstraint("job_id", "folder_name", name="uq_job_folder_name"),
    )

    id = Column(Integer, primary_key=True, index=True)
    job_id = Column(Integer, ForeignKey("jobs.id", ondelete="CASCADE"), nullable=False, index=True)

    folder_name = Column(String(150), nullable=False)
    r2_folder_prefix = Column(String(650), nullable=False)
    category = Column(String(50), nullable=False, default="lainnya")

    created_at = Column(DateTime(timezone=True), nullable=False, default=utc_now)
    updated_at = Column(DateTime(timezone=True), nullable=False, default=utc_now, onupdate=utc_now)

    job = relationship("Job", back_populates="folders")
    photos = relationship(
        "DocumentationPhoto",
        back_populates="folder",
        cascade="all, delete-orphan",
        order_by="DocumentationPhoto.uploaded_at",
    )


class DocumentationPhoto(Base):
    """Metadata foto dokumentasi yang file-nya tersimpan di Cloudflare R2."""

    __tablename__ = "documentation_photos"

    id = Column(Integer, primary_key=True, index=True)
    job_id = Column(Integer, ForeignKey("jobs.id", ondelete="CASCADE"), nullable=False, index=True)
    folder_id = Column(
        Integer,
        ForeignKey("documentation_folders.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )

    file_name = Column(String(255), nullable=False)
    object_key = Column(String(800), unique=True, nullable=False)
    content_type = Column(String(100), nullable=False, default="image/jpeg")

    telegram_message_id = Column(BigInteger, nullable=True)
    telegram_file_id = Column(String(255), nullable=True)
    media_group_id = Column(String(100), nullable=True, index=True)
    uploaded_by_telegram_id = Column(BigInteger, nullable=True)
    uploaded_by_name = Column(String(255), nullable=True)

    # Diisi admin di dashboard: "belum_diklasifikasi", "sebelum_joint", "setelah_joint", dll.
    photo_condition = Column(String(50), nullable=False, default="belum_diklasifikasi")
    admin_note = Column(Text, nullable=True)

    uploaded_at = Column(DateTime(timezone=True), nullable=False, default=utc_now, index=True)

    job = relationship("Job", back_populates="photos")
    folder = relationship("DocumentationFolder", back_populates="photos")


class SyncFailure(Base):
    """Log kegagalan sinkronisasi metadata DB setelah upload ke R2."""

    __tablename__ = "sync_failures"

    id = Column(Integer, primary_key=True, index=True)
    telegram_chat_id = Column(BigInteger, nullable=True, index=True)
    object_key = Column(String(800), nullable=True)
    payload_json = Column(Text, nullable=False)
    error_message = Column(Text, nullable=False)
    retry_count = Column(Integer, nullable=False, default=0)
    resolved = Column(Boolean, nullable=False, default=False, index=True)

    created_at = Column(DateTime(timezone=True), nullable=False, default=utc_now)
    resolved_at = Column(DateTime(timezone=True), nullable=True)


# ==========================================
# 3. HELPER SESSION & INISIALISASI
# ==========================================

@contextmanager
def session_scope():
    """Context manager transaksi DB untuk Bot Telegram dan skrip CLI."""
    db = SessionLocal()
    try:
        yield db
        db.commit()
    except Exception:
        db.rollback()
        raise
    finally:
        db.close()


def get_db():
    """Dependency session DB untuk endpoint FastAPI."""
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()


def test_db_connection() -> bool:
    """Uji koneksi ke database Supabase."""
    try:
        with engine.connect() as conn:
            conn.execute(text("SELECT 1"))
        print("[DB] Koneksi Supabase PostgreSQL berhasil!")
        return True
    except Exception as error:
        print("[DB] Koneksi Supabase PostgreSQL gagal:", error)
        return False


def init_db() -> None:
    """Buat seluruh tabel di Supabase jika belum tersedia."""
    Base.metadata.create_all(bind=engine)
    print("[DB] Inisialisasi tabel database selesai.")


# ==========================================
# 4. HELPER OPERASI BISNIS (BOT & API)
# ==========================================

def classify_folder_category(folder_name: str) -> str:
    """Kategorikan nama folder berdasarkan caption Telegram."""
    normalized = (folder_name or "").strip().lower()
    if normalized == "odf server":
        return "odf_server"
    if normalized == "odf user":
        return "odf_user"
    if re.match(r"^jb(?:\b|[\s_-]|\d)", normalized):
        return "jb"
    if normalized.startswith("tanpacaption"):
        return "tanpa_caption"
    return "lainnya"


def get_or_create_job(
    db: Session,
    telegram_chat_id: int,
    group_name: str,
    r2_prefix: str,
) -> Job:
    """Ambil data pekerjaan berdasarkan chat_id, atau buat baru jika belum ada."""
    job = db.query(Job).filter(Job.telegram_chat_id == telegram_chat_id).first()
    if job is None:
        job = Job(
            telegram_chat_id=telegram_chat_id,
            group_name=group_name,
            r2_prefix=r2_prefix,
        )
        db.add(job)
        db.flush()
    else:
        if group_name and job.group_name != group_name:
            job.group_name = group_name
        if r2_prefix and job.r2_prefix != r2_prefix:
            job.r2_prefix = r2_prefix
        db.flush()
    return job


def update_job_field_status(
    db: Session,
    telegram_chat_id: int,
    group_name: str,
    r2_prefix: str,
    status: str,
    changed_by_telegram_id: Optional[int],
    changed_by_name: str,
    changed_by_username: Optional[str] = None,
) -> Job:
    """Perbarui status kerja lapangan dan catat riwayat perubahannya."""
    if status not in VALID_FIELD_STATUSES:
        raise ValueError(f"Status tidak valid: {status}")

    now = utc_now()
    job = get_or_create_job(db, telegram_chat_id, group_name, r2_prefix)

    job.field_status = status
    job.stage_kerja_lapangan = FIELD_TO_STAGE_STATUS[status]
    if status in {"sedang_proses", "selesai"} and job.current_stage == "prakerja":
        job.current_stage = "kerja_lapangan"

    job.last_status_by_id = changed_by_telegram_id
    job.last_status_by_name = changed_by_name
    job.last_status_by_username = changed_by_username
    job.last_status_at = now

    history = JobStatusHistory(
        job_id=job.id,
        status=status,
        changed_by_telegram_id=changed_by_telegram_id,
        changed_by_name=changed_by_name,
        changed_by_username=changed_by_username,
        changed_at=now,
    )
    db.add(history)
    db.flush()
    return job


def get_or_create_folder(
    db: Session,
    job_id: int,
    folder_name: str,
    r2_folder_prefix: str,
) -> DocumentationFolder:
    """Ambil folder dokumentasi berdasarkan job_id & nama folder, atau buat baru."""
    folder = (
        db.query(DocumentationFolder)
        .filter(
            DocumentationFolder.job_id == job_id,
            DocumentationFolder.folder_name == folder_name,
        )
        .first()
    )
    if folder is None:
        folder = DocumentationFolder(
            job_id=job_id,
            folder_name=folder_name,
            r2_folder_prefix=r2_folder_prefix,
            category=classify_folder_category(folder_name),
        )
        db.add(folder)
        db.flush()
    else:
        folder.updated_at = utc_now()
        db.flush()
    return folder


def save_photo_metadata(
    db: Session,
    telegram_chat_id: int,
    group_name: str,
    r2_prefix: str,
    folder_name: str,
    r2_folder_prefix: str,
    file_name: str,
    object_key: str,
    content_type: str = "image/jpeg",
    telegram_message_id: Optional[int] = None,
    telegram_file_id: Optional[str] = None,
    media_group_id: Optional[str] = None,
    uploaded_by_telegram_id: Optional[int] = None,
    uploaded_by_name: Optional[str] = None,
) -> DocumentationPhoto:
    """Simpan metadata foto hasil upload R2 ke tabel documentation_photos."""
    existing = (
        db.query(DocumentationPhoto)
        .filter(DocumentationPhoto.object_key == object_key)
        .first()
    )
    if existing is not None:
        return existing

    job = get_or_create_job(db, telegram_chat_id, group_name, r2_prefix)
    folder = get_or_create_folder(db, job.id, folder_name, r2_folder_prefix)

    photo = DocumentationPhoto(
        job_id=job.id,
        folder_id=folder.id,
        file_name=file_name,
        object_key=object_key,
        content_type=content_type or "image/jpeg",
        telegram_message_id=telegram_message_id,
        telegram_file_id=telegram_file_id,
        media_group_id=media_group_id,
        uploaded_by_telegram_id=uploaded_by_telegram_id,
        uploaded_by_name=uploaded_by_name,
    )
    db.add(photo)
    db.flush()
    return photo


def log_sync_failure(
    db: Session,
    telegram_chat_id: Optional[int],
    object_key: Optional[str],
    payload: dict,
    error_message: str,
) -> SyncFailure:
    """Catat kegagalan simpan metadata agar bisa di-retry di lain waktu."""
    failure = SyncFailure(
        telegram_chat_id=telegram_chat_id,
        object_key=object_key,
        payload_json=json.dumps(payload, ensure_ascii=False, default=str),
        error_message=error_message,
    )
    db.add(failure)
    db.flush()
    return failure