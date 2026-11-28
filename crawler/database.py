import sqlite3
import os
import json
import uuid
from datetime import datetime

DB_FILE = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "crawler_data.db")

def get_db():
    conn = sqlite3.connect(DB_FILE, check_same_thread=False)
    conn.row_factory = sqlite3.Row
    return conn

def init_db():
    conn = get_db()
    cursor = conn.cursor()

    # Bảng staging crawled_clips chuẩn theo kiến trúc App Chiếu Phim AI
    cursor.execute("""
    CREATE TABLE IF NOT EXISTS crawled_clips (
        id TEXT PRIMARY KEY,
        platform TEXT NOT NULL,
        external_id TEXT NOT NULL,
        source_url TEXT,
        title TEXT,
        description TEXT,
        hashtags TEXT,
        series_title TEXT,
        episode_number INTEGER,
        duration_seconds INTEGER DEFAULT 0,
        aspect_ratio TEXT DEFAULT '9:16',
        storage_video_key TEXT,
        storage_poster_key TEXT,
        status TEXT DEFAULT 'FETCHED',
        film_id TEXT,
        local_video_path TEXT,
        local_poster_path TEXT,
        file_size_bytes INTEGER DEFAULT 0,
        metadata TEXT,
        created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
        updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
        UNIQUE(platform, external_id)
    );
    """)

    # Bảng tasks lưu tiến trình cào
    cursor.execute("""
    CREATE TABLE IF NOT EXISTS tasks (
        id TEXT PRIMARY KEY,
        platform TEXT,
        mode TEXT,
        query TEXT,
        max_count INTEGER,
        status TEXT,
        total_found INTEGER DEFAULT 0,
        completed_count INTEGER DEFAULT 0,
        created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
        error_msg TEXT
    );
    """)
    conn.commit()
    conn.close()

def is_clip_downloaded(platform: str, external_id: str) -> bool:
    """Kiểm tra video đã được cào chưa dựa trên platform và external_id."""
    conn = get_db()
    cursor = conn.cursor()
    cursor.execute(
        "SELECT id FROM crawled_clips WHERE platform = ? AND external_id = ?",
        (platform.upper(), str(external_id))
    )
    res = cursor.fetchone()
    conn.close()
    return res is not None

# Backward compatibility alias
def is_video_downloaded(video_id: str) -> bool:
    conn = get_db()
    cursor = conn.cursor()
    cursor.execute("SELECT id FROM crawled_clips WHERE external_id = ?", (str(video_id),))
    res = cursor.fetchone()
    conn.close()
    return res is not None

def upsert_crawled_clip(
    platform: str,
    external_id: str,
    source_url: str,
    title: str,
    description: str = "",
    hashtags: list = None,
    series_title: str = "",
    episode_number: int = None,
    duration_seconds: int = 0,
    aspect_ratio: str = "9:16",
    storage_video_key: str = None,
    storage_poster_key: str = None,
    status: str = "FETCHED",
    film_id: str = None,
    local_video_path: str = "",
    local_poster_path: str = "",
    file_size_bytes: int = 0,
    metadata: dict = None
) -> str:
    """Lưu hoặc cập nhật thông tin clip vào bảng crawled_clips."""
    conn = get_db()
    cursor = conn.cursor()
    
    # Check if exists
    cursor.execute(
        "SELECT id FROM crawled_clips WHERE platform = ? AND external_id = ?",
        (platform.upper(), str(external_id))
    )
    row = cursor.fetchone()
    clip_id = row["id"] if row else str(uuid.uuid4())
    
    meta_json = json.dumps(metadata, ensure_ascii=False) if metadata else "{}"
    tags_json = json.dumps(hashtags, ensure_ascii=False) if hashtags else "[]"
    now_str = datetime.now().isoformat()

    cursor.execute("""
    INSERT INTO crawled_clips (
        id, platform, external_id, source_url, title, description, hashtags,
        series_title, episode_number, duration_seconds, aspect_ratio,
        storage_video_key, storage_poster_key, status, film_id,
        local_video_path, local_poster_path, file_size_bytes, metadata,
        created_at, updated_at
    )
    VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
    ON CONFLICT(platform, external_id) DO UPDATE SET
        source_url = excluded.source_url,
        title = excluded.title,
        description = excluded.description,
        hashtags = excluded.hashtags,
        series_title = excluded.series_title,
        episode_number = excluded.episode_number,
        duration_seconds = excluded.duration_seconds,
        aspect_ratio = excluded.aspect_ratio,
        storage_video_key = COALESCE(excluded.storage_video_key, crawled_clips.storage_video_key),
        storage_poster_key = COALESCE(excluded.storage_poster_key, crawled_clips.storage_poster_key),
        status = excluded.status,
        film_id = COALESCE(excluded.film_id, crawled_clips.film_id),
        local_video_path = excluded.local_video_path,
        local_poster_path = excluded.local_poster_path,
        file_size_bytes = excluded.file_size_bytes,
        metadata = excluded.metadata,
        updated_at = excluded.updated_at
    """, (
        clip_id, platform.upper(), str(external_id), source_url, title, description, tags_json,
        series_title, episode_number, duration_seconds, aspect_ratio,
        storage_video_key, storage_poster_key, status, film_id,
        local_video_path, local_poster_path, file_size_bytes, meta_json,
        now_str, now_str
    ))
    conn.commit()
    conn.close()
    return clip_id

def update_clip_storage(clip_id: str, storage_video_key: str, storage_poster_key: str = None, status: str = "UPLOADED"):
    """Cập nhật key lưu trữ R2 sau khi upload thành công."""
    conn = get_db()
    cursor = conn.cursor()
    now_str = datetime.now().isoformat()
    if storage_poster_key:
        cursor.execute("""
        UPDATE crawled_clips 
        SET storage_video_key = ?, storage_poster_key = ?, status = ?, updated_at = ?
        WHERE id = ?
        """, (storage_video_key, storage_poster_key, status, now_str, clip_id))
    else:
        cursor.execute("""
        UPDATE crawled_clips 
        SET storage_video_key = ?, status = ?, updated_at = ?
        WHERE id = ?
        """, (storage_video_key, status, now_str, clip_id))
    conn.commit()
    conn.close()

def get_clip_by_id(clip_id: str):
    conn = get_db()
    cursor = conn.cursor()
    cursor.execute("SELECT * FROM crawled_clips WHERE id = ?", (clip_id,))
    row = cursor.fetchone()
    conn.close()
    return dict(row) if row else None

def get_all_series():
    """Lấy danh sách các bộ phim / series duy nhất kèm số lượng tập."""
    conn = get_db()
    cursor = conn.cursor()
    cursor.execute("""
    SELECT 
        series_title,
        platform,
        COUNT(*) as episode_count,
        SUM(file_size_bytes) as total_bytes,
        MIN(created_at) as created_at,
        MAX(updated_at) as updated_at,
        (
            SELECT storage_poster_key 
            FROM crawled_clips c2 
            WHERE c2.series_title = c.series_title AND c2.storage_poster_key IS NOT NULL 
            LIMIT 1
        ) as poster_key
    FROM crawled_clips c
    WHERE series_title IS NOT NULL AND TRIM(series_title) != ''
    GROUP BY series_title, platform
    ORDER BY MAX(updated_at) DESC
    """)
    rows = [dict(r) for r in cursor.fetchall()]
    conn.close()
    return rows

def get_all_clips(status: str = None, platform: str = None, series_title: str = None, limit: int = 200):
    conn = get_db()
    cursor = conn.cursor()
    query = "SELECT * FROM crawled_clips"
    params = []
    conditions = []
    if status:
        conditions.append("status = ?")
        params.append(status.upper())
    if platform:
        conditions.append("platform = ?")
        params.append(platform.upper())
    if series_title:
        conditions.append("series_title = ?")
        params.append(series_title)
    if conditions:
        query += " WHERE " + " AND ".join(conditions)
    query += " ORDER BY series_title ASC, episode_number ASC, created_at DESC LIMIT ?"
    params.append(limit)
    
    cursor.execute(query, tuple(params))
    rows = [dict(r) for r in cursor.fetchall()]
    conn.close()
    return rows

def get_failed_clips_by_series(series_title: str):
    """Lấy danh sách các tập bị lỗi/thiếu của một bộ phim để tải lại."""
    conn = get_db()
    cursor = conn.cursor()
    cursor.execute("SELECT * FROM crawled_clips WHERE series_title = ? AND status = 'FAILED' ORDER BY episode_number ASC", (series_title,))
    rows = [dict(r) for r in cursor.fetchall()]
    conn.close()
    return rows

def delete_clips_by_series(series_title: str):
    """Xóa các tập phim của một bộ phim trong database."""
    conn = get_db()
    cursor = conn.cursor()
    cursor.execute("DELETE FROM crawled_clips WHERE series_title = ?", (series_title,))
    deleted = cursor.rowcount
    conn.commit()
    conn.close()
    return deleted

def get_db_stats():
    conn = get_db()
    cursor = conn.cursor()
    cursor.execute("SELECT COUNT(*), COALESCE(SUM(file_size_bytes), 0) FROM crawled_clips")
    r = cursor.fetchone()
    total_clips = r[0] if r else 0
    total_bytes = r[1] if r else 0

    cursor.execute("SELECT COUNT(*) FROM crawled_clips WHERE status = 'UPLOADED'")
    r_up = cursor.fetchone()
    uploaded_count = r_up[0] if r_up else 0

    cursor.execute("SELECT COUNT(*) FROM crawled_clips WHERE status = 'SYNCED'")
    r_syn = cursor.fetchone()
    synced_count = r_syn[0] if r_syn else 0

    conn.close()
    return {
        "total_videos": total_clips,
        "total_bytes": total_bytes,
        "total_mb": round(total_bytes / (1024 * 1024), 2),
        "uploaded_count": uploaded_count,
        "synced_count": synced_count
    }

# Compatibility helpers
get_all_downloads = get_all_clips
get_stats = get_db_stats

def record_download(video_id, platform, title, channel="", duration=0, file_path="", file_size=0, thumbnail="", webpage_url="", metadata=None):
    aspect_ratio = "9:16" if platform.lower() == "tiktok" else "16:9"
    series_title = metadata.get("series_title", "") if metadata else ""
    ep_num = metadata.get("episode") if metadata else None
    return upsert_crawled_clip(
        platform=platform,
        external_id=str(video_id),
        source_url=webpage_url,
        title=title,
        description=metadata.get("description", "") if metadata else "",
        series_title=series_title,
        episode_number=ep_num,
        duration_seconds=duration,
        aspect_ratio=aspect_ratio,
        status="FETCHED",
        local_video_path=file_path,
        local_poster_path="",
        file_size_bytes=file_size,
        metadata=metadata
    )

init_db()
