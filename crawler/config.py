import os
import json

CONFIG_FILE = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "r2_config.json")

DEFAULT_CONFIG = {
    "account_id": os.getenv("R2_ACCOUNT_ID", ""),
    "access_key_id": os.getenv("R2_ACCESS_KEY_ID", ""),
    "secret_access_key": os.getenv("R2_SECRET_ACCESS_KEY", ""),
    "endpoint_url": os.getenv("R2_ENDPOINT_URL", ""),
    "bucket_name": os.getenv("R2_BUCKET_NAME", "ai-films-storage"),
    "public_domain": os.getenv("R2_PUBLIC_DOMAIN", ""),
    "auto_upload": True,
    "delete_local_after_upload": True
}

def load_r2_config():
    if os.path.exists(CONFIG_FILE):
        try:
            with open(CONFIG_FILE, "r", encoding="utf-8") as f:
                data = json.load(f)
                config = {**DEFAULT_CONFIG, **data}
                return config
        except Exception:
            pass
    # Save default config if not exists
    save_r2_config(DEFAULT_CONFIG)
    return DEFAULT_CONFIG.copy()

def save_r2_config(data: dict):
    config = {**DEFAULT_CONFIG, **data}
    with open(CONFIG_FILE, "w", encoding="utf-8") as f:
        json.dump(config, f, indent=2, ensure_ascii=False)
    return config
