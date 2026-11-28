import asyncio
import os
import json
import re
from datetime import datetime
from playwright.async_api import async_playwright

from .database import record_download, is_video_downloaded, upsert_crawled_clip
from .tiktok_auth import get_saved_cookies

CHROME_PATH = r'C:\Users\PC\AppData\Local\Google\Chrome\Application\chrome.exe'
DOWNLOADS_DIR = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "downloads"))


def is_tiktok_url(url: str) -> bool:
    if not url:
        return False
    return "tiktok.com" in url.lower()


def sanitize_filename(name: str) -> str:
    cleaned = re.sub(r'[\\/*?:"<>|]', "", name)
    cleaned = re.sub(r'\s+', " ", cleaned).strip()
    return cleaned[:60] if cleaned else "Untitled"


async def scan_tiktok_drama_series_async(url: str, log_cb=None) -> dict:
    """
    Tự động quét toàn bộ các tập của bộ phim TikTok bằng Playwright headless.
    Bắt API api/drama/episode/item_list và tự động lật trang (cursor) để lấy trọn vẹn 100% các tập.
    """
    def log(msg):
        if log_cb:
            log_cb(msg)
        else:
            print(f"[TikTok Drama] {msg}")

    log(f"Khởi chạy trình duyệt mô phỏng quét danh sách tập từ: {url}")
    
    async with async_playwright() as p:
        browser = await p.chromium.launch(
            executable_path=CHROME_PATH,
            headless=True,
            args=[
                '--disable-blink-features=AutomationControlled',
                '--no-sandbox',
                '--disable-infobars',
            ]
        )
        context = await browser.new_context(
            user_agent='Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36',
            viewport={'width': 1400, 'height': 900},
            locale='vi-VN',
        )

        # Nạp cookies TikTok đã lưu nếu có
        saved_cookies = get_saved_cookies()
        if saved_cookies:
            try:
                await context.add_cookies(saved_cookies)
                log(f"Đã nạp {len(saved_cookies)} cookie TikTok xác thực vào phiên quét.")
            except Exception as ce:
                log(f"Cảnh báo nạp cookie: {ce}")

        page = await context.new_page()

        all_episodes = {}
        drama_meta = {}
        base_api_url = None

        async def handle_response(response):
            nonlocal base_api_url
            if 'api/drama/episode/item_list' in response.url:
                try:
                    data = json.loads(await response.text())
                    items = data.get('itemList', [])
                    for it in items:
                        d_info = it.get('dramaInfo', {})
                        if not drama_meta.get('title'):
                            drama_meta['title'] = d_info.get('dramaName') or "TikTok Drama Series"
                            drama_meta['total'] = d_info.get('numVideos') or 0
                            drama_meta['drama_id'] = d_info.get('dramaID')
                        
                        ep_no = d_info.get('DramaVideoData', {}).get('EpisodeNumber')
                        ep_id = it.get('id')
                        v = it.get('video') or {}
                        cover_val = v.get('cover') if isinstance(v, dict) else None
                        desc = it.get('desc') or (f"Tập {ep_no}" if ep_no else "TikTok Video")
                        author = it.get('author', {}).get('nickname') or it.get('author', {}).get('uniqueId') or "TikTok"

                        all_episodes[ep_id] = {
                            "id": ep_id,
                            "episode": ep_no,
                            "title": desc,
                            "channel": author,
                            "url": f"https://www.tiktok.com/@{it.get('author', {}).get('uniqueId', 'user')}/video/{ep_id}",
                            "duration": v.get('duration') if isinstance(v, dict) else 0,
                            "thumbnail": cover_val or "",
                            "series_title": drama_meta.get('title') or "TikTok Drama",
                            "is_downloaded": is_video_downloaded(ep_id),
                            "selected": not is_video_downloaded(ep_id),
                            "play_addr": v.get('playAddr') if isinstance(v, dict) else None,
                            "download_addr": v.get('downloadAddr') if isinstance(v, dict) else None
                        }
                except Exception as e:
                    log(f"Lỗi đọc dữ liệu API tập: {e}")

        async def handle_request(req):
            nonlocal base_api_url
            if 'api/drama/episode/item_list' in req.url and not base_api_url:
                base_api_url = req.url

        page.on('response', handle_response)
        page.on('request', handle_request)

        log("Đang mở trang TikTok Drama...")
        try:
            await page.goto(url, wait_until='domcontentloaded', timeout=35000)
        except Exception as e:
            log(f"Cảnh báo nạp trang: {e}")

        # Chờ tối đa 8 giây để bắt request đầu tiên
        for _ in range(16):
            if base_api_url and all_episodes:
                break
            await asyncio.sleep(0.5)

        log(f"Trang 1: Đã bóc tách được {len(all_episodes)} tập đầu tiên.")

        # Nếu có tổng số tập lớn hơn số tập trang 1 -> Tự động gọi các trang tiếp theo
        total_expected = drama_meta.get('total') or 0
        current_cursor = len(all_episodes)

        while base_api_url and current_cursor < total_expected:
            log(f"Đang tự động bóc tách trang tiếp theo từ tập {current_cursor + 1}...")
            next_url = re.sub(r'cursor=\d+', f'cursor={current_cursor}', base_api_url)
            try:
                res = await context.request.get(next_url)
                if res.status == 200:
                    data = await res.json()
                    items = data.get('itemList', [])
                    if not items:
                        break
                    for it in items:
                        d_info = it.get('dramaInfo', {})
                        ep_no = d_info.get('DramaVideoData', {}).get('EpisodeNumber')
                        ep_id = it.get('id')
                        v = it.get('video') or {}
                        cover_val = v.get('cover') if isinstance(v, dict) else None
                        desc = it.get('desc') or (f"Tập {ep_no}" if ep_no else "TikTok Video")
                        author = it.get('author', {}).get('nickname') or it.get('author', {}).get('uniqueId') or "TikTok"

                        all_episodes[ep_id] = {
                            "id": ep_id,
                            "episode": ep_no,
                            "title": desc,
                            "channel": author,
                            "url": f"https://www.tiktok.com/@{it.get('author', {}).get('uniqueId', 'user')}/video/{ep_id}",
                            "duration": v.get('duration') if isinstance(v, dict) else 0,
                            "thumbnail": cover_val or "",
                            "series_title": drama_meta.get('title') or "TikTok Drama",
                            "is_downloaded": is_video_downloaded(ep_id),
                            "selected": not is_video_downloaded(ep_id),
                            "play_addr": v.get('playAddr') if isinstance(v, dict) else None,
                            "download_addr": v.get('downloadAddr') if isinstance(v, dict) else None
                        }
                    current_cursor += len(items)
                    if not data.get('hasMore'):
                        break
                else:
                    break
            except Exception as e:
                log(f"Lỗi lấy trang kế: {e}")
                break

        await browser.close()

    sorted_items = sorted(all_episodes.values(), key=lambda x: (x.get("episode") is None, x.get("episode") or 9999))
    series_title = drama_meta.get('title') or "TikTok Drama Series"
    log(f"Quét hoàn tất: Tìm thấy tổng cộng {len(sorted_items)} tập phim thuộc bộ '{series_title}'.")

    return {
        "series_title": series_title,
        "total": len(sorted_items),
        "items": sorted_items
    }


def scan_tiktok_drama_series(url: str, log_cb=None) -> dict:
    """Synchronous wrapper for scanning TikTok drama series."""
    return asyncio.run(scan_tiktok_drama_series_async(url, log_cb))


async def download_tiktok_batch_async(items, series_title: str, max_size_mb: float, task_id: str, log_cb=None, stop_check=None):
    """
    Tải hàng loạt các tập phim TikTok đã chọn bằng 1 phiên trình duyệt Playwright duy nhất.
    """
    def log(msg):
        if log_cb:
            log_cb(msg)
        else:
            print(f"[TikTok Downloader] {msg}")

    folder_name = sanitize_filename(series_title)
    target_dir = os.path.join(DOWNLOADS_DIR, "tiktok", folder_name)
    os.makedirs(target_dir, exist_ok=True)

    log(f"Bắt đầu quy trình tải mô phỏng cho {len(items)} tập phim vào: downloads/tiktok/{folder_name}")

    total_downloaded_bytes = 0

    async with async_playwright() as p:
        browser = await p.chromium.launch(
            executable_path=CHROME_PATH,
            headless=True,
            args=[
                '--disable-blink-features=AutomationControlled',
                '--no-sandbox',
                '--disable-infobars',
            ]
        )
        context = await browser.new_context(
            user_agent='Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36',
            viewport={'width': 1400, 'height': 900},
            locale='vi-VN',
        )

        # Nạp cookies TikTok đã lưu nếu có
        saved_cookies = get_saved_cookies()
        if saved_cookies:
            try:
                await context.add_cookies(saved_cookies)
                log(f"Đã nạp {len(saved_cookies)} cookie TikTok xác thực vào phiên tải.")
            except Exception as ce:
                log(f"Cảnh báo nạp cookie: {ce}")
        else:
            log("⚠️ CẢNH BÁO: Chưa có Cookie đăng nhập TikTok! Các tập bị khóa (Login-gate) sẽ không thể tải.")

        # Tự động nạp trước play_addr / download_addr nếu các tập chưa có (ví dụ khi bấm Tải lại tập lỗi)
        missing_addrs = [it for it in items if not it.get("play_addr") and not it.get("download_addr")]
        if missing_addrs and items:
            first_url = items[0].get("url")
            if first_url:
                log("Đang nạp bảng định tuyến luồng video trực tiếp từ danh mục Drama...")
                try:
                    scanned = await scan_tiktok_drama_series_async(first_url, log_cb=lambda m: None)
                    play_map = {it["id"]: (it.get("play_addr"), it.get("download_addr")) for it in scanned.get("items", [])}
                    for it in items:
                        if it["id"] in play_map:
                            it["play_addr"], it["download_addr"] = play_map[it["id"]]
                    log(f"✓ Đã nạp thành công luồng CDN cho {len(play_map)} tập phim.")
                except Exception as se:
                    log(f"Cảnh báo nạp trước URL luồng: {se}")

        def is_valid_drama_stream(u: str) -> bool:
            if not u:
                return False
            u_l = u.lower()
            # Loại bỏ triệt để phụ đề WebVTT, popup đăng nhập và các nội dung rác
            for bad in ["playback1.mp4", "ttwstatic.com", "webapp-login", ".vtt", "subtitles", "caption", ".sub", ".srt", "audio/"]:
                if bad in u_l:
                    return False
            # Phải thuộc CDN TikTok
            if not ("video/tos/" in u or ".tiktokcdn.com/" in u or "tiktokv.com/" in u):
                return False
            return ("mime_type=video_mp4" in u or "webapp-prime" in u or "format=mp4" in u or ".mp4" in u_l)

        for idx, item in enumerate(items, start=1):
            if stop_check and stop_check():
                log("Đã phát hiện yêu cầu dừng tải từ người dùng.")
                break

            ep_num = item.get("episode")
            ep_prefix = f"[Tap_{ep_num:02d}]_" if ep_num is not None else f"[Tap_{idx:02d}]_"
            clean_title = sanitize_filename(item.get("title") or "Episode")
            filename = f"{ep_prefix}{item['id']}_{clean_title}.mp4"
            out_path = os.path.join(target_dir, filename)

            # Kiểm tra nếu file đã có sẵn trên ổ cứng
            if os.path.exists(out_path) and os.path.getsize(out_path) > 100000:
                log(f"File video tập {ep_num or idx} đã có sẵn trên máy ({round(os.path.getsize(out_path)/(1024*1024), 2)} MB).")
                item["status"] = "success"
                item["progress"] = 100
                item["file_path"] = out_path

                # Vẫn đảm bảo đẩy đủ video, poster và .meta.json lên Cloudflare R2 nếu được cấu hình
                from .config import load_r2_config
                from .r2_storage import upload_clip_to_r2, slugify, detect_language_country, extract_genres_and_tags
                r2_cfg = load_r2_config()
                if r2_cfg.get("auto_upload"):
                    try:
                        s_slug = slugify(series_title)
                        s_lang, s_country = detect_language_country(f"{series_title} {item['title']}")
                        s_genres, s_tags = extract_genres_and_tags(item["title"], series_title, item.get("description", ""))
                        meta_data = {
                            "id": item["id"],
                            "title": item["title"],
                            "episode": ep_num,
                            "series_title": series_title,
                            "series_slug": s_slug,
                            "platform": "tiktok",
                            "size_bytes": os.path.getsize(out_path),
                            "duration": item.get("duration", 0),
                            "channel": item.get("channel", ""),
                            "url": item["url"],
                            "thumbnail": item.get("thumbnail", ""),
                            "genres": s_genres,
                            "tags": s_tags,
                            "synopsis": item.get("description") or f"{series_title} - {item['title']} (Tập {ep_num or idx})",
                            "language": s_lang,
                            "country": s_country,
                            "crawled_at": datetime.now().isoformat()
                        }
                        clip_id = upsert_crawled_clip(
                            platform="TIKTOK",
                            external_id=str(item["id"]),
                            source_url=item["url"],
                            title=item["title"],
                            description=meta_data["synopsis"],
                            series_title=series_title,
                            episode_number=ep_num,
                            duration_seconds=item.get("duration", 0),
                            aspect_ratio="9:16",
                            status="FETCHED",
                            local_video_path=out_path,
                            local_poster_path="",
                            file_size_bytes=os.path.getsize(out_path),
                            metadata=meta_data
                        )
                        r2_res = upload_clip_to_r2(clip_id, log_cb=log)
                        item["r2_url"] = r2_res.get("video_url")
                        if r2_cfg.get("delete_local_after_upload") and os.path.exists(out_path):
                            os.remove(out_path)
                    except Exception as err:
                        log(f"Cảnh báo kiểm tra đồng bộ R2 tập {ep_num or idx}: {err}")
                continue

            item["status"] = "downloading"
            item["progress"] = 10
            log(f"[{idx}/{len(items)}] Đang nạp & lấy luồng video tập {ep_num or idx}: {clean_title} ...")

            body = None

            # PHƯƠNG ÁN 1: Tải trực tiếp qua play_addr hoặc download_addr từ API TikTok (Siêu nhanh & Chuẩn 100%)
            candidate_urls = []
            if item.get("play_addr"):
                candidate_urls.append(item["play_addr"])
            if item.get("download_addr"):
                candidate_urls.append(item["download_addr"])

            for cand_url in candidate_urls:
                try:
                    resp = await context.request.get(cand_url, headers={'referer': 'https://www.tiktok.com/'}, timeout=60000)
                    if resp.status in [200, 206]:
                        c_body = await resp.body()
                        # Xác thực nghiêm ngặt: Phải từ 100KB trở lên, không phải WebVTT hay HTML
                        if len(c_body) >= 100000 and not c_body.startswith(b'WEBVTT') and not c_body.startswith(b'<!DOCTYPE') and not c_body.startswith(b'<html'):
                            body = c_body
                            log(f"✓ Đã bắt trực tiếp luồng video CDN tập {ep_num or idx} ({round(len(body)/(1024*1024), 2)} MB).")
                            break
                except Exception:
                    pass

            # PHƯƠNG ÁN 2 (Dự phòng): Mở một Tab trình duyệt hoàn toàn độc lập cho riêng tập này
            if not body:
                log(f"Nạp qua trình duyệt độc lập cho tập {ep_num or idx}...")
                ep_page = await context.new_page()
                try:
                    stream_url = None

                    async def handle_response(res):
                        nonlocal stream_url
                        u = res.url
                        if is_valid_drama_stream(u) and not stream_url:
                            ctype = res.headers.get('content-type', '').lower()
                            if 'text' not in ctype and 'vtt' not in ctype and 'json' not in ctype:
                                if res.status in [200, 206]:
                                    stream_url = u

                    ep_page.on('response', handle_response)

                    try:
                        await ep_page.goto(item["url"], wait_until='domcontentloaded', timeout=30000)
                        await asyncio.sleep(1.5)  # Chờ Single Page App ổn định routing
                    except Exception as ge:
                        log(f"Cảnh báo mở trang tập {ep_num or idx}: {ge}")

                    # 1. Kiểm tra màn hình khóa đăng nhập
                    is_login_gated = False
                    try:
                        is_login_gated = await ep_page.evaluate("""() => {
                            const text = document.body ? document.body.innerText : '';
                            return text.includes('Log in to start watching') || text.includes('Đăng nhập để bắt đầu xem');
                        }""")
                    except Exception:
                        pass

                    if is_login_gated:
                        raise ValueError("Tập bị khóa đăng nhập (Yêu cầu Cookie TikTok hợp lệ)")

                    # 2. Tự động Play video nếu đang tạm dừng
                    try:
                        await ep_page.evaluate("""() => {
                            const v = document.querySelector('div[data-e2e=\"browse-video\"] video') || document.querySelector('video');
                            if (v && v.paused) v.play().catch(() => {});
                        }""")
                    except Exception:
                        pass

                    # 3. Chờ bắt luồng video chuẩn
                    for _ in range(16):
                        if stream_url:
                            break
                        try:
                            dom_src = await ep_page.evaluate("""() => {
                                const v = document.querySelector('div[data-e2e=\"browse-video\"] video') || document.querySelector('video');
                                return v ? (v.currentSrc || v.src || '') : '';
                            }""")
                            if dom_src and is_valid_drama_stream(dom_src):
                                stream_url = dom_src
                                break
                        except Exception:
                            pass
                        await asyncio.sleep(0.5)

                    if not stream_url:
                        raise ValueError("Không bắt được video stream từ trang")

                    resp = await context.request.get(stream_url, headers={'referer': 'https://www.tiktok.com/'}, timeout=120000)
                    if resp.status in [200, 206]:
                        c_body = await resp.body()
                        if len(c_body) < 100000 or c_body.startswith(b'WEBVTT') or c_body.startswith(b'<!DOCTYPE'):
                            raise ValueError(f"Dữ liệu tải về không phải video MP4 ({len(c_body)} bytes).")
                        body = c_body
                    else:
                        raise ValueError(f"HTTP {resp.status} khi tải stream.")

                finally:
                    await ep_page.close()

            try:
                if not body:
                    raise ValueError("Không thể thu thập dữ liệu video hợp lệ.")

                file_size = len(body)

                # Kiểm tra giới hạn dung lượng
                if max_size_mb > 0 and (total_downloaded_bytes + file_size) > (max_size_mb * 1024 * 1024):
                    log(f"CẢNH BÁO: Đã chạm ngưỡng dung lượng an toàn tối đa {max_size_mb} MB. Dừng tải các tập còn lại!")
                    item["status"] = "stopped"
                    item["error"] = "Chạm giới hạn dung lượng 2GB"
                    break

                with open(out_path, 'wb') as f:
                    f.write(body)

                total_downloaded_bytes += file_size
                item["status"] = "success"
                item["progress"] = 100
                item["file_path"] = out_path

                # Lưu metadata phong phú (genres, tags, series_slug, poster, synopsis, v.v.)
                from .r2_storage import slugify, detect_language_country, extract_genres_and_tags
                meta_path = out_path.replace(".mp4", ".meta.json")
                s_slug = slugify(series_title)
                s_lang, s_country = detect_language_country(f"{series_title} {item['title']}")
                s_genres, s_tags = extract_genres_and_tags(item["title"], series_title, item.get("description", ""))
                s_synopsis = item.get("description") or f"{series_title} - {item['title']}"

                meta_data = {
                    "id": item["id"],
                    "title": item["title"],
                    "episode": ep_num,
                    "series_title": series_title,
                    "series_slug": s_slug,
                    "platform": "tiktok",
                    "size_bytes": file_size,
                    "duration": item.get("duration", 0),
                    "channel": item.get("channel", ""),
                    "url": item["url"],
                    "thumbnail": item.get("thumbnail", ""),
                    "genres": s_genres,
                    "tags": s_tags,
                    "synopsis": s_synopsis,
                    "language": s_lang,
                    "country": s_country,
                    "crawled_at": datetime.now().isoformat()
                }
                with open(meta_path, "w", encoding="utf-8") as mf:
                    json.dump(meta_data, mf, ensure_ascii=False, indent=2)

                from .config import load_r2_config
                from .r2_storage import upload_clip_to_r2

                clip_id = upsert_crawled_clip(
                    platform="TIKTOK",
                    external_id=str(item["id"]),
                    source_url=item["url"],
                    title=item["title"],
                    description=s_synopsis,
                    series_title=series_title,
                    episode_number=ep_num,
                    duration_seconds=item.get("duration", 0),
                    aspect_ratio="9:16",
                    status="FETCHED",
                    local_video_path=out_path,
                    local_poster_path="",
                    file_size_bytes=file_size,
                    metadata=meta_data
                )

                log(f"✓ [Tập {ep_num or idx:02d}] Tải thành công ({round(file_size / (1024 * 1024), 2)} MB) -> {filename}")

                # Tự động đẩy lên Cloudflare R2 nếu được bật trong config
                r2_cfg = load_r2_config()
                if r2_cfg.get("auto_upload"):
                    try:
                        log(f"☁️ Đang tự động đẩy tập {ep_num or idx} lên Cloudflare R2...")
                        r2_res = upload_clip_to_r2(clip_id, log_cb=log)
                        item["r2_url"] = r2_res.get("video_url")
                        log(f"✓ [Tập {ep_num or idx:02d}] Đã hoàn tất đưa lên R2 CDN: {r2_res.get('video_url')}")
                        
                        # Xóa file tạm cục bộ nếu được cấu hình (tiết kiệm ổ cứng)
                        if r2_cfg.get("delete_local_after_upload") and os.path.exists(out_path):
                            os.remove(out_path)
                            log(f"🗑️ Đã xóa file video tạm cục bộ (Video đã an toàn trên Cloudflare R2).")
                    except Exception as r2_err:
                        log(f"Cảnh báo lỗi upload R2: {r2_err}")

            except Exception as e:
                log(f"❌ [Tập {ep_num or idx:02d}] Thất bại: {e}")
                item["status"] = "failed"
                item["error"] = str(e)
                upsert_crawled_clip(
                    platform="TIKTOK",
                    external_id=str(item["id"]),
                    source_url=item["url"],
                    title=item["title"],
                    series_title=series_title,
                    episode_number=ep_num,
                    status="FAILED",
                    metadata={"error": str(e)}
                )

        await browser.close()

    log(f"Hoàn thành nhiệm vụ tải TikTok! Tổng dung lượng đã tải: {round(total_downloaded_bytes / (1024 * 1024), 2)} MB.")
