
from services.cloud_storage import (
    upload_file_to_r2,
    create_presigned_url
)

# File contoh untuk pengujian
test_content = b"Testing Cloudflare R2 Storage"

# Lokasi file di bucket
object_key = "testing/koneksi-r2.txt"

try:

    # 1. Upload file
    upload_file_to_r2(
        file_bytes=test_content,
        object_key=object_key,
        content_type="text/plain"
    )

    # 2. Membuat URL akses sementara
    url = create_presigned_url(
        object_key
    )

    print("\n================================")
    print("R2 BERHASIL DIUJI")
    print("================================")

    print("Object Key:", object_key)
    print("Presigned URL:")
    print(url)

    print("\nBuka URL tersebut di browser.")

except Exception as error:

    print("[ERROR]", error)
