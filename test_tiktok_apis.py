import requests

test_url = 'https://www.tiktok.com/@xiaoj_jp/video/7710807110996528392'

# Test 1: TikWM via POST
try:
    s = requests.Session()
    s.headers.update({
        'User-Agent': 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36'
    })
    r = s.post('https://tikwm.com/api/', data={'url': test_url, 'hd': 1}, timeout=8)
    print("TikWM status:", r.status_code, "data:", r.text[:200])
except Exception as e:
    print("TikWM error:", e)

# Test 2: Snaptik / Tiktod
try:
    r = requests.get(f'https://api.douyin.wtf/tiktok?url={test_url}', timeout=8)
    print("Douyin.wtf status:", r.status_code, "data:", r.text[:200])
except Exception as e:
    print("Douyin.wtf error:", e)

# Test 3: Lovetik
try:
    r = requests.post('https://lovetik.com/api/ajax/search', data={'query': test_url}, timeout=8)
    print("Lovetik status:", r.status_code, "data:", r.text[:200])
except Exception as e:
    print("Lovetik error:", e)
