
import os
from urllib.parse import urlparse

import boto3
import certifi
from botocore.config import Config
from dotenv import load_dotenv


# ==========================================
# 1. MEMBACA KONFIGURASI ENVIRONMENT
# ==========================================

load_dotenv()

ACCOUNT_ID = (os.getenv("R2_ACCOUNT_ID") or "").strip()
ACCESS_KEY_ID = (os.getenv("R2_ACCESS_KEY_ID") or "").strip()
SECRET_ACCESS_KEY = (os.getenv("R2_SECRET_ACCESS_KEY") or "").strip()

BUCKET_NAME = (os.getenv("R2_BUCKET_NAME") or "").strip()
ENDPOINT_URL = (os.getenv("R2_ENDPOINT_URL") or "").strip().rstrip("/")


# ==========================================
# 2. MEMERIKSA KONFIGURASI
# ==========================================

required_values = {
    "R2_ACCOUNT_ID": ACCOUNT_ID,
    "R2_ACCESS_KEY_ID": ACCESS_KEY_ID,
    "R2_SECRET_ACCESS_KEY": SECRET_ACCESS_KEY,
    "R2_BUCKET_NAME": BUCKET_NAME,
    "R2_ENDPOINT_URL": ENDPOINT_URL,
}

missing = [
    key for key, value in required_values.items()
    if not value
]

if missing:
    raise RuntimeError(
        "Konfigurasi R2 belum lengkap: "
        + ", ".join(missing)
    )


def _validate_endpoint(account_id: str, endpoint_url: str) -> None:
    """Memastikan format endpoint R2 valid dan cocok dengan R2_ACCOUNT_ID."""
    parsed = urlparse(endpoint_url)
    hostname = (parsed.hostname or "").lower()
    expected_prefix = f"{account_id.lower()}."

    if parsed.scheme != "https" or not hostname:
        raise RuntimeError(
            f"R2_ENDPOINT_URL tidak valid (harus diawali https://): {endpoint_url}"
        )

    if hostname.endswith(".r2.cloudflarestorage.com") and not hostname.startswith(expected_prefix):
        raise RuntimeError(
            "R2_ENDPOINT_URL tidak cocok dengan R2_ACCOUNT_ID. "
            f"Hostname endpoint '{hostname}' seharusnya diawali '{account_id}.'. "
            "Periksa kemungkinan salah ketik di file .env."
        )


_validate_endpoint(ACCOUNT_ID, ENDPOINT_URL)


# ==========================================
# 3. MEMBUAT KONEKSI CLOUDFLARE R2
# ==========================================

s3 = boto3.client(
    "s3",

    endpoint_url=ENDPOINT_URL,

    aws_access_key_id=ACCESS_KEY_ID,

    aws_secret_access_key=SECRET_ACCESS_KEY,

    region_name="auto",

    # Menggunakan sertifikat CA dari certifi
    verify=certifi.where(),

    config=Config(
        signature_version="s3v4",
        connect_timeout=10,
        read_timeout=30,
        s3={
            "addressing_style": "path"
        }
    )
)


# ==========================================
# 4. FUNGSI UPLOAD FILE KE R2
# ==========================================

def upload_file_to_r2(
    file_bytes,
    object_key,
    content_type="image/jpeg"
):

    try:

        s3.put_object(
            Bucket=BUCKET_NAME,

            Key=object_key,

            Body=file_bytes,

            ContentType=content_type
        )

        print(
            f"[R2] Upload berhasil: {object_key}"
        )

        return object_key

    except Exception as error:

        print(
            f"[R2] Upload gagal: {error}"
        )

        raise


# ==========================================
# 5. MEMBUAT PRESIGNED URL
# ==========================================

def create_presigned_url(
    object_key,
    expires_in=900
):

    try:

        url = s3.generate_presigned_url(

            "get_object",

            Params={
                "Bucket": BUCKET_NAME,
                "Key": object_key
            },

            ExpiresIn=expires_in
        )

        return url

    except Exception as error:

        print(
            f"[R2] Gagal membuat URL: {error}"
        )

        raise


# ==========================================
# 6. MENGHAPUS FILE DARI R2
# ==========================================

def delete_file_from_r2(object_key):

    try:

        s3.delete_object(
            Bucket=BUCKET_NAME,
            Key=object_key
        )

        print(
            f"[R2] File berhasil dihapus: {object_key}"
        )

    except Exception as error:

        print(
            f"[R2] Gagal menghapus file: {error}"
        )

        raise


# ==========================================
# 7. MENGUJI KONEKSI R2
# ==========================================

def test_r2_connection():

    try:

        s3.head_bucket(
            Bucket=BUCKET_NAME
        )

        print("[R2] Koneksi berhasil!")
        print("[R2] Bucket:", BUCKET_NAME)

        return True

    except Exception as error:

        print("[R2] Koneksi gagal:", error)

        return False
