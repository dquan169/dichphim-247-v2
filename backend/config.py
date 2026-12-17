"""Cấu hình ứng dụng, đọc từ biến môi trường và cài đặt lưu cục bộ."""
import json
import os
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

# Whisper dự phòng khi chưa có GEMINI_API_KEY hoặc người dùng chọn chế độ miễn phí
WHISPER_MODEL = os.getenv("WHISPER_MODEL", "base")

# Xử lý
CONCURRENCY = int(os.getenv("CONCURRENCY", "2"))        # số đoạn xử lý song song / job
MAX_ACTIVE_JOBS = int(os.getenv("MAX_ACTIVE_JOBS", "2"))
MAX_HEIGHT = int(os.getenv("MAX_HEIGHT", "720"))
MAX_DURATION = int(os.getenv("MAX_DURATION", str(3 * 3600)))  # giây, cho video thường
X264_PRESET = os.getenv("X264_PRESET", "veryfast")
DEMUCS_MODEL = os.getenv("DEMUCS_MODEL", "htdemucs")
DISABLE_DEMUCS = os.getenv("DISABLE_DEMUCS", "0") == "1"
JOB_TTL_HOURS = float(os.getenv("JOB_TTL_HOURS", "24"))

SAMPLE_RATE = 44100


def _load_runtime() -> dict:
    if SETTINGS_FILE.exists():
        try:
            return json.loads(SETTINGS_FILE.read_text(encoding="utf-8"))
        except Exception:
            return {}
    return {}


def save_runtime(gemini_api_key: str | None = None, gemini_model: str | None = None,
                 cookies_text: str | None = None) -> None:
    data = _load_runtime()
    if gemini_api_key is not None:
        key = gemini_api_key.strip()
        if key:
            data["gemini_api_key"] = key
        else:
            data.pop("gemini_api_key", None)
    if gemini_model is not None and gemini_model.strip():
        data["gemini_model"] = gemini_model.strip()
    SETTINGS_FILE.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
    try:
        os.chmod(SETTINGS_FILE, 0o600)
    except OSError:
        pass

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


def get_cookies_path() -> str | None:
    if COOKIES_FILE.exists() and COOKIES_FILE.stat().st_size > 10:
        return str(COOKIES_FILE)
    env_path = os.getenv("YTDLP_COOKIES")
    if env_path and Path(env_path).exists():
        return env_path
    return None


def public_settings() -> dict:
    rt = _load_runtime()
    env_key = os.getenv("GEMINI_API_KEY") or os.getenv("GOOGLE_API_KEY")
    ui_key = rt.get("gemini_api_key")
    active_key = ui_key or env_key
    source = "ui" if ui_key else ("env" if env_key else None)
    masked = f"••••{active_key[-4:]}" if active_key and len(active_key) >= 6 else ("••••" if active_key else None)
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
    return {
        "has_gemini_key": bool(active_key),
        "key_source": source,
        "masked_key": masked,
        "model": get_gemini_model(),
        "has_cookies": bool(cookies_path),
        "cookies_lines": cookies_lines,
    }
