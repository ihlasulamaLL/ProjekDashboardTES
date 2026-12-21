"""Helper untuk mengakses Cloudflare R2 menggunakan API kompatibel S3."""

import os
import re
from pathlib import Path
from urllib.parse import urlparse

import boto3
import certifi
from botocore.config import Config
from dotenv import load_dotenv


# Baca .env dari folder utama TelegramDataRecap, bukan bergantung pada
# current working directory saat perintah dijalankan.
PROJECT_DIR = Path(__file__).resolve().parents[1]
load_dotenv(PROJECT_DIR / ".env")

ACCOUNT_ID = (os.getenv("R2_ACCOUNT_ID") or "").strip()
ACCESS_KEY_ID = (os.getenv("R2_ACCESS_KEY_ID") or "").strip()
SECRET_ACCESS_KEY = (os.getenv("R2_SECRET_ACCESS_KEY") or "").strip()
BUCKET_NAME = (os.getenv("R2_BUCKET_NAME") or "").strip()
ENDPOINT_URL = (os.getenv("R2_ENDPOINT_URL") or "").strip().rstrip("/")


# Periksa semua konfigurasi wajib sebelum membuat client.
required_values = {
    "R2_ACCOUNT_ID": ACCOUNT_ID,
    "R2_ACCESS_KEY_ID": ACCESS_KEY_ID,
    "R2_SECRET_ACCESS_KEY": SECRET_ACCESS_KEY,
    "R2_BUCKET_NAME": BUCKET_NAME,
    "R2_ENDPOINT_URL": ENDPOINT_URL,
}

missing = [name for name, value in required_values.items() if not value]
if missing:
    raise RuntimeError(
        "Konfigurasi R2 belum lengkap: " + ", ".join(missing)
    )


def _validate_endpoint(account_id: str, endpoint_url: str) -> None:
    """Pastikan endpoint memakai format endpoint S3 R2 milik account ini."""
    parsed = urlparse(endpoint_url)
    hostname = (parsed.hostname or "").lower()
    expected_hostname = f"{account_id.lower()}.r2.cloudflarestorage.com"

    if parsed.scheme != "https" or hostname != expected_hostname:
        raise RuntimeError(
            "R2_ENDPOINT_URL tidak sesuai. Gunakan format "
            f"https://{expected_hostname}"
        )

    if parsed.path not in ("", "/") or parsed.query or parsed.fragment:
        raise RuntimeError(
            "R2_ENDPOINT_URL hanya boleh berisi alamat endpoint, "
            "jangan tambahkan nama bucket atau parameter lain."
        )


_validate_endpoint(ACCOUNT_ID, ENDPOINT_URL)


# Client boto3 untuk Cloudflare R2.
s3 = boto3.client(
    "s3",
    endpoint_url=ENDPOINT_URL,
    aws_access_key_id=ACCESS_KEY_ID,
    aws_secret_access_key=SECRET_ACCESS_KEY,
    region_name="auto",
    verify=certifi.where(),
    config=Config(
        signature_version="s3v4",
        connect_timeout=10,
        read_timeout=30,
        s3={"addressing_style": "path"},
    ),
)


def safe_folder_name(text: str, fallback: str = "tanpa_nama") -> str:
    """Bersihkan nama grup/caption agar aman dijadikan nama folder R2."""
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


def get_group_prefix(chat_id: int, group_name: str) -> str:
    """Buat prefix R2 berdasarkan nama grup dan ID Telegram."""
    group_slug = safe_folder_name(group_name, f"chat_{chat_id}")
    return f"telegram/{group_slug} ({chat_id})"


def upload_file_to_r2(file_bytes, object_key: str, content_type="application/octet-stream"):
    """Unggah bytes ke R2 dan kembalikan object key."""
    if not object_key or object_key.startswith("/"):
        raise ValueError("object_key harus terisi dan tidak diawali '/' .")

    s3.put_object(
        Bucket=BUCKET_NAME,
        Key=object_key,
        Body=file_bytes,
        ContentType=content_type or "application/octet-stream",
    )
    print(f"[R2] Upload berhasil: {object_key}")
    return object_key


def list_object_keys(prefix: str):
    """Ambil semua object key pada prefix tertentu (dipakai untuk penomoran)."""
    keys = []
    paginator = s3.get_paginator("list_objects_v2")

    for page in paginator.paginate(Bucket=BUCKET_NAME, Prefix=prefix):
        for item in page.get("Contents", []):
            key = item.get("Key")
            if key:
                keys.append(key)

    return keys


def create_presigned_url(object_key: str, expires_in=900):
    """Buat URL sementara untuk membaca file dari bucket privat."""
    return s3.generate_presigned_url(
        "get_object",
        Params={"Bucket": BUCKET_NAME, "Key": object_key},
        ExpiresIn=expires_in,
    )


def delete_file_from_r2(object_key: str):
    """Hapus sebuah object dari R2."""
    s3.delete_object(Bucket=BUCKET_NAME, Key=object_key)
    print(f"[R2] File berhasil dihapus: {object_key}")


def test_r2_connection() -> bool:
    """Uji akses bucket dan izin membaca daftar object."""
    try:
        s3.head_bucket(Bucket=BUCKET_NAME)
        # Uji list agar fitur penomoran folder/foto juga dapat digunakan.
        s3.list_objects_v2(Bucket=BUCKET_NAME, MaxKeys=1)
        print("[R2] Koneksi dan akses bucket berhasil!")
        print("[R2] Bucket:", BUCKET_NAME)
        return True
    except Exception as error:
        print("[R2] Pemeriksaan bucket gagal:", error)
        return False