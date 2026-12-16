import os
import json

try:
    from dotenv import load_dotenv
except ImportError:
    load_dotenv = None

ROOT_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
ENV_FILE = os.path.join(ROOT_DIR, ".env")
CONFIG_FILE = os.path.join(ROOT_DIR, "r2_config.json")


def _load_env():
    if load_dotenv is not None:
        load_dotenv(ENV_FILE)
        return
    if not os.path.exists(ENV_FILE):
        return
    try:
        with open(ENV_FILE, "r", encoding="utf-8") as f:
            for raw_line in f:
                line = raw_line.strip()
                if not line or line.startswith("#") or "=" not in line:
                    continue
                key, val = line.split("=", 1)
                os.environ.setdefault(key.strip(), val.strip().strip('"').strip("'"))
    except Exception:
        pass


def _env_first(*keys: str, default: str = "") -> str:
    for key in keys:
        val = os.getenv(key, "").strip()
        if val:
            return val
    return default


def _env_bool(key: str, default: bool = True) -> bool:
    val = os.getenv(key, "").strip().lower()
    if not val:
        return default
    return val in ("1", "true", "yes", "on")


def _build_default_config() -> dict:
    _load_env()
    return {
        "account_id": _env_first("R2_ACCOUNT_ID"),
        "access_key_id": _env_first("STORAGE_ACCESS_KEY_ID", "R2_ACCESS_KEY_ID"),
        "secret_access_key": _env_first("STORAGE_SECRET_ACCESS_KEY", "R2_SECRET_ACCESS_KEY"),
        "endpoint_url": _env_first("STORAGE_ENDPOINT", "R2_ENDPOINT_URL", "R2_ENDPOINT"),
        "bucket_name": _env_first("STORAGE_BUCKET", "R2_BUCKET_NAME", "R2_BUCKET", default="film-ai"),
        "public_domain": _env_first("STORAGE_PUBLIC_URL", "R2_PUBLIC_DOMAIN"),
        "region": _env_first("STORAGE_REGION", default="us-east-1"),
        "force_path_style": _env_bool("STORAGE_FORCE_PATH_STYLE", True),
        "auto_upload": _env_bool("STORAGE_AUTO_UPLOAD", True),
        "delete_local_after_upload": _env_bool("STORAGE_DELETE_LOCAL_AFTER_UPLOAD", True),
        "backend_api_url": _env_first("BACKEND_API_URL"),
        "backend_admin_email": _env_first("BACKEND_ADMIN_EMAIL", "BACKEND_ADMIN_USERNAME"),
        "backend_admin_password": _env_first("BACKEND_ADMIN_PASSWORD"),
        "auto_sync_backend": _env_bool("AUTO_SYNC_BACKEND", True),
    }


DEFAULT_CONFIG = _build_default_config()


def load_r2_config():
    defaults = _build_default_config()
    config = defaults.copy()
    if os.path.exists(CONFIG_FILE):
        try:
            with open(CONFIG_FILE, "r", encoding="utf-8") as f:
                data = json.load(f)
                config = {**defaults, **data}
        except Exception:
            pass

    # Ưu tiên biến môi trường STORAGE_* mới nếu được cấu hình trong .env
    env_overrides = {
        "endpoint_url": os.getenv("STORAGE_ENDPOINT", "").strip(),
        "bucket_name": os.getenv("STORAGE_BUCKET", "").strip(),
        "access_key_id": os.getenv("STORAGE_ACCESS_KEY_ID", "").strip(),
        "secret_access_key": os.getenv("STORAGE_SECRET_ACCESS_KEY", "").strip(),
        "public_domain": os.getenv("STORAGE_PUBLIC_URL", "").strip(),
        "region": os.getenv("STORAGE_REGION", "").strip(),
        "backend_api_url": os.getenv("BACKEND_API_URL", "").strip(),
        "backend_admin_email": _env_first("BACKEND_ADMIN_EMAIL", "BACKEND_ADMIN_USERNAME"),
        "backend_admin_password": os.getenv("BACKEND_ADMIN_PASSWORD", "").strip(),
    }
    for k, v in env_overrides.items():
        if v:
            config[k] = v

    if not os.path.exists(CONFIG_FILE):
        save_r2_config(config)
    return config


def save_r2_config(data: dict):
    defaults = _build_default_config()
    config = {**defaults, **data}
    with open(CONFIG_FILE, "w", encoding="utf-8") as f:
        json.dump(config, f, indent=2, ensure_ascii=False)
    return config
