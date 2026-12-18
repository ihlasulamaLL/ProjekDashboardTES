
import os
import boto3

from dotenv import load_dotenv

load_dotenv()

# ====================================
# KONFIGURASI R2
# ====================================

ACCOUNT_ID = os.getenv("R2_ACCOUNT_ID")
ACCESS_KEY_ID = os.getenv("R2_ACCESS_KEY_ID")
SECRET_ACCESS_KEY = os.getenv("R2_SECRET_ACCESS_KEY")

BUCKET_NAME = os.getenv("R2_BUCKET_NAME")
ENDPOINT_URL = os.getenv("R2_ENDPOINT_URL")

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


# ====================================
# MEMBUAT KONEKSI R2
# ====================================

s3 = boto3.client(
    "s3",
    endpoint_url=ENDPOINT_URL,
    aws_access_key_id=ACCESS_KEY_ID,
    aws_secret_access_key=SECRET_ACCESS_KEY,
    region_name="auto"
)


# ====================================
# MENGUNGGAH FOTO KE R2
# ====================================

def upload_file_to_r2(
    file_bytes,
    object_key,
    content_type="image/jpeg"
):

    response = s3.put_object(
        Bucket=BUCKET_NAME,
        Key=object_key,
        Body=file_bytes,
        ContentType=content_type
    )

    print(
        f"[R2] Upload berhasil: {object_key}"
    )

    return object_key


# ====================================
# MEMBUAT URL AKSES SEMENTARA
# ====================================

def create_presigned_url(
    object_key,
    expires_in=900
):

    url = s3.generate_presigned_url(
        "get_object",
        Params={
            "Bucket": BUCKET_NAME,
            "Key": object_key
        },
        ExpiresIn=expires_in
    )

    return url
