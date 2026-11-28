import requests
import time
import sys

BASE = 'http://127.0.0.1:8000'

print("--- 1. Kiểm tra Trang Web UI ---")
r = requests.get(BASE)
assert r.status_code == 200, f"Index failed: {r.status_code}"
assert "AI Video Auto-Crawler" in r.text, "Title not in index html"
print("✓ Web UI index tải thành công (HTTP 200)")

print("\n--- 2. Kích hoạt Nhiệm vụ Quét & Tải Tự Động ---")
start_payload = {
    'platform': 'youtube',
    'mode': 'search',
    'query': 'Sora AI short video sample',
    'max_count': 1,
    'duration_filter': 'shorts',
    'save_metadata': True,
    'skip_existing': False
}
r2 = requests.post(f"{BASE}/api/start", json=start_payload)
assert r2.status_code == 200, f"Start failed: {r2.text}"
task_id = r2.json()['task_id']
print(f"✓ Đã tạo nhiệm vụ với Task ID: {task_id}")

print("\n--- 3. Theo dõi Tiến trình Quét & Tải Video ---")
status = "running"
for i in range(40):
    time.sleep(2)
    st = requests.get(f"{BASE}/api/status/{task_id}").json()
    status = st['status']
    logs = st.get('logs', [])
    last_log = logs[-1] if logs else 'Đang chuẩn bị...'
    print(f"[{i*2}s] Trạng thái: {status.upper()} | {last_log}")
    if status in ['completed', 'failed', 'stopped']:
        break

assert status == 'completed', f"Task failed with status: {status}"
print("✓ Nhiệm vụ đã hoàn thành thành công!")

print("\n--- 4. Kiểm tra Kho Thư Viện Video (Database & Disk) ---")
lib = requests.get(f"{BASE}/api/library").json()
assert len(lib) > 0, "Thư viện rỗng"
item = lib[0]
print(f"✓ Tìm thấy video đã tải trong thư viện:")
print(f"   - Tiêu đề: {item.get('title')}")
print(f"   - Tác giả: {item.get('channel')}")
print(f"   - File path: {item.get('file_path')}")
print(f"   - File size: {item.get('file_size')} bytes")
print(f"   - File tồn tại trên ổ đĩa: {item.get('file_exists')}")

print("\n--- 5. Kiểm tra Thống kê (Stats) ---")
stats = requests.get(f"{BASE}/api/stats").json()
print(f"✓ Thống kê tổng: {stats['total_videos']} video, {stats['total_mb']} MB")

print("\n==========================================")
print(">>> TẤT CẢ CÁC BƯỚC TEST ĐÃ THÀNH CÔNG 100% <<<")
print("==========================================")
