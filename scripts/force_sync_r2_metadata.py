import os
import sys
import json
import sqlite3
import cv2

# Thêm root dir vào sys.path
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from crawler.r2_storage import get_s3_client, slugify, detect_language_country, extract_genres_and_tags
from crawler.database import get_db

def force_sync_all_metadata_and_posters():
    print("=== BẮT ĐẦU FORCE-GENERATE VÀ UPLOAD POSTERS + .META.JSON LÊN R2 ===")
    client, cfg = get_s3_client()
    bucket = cfg["bucket_name"]
    pub_url = cfg.get("public_domain", "").rstrip("/")
    if not pub_url:
        pub_url = f"{cfg['endpoint_url']}/{bucket}"

    conn = get_db()
    c = conn.cursor()
    c.execute("""
        SELECT id, external_id, platform, title, series_title, episode_number, 
               duration_seconds, source_url, file_size_bytes, description, metadata,
               storage_video_key, local_video_path
        FROM crawled_clips
        ORDER BY episode_number ASC
    """)
    clips = [dict(r) for r in c.fetchall()]
    print(f"Tìm thấy {len(clips)} clip trong database.")

    success_posters = 0
    success_meta = 0

    for idx, clip in enumerate(clips, start=1):
        ext_id = clip["external_id"]
        platform = (clip["platform"] or "tiktok").lower()
        ep_no = clip.get("episode_number") or idx
        series_title = clip.get("series_title") or "Những Bạn Cực Đẹp Khó Giấu Quá"
        series_slug = slugify(series_title)
        title = clip.get("title") or f"Tập {ep_no}"
        video_key = clip.get("storage_video_key") or f"raw/crawler/{platform}/{ext_id}.mp4"
        video_url = f"{pub_url}/{video_key}"

        print(f"\n[{idx}/{len(clips)}] Xử lý Tập {ep_no:02d} (ID: {ext_id})...")

        # 1. Trích xuất và upload Poster
        poster_key = f"posters/crawler/{platform}/{ext_id}.jpg"
        poster_url = f"{pub_url}/{poster_key}"
        try:
            # Dùng cv2 đọc trực tiếp frame từ URL video trên R2
            cap = cv2.VideoCapture(video_url)
            fps = cap.get(cv2.CAP_PROP_FPS) or 30.0
            cap.set(cv2.CAP_PROP_POS_FRAMES, int(fps * 1.0))
            ret, frame = cap.read()
            if not ret or frame is None:
                cap.set(cv2.CAP_PROP_POS_FRAMES, 0)
                ret, frame = cap.read()
            cap.release()

            if ret and frame is not None:
                _, img_encoded = cv2.imencode('.jpg', frame, [int(cv2.IMWRITE_JPEG_QUALITY), 90])
                poster_bytes = img_encoded.tobytes()
                client.put_object(
                    Bucket=bucket,
                    Key=poster_key,
                    Body=poster_bytes,
                    ContentType="image/jpeg"
                )
                print(f"  ✓ Đã upload Poster -> {poster_key} ({len(poster_bytes)} bytes)")
                success_posters += 1
            else:
                print(f"  ⚠️ Không thể đọc frame từ video {video_url}")
                poster_key = None
                poster_url = None
        except Exception as pe:
            print(f"  ❌ Lỗi poster: {pe}")
            poster_key = None
            poster_url = None

        # 2. Xây dựng và upload .meta.json
        lang, country = detect_language_country(f"{series_title} {title}")
        genres, tags = extract_genres_and_tags(title, series_title, clip.get("description") or "")
        
        # Bổ sung các thể loại phù hợp nếu phim Nhật/Ngôn tình/Hài hước
        for g in ["Ngôn Tình", "Drama", "Hài Hước"]:
            if g not in genres:
                genres.append(g)
        for t in ["#drama", "#tiktokdrama", "#phimngan", "#ngontinh", "#japan"]:
            if t not in tags:
                tags.append(t)

        synopsis = clip.get("description") or f"{series_title} - {title} (Tập {ep_no})"

        meta_dict = {
            "id": ext_id,
            "title": title,
            "episode": ep_no,
            "series_title": series_title,
            "series_slug": series_slug,
            "platform": platform,
            "duration_seconds": clip.get("duration_seconds") or 0,
            "source_url": clip.get("source_url") or "",
            "video_key": video_key,
            "video_url": video_url,
            "poster_key": poster_key,
            "poster_url": poster_url,
            "aspect_ratio": "9:16",
            "file_size_bytes": clip.get("file_size_bytes") or 0,
            "genres": genres[:5],
            "tags": tags[:8],
            "synopsis": synopsis,
            "language": lang,
            "country": country
        }

        meta_key = f"raw/crawler/{platform}/{ext_id}.meta.json"
        try:
            client.put_object(
                Bucket=bucket,
                Key=meta_key,
                Body=json.dumps(meta_dict, ensure_ascii=False, indent=2).encode('utf-8'),
                ContentType="application/json"
            )
            print(f"  ✓ Đã upload .meta.json -> {meta_key}")
            success_meta += 1
        except Exception as me:
            print(f"  ❌ Lỗi upload .meta.json: {me}")

        # 3. Cập nhật SQLite
        c.execute("""
            UPDATE crawled_clips 
            SET storage_poster_key = ?, metadata = ?
            WHERE id = ?
        """, (poster_key, json.dumps(meta_dict, ensure_ascii=False), clip["id"]))

    conn.commit()
    conn.close()

    print("\n=== HOÀN TẤT BÙ METADATA VÀ POSTER LÊN CLOUDFLARE R2 ===")
    print(f"- Tổng video xử lý: {len(clips)}")
    print(f"- Poster tải lên R2 thành công: {success_posters}/{len(clips)}")
    print(f"- Metadata .meta.json tải lên R2 thành công: {success_meta}/{len(clips)}")

if __name__ == "__main__":
    force_sync_all_metadata_and_posters()
