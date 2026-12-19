"""Cấu hình ứng dụng, bảo mật quyền quản trị chủ sở hữu, OAuth Google/Facebook và cài đặt lưu cục bộ."""
import hashlib
import hmac
import json
import os
import secrets
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent.parent
FRONTEND_DIR = BASE_DIR / "frontend"
DATA_DIR = Path(os.getenv("DATA_DIR", str(BASE_DIR / "data")))
DATA_DIR.mkdir(parents=True, exist_ok=True)

ENV_FILE = BASE_DIR / ".env"
if ENV_FILE.exists():
    for _ln in ENV_FILE.read_text(encoding="utf-8", errors="ignore").splitlines():
        _ln = _ln.strip()
        if _ln and not _ln.startswith("#") and "=" in _ln:
            _k, _v = _ln.split("=", 1)
            os.environ.setdefault(_k.strip(), _v.strip().strip('"').strip("'"))

SETTINGS_FILE = DATA_DIR / "runtime_settings.json"
COOKIES_FILE = DATA_DIR / "cookies.txt"

# Gemini – dùng để nhận dạng giọng nói + dịch
DEFAULT_GEMINI_MODEL = os.getenv("GEMINI_MODEL", "gemini-3.5-flash-lite")
_tb = os.getenv("GEMINI_THINKING_BUDGET")
GEMINI_THINKING_BUDGET = int(_tb) if _tb not in (None, "") else None

# Xử lý (tối ưu nghiêm ngặt cho Render Free 512MB RAM / 0.1 vCPU để tuyệt đối không bao giờ OOM khởi động lại)
_IS_RENDER = bool(os.getenv("RENDER"))

# Whisper dự phòng khi chưa có GEMINI_API_KEY hoặc người dùng chọn chế độ miễn phí (trên Render Free bắt buộc dùng tiny)
WHISPER_MODEL = os.getenv("WHISPER_MODEL", "tiny" if _IS_RENDER else "base")
# Trên Render Free 512MB, không tự nạp Whisper nặng ~290MB khi Gemini chỉ chạm giới hạn tạm thời (tránh OOM sập toàn bộ phiên đang xem)
ALLOW_RENDER_WHISPER_FALLBACK = os.getenv("ALLOW_RENDER_WHISPER_FALLBACK", "0") == "1"

CONCURRENCY = int(os.getenv("CONCURRENCY", "2" if _IS_RENDER else "6"))
CPU_CONCURRENCY = int(os.getenv("CPU_CONCURRENCY", "1" if _IS_RENDER else str(max(2, min(4, os.cpu_count() or 2)))))
MAX_ACTIVE_JOBS = int(os.getenv("MAX_ACTIVE_JOBS", "1" if _IS_RENDER else "4"))
MAX_CACHED_JOBS_IN_RAM = int(os.getenv("MAX_CACHED_JOBS_IN_RAM", "3" if _IS_RENDER else "24"))
MAX_HEIGHT = int(os.getenv("MAX_HEIGHT", "720"))
MAX_DURATION = int(os.getenv("MAX_DURATION", str(6 * 3600)))  # giây, hỗ trợ phim/video rất dài tới 6 tiếng
X264_PRESET = os.getenv("X264_PRESET", "ultrafast")
DEMUCS_MODEL = os.getenv("DEMUCS_MODEL", "htdemucs")
DISABLE_DEMUCS = os.getenv("DISABLE_DEMUCS", "1" if _IS_RENDER else "0") == "1"
JOB_TTL_HOURS = float(os.getenv("JOB_TTL_HOURS", "6" if _IS_RENDER else "48"))
KEEPALIVE_IDLE_SECONDS = int(os.getenv("KEEPALIVE_IDLE_SECONDS", str(3 * 3600)))  # giữ máy chủ thức 3 tiếng cho phiên đang xem/tạm dừng
MAX_UPLOAD_MB = int(os.getenv("MAX_UPLOAD_MB", "200" if _IS_RENDER else "500"))

# Bảo mật chủ sở hữu & tên miền hợp lệ (ngăn web lạ nhúng hoặc ăn cắp API)
SITE_SLUG = "dquan169-dichphim"
ADMIN_USERNAME = os.getenv("ADMIN_USERNAME", "dquan169").strip().lower() or "dquan169"
PUBLIC_SITE_URL = os.getenv("PUBLIC_SITE_URL", "https://dquan169-dichphim.static.hf.space").strip().rstrip("/")
PUBLIC_BACKEND_URL = os.getenv("PUBLIC_BACKEND_URL", "").strip().rstrip("/")

_DEFAULT_ORIGINS = [
    "https://dquan169-dichphim.static.hf.space",
    "https://dichphim-live.onrender.com",
    "http://localhost:8000",
    "http://127.0.0.1:8000",
]
_EXTRA_ORIGINS = [x.strip().rstrip("/") for x in os.getenv("ALLOWED_ORIGINS", "").split(",") if x.strip()]
ALLOWED_ORIGINS = list(dict.fromkeys([*(_DEFAULT_ORIGINS), *([PUBLIC_SITE_URL] if PUBLIC_SITE_URL else []), *(_EXTRA_ORIGINS)]))

SAMPLE_RATE = 44100
VOICE_SAMPLE_RATE = 24000  # Tần số gốc của Edge TTS / BytePlus & đầu ra voice_*.mp3 (nhẹ hơn 3.7x so với 44.1k stereo)

_RUNTIME_CACHE_SIG: tuple[int, int] | None = None
_RUNTIME_CACHE_DATA: dict = {}


def _load_runtime() -> dict:
    global _RUNTIME_CACHE_SIG, _RUNTIME_CACHE_DATA
    try:
        st = SETTINGS_FILE.stat()
    except OSError:
        _RUNTIME_CACHE_SIG = None
        _RUNTIME_CACHE_DATA = {}
        return {}
    sig = (st.st_mtime_ns, st.st_size)
    if _RUNTIME_CACHE_SIG == sig:
        return dict(_RUNTIME_CACHE_DATA)
    try:
        parsed = json.loads(SETTINGS_FILE.read_text(encoding="utf-8"))
        if not isinstance(parsed, dict):
            parsed = {}
    except Exception:
        parsed = {}
    _RUNTIME_CACHE_SIG = sig
    _RUNTIME_CACHE_DATA = parsed
    return dict(parsed)


def _write_runtime(data: dict) -> None:
    global _RUNTIME_CACHE_SIG, _RUNTIME_CACHE_DATA
    tmp = SETTINGS_FILE.with_suffix(".json.tmp")
    tmp.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
    tmp.replace(SETTINGS_FILE)
    try:
        os.chmod(SETTINGS_FILE, 0o600)
    except OSError:
        pass
    try:
        st = SETTINGS_FILE.stat()
        _RUNTIME_CACHE_SIG = (st.st_mtime_ns, st.st_size)
        _RUNTIME_CACHE_DATA = dict(data)
    except OSError:
        _RUNTIME_CACHE_SIG = None
        _RUNTIME_CACHE_DATA = dict(data)


def _pbkdf2(secret: str, salt_hex: str | None = None) -> tuple[str, str]:
    salt = bytes.fromhex(salt_hex) if salt_hex else secrets.token_bytes(16)
    dk = hashlib.pbkdf2_hmac("sha256", secret.encode("utf-8"), salt, 150_000)
    return salt.hex(), dk.hex()


def verify_admin_secret(candidate: str) -> bool:
    """Xác thực chủ sở hữu trang web:
    1) Kiểm tra mật khẩu quản trị tuỳ chỉnh đã lưu trong runtime_settings.json (nếu có),
    2) Kiểm tra biến môi trường ADMIN_PASSWORD (nếu có),
    3) Nếu chưa đặt mật khẩu riêng, cho phép mở khoá bằng chính GEMINI_API_KEY của máy chủ (chỉ chủ sở hữu biết).
    """
    cand = (candidate or "").strip()
    if not cand:
        return False

    rt = _load_runtime()
    if rt.get("admin_pw_salt") and rt.get("admin_pw_hash"):
        _, dk = _pbkdf2(cand, rt["admin_pw_salt"])
        if hmac.compare_digest(dk, rt["admin_pw_hash"]):
            return True

    env_pw = (os.getenv("ADMIN_PASSWORD") or "").strip()
    if env_pw and hmac.compare_digest(cand, env_pw):
        return True

    # Chỉ cho phép bootstrap bằng GEMINI_API_KEY khi chủ web chưa đặt ADMIN_PASSWORD riêng
    if not env_pw and not rt.get("admin_pw_hash"):
        gkey = get_gemini_key()
        if gkey and hmac.compare_digest(cand, gkey):
            return True

    return False


def has_custom_admin_password() -> bool:
    rt = _load_runtime()
    return bool(rt.get("admin_pw_hash") or (os.getenv("ADMIN_PASSWORD") or "").strip())


def save_runtime(
    gemini_api_key: str | None = None,
    gemini_model: str | None = None,
    cookies_text: str | None = None,
    google_client_id: str | None = None,
    google_client_secret: str | None = None,
    facebook_app_id: str | None = None,
    facebook_app_secret: str | None = None,
    byteplus_api_key: str | None = None,
    byteplus_app_id: str | None = None,
    byteplus_access_key: str | None = None,
    byteplus_tts_url: str | None = None,
    byteplus_resource_id: str | None = None,
    new_admin_password: str | None = None,
) -> None:
    data = _load_runtime()
    if gemini_api_key is not None:
        key = gemini_api_key.strip()
        if key:
            data["gemini_api_key"] = key
        else:
            data.pop("gemini_api_key", None)
    if gemini_model is not None and gemini_model.strip():
        data["gemini_model"] = gemini_model.strip()

    for field, val in (
        ("google_client_id", google_client_id),
        ("google_client_secret", google_client_secret),
        ("facebook_app_id", facebook_app_id),
        ("facebook_app_secret", facebook_app_secret),
        ("byteplus_api_key", byteplus_api_key),
        ("byteplus_app_id", byteplus_app_id),
        ("byteplus_access_key", byteplus_access_key),
        ("byteplus_tts_url", byteplus_tts_url),
        ("byteplus_resource_id", byteplus_resource_id),
    ):
        if val is not None:
            v = val.strip()
            if v:
                data[field] = v
            else:
                data.pop(field, None)

    if new_admin_password is not None:
        pw = new_admin_password.strip()
        if len(pw) < 6:
            raise ValueError("Mật khẩu quản trị phải có tối thiểu 6 ký tự.")
        salt, h = _pbkdf2(pw)
        data["admin_pw_salt"] = salt
        data["admin_pw_hash"] = h

    _write_runtime(data)

    if cookies_text is not None:
        txt = cookies_text.strip()
        if txt:
            COOKIES_FILE.write_text(txt + "\n", encoding="utf-8")
            try:
                os.chmod(COOKIES_FILE, 0o600)
            except OSError:
                pass
        elif COOKIES_FILE.exists():
            COOKIES_FILE.unlink(missing_ok=True)


def get_gemini_key() -> str | None:
    rt = _load_runtime().get("gemini_api_key")
    if rt:
        return rt
    return os.getenv("GEMINI_API_KEY") or os.getenv("GOOGLE_API_KEY") or None


def get_gemini_model() -> str:
    return _load_runtime().get("gemini_model") or DEFAULT_GEMINI_MODEL


DEFAULT_BYTEPLUS_TTS_URL = "https://voice.ap-southeast-1.bytepluses.com/api/v3/tts/unidirectional"


def get_byteplus_tts() -> dict[str, str]:
    """Đọc cấu hình BytePlus Speech / Volcengine TTS chính thức (X-Api-Key hoặc AppID + AccessKey)."""
    rt = _load_runtime()
    api_key = (rt.get("byteplus_api_key") or os.getenv("BYTEPLUS_API_KEY") or os.getenv("VOLCENGINE_API_KEY") or "").strip()
    app_id = (rt.get("byteplus_app_id") or os.getenv("BYTEPLUS_APP_ID") or os.getenv("VOLCENGINE_APP_ID") or "").strip()
    access_key = (
        rt.get("byteplus_access_key")
        or os.getenv("BYTEPLUS_ACCESS_KEY")
        or os.getenv("VOLCENGINE_ACCESS_KEY")
        or ""
    ).strip()
    endpoint = (
        rt.get("byteplus_tts_url")
        or os.getenv("BYTEPLUS_TTS_URL")
        or os.getenv("VOLCENGINE_TTS_URL")
        or DEFAULT_BYTEPLUS_TTS_URL
    ).strip()
    resource_id = (
        rt.get("byteplus_resource_id")
        or os.getenv("BYTEPLUS_RESOURCE_ID")
        or os.getenv("VOLCENGINE_RESOURCE_ID")
        or ""
    ).strip()
    return {
        "api_key": api_key,
        "app_id": app_id,
        "access_key": access_key,
        "endpoint": endpoint or DEFAULT_BYTEPLUS_TTS_URL,
        "resource_id": resource_id,
    }


def has_byteplus_tts() -> bool:
    bp = get_byteplus_tts()
    return bool(bp["api_key"] or (bp["app_id"] and bp["access_key"]))


def get_cookies_path() -> str | None:
    if COOKIES_FILE.exists() and COOKIES_FILE.stat().st_size > 10:
        return str(COOKIES_FILE)
    env_path = os.getenv("YTDLP_COOKIES")
    if env_path and Path(env_path).exists():
        return env_path
    return None


def get_google_oauth() -> tuple[str, str]:
    rt = _load_runtime()
    cid = str(rt.get("google_client_id") or "").strip() or str(os.getenv("GOOGLE_CLIENT_ID") or "").strip()
    csec = str(rt.get("google_client_secret") or "").strip() or str(os.getenv("GOOGLE_CLIENT_SECRET") or "").strip()
    return cid, csec


def get_facebook_oauth() -> tuple[str, str]:
    rt = _load_runtime()
    fid = str(rt.get("facebook_app_id") or "").strip() or str(os.getenv("FACEBOOK_APP_ID") or "").strip()
    fsec = str(rt.get("facebook_app_secret") or "").strip() or str(os.getenv("FACEBOOK_APP_SECRET") or "").strip()
    return fid, fsec


def oauth_public_status() -> dict:
    gcid, gcsec = get_google_oauth()
    ffid, ffsec = get_facebook_oauth()
    return {
        "google": bool(gcid and gcsec),
        "facebook": bool(ffid and ffsec),
    }


def public_settings() -> dict:
    """Thông tin công khai an toàn — tuyệt đối không lộ API key, secret hay cấu hình nhạy cảm cho khách."""
    return {
        "has_gemini_key": bool(get_gemini_key()),
        "has_byteplus_tts": has_byteplus_tts(),
        "has_cookies": bool(get_cookies_path()),
        "admin_locked": True,
        "site_slug": SITE_SLUG,
        "auth_providers": oauth_public_status(),
        "max_upload_mb": MAX_UPLOAD_MB,
    }


def admin_settings(backend_base: str = "") -> dict:
    """Thông tin đầy đủ CHỈ trả về khi chủ sở hữu đã xác thực Admin."""
    rt = _load_runtime()
    env_key = os.getenv("GEMINI_API_KEY") or os.getenv("GOOGLE_API_KEY")
    ui_key = rt.get("gemini_api_key")
    active_key = ui_key or env_key
    source = "ui" if ui_key else ("env" if env_key else None)
    masked = f"••••{active_key[-4:]}" if active_key and len(active_key) >= 6 else ("••••" if active_key else None)
    bp = get_byteplus_tts()
    bp_secret = bp["api_key"] or bp["access_key"]
    bp_masked = f"••••{bp_secret[-4:]}" if bp_secret and len(bp_secret) >= 6 else ("••••" if bp_secret else None)
    bp_mode = "api_key" if bp["api_key"] else ("app_key" if (bp["app_id"] and bp["access_key"]) else None)
    cookies_path = get_cookies_path()
    cookies_lines = 0
    if cookies_path:
        try:
            cookies_lines = sum(
                1 for ln in Path(cookies_path).read_text(encoding="utf-8", errors="ignore").splitlines()
                if ln.strip() and not ln.strip().startswith("#")
            )
        except Exception:
            cookies_lines = 0
    gcid, gcsec = get_google_oauth()
    ffid, ffsec = get_facebook_oauth()
    base = (PUBLIC_BACKEND_URL or backend_base or "https://dichphim-live.onrender.com").rstrip("/")
    return {
        "has_gemini_key": bool(active_key),
        "key_source": source,
        "masked_key": masked,
        "model": get_gemini_model(),
        "byteplus_tts": {
            "enabled": has_byteplus_tts(),
            "auth_mode": bp_mode,
            "masked_key": bp_masked,
            "app_id": bp["app_id"],
            "endpoint": bp["endpoint"],
            "resource_id": bp["resource_id"],
        },
        "has_cookies": bool(cookies_path),
        "cookies_lines": cookies_lines,
        "has_custom_admin_password": has_custom_admin_password(),
        "admin_username": ADMIN_USERNAME,
        "site_slug": SITE_SLUG,
        "allowed_origins": ALLOWED_ORIGINS,
        "oauth": {
            "google_enabled": bool(gcid and gcsec),
            "google_client_id": gcid,
            "has_google_secret": bool(gcsec),
            "google_redirect_uri": f"{base}/api/auth/oauth/google/callback",
            "facebook_enabled": bool(ffid and ffsec),
            "facebook_app_id": ffid,
            "has_facebook_secret": bool(ffsec),
            "facebook_redirect_uri": f"{base}/api/auth/oauth/facebook/callback",
        },
    }
