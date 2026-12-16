import os
import uuid
import threading
from typing import Optional
from fastapi import FastAPI, HTTPException, BackgroundTasks
from fastapi.staticfiles import StaticFiles
from fastapi.responses import FileResponse, HTMLResponse
from pydantic import BaseModel

from crawler.downloader import DownloadTask, DOWNLOADS_DIR, crawl_all_links, scan_video_items
from crawler.database import (
    get_all_downloads, get_stats, get_db, get_all_clips, 
    get_clip_by_id, get_db_stats, get_all_series,
    get_failed_clips_by_series, delete_clips_by_series
)
from crawler.config import load_r2_config, save_r2_config
from crawler.r2_storage import upload_clip_to_r2, test_r2_connection, trigger_backend_sync
from crawler.tiktok_auth import (
    check_tiktok_login_status_async, open_login_browser_and_capture_cookies, 
    clear_cookies, extract_tiktok_cookies_from_local_chrome, parse_and_save_cookie_string
)

app = FastAPI(title="AI Video Auto-Crawler")

# Keep tasks in memory for real-time status
active_tasks = {}

class StartTaskRequest(BaseModel):
    platform: str = "youtube"
    mode: str = "search_series"  # 'search_series', 'playlist', 'search'
    query: str
    max_count: int = 10
    duration_filter: str = "all"
    save_metadata: bool = True
    skip_existing: bool = True
    max_size_mb: float = 2048.0  # Tối đa 2GB mặc định theo yêu cầu

class ScanRequest(BaseModel):
    platform: str = "youtube"
    mode: str = "search_series"
    query: str
    max_count: int = 0
    duration_filter: str = "all"
    skip_existing: bool = False

class DownloadSelectedRequest(BaseModel):
    platform: str = "youtube"
    query: str
    items: list
    save_metadata: bool = True
    max_size_mb: float = 2048.0
    custom_series_title: Optional[str] = None

@app.post("/api/scan")
def scan_endpoint(req: ScanRequest):
    if not req.query.strip():
        raise HTTPException(status_code=400, detail="Vui lòng nhập từ khóa hoặc đường dẫn URL.")
    try:
        data = scan_video_items(
            platform=req.platform,
            mode=req.mode,
            query=req.query.strip(),
            max_count=req.max_count,
            duration_filter=req.duration_filter,
            skip_existing=req.skip_existing
        )
        return data
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"Lỗi khi quét: {str(e)}")

@app.post("/api/download-selected")
def download_selected_endpoint(req: DownloadSelectedRequest):
    if not req.items:
        raise HTTPException(status_code=400, detail="Không có tập phim nào được chọn để tải.")
    
    # Gán tên bộ phim tùy chỉnh nếu người dùng nhập/chọn
    chosen_series = req.custom_series_title.strip() if req.custom_series_title and req.custom_series_title.strip() else None
    if chosen_series:
        for it in req.items:
            it["series_title"] = chosen_series

    task_id = str(uuid.uuid4())[:8]
    task = DownloadTask(
        task_id=task_id,
        platform=req.platform,
        mode="selected",
        query=req.query,
        max_count=len(req.items),
        save_metadata=req.save_metadata,
        skip_existing=False,
        max_size_mb=req.max_size_mb,
        initial_items=req.items,
        series_name=chosen_series
    )
    active_tasks[task_id] = task

    thread = threading.Thread(target=task.run_sync, daemon=True)
    thread.start()

    return {"status": "ok", "task_id": task_id, "series_title": chosen_series}

@app.get("/api/series")
def get_series_list():
    """Lấy danh sách các bộ phim / series có sẵn."""
    return get_all_series()

@app.post("/api/cache/clean-local")
def clean_local_cache():
    """Dọn sạch các file video tạm thời trên ổ cứng để giải phóng dung lượng."""
    import shutil
    cleaned_count = 0
    if os.path.exists(DOWNLOADS_DIR):
        for item in os.listdir(DOWNLOADS_DIR):
            p = os.path.join(DOWNLOADS_DIR, item)
            try:
                if os.path.isdir(p):
                    shutil.rmtree(p, ignore_errors=True)
                else:
                    os.remove(p)
                cleaned_count += 1
            except Exception:
                pass
    return {"status": "ok", "message": "Đã dọn dẹp sạch sẽ thư mục video tạm trên ổ cứng."}

class ExtractLinksRequest(BaseModel):
    url: str
    platform: str = "youtube"
    filter_keyword: Optional[str] = None
    duration_filter: str = "all"
    max_count: int = 0  # 0 nghĩa là cào toàn bộ link

@app.post("/api/extract-links")
def extract_links_endpoint(req: ExtractLinksRequest):
    if not req.url or not req.url.strip():
        raise HTTPException(status_code=400, detail="Vui lòng nhập đường dẫn URL Playlist / Kênh.")
    try:
        data = crawl_all_links(
            target_url=req.url.strip(),
            platform=req.platform,
            filter_keyword=req.filter_keyword,
            duration_filter=req.duration_filter,
            max_count=req.max_count
        )
        return data
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"Lỗi khi cào link: {str(e)}")

@app.post("/api/start")
def start_task(req: StartTaskRequest):
    if not req.query.strip():
        raise HTTPException(status_code=400, detail="Vui lòng nhập từ khóa hoặc đường dẫn URL.")
    
    task_id = str(uuid.uuid4())[:8]
    task = DownloadTask(
        task_id=task_id,
        platform=req.platform,
        mode=req.mode,
        query=req.query,
        max_count=req.max_count,
        duration_filter=req.duration_filter,
        save_metadata=req.save_metadata,
        skip_existing=req.skip_existing,
        max_size_mb=req.max_size_mb
    )
    active_tasks[task_id] = task

    # Run in background thread
    thread = threading.Thread(target=task.run_sync, daemon=True)
    thread.start()

    return {"status": "ok", "task_id": task_id}

@app.get("/api/status/{task_id}")
def get_task_status(task_id: str):
    task = active_tasks.get(task_id)
    if not task:
        raise HTTPException(status_code=404, detail="Không tìm thấy nhiệm vụ.")
    
    return {
        "task_id": task.task_id,
        "status": task.status,
        "platform": task.platform,
        "mode": task.mode,
        "query": task.query,
        "max_count": task.max_count,
        "items": task.items,
        "logs": task.logs,
        "current_download": task.current_download
    }

@app.post("/api/stop/{task_id}")
def stop_task(task_id: str):
    task = active_tasks.get(task_id)
    if not task:
        raise HTTPException(status_code=404, detail="Không tìm thấy nhiệm vụ.")
    task.stop()
    return {"status": "ok", "message": "Đã gửi tín hiệu dừng."}

@app.get("/api/library")
def get_library(status: Optional[str] = None, platform: Optional[str] = None, series_title: Optional[str] = None, limit: int = 100):
    clips = get_all_clips(status=status, platform=platform, series_title=series_title, limit=limit)
    cfg = load_r2_config()
    pub_domain = cfg.get("public_domain", "").rstrip("/")
    
    for item in clips:
        # Kiểm tra file trên đĩa
        item["file_exists"] = os.path.exists(item["local_video_path"]) if item.get("local_video_path") else False
        # Tạo URL xem trực tiếp từ R2 nếu đã upload
        if item.get("storage_video_key"):
            item["r2_url"] = f"{pub_domain}/{item['storage_video_key']}" if pub_domain else item["storage_video_key"]
        else:
            item["r2_url"] = None
        if item.get("storage_poster_key"):
            item["r2_poster_url"] = f"{pub_domain}/{item['storage_poster_key']}" if pub_domain else item["storage_poster_key"]
        else:
            item["r2_poster_url"] = None
    return clips

@app.get("/api/stats")
def get_statistics():
    return get_db_stats()

@app.get("/api/r2/config")
def get_r2_configuration():
    cfg = load_r2_config()
    # Mask secret key for security in UI display
    secret = cfg.get("secret_access_key", "")
    masked_secret = secret[:6] + "..." + secret[-4:] if len(secret) > 10 else secret
    return {**cfg, "secret_access_key_masked": masked_secret}

class R2ConfigUpdate(BaseModel):
    account_id: Optional[str] = None
    access_key_id: Optional[str] = None
    secret_access_key: Optional[str] = None
    endpoint_url: Optional[str] = None
    bucket_name: Optional[str] = None
    public_domain: Optional[str] = None
    region: Optional[str] = None
    force_path_style: Optional[bool] = None
    auto_upload: Optional[bool] = None

@app.post("/api/r2/config")
def update_r2_configuration(data: R2ConfigUpdate):
    update_dict = {k: v for k, v in data.model_dump().items() if v is not None}
    saved = save_r2_config(update_dict)
    return {"status": "ok", "message": "Đã lưu cấu hình Cloudflare R2 thành công.", "config": saved}

@app.post("/api/r2/test")
def test_r2_connection_endpoint():
    res = test_r2_connection()
    return res

@app.post("/api/r2/upload/{clip_id}")
def upload_single_clip_endpoint(clip_id: str):
    try:
        res = upload_clip_to_r2(clip_id)
        return {"status": "ok", "result": res}
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"Lỗi tải lên R2: {str(e)}")

class BatchUploadRequest(BaseModel):
    clip_ids: list

@app.post("/api/r2/upload-batch")
def upload_batch_endpoint(req: BatchUploadRequest, bg_tasks: BackgroundTasks):
    if not req.clip_ids:
        raise HTTPException(status_code=400, detail="Danh sách clip rỗng.")
    
    def do_batch_upload(ids):
        uploaded_any = False
        for cid in ids:
            try:
                upload_clip_to_r2(cid, sync_backend=False)
                uploaded_any = True
            except Exception as e:
                print(f"[Batch Storage] Lỗi upload clip {cid}: {e}")
        if uploaded_any:
            cfg = load_r2_config()
            if cfg.get("auto_sync_backend", True):
                trigger_backend_sync()

    bg_tasks.add_task(do_batch_upload, req.clip_ids)
    return {"status": "ok", "message": f"Đang bắt đầu tải {len(req.clip_ids)} video lên Cloudflare R2..."}

@app.get("/api/video/{video_id}")
def stream_video(video_id: str):
    conn = get_db()
    cursor = conn.cursor()
    cursor.execute("SELECT file_path FROM downloads WHERE video_id = ?", (video_id,))
    row = cursor.fetchone()
    conn.close()
    
    if not row or not row[0] or not os.path.exists(row[0]):
        raise HTTPException(status_code=404, detail="Video file không tồn tại trên ổ đĩa.")
    
    return FileResponse(row[0], media_type="video/mp4")

@app.post("/api/open-folder")
def open_download_folder():
    try:
        os.startfile(DOWNLOADS_DIR)
        return {"status": "ok", "path": DOWNLOADS_DIR}
    except Exception as e:
        return {"status": "error", "message": str(e)}

# TikTok Cookie & Auth Endpoints
@app.get("/api/tiktok/auth-status")
async def get_tiktok_auth_status():
    return await check_tiktok_login_status_async()

@app.post("/api/tiktok/login")
async def start_tiktok_login():
    res = await open_login_browser_and_capture_cookies(timeout_seconds=180)
    return res

@app.post("/api/tiktok/logout")
def logout_tiktok():
    clear_cookies()
    return {"status": "ok", "message": "Đã xóa cookie TikTok."}

class ImportCookieRequest(BaseModel):
    cookie_string: str

@app.post("/api/tiktok/extract-from-chrome")
def extract_cookies_chrome():
    return extract_tiktok_cookies_from_local_chrome()

@app.post("/api/tiktok/import-cookie")
def import_tiktok_cookie(req: ImportCookieRequest):
    return parse_and_save_cookie_string(req.cookie_string)

class RetryFailedRequest(BaseModel):
    series_title: str

@app.post("/api/series/retry-failed")
def retry_failed_episodes(req: RetryFailedRequest):
    failed = get_failed_clips_by_series(req.series_title)
    if not failed:
        raise HTTPException(status_code=400, detail="Không có tập phim nào bị lỗi cần tải lại cho bộ này.")
    
    items = []
    for f in failed:
        items.append({
            "id": f["external_id"],
            "title": f["title"],
            "url": f["source_url"],
            "episode": f["episode_number"],
            "series_title": f["series_title"],
            "selected": True,
            "status": "pending"
        })
    
    task_id = str(uuid.uuid4())[:8]
    task = DownloadTask(
        task_id=task_id,
        platform="tiktok",
        mode="selected",
        query=items[0]["url"] if items else "",
        max_count=len(items),
        items=items,
        series_name=req.series_title
    )
    active_tasks[task_id] = task
    thread = threading.Thread(target=task.run_sync, daemon=True)
    thread.start()
    return {"status": "ok", "task_id": task_id, "retry_count": len(items)}

@app.post("/api/series/delete")
def delete_series(req: RetryFailedRequest):
    count = delete_clips_by_series(req.series_title)
    return {"status": "ok", "deleted_count": count}

@app.post("/api/r2/force-sync-metadata")
def api_force_sync_r2_metadata():
    """Tự động kiểm tra, trích xuất poster và đẩy đủ file .meta.json + poster lên R2 cho mọi clip."""
    from scripts.force_sync_r2_metadata import force_sync_all_metadata_and_posters
    import threading
    thread = threading.Thread(target=force_sync_all_metadata_and_posters, daemon=True)
    thread.start()
    return {"status": "ok", "message": "Đang chạy tiến trình đồng bộ toàn bộ poster và .meta.json lên Cloudflare R2..."}

# Serve Static UI
STATIC_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "static")
os.makedirs(STATIC_DIR, exist_ok=True)
app.mount("/static", StaticFiles(directory=STATIC_DIR), name="static")

@app.get("/")
def index():
    return FileResponse(os.path.join(STATIC_DIR, "index.html"))

if __name__ == "__main__":
    import uvicorn
    print(f"Khởi động Web UI tại: http://localhost:8000")
    print(f"Thư mục lưu video: {DOWNLOADS_DIR}")
    uvicorn.run("main:app", host="127.0.0.1", port=8000, reload=False)
