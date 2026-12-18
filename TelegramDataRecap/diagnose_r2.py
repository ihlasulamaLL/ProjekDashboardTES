"""Skrip diagnostik terpisah untuk memeriksa koneksi Cloudflare R2."""

import argparse
import os
import socket
import ssl
import sys
from urllib.parse import urlparse

import boto3
import botocore
import certifi
import urllib3
from dotenv import load_dotenv


load_dotenv()


def check_env() -> bool:
    """Memeriksa kelengkapan variabel R2 tanpa menampilkan kredensial."""
    print("\n[1] Memeriksa konfigurasi .env (tanpa kredensial)")
    account_id = (os.getenv("R2_ACCOUNT_ID") or "").strip()
    bucket_name = (os.getenv("R2_BUCKET_NAME") or "").strip()
    endpoint = (os.getenv("R2_ENDPOINT_URL") or "").strip().rstrip("/")
    access_key_set = bool((os.getenv("R2_ACCESS_KEY_ID") or "").strip())
    secret_key_set = bool((os.getenv("R2_SECRET_ACCESS_KEY") or "").strip())

    print("  R2_ACCOUNT_ID       :", account_id or "<KOSONG>")
    print("  R2_BUCKET_NAME      :", bucket_name or "<KOSONG>")
    print("  R2_ENDPOINT_URL     :", endpoint or "<KOSONG>")
    print("  R2_ACCESS_KEY_ID    :", "TERISI" if access_key_set else "KOSONG")
    print("  R2_SECRET_ACCESS_KEY:", "TERISI" if secret_key_set else "KOSONG")

    if not all([account_id, bucket_name, endpoint, access_key_set, secret_key_set]):
        print("  [GAGAL] Ada konfigurasi R2 yang kosong.")
        return False

    parsed = urlparse(endpoint)
    hostname = (parsed.hostname or "").lower()
    if parsed.scheme != "https" or not hostname:
        print("  [GAGAL] R2_ENDPOINT_URL harus berupa URL https:// yang valid.")
        return False

    if hostname.endswith(".r2.cloudflarestorage.com") and not hostname.startswith(f"{account_id.lower()}."):
        print("  [GAGAL] Hostname R2_ENDPOINT_URL tidak cocok dengan R2_ACCOUNT_ID.")
        return False

    print("  [OK] Konfigurasi R2 lengkap dan konsisten.")
    return True


def check_versions() -> bool:
    """Menampilkan versi Python, OpenSSL, dan library terkait."""
    print("\n[2] Memeriksa versi Python, OpenSSL, dan library")
    print("  Python  :", sys.version.split()[0])
    print("  OpenSSL :", ssl.OPENSSL_VERSION)
    print("  boto3   :", boto3.__version__)
    print("  botocore:", botocore.__version__)
    print("  urllib3 :", urllib3.__version__)
    print("  certifi :", certifi.__version__)
    print("  CA file :", certifi.where())
    print("  [OK] Versi komponen terbaca.")
    return True


def check_proxy() -> bool:
    """Memeriksa environment variable proxy dan CA override."""
    print("\n[3] Memeriksa environment variable proxy & CA")
    keys = (
        "HTTP_PROXY", "HTTPS_PROXY", "ALL_PROXY", "NO_PROXY",
        "http_proxy", "https_proxy", "all_proxy", "no_proxy",
        "SSL_CERT_FILE", "REQUESTS_CA_BUNDLE", "AWS_CA_BUNDLE",
    )
    found = {k: os.environ[k] for k in keys if os.environ.get(k)}
    if not found:
        print("  [OK] Tidak ada proxy/CA override di environment.")
    else:
        for k, v in found.items():
            print(f"  {k} = {v}")
    return True


def _get_hostname() -> str:
    endpoint = (os.getenv("R2_ENDPOINT_URL") or "").strip()
    return (urlparse(endpoint).hostname or "").strip()


def check_dns() -> bool:
    """Memeriksa resolusi DNS untuk endpoint R2."""
    print("\n[4] Memeriksa resolusi DNS")
    hostname = _get_hostname()
    if not hostname:
        print("  [GAGAL] Hostname endpoint tidak ditemukan.")
        return False

    try:
        infos = socket.getaddrinfo(hostname, 443, type=socket.SOCK_STREAM)
        ips = sorted({info[4][0] for info in infos})
        print(f"  Hostname: {hostname}")
        print(f"  IP      : {', '.join(ips)}")
        print("  [OK] DNS berhasil di-resolve.")
        return True
    except Exception as error:
        print(f"  [GAGAL] Resolusi DNS gagal: {error}")
        return False


def check_tls() -> bool:
    """Memeriksa TLS handshake dan penerbit sertifikat endpoint R2."""
    print("\n[5] Memeriksa TLS handshake (dengan verifikasi certifi)")
    hostname = _get_hostname()
    if not hostname:
        print("  [GAGAL] Hostname endpoint tidak ditemukan.")
        return False

    ctx = ssl.create_default_context(cafile=certifi.where())
    try:
        with socket.create_connection((hostname, 443), timeout=15) as sock:
            with ctx.wrap_socket(sock, server_hostname=hostname) as ssock:
                cert = ssock.getpeercert() or {}
                subject = dict(item[0] for item in cert.get("subject", ()))
                issuer = dict(item[0] for item in cert.get("issuer", ()))
                print("  TLS Version:", ssock.version())
                print("  Cipher     :", ssock.cipher())
                print("  Subject CN :", subject.get("commonName"))
                print("  Issuer Org :", issuer.get("organizationName"))
                print("  [OK] TLS handshake dan verifikasi sertifikat berhasil.")
                return True
    except Exception as error:
        print(f"  [GAGAL] TLS handshake gagal ({type(error).__name__}): {error}")
        return False


def check_r2() -> bool:
    """Memeriksa akses bucket Cloudflare R2 melalui services.cloud_storage."""
    print("\n[6] Memeriksa koneksi bucket R2 melalui boto3")
    try:
        from services.cloud_storage import test_r2_connection
        ok = test_r2_connection()
        if not ok:
            print("  [GAGAL] head_bucket R2 gagal.")
        return ok
    except Exception as error:
        print(f"  [GAGAL] Error saat inisialisasi/akses R2: {error}")
        return False


STEPS = {
    "env": check_env,
    "versions": check_versions,
    "proxy": check_proxy,
    "dns": check_dns,
    "tls": check_tls,
    "r2": check_r2,
}


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Diagnostik terpisah untuk koneksi Cloudflare R2."
    )
    parser.add_argument(
        "--step",
        choices=["all", *STEPS.keys()],
        default="all",
        help="Pilih langkah diagnostik yang ingin dijalankan (default: all).",
    )
    args = parser.parse_args()

    selected = list(STEPS.keys()) if args.step == "all" else [args.step]
    results = [STEPS[name]() for name in selected]
    all_ok = all(results)

    print("\n========================================")
    print("RINGKASAN DIAGNOSTIK:", "SEMUA OK" if all_ok else "ADA YANG GAGAL")
    print("========================================")
    return 0 if all_ok else 1


if __name__ == "__main__":
    raise SystemExit(main())

