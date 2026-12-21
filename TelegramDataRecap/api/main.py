"""Backend REST API FastAPI untuk Dashboard Monitoring PT TeknikaTama Energi Solusi."""

import os
from contextlib import asynccontextmanager
from datetime import datetime
from typing import List, Literal, Optional

from fastapi import Depends, FastAPI, HTTPException, Query
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel, Field
from sqlalchemy import func
from sqlalchemy.orm import Session, selectinload

from services.cloud_storage import create_presigned_url, test_r2_connection
from services.database import (
    DocumentationFolder,
    DocumentationPhoto,
    Job,
    JobStatusHistory,
    SyncFailure,
    get_db,
    init_db,
    test_db_connection,
)


# ==========================================
# 1. KONFIGURASI & LIFESPAN STARTUP
# ==========================================

PRESIGNED_EXPIRES_SECONDS = 900  # 15 menit

StageStatus = Literal["belum", "proses", "selesai"]
BusinessStage = Literal[
    "prakerja",
    "kerja_lapangan",
    "administrasi",
    "penagihan",
    "pencairan",
]
PhotoCondition = Literal[
    "belum_diklasifikasi",
    "sebelum_diproses",
    "sebelum_joint",
    "setelah_joint",
    "pelabelan",
    "lainnya",
]


@asynccontextmanager
async def lifespan(app: FastAPI):
    """Pastikan koneksi database & R2 siap saat API dijalankan."""
    if not test_db_connection():
        raise RuntimeError("FastAPI gagal terhubung ke Supabase PostgreSQL.")
    init_db()

    if not test_r2_connection():
        raise RuntimeError("FastAPI gagal terhubung ke Cloudflare R2.")

    yield


app = FastAPI(
    title="API Monitoring Pekerjaan & Dokumentasi Lapangan",
    description="Backend FastAPI untuk dashboard PT TeknikaTama Energi Solusi.",
    version="1.0.0",
    lifespan=lifespan,
)

raw_origins = os.getenv(
    "CORS_ORIGINS",
    "http://localhost:5173,http://127.0.0.1:5173,http://localhost:3000,http://127.0.0.1:3000",
)
allowed_origins = [origin.strip() for origin in raw_origins.split(",") if origin.strip()]

app.add_middleware(
    CORSMiddleware,
    allow_origins=allowed_origins,
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)


# ==========================================
# 2. SKEMA REQUEST & RESPONSE (PYDANTIC)
# ==========================================

class StageUpdateRequest(BaseModel):
    current_stage: Optional[BusinessStage] = None
    stage_prakerja: Optional[StageStatus] = None
    stage_kerja_lapangan: Optional[StageStatus] = None
    stage_administrasi: Optional[StageStatus] = None
    stage_penagihan: Optional[StageStatus] = None
    stage_pencairan: Optional[StageStatus] = None


class PhotoReviewRequest(BaseModel):
    photo_condition: Optional[PhotoCondition] = None
    admin_note: Optional[str] = Field(default=None, max_length=1000)


class StatusHistoryOut(BaseModel):
    id: int
    status: str
    changed_by_telegram_id: Optional[int]
    changed_by_name: str
    changed_by_username: Optional[str]
    changed_at: datetime

    model_config = {"from_attributes": True}


class FolderSummaryOut(BaseModel):
    id: int
    folder_name: str
    r2_folder_prefix: str
    category: str
    photo_count: int
    classified_count: int
    created_at: datetime
    updated_at: datetime


class PhotoOut(BaseModel):
    id: int
    job_id: int
    folder_id: int
    folder_name: str
    folder_category: str
    file_name: str
    object_key: str
    content_type: str
    presigned_url: str
    media_group_id: Optional[str]
    uploaded_by_name: Optional[str]
    photo_condition: str
    admin_note: Optional[str]
    uploaded_at: datetime


class JobListItemOut(BaseModel):
    id: int
    telegram_chat_id: int
    group_name: str
    r2_prefix: str
    current_stage: str
    stage_prakerja: str
    stage_kerja_lapangan: str
    stage_administrasi: str
    stage_penagihan: str
    stage_pencairan: str
    field_status: str
    last_status_by_name: Optional[str]
    last_status_by_username: Optional[str]
    last_status_at: Optional[datetime]
    total_folders: int
    total_photos: int
    has_odf_server: bool
    has_odf_user: bool
    jb_folder_count: int
    unclassified_photos: int
    created_at: datetime
    updated_at: datetime


class JobDetailOut(JobListItemOut):
    folders: List[FolderSummaryOut]
    status_history: List[StatusHistoryOut]


# ==========================================
# 3. HELPER SERIALISASI
# ==========================================

def _build_job_summary_fields(job: Job) -> dict:
    folders = job.folders or []
    photos = job.photos or []

    has_odf_server = any(f.category == "odf_server" for f in folders)
    has_odf_user = any(f.category == "odf_user" for f in folders)
    jb_folder_count = sum(1 for f in folders if f.category == "jb")
    unclassified_photos = sum(
        1 for p in photos if p.photo_condition == "belum_diklasifikasi"
    )

    return {
        "id": job.id,
        "telegram_chat_id": job.telegram_chat_id,
        "group_name": job.group_name,
        "r2_prefix": job.r2_prefix,
        "current_stage": job.current_stage,
        "stage_prakerja": job.stage_prakerja,
        "stage_kerja_lapangan": job.stage_kerja_lapangan,
        "stage_administrasi": job.stage_administrasi,
        "stage_penagihan": job.stage_penagihan,
        "stage_pencairan": job.stage_pencairan,
        "field_status": job.field_status,
        "last_status_by_name": job.last_status_by_name,
        "last_status_by_username": job.last_status_by_username,
        "last_status_at": job.last_status_at,
        "total_folders": len(folders),
        "total_photos": len(photos),
        "has_odf_server": has_odf_server,
        "has_odf_user": has_odf_user,
        "jb_folder_count": jb_folder_count,
        "unclassified_photos": unclassified_photos,
        "created_at": job.created_at,
        "updated_at": job.updated_at,
    }


def _photo_to_out(photo: DocumentationPhoto, folder: DocumentationFolder) -> PhotoOut:
    return PhotoOut(
        id=photo.id,
        job_id=photo.job_id,
        folder_id=photo.folder_id,
        folder_name=folder.folder_name,
        folder_category=folder.category,
        file_name=photo.file_name,
        object_key=photo.object_key,
        content_type=photo.content_type,
        presigned_url=create_presigned_url(
            photo.object_key,
            expires_in=PRESIGNED_EXPIRES_SECONDS,
        ),
        media_group_id=photo.media_group_id,
        uploaded_by_name=photo.uploaded_by_name,
        photo_condition=photo.photo_condition,
        admin_note=photo.admin_note,
        uploaded_at=photo.uploaded_at,
    )


# ==========================================
# 4. ENDPOINT API
# ==========================================

@app.get("/health")
def health_check():
    """Cek kesehatan layanan API, database, dan Cloudflare R2."""
    db_ok = test_db_connection()
    r2_ok = test_r2_connection()
    return {
        "status": "ok" if (db_ok and r2_ok) else "degraded",
        "database": "connected" if db_ok else "error",
        "r2": "connected" if r2_ok else "error",
    }


@app.get("/api/summary")
def get_dashboard_summary(db: Session = Depends(get_db)):
    """Ringkasan statistik pekerjaan untuk kartu header Dashboard."""
    total_jobs = db.query(func.count(Job.id)).scalar() or 0
    total_photos = db.query(func.count(DocumentationPhoto.id)).scalar() or 0
    unresolved_failures = (
        db.query(func.count(SyncFailure.id))
        .filter(SyncFailure.resolved.is_(False))
        .scalar()
        or 0
    )

    field_status_rows = (
        db.query(Job.field_status, func.count(Job.id))
        .group_by(Job.field_status)
        .all()
    )
    stage_rows = (
        db.query(Job.current_stage, func.count(Job.id))
        .group_by(Job.current_stage)
        .all()
    )

    return {
        "total_jobs": total_jobs,
        "total_photos": total_photos,
        "unresolved_sync_failures": unresolved_failures,
        "by_field_status": {status: count for status, count in field_status_rows},
        "by_current_stage": {stage: count for stage, count in stage_rows},
    }


@app.get("/api/jobs", response_model=List[JobListItemOut])
def list_jobs(
    search: Optional[str] = Query(default=None, description="Cari berdasarkan nama grup"),
    field_status: Optional[str] = Query(default=None, description="Filter status kerja lapangan"),
    current_stage: Optional[BusinessStage] = Query(default=None, description="Filter tahapan bisnis"),
    db: Session = Depends(get_db),
):
    """Ambil daftar seluruh pekerjaan beserta progres 5 tahapan dan kelengkapan foto."""
    query = db.query(Job).options(
        selectinload(Job.folders),
        selectinload(Job.photos),
    )

    if search and search.strip():
        query = query.filter(Job.group_name.ilike(f"%{search.strip()}%"))
    if field_status:
        query = query.filter(Job.field_status == field_status)
    if current_stage:
        query = query.filter(Job.current_stage == current_stage)

    jobs = query.order_by(Job.updated_at.desc()).all()
    return [JobListItemOut(**_build_job_summary_fields(job)) for job in jobs]


@app.get("/api/jobs/{job_id}", response_model=JobDetailOut)
def get_job_detail(job_id: int, db: Session = Depends(get_db)):
    """Ambil detail 1 pekerjaan, daftar folder dokumentasi, dan riwayat status."""
    job = (
        db.query(Job)
        .options(
            selectinload(Job.folders).selectinload(DocumentationFolder.photos),
            selectinload(Job.photos),
            selectinload(Job.status_history),
        )
        .filter(Job.id == job_id)
        .first()
    )
    if job is None:
        raise HTTPException(status_code=404, detail="Pekerjaan tidak ditemukan.")

    folders_out = []
    for folder in sorted(job.folders, key=lambda f: f.folder_name.lower()):
        folder_photos = folder.photos or []
        classified = sum(
            1 for p in folder_photos if p.photo_condition != "belum_diklasifikasi"
        )
        folders_out.append(
            FolderSummaryOut(
                id=folder.id,
                folder_name=folder.folder_name,
                r2_folder_prefix=folder.r2_folder_prefix,
                category=folder.category,
                photo_count=len(folder_photos),
                classified_count=classified,
                created_at=folder.created_at,
                updated_at=folder.updated_at,
            )
        )

    history_out = [
        StatusHistoryOut.model_validate(item) for item in (job.status_history or [])
    ]

    summary = _build_job_summary_fields(job)
    return JobDetailOut(
        **summary,
        folders=folders_out,
        status_history=history_out,
    )


@app.get("/api/jobs/{job_id}/photos", response_model=List[PhotoOut])
def list_job_photos(
    job_id: int,
    folder_id: Optional[int] = Query(default=None),
    photo_condition: Optional[PhotoCondition] = Query(default=None),
    db: Session = Depends(get_db),
):
    """Ambil daftar foto pekerjaan dengan presigned URL R2 untuk ditampilkan di dashboard."""
    job_exists = db.query(Job.id).filter(Job.id == job_id).first()
    if job_exists is None:
        raise HTTPException(status_code=404, detail="Pekerjaan tidak ditemukan.")

    query = (
        db.query(DocumentationPhoto, DocumentationFolder)
        .join(DocumentationFolder, DocumentationPhoto.folder_id == DocumentationFolder.id)
        .filter(DocumentationPhoto.job_id == job_id)
    )

    if folder_id is not None:
        query = query.filter(DocumentationPhoto.folder_id == folder_id)
    if photo_condition is not None:
        query = query.filter(DocumentationPhoto.photo_condition == photo_condition)

    rows = query.order_by(
        DocumentationFolder.folder_name.asc(),
        DocumentationPhoto.uploaded_at.asc(),
    ).all()

    return [_photo_to_out(photo, folder) for photo, folder in rows]


@app.patch("/api/jobs/{job_id}/stages", response_model=JobListItemOut)
def update_job_stages(
    job_id: int,
    payload: StageUpdateRequest,
    db: Session = Depends(get_db),
):
    """Perbarui tahapan bisnis pekerjaan oleh admin dari dashboard."""
    job = (
        db.query(Job)
        .options(selectinload(Job.folders), selectinload(Job.photos))
        .filter(Job.id == job_id)
        .first()
    )
    if job is None:
        raise HTTPException(status_code=404, detail="Pekerjaan tidak ditemukan.")

    updates = payload.model_dump(exclude_unset=True)
    if not updates:
        raise HTTPException(status_code=400, detail="Tidak ada perubahan yang dikirim.")

    for field_name, value in updates.items():
        setattr(job, field_name, value)

    db.commit()
    db.refresh(job)
    return JobListItemOut(**_build_job_summary_fields(job))


@app.patch("/api/photos/{photo_id}", response_model=PhotoOut)
def update_photo_review(
    photo_id: int,
    payload: PhotoReviewRequest,
    db: Session = Depends(get_db),
):
    """Tandai kondisi foto (sebelum/sesudah joint, pelabelan) & catatan oleh admin."""
    row = (
        db.query(DocumentationPhoto, DocumentationFolder)
        .join(DocumentationFolder, DocumentationPhoto.folder_id == DocumentationFolder.id)
        .filter(DocumentationPhoto.id == photo_id)
        .first()
    )
    if row is None:
        raise HTTPException(status_code=404, detail="Foto tidak ditemukan.")

    photo, folder = row
    updates = payload.model_dump(exclude_unset=True)
    if not updates:
        raise HTTPException(status_code=400, detail="Tidak ada perubahan yang dikirim.")

    for field_name, value in updates.items():
        setattr(photo, field_name, value)

    db.commit()
    db.refresh(photo)
    return _photo_to_out(photo, folder)