"""
Script đồng bộ dữ liệu một lần từ Cloudflare R2 sang MinIO tự host.

Cách dùng:
    python scripts/migrate_r2_to_minio.py
    python scripts/migrate_r2_to_minio.py --minio-endpoint http://100.76.3.59:9000
    python scripts/migrate_r2_to_minio.py --dry-run
    python scripts/migrate_r2_to_minio.py --workers 8
"""

import argparse
import json
import os
import re
import sys
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from typing import Dict, List, Optional, Tuple

import boto3
from boto3.s3.transfer import TransferConfig
from botocore.config import Config
from botocore.exceptions import ClientError

try:
    from dotenv import load_dotenv
except ImportError:
    load_dotenv = None


ROOT_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DEFAULT_PREFIXES = ["raw/crawler/", "posters/crawler/"]
DEFAULT_PUBLIC_BASE = "https://baoanh.tail50bc75.ts.net/media/film-ai"
R2_URL_PATTERN = re.compile(r"^https?://[^/]*r2\.(?:dev|cloudflarestorage\.com)/(.+)$", re.IGNORECASE)


def _load_env_file():
    env_path = os.path.join(ROOT_DIR, ".env")
    if load_dotenv is not None:
        load_dotenv(env_path)
        return
    if not os.path.exists(env_path):
        return
    with open(env_path, "r", encoding="utf-8") as f:
        for raw_line in f:
            line = raw_line.strip()
            if not line or line.startswith("#") or "=" not in line:
                continue
            key, val = line.split("=", 1)
            key = key.strip()
            val = val.strip().strip('"').strip("'")
            os.environ.setdefault(key, val)


def _env_first(*keys: str, default: str = "") -> str:
    for key in keys:
        val = os.getenv(key, "").strip()
        if val:
            return val
    return default


def create_r2_client():
    endpoint = _env_first("R2_ENDPOINT", "R2_ENDPOINT_URL")
    access_key = _env_first("R2_ACCESS_KEY_ID")
    secret_key = _env_first("R2_SECRET_ACCESS_KEY")
    bucket = _env_first("R2_BUCKET", "R2_BUCKET_NAME")

    missing = []
    if not endpoint:
        missing.append("R2_ENDPOINT")
    if not access_key:
        missing.append("R2_ACCESS_KEY_ID")
    if not secret_key:
        missing.append("R2_SECRET_ACCESS_KEY")
    if not bucket:
        missing.append("R2_BUCKET")
    if missing:
        raise ValueError(f"Thiếu biến môi trường R2 trong .env: {', '.join(missing)}")

    client = boto3.client(
        "s3",
        endpoint_url=endpoint,
        aws_access_key_id=access_key,
        aws_secret_access_key=secret_key,
        region_name="auto",
        config=Config(
            signature_version="s3v4",
            retries={"max_attempts": 3, "mode": "standard"},
        ),
    )
    return client, bucket


def create_minio_client(endpoint: str, access_key: str, secret_key: str, region: str = "us-east-1"):
    return boto3.client(
        "s3",
        endpoint_url=endpoint,
        aws_access_key_id=access_key,
        aws_secret_access_key=secret_key,
        region_name=region,
        config=Config(
            signature_version="s3v4",
            s3={"addressing_style": "path"},
            retries={"max_attempts": 3, "mode": "standard"},
        ),
    )


def ensure_bucket_exists(minio_client, bucket: str, dry_run: bool = False):
    try:
        minio_client.head_bucket(Bucket=bucket)
    except ClientError as e:
        code = e.response.get("Error", {}).get("Code", "")
        if code in ("404", "NoSuchBucket", "NotFound"):
            if dry_run:
                print(f"[DRY-RUN] Sẽ tạo bucket MinIO: {bucket}")
                return
            minio_client.create_bucket(Bucket=bucket)
            print(f"[MinIO] Đã tạo bucket mới: {bucket}")
        else:
            raise


def list_r2_objects(r2_client, bucket: str, prefixes: List[str]) -> List[Dict]:
    objects: List[Dict] = []
    seen_keys = set()
    paginator = r2_client.get_paginator("list_objects_v2")

    for prefix in prefixes:
        for page in paginator.paginate(Bucket=bucket, Prefix=prefix):
            for obj in page.get("Contents", []):
                key = obj["Key"]
                if key.endswith("/") or key in seen_keys:
                    continue
                seen_keys.add(key)
                objects.append(obj)

    return objects


def _rewrite_url_field(url_val: Optional[str], key_val: Optional[str], public_base: str) -> Optional[str]:
    if not url_val or not isinstance(url_val, str):
        return url_val

    match = R2_URL_PATTERN.match(url_val.strip())
    if not match:
        return url_val

    target_key = (key_val or match.group(1)).lstrip("/")
    return f"{public_base.rstrip('/')}/{target_key}"


def transform_meta_json(raw_bytes: bytes, public_base: str) -> Tuple[bytes, bool]:
    """Cập nhật video_url / poster_url nếu đang trỏ về *.r2.dev/..."""
    try:
        data = json.loads(raw_bytes.decode("utf-8"))
    except Exception:
        return raw_bytes, False

    if not isinstance(data, dict):
        return raw_bytes, False

    changed = False
    for url_field, key_field in (("video_url", "video_key"), ("poster_url", "poster_key")):
        old_val = data.get(url_field)
        new_val = _rewrite_url_field(old_val, data.get(key_field), public_base)
        if new_val != old_val:
            data[url_field] = new_val
            changed = True

    if not changed:
        return raw_bytes, False

    updated_bytes = json.dumps(data, ensure_ascii=False, indent=2).encode("utf-8")
    return updated_bytes, True


def get_minio_object_size(minio_client, bucket: str, key: str) -> Optional[int]:
    try:
        head = minio_client.head_object(Bucket=bucket, Key=key)
        return int(head.get("ContentLength", -1))
    except ClientError as e:
        code = e.response.get("Error", {}).get("Code", "")
        if code in ("404", "NoSuchKey", "NotFound"):
            return None
        raise


def migrate_single_object(
    r2_client,
    r2_bucket: str,
    minio_client,
    minio_bucket: str,
    obj: Dict,
    public_base: str,
    dry_run: bool = False,
) -> Dict:
    key = obj["Key"]
    r2_size = int(obj.get("Size", 0))

    try:
        existing_size = get_minio_object_size(minio_client, minio_bucket, key)
        is_meta = key.lower().endswith(".meta.json")

        # Với file nhị phân (.mp4, .jpg, ...): skip ngay nếu MinIO đã có cùng dung lượng
        if not is_meta and existing_size is not None and existing_size == r2_size:
            return {"key": key, "status": "skipped", "bytes": 0, "reason": "same size"}

        if dry_run and not is_meta:
            return {"key": key, "status": "copied", "bytes": r2_size, "reason": "dry-run"}

        r2_resp = r2_client.get_object(Bucket=r2_bucket, Key=key)
        content_type = r2_resp.get("ContentType") or "application/octet-stream"

        if is_meta:
            raw_bytes = r2_resp["Body"].read()
            final_bytes, updated = transform_meta_json(raw_bytes, public_base)
            if existing_size is not None and existing_size == len(final_bytes):
                return {"key": key, "status": "skipped", "bytes": 0, "reason": "same size"}

            if dry_run:
                note = "dry-run (updated r2 URL)" if updated else "dry-run"
                return {"key": key, "status": "copied", "bytes": len(final_bytes), "reason": note}

            minio_client.put_object(
                Bucket=minio_bucket,
                Key=key,
                Body=final_bytes,
                ContentType="application/json",
            )
            return {
                "key": key,
                "status": "copied",
                "bytes": len(final_bytes),
                "meta_updated": updated,
            }

        # Stream trực tiếp từ R2 sang MinIO, max_concurrency=1 vì StreamingBody không thread-safe
        transfer_cfg = TransferConfig(
            multipart_threshold=16 * 1024 * 1024,
            multipart_chunksize=16 * 1024 * 1024,
            max_concurrency=1,
        )
        minio_client.upload_fileobj(
            Fileobj=r2_resp["Body"],
            Bucket=minio_bucket,
            Key=key,
            ExtraArgs={"ContentType": content_type},
            Config=transfer_cfg,
        )
        return {"key": key, "status": "copied", "bytes": r2_size}

    except Exception as e:
        return {"key": key, "status": "failed", "bytes": 0, "error": str(e)}


def main():
    _load_env_file()

    parser = argparse.ArgumentParser(description="Đồng bộ dữ liệu từ Cloudflare R2 sang MinIO")
    parser.add_argument(
        "--minio-endpoint",
        default=_env_first("STORAGE_ENDPOINT", "MINIO_ENDPOINT", default="http://192.168.1.18:9000"),
        help="Endpoint MinIO (LAN: http://192.168.1.18:9000 | Tailscale: http://100.76.3.59:9000)",
    )
    parser.add_argument(
        "--minio-bucket",
        default=_env_first("STORAGE_BUCKET", "MINIO_BUCKET", default="film-ai"),
        help="Tên bucket trên MinIO (mặc định: film-ai)",
    )
    parser.add_argument(
        "--minio-access-key",
        default=_env_first("STORAGE_ACCESS_KEY_ID", "MINIO_ACCESS_KEY", default="film_ai_minio"),
    )
    parser.add_argument(
        "--minio-secret-key",
        default=_env_first("STORAGE_SECRET_ACCESS_KEY", "MINIO_SECRET_KEY", default="film_ai_minio_prod_2026"),
    )
    parser.add_argument(
        "--public-base-url",
        default=_env_first("STORAGE_PUBLIC_URL", default=DEFAULT_PUBLIC_BASE),
        help="Public URL base mới dùng để cập nhật video_url/poster_url trong .meta.json",
    )
    parser.add_argument(
        "--prefixes",
        nargs="+",
        default=DEFAULT_PREFIXES,
        help="Danh sách prefix cần đồng bộ trên R2 (mặc định: raw/crawler/ posters/crawler/)",
    )
    parser.add_argument(
        "--workers",
        type=int,
        default=8,
        help="Số luồng upload song song mỗi batch (khuyến nghị 5-10, mặc định: 8)",
    )
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="Chỉ kiểm tra và in danh sách dự kiến, không ghi lên MinIO",
    )
    args = parser.parse_args()

    workers = max(1, min(args.workers, 20))
    print("=== ĐỒNG BỘ DỮ LIỆU CLOUDFLARE R2 -> MINIO ===")
    print(f"MinIO Endpoint : {args.minio_endpoint}")
    print(f"MinIO Bucket   : {args.minio_bucket}")
    print(f"Public Base URL: {args.public_base_url}")
    print(f"Prefixes       : {', '.join(args.prefixes)}")
    print(f"Workers        : {workers} | Dry-run: {args.dry_run}")

    r2_client, r2_bucket = create_r2_client()
    minio_client = create_minio_client(
        endpoint=args.minio_endpoint,
        access_key=args.minio_access_key,
        secret_key=args.minio_secret_key,
        region="us-east-1",
    )
    ensure_bucket_exists(minio_client, args.minio_bucket, dry_run=args.dry_run)

    print(f"\nĐang liệt kê object trên R2 bucket '{r2_bucket}'...")
    objects = list_r2_objects(r2_client, r2_bucket, args.prefixes)
    total = len(objects)
    print(f"Tìm thấy {total} object cần kiểm tra/đồng bộ.\n")

    if total == 0:
        print("Không có object nào để đồng bộ.")
        return

    start_time = time.time()
    copied_count = 0
    skipped_count = 0
    failed_items: List[Dict] = []
    meta_updated_count = 0
    total_bytes = 0

    with ThreadPoolExecutor(max_workers=workers) as executor:
        futures = [
            executor.submit(
                migrate_single_object,
                r2_client,
                r2_bucket,
                minio_client,
                args.minio_bucket,
                obj,
                args.public_base_url,
                args.dry_run,
            )
            for obj in objects
        ]

        for idx, future in enumerate(as_completed(futures), start=1):
            res = future.result()
            status = res["status"]
            key = res["key"]
            if status == "copied":
                copied_count += 1
                total_bytes += res.get("bytes", 0)
                if res.get("meta_updated"):
                    meta_updated_count += 1
                print(f"[{idx}/{total}] ✓ COPIED  {key} ({res.get('bytes', 0)} bytes)")
            elif status == "skipped":
                skipped_count += 1
                print(f"[{idx}/{total}] - SKIPPED {key} ({res.get('reason', 'exists')})")
            else:
                failed_items.append(res)
                print(f"[{idx}/{total}] ✗ FAILED  {key} -> {res.get('error')}")

    elapsed = time.time() - start_time
    print("\n=== BÁO CÁO ĐỒNG BỘ R2 -> MINIO ===")
    print(f"Tổng object quét     : {total}")
    print(f"Thành công (copied)  : {copied_count} ({round(total_bytes / (1024 * 1024), 2)} MB)")
    print(f"Đã có sẵn (skipped)  : {skipped_count}")
    print(f"Meta JSON đã sửa URL : {meta_updated_count}")
    print(f"Thất bại (failed)    : {len(failed_items)}")
    print(f"Thời gian chạy       : {elapsed:.2f}s")

    if failed_items:
        print("\nDanh sách file thất bại:")
        for item in failed_items:
            print(f"  - {item['key']}: {item.get('error')}")
        sys.exit(1)


if __name__ == "__main__":
    main()
