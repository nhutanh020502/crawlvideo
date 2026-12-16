import os
import json
import re
import unicodedata
import boto3
import requests
import urllib.request
import mimetypes
from botocore.config import Config
from .config import load_r2_config
from .database import update_clip_storage, get_clip_by_id

def slugify(text: str) -> str:
    """Chuyển text tiếng Việt/Unicode có dấu thành slug không dấu an toàn (kebab-case)."""
    if not text:
        return "drama-series"
    # Chuẩn hóa unicode tiếng Việt
    text = unicodedata.normalize('NFD', text)
    text = ''.join([c for c in text if unicodedata.category(c) != 'Mn'])
    text = text.replace('đ', 'd').replace('Đ', 'd')
    # Xóa ký tự đặc biệt
    text = re.sub(r'[^a-zA-Z0-9\s-]', '', text)
    # Gộp khoảng trắng thành dấu gạch nối
    text = re.sub(r'[\s_]+', '-', text).strip('-').lower()
    return text or "drama-series"

def detect_language_country(text: str) -> tuple:
    """Tự động nhận diện ngôn ngữ và quốc gia dựa trên ký tự."""
    if not text:
        return "vi", "VN"
    # Tiếng Nhật (Hiragana / Katakana)
    if re.search(r'[\u3040-\u309F\u30A0-\u30FF]', text):
        return "ja", "JP"
    # Tiếng Trung (Hanzi)
    if re.search(r'[\u4E00-\u9FFF]', text):
        return "zh", "CN"
    # Mặc định tiếng Việt
    return "vi", "VN"

def extract_genres_and_tags(title: str, series_title: str = "", raw_desc: str = "") -> tuple:
    """Trích xuất thể loại (genres) và thẻ (tags) từ tiêu đề và mô tả."""
    combined = f"{title or ''} {series_title or ''} {raw_desc or ''}".lower()
    
    genre_keywords = {
        "Ngôn Tình": ["ngôn tình", "tình yêu", "yêu đương", "hẹn hò", "tình cảm", "cưới trước yêu sau", "hôn nhân"],
        "Tổng Tài": ["tổng tài", "chủ tịch", "tổng giám đốc", "giám đốc", "bá đạo"],
        "Cổ Trang": ["cổ trang", "xuyên không", "hoàng đế", "vương gia", "hoàng phi", "thần thoại", "tu tiên"],
        "Hài Hước": ["hài hước", "vui nhộn", "cười", "hài kịch", "bựa"],
        "Kịch Tính / Drama": ["drama", "drama ngắn", "mẹ chồng", "con dâu", "trả thù", "phản bội", "ngoại tình", "tiểu tam"],
        "Học Đường": ["học đường", "thanh xuân", "vườn trường", "học sinh", "sinh viên"],
        "Gia Đình": ["gia đình", "mẹ chồng", "cha mẹ", "con cái", "gia tộc"],
        "Hành Động": ["hành động", "sát thủ", "võ thuật", "đánh nhau"],
        "Kinh Dị / Bí Ẩn": ["kinh dị", "ma quái", "bí ẩn", "trinh thám", "ly kỳ"]
    }

    genres = []
    for genre, kw_list in genre_keywords.items():
        if any(kw in combined for kw in kw_list):
            genres.append(genre)
    
    if not genres:
        genres = ["Drama", "Phim Ngắn"]

    # Extract tags (#hashtag)
    raw_tags = re.findall(r'#(\w+)', combined)
    tags = [f"#{t}" for t in raw_tags]
    default_tags = ["#drama", "#phimngan", "#tiktokdrama"]
    for dt in default_tags:
        if dt not in tags:
            tags.append(dt)

    return genres, tags[:8]

def get_s3_client():
    cfg = load_r2_config()
    boto_cfg_kwargs = {
        "signature_version": "s3v4",
        "retries": {"max_attempts": 3, "mode": "standard"},
    }
    if cfg.get("force_path_style", True):
        boto_cfg_kwargs["s3"] = {"addressing_style": "path"}

    client = boto3.client(
        "s3",
        endpoint_url=cfg["endpoint_url"],
        aws_access_key_id=cfg["access_key_id"],
        aws_secret_access_key=cfg["secret_access_key"],
        region_name=cfg.get("region") or "us-east-1",
        config=Config(**boto_cfg_kwargs),
    )
    return client, cfg

def test_r2_connection() -> dict:
    """Kiểm tra kết nối và quyền đọc/ghi bucket S3/MinIO."""
    try:
        client, cfg = get_s3_client()
        bucket = cfg["bucket_name"]
        client.list_objects_v2(Bucket=bucket, MaxKeys=1)
        return {
            "success": True,
            "bucket": bucket,
            "endpoint": cfg.get("endpoint_url"),
            "message": f"Kết nối Storage thành công đến bucket '{bucket}' ({cfg.get('endpoint_url')})."
        }
    except Exception as e:
        return {
            "success": False,
            "error": str(e),
            "message": f"Lỗi kết nối Storage: {str(e)}"
        }


def trigger_backend_sync(log_cb=None) -> dict:
    """Gọi API backend POST /api/admin/films/sync-r2 để đồng bộ phim/tập mới vào PostgreSQL."""
    def log(msg):
        if log_cb:
            log_cb(msg)
        else:
            print(f"[Backend Sync] {msg}")

    cfg = load_r2_config()
    api_url = (cfg.get("backend_api_url") or "").strip().rstrip("/")
    email = (cfg.get("backend_admin_email") or "").strip()
    password = (cfg.get("backend_admin_password") or "").strip()

    if not api_url or not email or not password:
        return {"skipped": True, "reason": "Chưa cấu hình BACKEND_API_URL / thông tin đăng nhập admin."}

    try:
        login_res = requests.post(
            f"{api_url}/api/admin/auth/login",
            json={"email": email, "password": password},
            timeout=15,
        )
        login_res.raise_for_status()
        login_data = login_res.json() if login_res.content else {}
        token = (
            login_data.get("access_token")
            or login_data.get("token")
            or (login_data.get("data") or {}).get("access_token")
            or (login_data.get("data") or {}).get("token")
        )
        if not token:
            raise ValueError("Không nhận được Bearer token từ /api/admin/auth/login")

        sync_res = requests.post(
            f"{api_url}/api/admin/films/sync-r2",
            headers={"Authorization": f"Bearer {token}"},
            timeout=60,
        )
        sync_res.raise_for_status()
        log("✓ Đã kích hoạt đồng bộ backend (/api/admin/films/sync-r2) thành công.")
        return {"success": True, "response": sync_res.json() if sync_res.content else {}}
    except Exception as e:
        log(f"Cảnh báo đồng bộ backend (/api/admin/films/sync-r2): {e}")
        return {"success": False, "error": str(e)}

def upload_file_to_r2(local_path: str, storage_key: str, content_type: str = None) -> str:
    """Tải một file từ máy tính lên Cloudflare R2 và trả về URL công khai."""
    if not os.path.exists(local_path):
        raise FileNotFoundError(f"Không tìm thấy file: {local_path}")
    
    client, cfg = get_s3_client()
    bucket = cfg["bucket_name"]

    if not content_type:
        content_type, _ = mimetypes.guess_type(local_path)
        content_type = content_type or "application/octet-stream"

    file_size = os.path.getsize(local_path)

    extra_args = {
        'ContentType': content_type
    }

    client.upload_file(
        Filename=local_path,
        Bucket=bucket,
        Key=storage_key,
        ExtraArgs=extra_args
    )

    public_domain = cfg.get("public_domain", "").rstrip("/")
    if public_domain:
        return f"{public_domain}/{storage_key}"
    return f"{cfg['endpoint_url']}/{bucket}/{storage_key}"

def upload_clip_to_r2(clip_id: str, log_cb=None, sync_backend: bool = True) -> dict:
    """
    Tải cả video MP4, poster và .meta.json của một clip lên S3/MinIO:
    - Video -> raw/crawler/{platform}/{external_id}.mp4
    - Poster -> posters/crawler/{platform}/{external_id}.jpg
    - Metadata -> raw/crawler/{platform}/{external_id}.meta.json
    Sau khi tải xong, cập nhật trạng thái UPLOADED vào database.
    """
    def log(msg):
        if log_cb:
            log_cb(msg)
        else:
            print(f"[R2 Uploader] {msg}")

    clip = get_clip_by_id(clip_id)
    if not clip:
        raise ValueError(f"Không tìm thấy clip id: {clip_id}")

    platform = (clip.get("platform") or "unknown").lower()
    ext_id = clip.get("external_id") or clip["id"]
    local_video = clip.get("local_video_path")

    if not local_video or not os.path.exists(local_video):
        raise FileNotFoundError(f"File video cục bộ không tồn tại: {local_video}")

    log(f"Bắt đầu tải clip [{clip.get('title')}] lên Cloudflare R2...")

    # 1. Upload Video
    video_key = f"raw/crawler/{platform}/{ext_id}.mp4"
    log(f"Đang đẩy video MP4 -> {video_key} ({round(os.path.getsize(local_video)/(1024*1024), 2)} MB)...")
    video_url = upload_file_to_r2(local_video, video_key, content_type="video/mp4")
    log(f"✓ Video đã lên R2: {video_url}")

    # 2. Upload Poster (nếu có thumbnail hoặc file ảnh cục bộ)
    poster_key = None
    poster_url = None
    local_poster = clip.get("local_poster_path")

    # Nếu chưa có poster cục bộ nhưng có thumbnail url trong metadata -> tải về tạm rồi đẩy lên
    if not local_poster or not os.path.exists(local_poster):
        meta = {}
        try:
            meta = json.loads(clip.get("metadata") or "{}")
        except Exception:
            pass
        thumb_url = meta.get("thumbnail") or meta.get("cover")
        if thumb_url and thumb_url.startswith("http"):
            try:
                temp_poster = local_video.rsplit(".", 1)[0] + ".poster.jpg"
                urllib.request.urlretrieve(thumb_url, temp_poster)
                if os.path.exists(temp_poster):
                    local_poster = temp_poster
            except Exception as e:
                log(f"Không thể tải ảnh bìa tạm: {e}")

    # Fallback tối thượng: Nếu không có ảnh bìa từ TikTok -> Dùng OpenCV chụp 1 frame video làm poster
    if not local_poster or not os.path.exists(local_poster):
        try:
            import cv2
            cap = cv2.VideoCapture(local_video)
            fps = cap.get(cv2.CAP_PROP_FPS) or 30.0
            cap.set(cv2.CAP_PROP_POS_FRAMES, int(fps * 1.0))
            ret, frame = cap.read()
            if not ret or frame is None:
                cap.set(cv2.CAP_PROP_POS_FRAMES, 0)
                ret, frame = cap.read()
            cap.release()
            if ret and frame is not None:
                temp_poster = local_video.rsplit(".", 1)[0] + ".poster.jpg"
                cv2.imwrite(temp_poster, frame, [int(cv2.IMWRITE_JPEG_QUALITY), 90])
                if os.path.exists(temp_poster):
                    local_poster = temp_poster
                    log(f"✓ Đã tự động trích xuất frame video làm poster tập {clip.get('episode_number') or 1}.")
        except Exception as fe:
            log(f"Cảnh báo trích xuất poster frame: {fe}")

    if local_poster and os.path.exists(local_poster):
        poster_key = f"posters/crawler/{platform}/{ext_id}.jpg"
        log(f"Đang đẩy poster -> {poster_key}...")
        try:
            poster_url = upload_file_to_r2(local_poster, poster_key, content_type="image/jpeg")
            log(f"✓ Poster đã lên R2: {poster_url}")
        except Exception as e:
            log(f"Lỗi upload poster: {e}")

    # 3. Chuẩn hóa metadata (slug, genres, tags, synopsis, language, country, poster)
    series_title = clip.get("series_title") or "Drama Series"
    series_slug = slugify(series_title)
    clip_title = clip.get("title") or f"Tập {clip.get('episode_number') or 1}"
    raw_desc = clip.get("description") or ""
    synopsis = raw_desc or f"{series_title} - {clip_title}"
    lang, country = detect_language_country(f"{series_title} {clip_title}")
    genres, tags = extract_genres_and_tags(clip_title, series_title, raw_desc)

    # 4. Upload Metadata JSON (Để BE web phim đọc trực tiếp từ R2 lưu vào DB)
    meta_key = f"raw/crawler/{platform}/{ext_id}.meta.json"
    try:
        client, cfg = get_s3_client()
        meta_dict = {
            "id": ext_id,
            "title": clip_title,
            "episode": clip.get("episode_number"),
            "series_title": series_title,
            "series_slug": series_slug,
            "platform": platform,
            "duration_seconds": clip.get("duration_seconds") or 0,
            "source_url": clip.get("source_url") or "",
            "video_key": video_key,
            "video_url": video_url,
            "poster_key": poster_key,
            "poster_url": poster_url,
            "aspect_ratio": clip.get("aspect_ratio") or "9:16",
            "file_size_bytes": clip.get("file_size_bytes") or os.path.getsize(local_video),
            "genres": genres,
            "tags": tags,
            "synopsis": synopsis,
            "language": lang,
            "country": country
        }
        client.put_object(
            Bucket=cfg["bucket_name"],
            Key=meta_key,
            Body=json.dumps(meta_dict, ensure_ascii=False, indent=2).encode('utf-8'),
            ContentType="application/json"
        )
        log(f"✓ Metadata JSON đã lên R2: {meta_key}")
    except Exception as me:
        log(f"Cảnh báo upload metadata JSON: {me}")

    # 3. Update DB
    update_clip_storage(
        clip_id=clip_id,
        storage_video_key=video_key,
        storage_poster_key=poster_key,
        status="UPLOADED"
    )

    log(f"✓ Hoàn tất đưa video [{ext_id}] lên Storage! Trạng thái: UPLOADED")

    if sync_backend:
        cfg = load_r2_config()
        if cfg.get("auto_sync_backend", True):
            trigger_backend_sync(log_cb=log_cb)

    return {
        "clip_id": clip_id,
        "storage_video_key": video_key,
        "storage_poster_key": poster_key,
        "video_url": video_url,
        "poster_url": poster_url,
        "status": "UPLOADED"
    }
