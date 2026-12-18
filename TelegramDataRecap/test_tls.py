
import os
import ssl
import urllib.error
import urllib.request
from urllib.parse import urlparse

import certifi
from dotenv import load_dotenv

load_dotenv()

account_id = (os.getenv("R2_ACCOUNT_ID") or "").strip()
endpoint = (os.getenv("R2_ENDPOINT_URL") or "").strip().rstrip("/")

print("Menguji koneksi ke Cloudflare R2...")
print("Endpoint:", endpoint)

if not endpoint:
    raise SystemExit("[GAGAL] R2_ENDPOINT_URL belum diatur di .env.")

parsed = urlparse(endpoint)
hostname = (parsed.hostname or "").lower()
if parsed.scheme != "https" or not hostname:
    raise SystemExit(f"[GAGAL] R2_ENDPOINT_URL tidak valid: {endpoint}")

if account_id and hostname.endswith(".r2.cloudflarestorage.com"):
    if not hostname.startswith(f"{account_id.lower()}."):
        raise SystemExit(
            "[GAGAL] Hostname R2_ENDPOINT_URL tidak cocok dengan R2_ACCOUNT_ID!\n"
            f"  R2_ACCOUNT_ID  : {account_id}\n"
            f"  R2_ENDPOINT_URL: {endpoint}"
        )

ssl_context = ssl.create_default_context(cafile=certifi.where())

try:

    response = urllib.request.urlopen(
        endpoint,
        timeout=20,
        context=ssl_context,
    )

    print("[BERHASIL] HTTPS terkoneksi.")
    print("HTTP Status:", response.status)

except urllib.error.HTTPError as error:

    # HTTP 400, 403, atau 404 tetap menunjukkan
    # bahwa koneksi TLS/HTTPS berhasil.
    print("[BERHASIL] TLS berhasil, tetapi server")
    print("memberikan HTTP Status:", error.code)

except Exception as error:

    print("[GAGAL] Koneksi HTTPS bermasalah.")
    print("Jenis error:", type(error).__name__)
    print("Detail:", error)
