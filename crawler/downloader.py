import os
import json
import re
import shutil
import asyncio
import urllib.parse
from datetime import datetime
import yt_dlp
import imageio_ffmpeg
from .database import is_video_downloaded, record_download

BASE_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DOWNLOADS_DIR = os.path.join(BASE_DIR, "downloads")
os.makedirs(DOWNLOADS_DIR, exist_ok=True)

def get_ffmpeg_path():
    """Detect ffmpeg from system PATH or imageio_ffmpeg fallback."""
    if shutil.which("ffmpeg"):
        return "ffmpeg"
    try:
        return imageio_ffmpeg.get_ffmpeg_exe()
    except Exception:
        return None

FFMPEG_PATH = get_ffmpeg_path()

def extract_episode_number(title: str, default_index: int = None):
    """
    Tự động phân biệt tập/bộ dựa trên tiêu đề:
    Ví dụ: 'Tập 1', 'Part 2', 'Ep 03', 'Phần 4', '#5', 'Vol.6', 'Pt. 1'
    """
    if not title:
        return default_index
    
    pattern = r'(?i)(?:tập|tap|part|pt|ep|episode|phần|phan|p|vol|chapter|ch|#)\s*[\.:#_-]?\s*(\d+)'
    match = re.search(pattern, title)
    if match:
        try:
            return int(match.group(1))
        except ValueError:
            pass
    return default_index

class DownloadTask:
    def __init__(self, task_id: str, platform: str, mode: str, query: str, max_count: int = 10,
                 duration_filter: str = "all", save_metadata: bool = True, skip_existing: bool = True,
                 max_size_mb: float = 2048.0, initial_items: list = None, series_name: str = None):
        self.task_id = task_id
        self.platform = platform
        self.mode = mode # 'search_series', 'playlist', 'search'
        self.query = query.strip()
        self.max_count = int(max_count)
        self.duration_filter = duration_filter # 'all', 'shorts', 'long'
        self.save_metadata = save_metadata
        self.skip_existing = skip_existing
        self.max_size_mb = float(max_size_mb)
        
        self.status = "running" # 'running', 'completed', 'stopped', 'failed'
        self.items = list(initial_items) if initial_items else [] # list of video item dicts
        self.logs = []
        self.current_download = None
        self.is_stopped = False
        self.series_name = series_name
        self.total_downloaded_bytes = 0

    def log(self, message: str):
        now = datetime.now().strftime("%H:%M:%S")
        entry = f"[{now}] {message}"
        self.logs.append(entry)
        if len(self.logs) > 500:
            self.logs.pop(0)

    def stop(self):
        self.is_stopped = True
        self.status = "stopped"
        self.log("Nhiệm vụ đã được yêu cầu dừng bởi người dùng.")

    def run_sync(self):
        """Execute discovery and download."""
        try:
            limit_str = f"Dung lượng tối đa: {self.max_size_mb} MB (~{round(self.max_size_mb/1024, 1)} GB)" if self.max_size_mb > 0 else "Không giới hạn dung lượng"
            self.log(f"Bắt đầu nhiệm vụ: Nền tảng={self.platform.upper()}, Chế độ={self.mode}, Mục tiêu='{self.query}', {limit_str}")

            # Xử lý chuyên dụng cho TikTok Drama bằng Playwright (Bỏ qua hoàn toàn chặn WAF/IP)
            is_tiktok = self.platform.lower() == "tiktok" or "tiktok.com" in self.query.lower() or (self.items and any("tiktok.com" in (it.get("url") or "") for it in self.items))
            if is_tiktok:
                from .tiktok_drama import scan_tiktok_drama_series, download_tiktok_batch_async
                if not self.items:
                    self.log(f"Đang tự động bóc tách trọn bộ tập phim TikTok qua trình duyệt mô phỏng...")
                    scan_res = scan_tiktok_drama_series(self.query, log_cb=self.log)
                    self.items = scan_res.get("items", [])
                    self.series_name = scan_res.get("series_title")
                
                if not self.items:
                    self.log("Không tìm thấy tập phim nào từ link TikTok.")
                    self.status = "completed"
                    return

                if self.max_count > 0 and len(self.items) > self.max_count:
                    self.items = self.items[:self.max_count]

                self.series_name = self.series_name or self.items[0].get("series_title") or "TikTok Drama"
                asyncio.run(download_tiktok_batch_async(
                    items=self.items,
                    series_title=self.series_name,
                    max_size_mb=self.max_size_mb,
                    task_id=self.task_id,
                    log_cb=self.log,
                    stop_check=lambda: self.is_stopped
                ))
                self.status = "completed"
                return
            
            # Nếu chưa có items (chế độ tải tự động): Quét và lọc
            if not self.items:
                # 1. Discover items
                target_url = self._build_target_url()
                self.log(f"Đang tìm kiếm & bóc tách album/series từ: {target_url} ...")
                
                discovered_entries = self._discover(target_url)
                self.log(f"Đã quét được {len(discovered_entries)} video / tập tiềm năng.")

                # 2. Filter items
                filtered_entries = self._filter(discovered_entries)
                self.log(f"Sau khi lọc (độ dài & trùng lặp): {len(filtered_entries)} video sẵn sàng tải.")
                
                for entry in filtered_entries:
                    ep_num = entry.get("_extracted_episode")
                    series_t = entry.get("_series_title") or self.series_name or "AI Series"
                    self.items.append({
                        "id": entry.get("id"),
                        "title": entry.get("title") or "Unknown title",
                        "channel": entry.get("uploader") or entry.get("channel") or "Unknown",
                        "duration": entry.get("duration") or 0,
                        "thumbnail": entry.get("thumbnail") or "",
                        "url": entry.get("webpage_url") or entry.get("url") or f"https://www.youtube.com/watch?v={entry.get('id')}",
                        "status": "pending",
                        "progress": 0,
                        "episode": ep_num,
                        "series_title": series_t,
                        "file_path": "",
                        "error": None
                    })
            else:
                self.log(f"Đã nhận danh sách {len(self.items)} tập phim do người dùng chọn duyệt. Bắt đầu tải...")
                for item in self.items:
                    item["status"] = "pending"
                    item["progress"] = 0
                    if not item.get("series_title"):
                        item["series_title"] = self.series_name or self.query[:30]

            if not self.items:
                self.log("Không có video nào cần tải sau khi lọc.")
                self.status = "completed"
                return

            # 3. Download each item
            for i, item in enumerate(self.items):
                if self.is_stopped:
                    self.log("Đã dừng quá trình tải theo yêu cầu.")
                    break
                
                # Check maximum size quota (e.g. 2GB)
                if self.max_size_mb > 0 and self.total_downloaded_bytes >= self.max_size_mb * 1024 * 1024:
                    mb_downloaded = round(self.total_downloaded_bytes / (1024 * 1024), 2)
                    self.log(f"⚠️ Đã đạt hạn mức tải tối đa ({mb_downloaded} MB / {self.max_size_mb} MB). Tự động dừng an toàn!")
                    break

                item["status"] = "downloading"
                self.current_download = item["id"]
                ep_label = f"[Tập {item['episode']}] " if item.get('episode') else ""
                self.log(f"[{i+1}/{len(self.items)}] Đang tải: {ep_label}'{item['title']}'...")
                
                try:
                    out_path, meta = self._download_single_video(item)
                    item["status"] = "done"
                    item["progress"] = 100
                    item["file_path"] = out_path
                    self.log(f"✓ [Tập {item.get('episode') or i+1:02d}] Tải thành công ({round(os.path.getsize(out_path)/(1024*1024), 2)} MB) -> {os.path.basename(out_path)}")
                except Exception as e:
                    item["status"] = "failed"
                    item["error"] = str(e)
                    self.log(f"❌ [Tập {item.get('episode') or i+1:02d}] Thất bại [{item['id']}]: {e}")

            self.status = "completed"
            total_mb = round(self.total_downloaded_bytes / (1024 * 1024), 2)
            self.log(f"Hoàn thành toàn bộ nhiệm vụ! Tổng dung lượng đã tải: {total_mb} MB.")
        except Exception as e:
            self.status = "failed"
            self.log(f"Lỗi toàn cục trong quá trình chạy: {str(e)}")

    def _build_target_url(self):
        query = self.query
        if self.platform == "youtube":
            if self.mode == "search_series":
                # Tìm kiếm trực tiếp các Playlist / Bộ phim AI trên YouTube
                encoded_kw = urllib.parse.quote(query)
                return f"https://www.youtube.com/results?search_query={encoded_kw}&sp=EgIQAw%253D%253D"
            elif self.mode == "search":
                limit = self.max_count * 2 if self.max_count > 0 else 50
                return f"ytsearch{limit}:{query}"
            else:
                return query
        elif self.platform == "tiktok":
            if self.mode == "search" or self.mode == "search_series":
                return f"https://www.tiktok.com/search?q={query}"
            return query
        return query

    def _discover(self, target_url):
        ydl_opts = {
            'quiet': True,
            'extract_flat': 'in_playlist',
            'ignoreerrors': True,
            'skip_download': True,
            'ffmpeg_location': FFMPEG_PATH,
        }

        with yt_dlp.YoutubeDL(ydl_opts) as ydl:
            # Chế độ Săn Phim Bộ & Album: quét các playlist rồi bóc trọn bộ từng playlist
            if self.mode == "search_series" and self.platform == "youtube":
                self.log("Đang tìm kiếm các bộ phim / album AI trên YouTube...")
                res = ydl.extract_info(target_url, download=False)
                found_playlists = []
                for e in res.get('entries', []):
                    if not e: continue
                    pid = e.get('id')
                    url = e.get('url') or f"https://www.youtube.com/playlist?list={pid}"
                    if pid and ('list=' in url or pid.startswith('PL') or pid.startswith('OL')):
                        found_playlists.append({
                            'id': pid,
                            'title': e.get('title') or "Bộ phim AI",
                            'url': url
                        })
                    if len(found_playlists) >= 2: # Lấy 2 bộ phim đầu tiên để không quá dài
                        break

                if not found_playlists:
                    self.log("Không tìm thấy playlist chuyên biệt, chuyển sang tìm kiếm video theo series...")
                    res2 = ydl.extract_info(f"ytsearch30:{self.query} full series movie", download=False)
                    return [e for e in res2.get('entries', []) if e]

                all_episodes = []
                for pl in found_playlists:
                    self.log(f"-> Phát hiện bộ: '{pl['title']}' | Đang bóc tách đầy đủ tất cả các tập...")
                    pl_info = ydl.extract_info(pl['url'], download=False)
                    entries = pl_info.get('entries', [])
                    self.log(f"   Bộ '{pl['title']}' có tổng cộng {len(entries)} tập.")
                    for ep in entries:
                        if not ep: continue
                        ep['_series_title'] = pl['title']
                        all_episodes.append(ep)
                return all_episodes

            # Các chế độ khác (direct playlist url hoặc regular search)
            info = ydl.extract_info(target_url, download=False)
            if not info:
                return []
            if 'entries' in info:
                self.series_name = info.get("title") or info.get("uploader")
                entries = [e for e in info['entries'] if e]
                for e in entries:
                    e['_series_title'] = self.series_name
                return entries
            return [info]

    def _filter(self, entries):
        results = []
        for e in entries:
            vid_id = e.get("id")
            if not vid_id:
                continue

            # Check duplication
            if self.skip_existing and is_video_downloaded(vid_id):
                self.log(f"Bỏ qua video [{vid_id}] do đã có trong thư viện.")
                continue

            duration = e.get("duration") or 0
            if self.duration_filter == "shorts":
                if duration > 65:
                    continue
            elif self.duration_filter == "long":
                if duration > 0 and duration < 60:
                    continue

            # Tự động trích xuất số tập (Tập 1, Part 2, Ep 3...)
            playlist_idx = e.get("playlist_index")
            ep = extract_episode_number(e.get("title"), default_index=playlist_idx)
            e["_extracted_episode"] = ep

            results.append(e)

        # Nếu phát hiện video có đánh số tập, tự động sắp xếp theo thứ tự tập tăng dần (1, 2, 3...)
        ep_count = sum(1 for e in results if e.get("_extracted_episode") is not None)
        if ep_count > 1:
            self.log(f"Phát hiện {ep_count} video thuộc dạng bộ/tập. Đang tự động xếp theo thứ tự tập từ nhỏ đến lớn...")
            results.sort(key=lambda x: (x.get("_extracted_episode") is None, x.get("_extracted_episode") or 9999))

        return results[:self.max_count] if self.max_count > 0 else results

    def _download_single_video(self, item):
        series_folder = self._sanitize_filename(item.get("series_title") or self.query[:30])
        target_dir = os.path.join(DOWNLOADS_DIR, self.platform, series_folder)
        os.makedirs(target_dir, exist_ok=True)
        
        # Nếu có số tập, đặt tiền tố [Tap_01] để Windows tự động xếp chuẩn thứ tự từ tập đầu đến cuối
        ep = item.get("episode")
        ep_prefix = f"[Tap_{ep:02d}]_" if ep is not None else ""
        outtmpl = os.path.join(target_dir, f"{ep_prefix}%(id)s_%(title).60s.%(ext)s")

        def progress_hook(d):
            if d['status'] == 'downloading':
                total = d.get('total_bytes') or d.get('total_bytes_estimate') or 0
                downloaded = d.get('downloaded_bytes') or 0
                if total > 0:
                    pct = int(downloaded / total * 100)
                    item["progress"] = pct

        ydl_opts = {
            'format': 'bestvideo[ext=mp4]+bestaudio[ext=m4a]/best[ext=mp4]/best',
            'outtmpl': outtmpl,
            'merge_output_format': 'mp4',
            'progress_hooks': [progress_hook],
            'quiet': True,
            'no_warnings': True,
            'ffmpeg_location': FFMPEG_PATH,
        }

        with yt_dlp.YoutubeDL(ydl_opts) as ydl:
            meta = ydl.extract_info(item['url'], download=True)
            filename = ydl.prepare_filename(meta)
            
            # Make sure extension is .mp4 if merged
            base, _ = os.path.splitext(filename)
            mp4_file = base + ".mp4"
            final_file = mp4_file if os.path.exists(mp4_file) else filename
            
            file_size = os.path.getsize(final_file) if os.path.exists(final_file) else 0
            self.total_downloaded_bytes += file_size

            # Prepare clean metadata
            clean_meta = {
                "id": meta.get("id"),
                "title": meta.get("title"),
                "description": meta.get("description"),
                "tags": meta.get("tags") or [],
                "uploader": meta.get("uploader"),
                "channel_url": meta.get("channel_url"),
                "view_count": meta.get("view_count"),
                "like_count": meta.get("like_count"),
                "duration": meta.get("duration"),
                "webpage_url": meta.get("webpage_url"),
                "series_title": item.get("series_title"),
                "episode": item.get("episode"),
                "downloaded_at": datetime.now().isoformat()
            }

            # Save metadata JSON if enabled
            if self.save_metadata and meta:
                json_file = base + ".meta.json"
                with open(json_file, "w", encoding="utf-8") as f:
                    json.dump(clean_meta, f, ensure_ascii=False, indent=2)

            # Record in SQLite database for deduplication and staging
            from .database import upsert_crawled_clip
            from .config import load_r2_config
            from .r2_storage import upload_clip_to_r2

            clip_id = upsert_crawled_clip(
                platform=self.platform.upper(),
                external_id=str(meta.get("id") or item["id"]),
                source_url=meta.get("webpage_url") or item["url"],
                title=meta.get("title") or item["title"],
                description=meta.get("description") or "",
                hashtags=meta.get("tags") or [],
                series_title=item.get("series_title") or "",
                episode_number=item.get("episode"),
                duration_seconds=meta.get("duration") or item.get("duration", 0),
                aspect_ratio="9:16" if self.platform.lower() == "tiktok" else "16:9",
                status="FETCHED",
                local_video_path=final_file,
                local_poster_path="",
                file_size_bytes=file_size,
                metadata=clean_meta
            )

            # Tự động đẩy lên Cloudflare R2 nếu được bật
            r2_cfg = load_r2_config()
            if r2_cfg.get("auto_upload"):
                try:
                    self.log(f"☁️ Đang tự động đẩy video [{clip_id[:8]}] lên Cloudflare R2...")
                    r2_res = upload_clip_to_r2(clip_id, log_cb=self.log)
                    item["r2_url"] = r2_res.get("video_url")
                    self.log(f"✓ Hoàn tất đưa lên R2 CDN: {r2_res.get('video_url')}")

                    # Xóa file tạm cục bộ nếu được cấu hình (tiết kiệm ổ cứng)
                    if r2_cfg.get("delete_local_after_upload") and os.path.exists(final_file):
                        os.remove(final_file)
                        self.log("🗑️ Đã xóa file video tạm cục bộ (Đã lưu an toàn trên Cloudflare R2).")
                except Exception as r2_err:
                    self.log(f"Cảnh báo lỗi upload R2: {r2_err}")

            return final_file, meta

    def _sanitize_filename(self, name):
        return re.sub(r'[\\/*?:"<>| ]', '_', name)

def crawl_all_links(target_url: str, platform: str = "youtube", filter_keyword: str = None, duration_filter: str = "all", max_count: int = 0):
    """
    Tự động cào và bóc tách toàn bộ đường dẫn link video từ Playlist, Kênh, hoặc Bộ sưu tập.
    Không tải video, chỉ quét và trả về danh sách link đầy đủ kèm thông tin tập.
    """
    ydl_opts = {
        'quiet': True,
        'extract_flat': 'in_playlist',
        'ignoreerrors': True,
        'skip_download': True,
        'ffmpeg_location': FFMPEG_PATH,
    }
    if max_count and max_count > 0:
        ydl_opts['playlistend'] = max_count

    with yt_dlp.YoutubeDL(ydl_opts) as ydl:
        info = ydl.extract_info(target_url, download=False)
        if not info:
            return {"title": "Unknown", "total": 0, "items": [], "raw_links": []}

        collection_title = info.get("title") or info.get("uploader") or "Bộ sưu tập"
        entries = info.get("entries", []) if "entries" in info else [info]

        results = []
        for e in entries:
            if not e:
                continue
            vid_id = e.get("id")
            title = e.get("title") or "Unknown"

            # Filter keyword if specified (e.g. only AI or specific subject)
            if filter_keyword and filter_keyword.strip():
                kw = filter_keyword.strip().lower()
                if kw not in title.lower():
                    continue

            duration = e.get("duration") or 0
            if duration_filter == "shorts" and duration > 65:
                continue
            elif duration_filter == "long" and duration > 0 and duration < 60:
                continue

            ep = extract_episode_number(title, default_index=e.get("playlist_index"))
            url = e.get("webpage_url") or e.get("url")
            if not url or "watch?v=" not in url:
                url = f"https://www.youtube.com/watch?v={vid_id}"

            results.append({
                "id": vid_id,
                "title": title,
                "channel": e.get("uploader") or e.get("channel") or info.get("uploader") or "",
                "duration": duration,
                "episode": ep,
                "url": url,
                "thumbnail": e.get("thumbnail") or f"https://i.ytimg.com/vi/{vid_id}/hqdefault.jpg" if vid_id else ""
            })

        # Sắp xếp theo thứ tự tập nếu có
        ep_count = sum(1 for e in results if e.get("episode") is not None)
        if ep_count > 1:
            results.sort(key=lambda x: (x.get("episode") is None, x.get("episode") or 9999))

        raw_links = [item["url"] for item in results]

        return {
            "title": collection_title,
            "total": len(results),
            "items": results,
            "raw_links": raw_links
        }

def scan_video_items(platform: str, mode: str, query: str, max_count: int = 0, duration_filter: str = "all", skip_existing: bool = False):
    """
    Quét danh sách các tập phim/video cho người dùng xem trước và duyệt chọn trước khi tải.
    """
    # Nếu là link TikTok Drama: sử dụng cơ chế bóc tách Playwright chuyên dụng
    if platform.lower() == "tiktok" or "tiktok.com" in query.lower():
        from .tiktok_drama import scan_tiktok_drama_series
        return scan_tiktok_drama_series(query.strip())

    task = DownloadTask(
        task_id="preview_scan",
        platform=platform,
        mode=mode,
        query=query,
        max_count=max_count,
        duration_filter=duration_filter,
        skip_existing=skip_existing
    )
    target_url = task._build_target_url()
    discovered_entries = task._discover(target_url)
    filtered_entries = task._filter(discovered_entries)
    
    items = []
    for entry in filtered_entries:
        vid_id = entry.get("id")
        title = entry.get("title") or "Unknown title"
        ep_num = entry.get("_extracted_episode")
        series_t = entry.get("_series_title") or task.series_name or query
        is_dl = is_video_downloaded(vid_id) if vid_id else False
        url = entry.get("webpage_url") or entry.get("url") or f"https://www.youtube.com/watch?v={vid_id}"

        items.append({
            "id": vid_id,
            "title": title,
            "channel": entry.get("uploader") or entry.get("channel") or "Unknown",
            "duration": entry.get("duration") or 0,
            "thumbnail": entry.get("thumbnail") or (f"https://i.ytimg.com/vi/{vid_id}/hqdefault.jpg" if vid_id else ""),
            "url": url,
            "episode": ep_num,
            "series_title": series_t,
            "is_downloaded": is_dl,
            "selected": not is_dl
        })
        
    return {
        "series_title": task.series_name or query,
        "total": len(items),
        "items": items
    }
