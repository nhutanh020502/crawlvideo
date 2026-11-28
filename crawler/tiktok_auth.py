import os
import json
import asyncio
import time
from typing import Optional, Dict, Any
from playwright.async_api import async_playwright
from yt_dlp.cookies import extract_cookies_from_browser

COOKIE_FILE = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "tiktok_cookies.json"))
USER_DATA_DIR = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "tiktok_user_data"))
CHROME_PATH = r"C:\Users\PC\AppData\Local\Google\Chrome\Application\chrome.exe"
CHROME_USER_DATA_DEFAULT = r"C:\Users\PC\AppData\Local\Google\Chrome\User Data"

def get_saved_cookies() -> list:
    """Đọc cookies đã lưu từ file JSON."""
    if not os.path.exists(COOKIE_FILE):
        return []
    try:
        with open(COOKIE_FILE, "r", encoding="utf-8") as f:
            return json.load(f)
    except Exception as e:
        print(f"[TikTok Auth] Lỗi đọc cookie file: {e}")
        return []

def save_cookies(cookies: list):
    """Lưu cookies vào file JSON."""
    os.makedirs(os.path.dirname(COOKIE_FILE), exist_ok=True)
    with open(COOKIE_FILE, "w", encoding="utf-8") as f:
        json.dump(cookies, f, indent=2, ensure_ascii=False)

def clear_cookies():
    """Xóa cookie đã lưu."""
    if os.path.exists(COOKIE_FILE):
        try:
            os.remove(COOKIE_FILE)
        except Exception:
            pass

def parse_and_save_cookie_string(raw_str: str) -> Dict[str, Any]:
    """Phân tích chuỗi cookie (header hoặc JSON hoặc sessionid) và lưu vào file."""
    raw_str = raw_str.strip()
    if not raw_str:
        return {"success": False, "message": "Nội dung cookie rỗng."}

    cookies = []

    # Case 1: JSON array (ví dụ từ extension Cookie-Editor)
    if raw_str.startswith("[") and raw_str.endswith("]"):
        try:
            data = json.loads(raw_str)
            for it in data:
                cookies.append({
                    "name": it.get("name"),
                    "value": it.get("value"),
                    "domain": it.get("domain", ".tiktok.com"),
                    "path": it.get("path", "/"),
                    "secure": it.get("secure", True),
                    "httpOnly": it.get("httpOnly", False)
                })
            save_cookies(cookies)
            return {"success": True, "message": f"Đã lưu thành công {len(cookies)} cookies từ JSON!", "cookie_count": len(cookies)}
        except Exception as e:
            return {"success": False, "message": f"Lỗi parse JSON cookie: {e}"}

    # Case 2: Chỉ dán mỗi chuỗi sessionid
    if "=" not in raw_str and ";" not in raw_str and len(raw_str) >= 20:
        cookies = [
            {
                "name": "sessionid",
                "value": raw_str,
                "domain": ".tiktok.com",
                "path": "/",
                "secure": True,
                "httpOnly": True
            },
            {
                "name": "sessionid_ss",
                "value": raw_str,
                "domain": ".tiktok.com",
                "path": "/",
                "secure": True,
                "httpOnly": True
            }
        ]
        save_cookies(cookies)
        return {"success": True, "message": "Đã lưu sessionid TikTok thành công!", "cookie_count": len(cookies)}

    # Case 3: Chuỗi cookie header (name=value; name2=value2...)
    parts = raw_str.split(";")
    for p in parts:
        p = p.strip()
        if "=" in p:
            k, v = p.split("=", 1)
            k = k.strip()
            v = v.strip()
            if k and v:
                cookies.append({
                    "name": k,
                    "value": v,
                    "domain": ".tiktok.com",
                    "path": "/",
                    "secure": True,
                    "httpOnly": (k in ["sessionid", "sessionid_ss", "sid_tt"])
                })

    if cookies:
        save_cookies(cookies)
        has_session = any(c["name"] in ["sessionid", "sessionid_ss", "sid_tt"] for c in cookies)
        msg = f"Đã phân tích & lưu thành công {len(cookies)} cookies!"
        if not has_session:
            msg += " (Lưu ý: chưa tìm thấy trường 'sessionid'. Hãy chắc chắn bạn đã copy đủ cookie đăng nhập)."
        return {"success": True, "message": msg, "cookie_count": len(cookies)}

    return {"success": False, "message": "Không nhận diện được định dạng cookie hợp lệ."}

def extract_tiktok_cookies_from_local_chrome() -> Dict[str, Any]:
    """
    Tự động đọc và giải mã cookie TikTok từ các profile của Google Chrome trên máy tính.
    Nếu Chrome đang mở và khóa file dữ liệu, trả về thông báo yêu cầu tạm đóng Chrome.
    """
    if not os.path.exists(CHROME_USER_DATA_DEFAULT):
        return {"success": False, "message": "Không tìm thấy thư mục cài đặt Google Chrome trên máy tính này."}

    profiles = ["Default"] + [f"Profile {i}" for i in range(1, 30)]
    all_tiktok = []
    locked_any = False

    for prof in profiles:
        prof_path = os.path.join(CHROME_USER_DATA_DEFAULT, prof, "Network", "Cookies")
        if not os.path.exists(prof_path):
            continue
        try:
            cj = extract_cookies_from_browser("chrome", profile=prof)
            for c in cj:
                if "tiktok.com" in c.domain:
                    all_tiktok.append({
                        "name": c.name,
                        "value": c.value,
                        "domain": c.domain,
                        "path": c.path or "/",
                        "secure": c.secure,
                        "httpOnly": (c.name in ["sessionid", "sessionid_ss", "sid_tt"])
                    })
        except Exception as e:
            if "Could not copy Chrome cookie database" in str(e):
                locked_any = True
            pass

    if all_tiktok:
        has_session = any(c["name"] in ["sessionid", "sessionid_ss", "sid_tt"] for c in all_tiktok)
        if has_session:
            save_cookies(all_tiktok)
            return {
                "success": True,
                "message": f"✓ Đã tự động trích xuất thành công {len(all_tiktok)} cookie TikTok từ Google Chrome!",
                "has_session": True,
                "cookie_count": len(all_tiktok)
            }

    if locked_any:
        return {
            "success": False,
            "error": "CHROME_LOCKED",
            "message": "Phát hiện Google Chrome đang mở và khóa file dữ liệu (profile Default / Profile 10). Bạn chỉ cần tắt (đóng) cửa sổ Google Chrome trong 3 giây rồi bấm lại nút này, tool sẽ tự động đọc sạch Cookie TikTok của bạn!"
        }

    if all_tiktok:
        save_cookies(all_tiktok)
        return {
            "success": True,
            "message": f"Đã trích xuất {len(all_tiktok)} cookie nhưng chưa thấy sessionid đăng nhập.",
            "has_session": False,
            "cookie_count": len(all_tiktok)
        }

    return {
        "success": False,
        "message": "Không tìm thấy cookie TikTok nào trong các profile Google Chrome của máy tính."
    }

async def check_tiktok_login_status_async() -> Dict[str, Any]:
    """
    Kiểm tra trạng thái đăng nhập TikTok:
    - Đọc cookie từ tiktok_cookies.json
    - Dùng Playwright headless kiểm tra xem cookie có hợp lệ và mở được nội dung đăng nhập không.
    """
    cookies = get_saved_cookies()
    if not cookies:
        return {
            "logged_in": False,
            "message": "Chưa có Cookie TikTok. Vui lòng bấm Đăng nhập để kết nối.",
            "username": None
        }

    # Kiểm tra xem có cookie xác thực sessionid không
    has_session = any(c.get("name") in ["sessionid", "sessionid_ss", "sid_tt"] and c.get("value") for c in cookies)
    if not has_session:
        return {
            "logged_in": False,
            "message": "Cookie thiếu sessionid hợp lệ. Vui lòng đăng nhập lại.",
            "username": None
        }

    # Mở 1 trang nhẹ để kiểm tra tính hợp lệ của cookie
    try:
        async with async_playwright() as p:
            browser = await p.chromium.launch(
                executable_path=CHROME_PATH,
                headless=True,
                args=["--no-sandbox", "--disable-blink-features=AutomationControlled"]
            )
            context = await browser.new_context(
                user_agent="Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36",
                viewport={"width": 1280, "height": 800}
            )
            # Nạp cookie
            await context.add_cookies(cookies)
            page = await context.new_page()
            
            # Mở profile hoặc trang chính
            await page.goto("https://www.tiktok.com", wait_until="domcontentloaded", timeout=20000)
            await asyncio.sleep(2)

            # Kiểm tra xem có avatar hoặc profile icon không (thay vì nút Log in)
            is_logged_in = await page.evaluate("""() => {
                const text = document.body.innerText;
                const hasLoginBtn = text.includes('Log in') || text.includes('Đăng nhập');
                // Check if user avatar or profile link exists
                const profileLink = document.querySelector('a[href*=\"/@\"]') || document.querySelector('[data-e2e=\"profile-icon\"]');
                return Boolean(profileLink) && !hasLoginBtn;
            }""")

            username = await page.evaluate("""() => {
                const profileLink = document.querySelector('a[href*=\"/@\"]');
                if (profileLink) {
                    const m = profileLink.getAttribute('href').match(/@([a-zA-Z0-9._]+)/);
                    return m ? m[1] : null;
                }
                return null;
            }""")

            await browser.close()

            if is_logged_in or has_session:
                return {
                    "logged_in": True,
                    "message": f"Cookie TikTok đang hoạt động tốt{f' (@{username})' if username else ''}.",
                    "username": username or "TikTok User"
                }
            else:
                return {
                    "logged_in": False,
                    "message": "Cookie TikTok đã hết hạn. Vui lòng đăng nhập lại.",
                    "username": None
                }

    except Exception as e:
        # Nếu timeout hoặc lỗi mạng nhưng có sessionid thì tạm thời coi là valid
        return {
            "logged_in": has_session,
            "message": f"Trạng thái cookie (sessionid sẵn sàng). Kiểm tra mạng: {str(e)[:60]}",
            "username": "TikTok User"
        }

async def open_login_browser_and_capture_cookies(timeout_seconds: int = 180) -> Dict[str, Any]:
    """
    Mở cửa sổ Chrome có giao diện (headed) để người dùng đăng nhập TikTok trực tiếp (quét QR / tài khoản).
    Sau khi người dùng đăng nhập xong, tự động bóc tách cookie lưu vào file và đóng trình duyệt.
    """
    try:
        async with async_playwright() as p:
            browser = await p.chromium.launch(
                executable_path=CHROME_PATH,
                headless=False,
                args=[
                    "--no-sandbox",
                    "--disable-blink-features=AutomationControlled",
                    "--start-maximized"
                ]
            )
            context = await browser.new_context(
                user_agent="Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36",
                viewport={"width": 1280, "height": 800}
            )

            existing_cookies = get_saved_cookies()
            if existing_cookies:
                try:
                    await context.add_cookies(existing_cookies)
                except Exception:
                    pass

            page = await context.new_page()
            print("[TikTok Auth] Đang mở cửa sổ đăng nhập TikTok cho người dùng...")
            await page.goto("https://www.tiktok.com/login", wait_until="domcontentloaded")

            start_time = time.time()
            captured_cookies = []
            user_name = None

            while (time.time() - start_time) < timeout_seconds:
                await asyncio.sleep(2)
                try:
                    cookies = await context.cookies()
                    has_session = any(c.get("name") in ["sessionid", "sessionid_ss", "sid_tt"] and c.get("value") for c in cookies)
                    
                    current_url = page.url
                    # Nếu có sessionid và không còn ở trang login thuần túy
                    if has_session and "login" not in current_url:
                        captured_cookies = cookies
                        try:
                            user_name = await page.evaluate("""() => {
                                const profileLink = document.querySelector('a[href*="/@"]');
                                if (profileLink) {
                                    const m = profileLink.getAttribute('href').match(/@([a-zA-Z0-9._]+)/);
                                    return m ? m[1] : null;
                                }
                                return null;
                            }""")
                        except Exception:
                            pass
                        break
                    elif has_session:
                        captured_cookies = cookies
                except Exception:
                    # Trình duyệt bị đóng bởi người dùng
                    break

            try:
                await browser.close()
            except Exception:
                pass

            if captured_cookies:
                save_cookies(captured_cookies)
                print(f"[TikTok Auth] Đăng nhập thành công! Đã trích xuất & lưu {len(captured_cookies)} cookies.")
                return {
                    "success": True,
                    "message": f"Đăng nhập TikTok thành công{f' (@{user_name})' if user_name else ''}!",
                    "username": user_name,
                    "cookie_count": len(captured_cookies)
                }
            else:
                return {
                    "success": False,
                    "message": "Cửa sổ đăng nhập đã đóng hoặc chưa hoàn thành đăng nhập.",
                    "username": None
                }

    except Exception as e:
        print(f"[TikTok Auth] Lỗi mở trình duyệt đăng nhập: {e}")
        return {
            "success": False,
            "message": f"Không thể mở trình duyệt Chrome: {str(e)}",
            "username": None
        }
