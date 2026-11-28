# 🎬 AI Video Auto-Crawler & Cloudflare R2 Hub (Pro Edition)

Hệ thống tự động quét, cào trọn bộ phim drama ngắn (**TikTok Drama Series**) và video (**YouTube**), hỗ trợ lưu trữ phân tán trực tiếp lên **Cloudflare R2 CDN** và bảng Staging SQLite chuẩn kiến trúc App chiếu phim AI.

---

## 🌟 Tính Năng Nổi Bật

1. **Cào trọn bộ TikTok Drama Series (1-Click Full Season)**:
   - Dán link bất kỳ một tập phim, hệ thống tự động bóc tách trọn bộ (ví dụ: toàn bộ 44 tập).
   - Tự động đánh số thứ tự chuẩn: `[Tap_01]`, `[Tap_02]`...
   - Tốc độ tải siêu nhanh (1-2s/tập) bằng cách bóc tách trực tiếp luồng MP4 từ CDN API của TikTok.
2. **Tự động đồng bộ lên Cloudflare R2 Storage**:
   - Tải video thẳng lên Cloudflare R2 Bucket với chuẩn key `raw/crawler/{platform}/{id}.mp4`.
   - Cơ chế **Zero-Disk Accumulation**: Tự động dọn dẹp file tạm cục bộ ngay sau khi đẩy lên R2, không chiếm dụng dung lượng ổ cứng.
   - Hỗ trợ phát trực tiếp video từ R2 Public Dev URL hoặc Custom Domain CDN.
3. **Cơ chế xác thực Cookie TikTok (Vượt Login-Gate)**:
   - Tự động trích xuất cookie từ Google Chrome trên máy hoặc dán `sessionid`.
   - Tự động nạp cookie để mở khóa toàn bộ các tập phim yêu cầu tài khoản (tập 9+).
4. **Cơ chế Bắt lỗi & Tải bù thông minh (Smart Retry)**:
   - Đánh dấu trạng thái `FAILED` kèm lý do cụ thể cho các tập bị lỗi hoặc mạng chập chờn.
   - Nút 1-click **"Tải lại các tập lỗi"**: Chỉ quét và tải bù đúng các tập bị thiếu.
5. **Bộ lọc chất lượng & Chống file rác**:
   - Xác thực Header Magic Bytes chuẩn MP4 (`ftypisom`).
   - Loại bỏ triệt để file phụ đề WebVTT (1KB) hoặc video quảng cáo đề xuất chạy ngầm.
6. **Live Console thông minh (Chế độ Thu gọn & Chi tiết)**:
   - Mặc định ở chế độ **Thu gọn**: Chỉ hiển thị dòng kết quả từng tập tải thành công hoặc thất bại.
   - Chế độ **Chi tiết**: Theo dõi toàn bộ luồng mạng và request ngầm khi cần debug.

---

## 🚀 Hướng Dẫn Khởi Động

### 1. Cài đặt môi trường
```bash
pip install -r requirements.txt
playwright install chromium
```

### 2. Cấu hình Cloudflare R2
Sao chép file mẫu:
```bash
cp r2_config.example.json r2_config.json
```
Điền thông tin Account ID, Access Key ID, Secret Key và Bucket Name của Cloudflare R2 vào `r2_config.json` (hoặc cấu hình trực tiếp từ nút **Cấu hình Cloudflare R2** trên giao diện Web).

### 3. Khởi chạy Tool
- **Cách 1:** Nhấp đúp vào file `run.bat` (Windows).
- **Cách 2:** Chạy lệnh:
  ```bash
  python main.py
  ```
- Truy cập giao diện: **`http://127.0.0.1:8000`**

---

## 📁 Cấu Trúc Dự Án
```text
crawl/
├── crawler/
│   ├── config.py         # Quản lý cấu hình R2 & hệ thống
│   ├── database.py       # Quản lý SQLite Staging (crawled_clips, tasks)
│   ├── downloader.py     # Engine quản lý tác vụ tải (DownloadTask)
│   ├── r2_storage.py     # Kết nối Cloudflare R2 qua AWS S3 SDK (boto3)
│   ├── tiktok_auth.py    # Bóc tách Cookie từ Chrome & quản lý phiên TikTok
│   └── tiktok_drama.py   # Engine Playwright bóc tách & tải phim bộ TikTok
├── static/
│   ├── index.html        # Giao diện WebUI (Tailwind CSS, Dark Mode)
│   └── app.js            # Điều khiển giao diện & kết nối API real-time
├── main.py               # Máy chủ FastAPI Backend
├── requirements.txt      # Danh sách thư viện cần thiết
├── r2_config.example.json# File mẫu cấu hình Cloudflare R2
└── run.bat               # File khởi chạy 1-click cho Windows
```
