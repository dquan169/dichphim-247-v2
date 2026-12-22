"""Cấu hình ứng dụng, bảo mật quyền quản trị chủ sở hữu, OAuth Google/Facebook và cài đặt lưu cục bộ."""
import hashlib
import hmac
import json
import os
import re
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

# Gemini – dùng để nhận dạng giọng nói + dịch (ưu tiên gemini-helium → gemini-4-neon, hỗ trợ xoay vòng nhiều API key tự động)
_LEGACY_ENV_GEMINI_MODELS = frozenset({
    "gemini-3.5-flash-lite",
    "gemini-3.1-flash-lite",
    "gemini-2.5-flash-lite",
    "gemini-2.5-flash",
})
_raw_env_gemini_model = (os.getenv("GEMINI_MODEL") or "").strip()
_lock_env_gemini_model = (os.getenv("GEMINI_MODEL_LOCK") or "").strip() == "1"
if not _raw_env_gemini_model or (
    not _lock_env_gemini_model and _raw_env_gemini_model.lower() in _LEGACY_ENV_GEMINI_MODELS
):
    DEFAULT_GEMINI_MODEL = "gemini-helium"
else:
    DEFAULT_GEMINI_MODEL = _raw_env_gemini_model
_tb = os.getenv("GEMINI_THINKING_BUDGET")
GEMINI_THINKING_BUDGET = int(_tb) if _tb not in (None, "") else None

# Groq – dự phòng AI đám mây tự động khi toàn bộ key Gemini chạm giới hạn (0 MB RAM cục bộ!)
# Lưu ý: Groq đã đóng llama-3.3-70b-versatile, llama-3.1-8b-instant, qwen/qwen3-32b và llama-4-scout trên bậc Free/Dev từ tháng 7–8/2026!
_RETIRED_GROQ_LLM_MODELS = frozenset({
    "llama-3.3-70b-versatile",
    "llama-3.1-8b-instant",
    "qwen/qwen3-32b",
    "qwen/qwen3.6-27b",
    "meta-llama/llama-4-scout-17b-16e-instruct",
})
DEFAULT_GROQ_WHISPER_MODEL = os.getenv("GROQ_WHISPER_MODEL", "whisper-large-v3-turbo")
_raw_env_groq_llm = (os.getenv("GROQ_LLM_MODEL") or "").strip()
_lock_env_groq_llm = (os.getenv("GROQ_LLM_MODEL_LOCK") or "").strip() == "1"
if not _raw_env_groq_llm or (not _lock_env_groq_llm and _raw_env_groq_llm.lower() in _RETIRED_GROQ_LLM_MODELS):
    DEFAULT_GROQ_LLM_MODEL = "qwen/qwen3.8-27b"
else:
    DEFAULT_GROQ_LLM_MODEL = _raw_env_groq_llm

# Xử lý (tối ưu nghiêm ngặt cho Render Free 512MB RAM / 0.1 vCPU để tuyệt đối không bao giờ OOM khởi động lại)
_IS_RENDER = bool(os.getenv("RENDER"))

# Whisper dự phòng khi chưa có GEMINI_API_KEY hoặc người dùng chọn chế độ miễn phí (trên Render Free bắt buộc dùng tiny)
WHISPER_MODEL = os.getenv("WHISPER_MODEL", "tiny" if _IS_RENDER else "base")
# Trên Render Free 512MB, chỉ nạp Whisper tiny dự phòng khẩn cấp khi TOÀN BỘ Gemini + Groq cạn hạn mức VÀ RAM còn an toàn (< 325 MB), tự giải phóng sau 60s rỗi
ALLOW_RENDER_WHISPER_FALLBACK = os.getenv("ALLOW_RENDER_WHISPER_FALLBACK", "1") == "1"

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
        for gkey in get_gemini_keys():
            if gkey and hmac.compare_digest(cand, gkey):
                return True

    return False


def has_custom_admin_password() -> bool:
    rt = _load_runtime()
    return bool(rt.get("admin_pw_hash") or (os.getenv("ADMIN_PASSWORD") or "").strip())


def _key_fingerprint(key: str) -> str:
    return hashlib.sha1(key.encode("utf-8")).hexdigest()[:12]


def is_vertex_express_key(key: str | None) -> bool:
    """Nhận diện khoá Google Vertex AI Express Mode (tiền tố 'AQ.') để tự động gọi qua vertexai=True."""
    return str(key or "").strip().startswith("AQ.")


_GEMINI_KEY_RE = re.compile(r"(?:\bAIza[0-9A-Za-z_-]{20,}\b|\bAQ\.[0-9A-Za-z_-]{20,}\b)")
_GROQ_KEY_RE = re.compile(r"\bgsk_[0-9A-Za-z_-]{20,}\b")


def _extract_provider_tokens(text: str, provider: str | None) -> list[str]:
    """Trích xuất API key sạch từ văn bản người dùng dán (hỗ trợ KEY=VALUE, đánh số '1 AQ...' / '1. AIza...', dấu gạch đầu dòng, ghi chú #)."""
    s = str(text or "")
    if not s.strip():
        return []

    # Nếu dán kèm nhãn như "GEMINI_API_KEY_1=AIza...", "1 AQ...." hoặc "1 gsk_..." thì lọc đúng định dạng key chuẩn trước
    if provider == "gemini":
        matched = _GEMINI_KEY_RE.findall(s)
        if matched:
            return matched
    elif provider == "groq":
        matched = _GROQ_KEY_RE.findall(s)
        if matched:
            return matched

    items: list[str] = []
    for raw_line in s.splitlines():
        line = raw_line.strip()
        if not line or line.startswith("#"):
            continue
        # Bỏ ghi chú cuối dòng dạng "AIza... # key phụ"
        line = re.sub(r"\s+#.*$", "", line).strip()
        if not line:
            continue
        # Bỏ tiền tố đánh số / gạch đầu dòng dạng "1. ", "1 ", "- ", "* "
        line = re.sub(r"^(?:[-*•]+|\d+[.)]?)\s+", "", line).strip()
        # Hỗ trợ dán thẳng định dạng .env: "GEMINI_API_KEY_1=AIza..." hoặc "key1: gsk_..."
        if "=" in line and not line.startswith(("AIza", "AQ.", "gsk_")):
            left, right = line.split("=", 1)
            if re.fullmatch(r"[A-Za-z0-9_.-]+", left.strip()) and right.strip():
                line = right.strip()
        elif ":" in line and not line.startswith(("AIza", "AQ.", "gsk_", "http://", "https://")):
            left, right = line.split(":", 1)
            if len(left.strip()) <= 24 and right.strip():
                line = right.strip()
        for part in re.split(r"[,;\s]+", line):
            k = part.strip().strip('"').strip("'").strip("`")
            if not k or k.startswith("#"):
                continue
            if provider in ("gemini", "groq") and len(k) < 12:
                continue
            items.append(k)
    return items


def _parse_api_keys(raw, *, provider: str | None = None) -> list[str]:
    """Tách danh sách nhiều API key từ chuỗi (xuống dòng, dấu phẩy, .env, đánh số) hoặc list và khử trùng lặp."""
    if not raw:
        return []
    items: list[str] = []
    if isinstance(raw, (list, tuple)):
        for entry in raw:
            items.extend(_parse_api_keys(entry, provider=provider))
    else:
        items.extend(_extract_provider_tokens(str(raw), provider))
    seen: set[str] = set()
    out: list[str] = []
    for k in items:
        if k not in seen:
            seen.add(k)
            out.append(k)
    return out


def _mask_key(key: str | None) -> str | None:
    if not key:
        return None
    if len(key) >= 10:
        return f"{key[:4]}…{key[-4:]}"
    return f"••••{key[-4:]}" if len(key) >= 6 else "••••"


def save_runtime(
    gemini_api_key: str | None = None,
    gemini_api_keys: str | list[str] | None = None,
    gemini_keys_mode: str | None = None,
    remove_gemini_key_fp: str | None = None,
    gemini_model: str | None = None,
    groq_api_key: str | None = None,
    groq_api_keys: str | list[str] | None = None,
    groq_keys_mode: str | None = None,
    remove_groq_key_fp: str | None = None,
    groq_whisper_model: str | None = None,
    groq_llm_model: str | None = None,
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
    raw_gemini = gemini_api_keys if gemini_api_keys is not None else gemini_api_key
    if raw_gemini is not None:
        parsed_g = _parse_api_keys(raw_gemini, provider="gemini")
        mode_g = (gemini_keys_mode or "replace").strip().lower()
        if parsed_g:
            if mode_g == "append":
                existing_g = _ui_gemini_keys(data)
                merged_g = _parse_api_keys([existing_g, parsed_g], provider="gemini")
            else:
                merged_g = parsed_g
            data["gemini_api_keys"] = merged_g
            data["gemini_api_key"] = merged_g[0]
        elif mode_g != "append":
            data.pop("gemini_api_keys", None)
            data.pop("gemini_api_key", None)
    if remove_gemini_key_fp:
        fp_rm = remove_gemini_key_fp.strip().lower()
        kept_g = [k for k in _ui_gemini_keys(data) if _key_fingerprint(k) != fp_rm]
        if kept_g:
            data["gemini_api_keys"] = kept_g
            data["gemini_api_key"] = kept_g[0]
        else:
            data.pop("gemini_api_keys", None)
            data.pop("gemini_api_key", None)
    if gemini_model is not None and gemini_model.strip():
        data["gemini_model"] = gemini_model.strip()

    raw_groq = groq_api_keys if groq_api_keys is not None else groq_api_key
    if raw_groq is not None:
        parsed_q = _parse_api_keys(raw_groq, provider="groq")
        mode_q = (groq_keys_mode or "replace").strip().lower()
        if parsed_q:
            if mode_q == "append":
                existing_q = _ui_groq_keys(data)
                merged_q = _parse_api_keys([existing_q, parsed_q], provider="groq")
            else:
                merged_q = parsed_q
            data["groq_api_keys"] = merged_q
            data["groq_api_key"] = merged_q[0]
        elif mode_q != "append":
            data.pop("groq_api_keys", None)
            data.pop("groq_api_key", None)
    if remove_groq_key_fp:
        fp_rm = remove_groq_key_fp.strip().lower()
        kept_q = [k for k in _ui_groq_keys(data) if _key_fingerprint(k) != fp_rm]
        if kept_q:
            data["groq_api_keys"] = kept_q
            data["groq_api_key"] = kept_q[0]
        else:
            data.pop("groq_api_keys", None)
            data.pop("groq_api_key", None)
    if groq_whisper_model is not None:
        gwm = groq_whisper_model.strip()
        if gwm:
            data["groq_whisper_model"] = gwm
        else:
            data.pop("groq_whisper_model", None)
    if groq_llm_model is not None:
        glm = groq_llm_model.strip()
        if glm:
            data["groq_llm_model"] = glm
        else:
            data.pop("groq_llm_model", None)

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


def _ui_gemini_keys(rt: dict | None = None) -> list[str]:
    data = _load_runtime() if rt is None else rt
    return _parse_api_keys([data.get("gemini_api_keys"), data.get("gemini_api_key")], provider="gemini")


def _env_gemini_keys() -> list[str]:
    sources: list[str] = []
    for var in (
        "GEMINI_API_KEYS", "GEMINI_API_KEY", "GOOGLE_API_KEYS", "GOOGLE_API_KEY",
        "VERTEX_AI_API_KEYS", "VERTEX_AI_API_KEY", "VERTEX_AI_KEY",
    ):
        val = os.getenv(var)
        if val:
            sources.append(val)
    for idx in range(1, 51):
        for pfx in ("GEMINI_API_KEY_", "VERTEX_AI_API_KEY_"):
            val = os.getenv(f"{pfx}{idx}")
            if val:
                sources.append(val)
    return _parse_api_keys(sources, provider="gemini")


def get_gemini_key_entries() -> list[dict]:
    """Trả về danh sách khoá Gemini kèm nguồn gốc (ui/env), loại (vertex/aistudio) và fingerprint (chỉ dùng nội bộ máy chủ)."""
    rt = _load_runtime()
    ui_keys = _ui_gemini_keys(rt)
    env_keys = _env_gemini_keys()
    ui_set = set(ui_keys)
    env_set = set(env_keys)
    entries: list[dict] = []
    for idx, k in enumerate(_parse_api_keys([ui_keys, env_keys], provider="gemini")):
        src = "ui+env" if (k in ui_set and k in env_set) else ("ui" if k in ui_set else "env")
        entries.append({
            "index": idx,
            "key": k,
            "fp": _key_fingerprint(k),
            "masked": _mask_key(k) or "••••",
            "source": src,
            "kind": "vertex" if is_vertex_express_key(k) else "aistudio",
            "removable": k in ui_set,
        })
    return entries


def get_gemini_keys() -> list[str]:
    """Trả về toàn bộ danh sách Gemini API key đang xoay vòng (ưu tiên khoá UI trước, nối thêm khoá môi trường dự phòng)."""
    rt = _load_runtime()
    return _parse_api_keys([_ui_gemini_keys(rt), _env_gemini_keys()], provider="gemini")


def get_gemini_key() -> str | None:
    keys = get_gemini_keys()
    return keys[0] if keys else None


def get_gemini_model() -> str:
    return _load_runtime().get("gemini_model") or DEFAULT_GEMINI_MODEL


def _ui_groq_keys(rt: dict | None = None) -> list[str]:
    data = _load_runtime() if rt is None else rt
    return _parse_api_keys([data.get("groq_api_keys"), data.get("groq_api_key")], provider="groq")


def _env_groq_keys() -> list[str]:
    sources: list[str] = []
    for var in ("GROQ_API_KEYS", "GROQ_API_KEY"):
        val = os.getenv(var)
        if val:
            sources.append(val)
    for idx in range(1, 51):
        val = os.getenv(f"GROQ_API_KEY_{idx}")
        if val:
            sources.append(val)
    return _parse_api_keys(sources, provider="groq")


def get_groq_key_entries() -> list[dict]:
    """Trả về danh sách khoá Groq kèm nguồn gốc (ui/env) và fingerprint (chỉ dùng nội bộ máy chủ)."""
    rt = _load_runtime()
    ui_keys = _ui_groq_keys(rt)
    env_keys = _env_groq_keys()
    ui_set = set(ui_keys)
    env_set = set(env_keys)
    entries: list[dict] = []
    for idx, k in enumerate(_parse_api_keys([ui_keys, env_keys], provider="groq")):
        src = "ui+env" if (k in ui_set and k in env_set) else ("ui" if k in ui_set else "env")
        entries.append({
            "index": idx,
            "key": k,
            "fp": _key_fingerprint(k),
            "masked": _mask_key(k) or "••••",
            "source": src,
            "removable": k in ui_set,
        })
    return entries


def get_groq_keys() -> list[str]:
    """Trả về toàn bộ danh sách Groq API key dự phòng (hỗ trợ xoay vòng nhiều key Groq)."""
    rt = _load_runtime()
    return _parse_api_keys([_ui_groq_keys(rt), _env_groq_keys()], provider="groq")


def get_groq_key() -> str | None:
    keys = get_groq_keys()
    return keys[0] if keys else None


def has_groq_key() -> bool:
    return bool(get_groq_keys())


def get_groq_whisper_model() -> str:
    return (_load_runtime().get("groq_whisper_model") or DEFAULT_GROQ_WHISPER_MODEL).strip() or DEFAULT_GROQ_WHISPER_MODEL


def get_groq_llm_model() -> str:
    val = (_load_runtime().get("groq_llm_model") or DEFAULT_GROQ_LLM_MODEL).strip() or DEFAULT_GROQ_LLM_MODEL
    if not _lock_env_groq_llm and val.lower() in _RETIRED_GROQ_LLM_MODELS:
        return DEFAULT_GROQ_LLM_MODEL
    return val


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
    g_keys = get_gemini_keys()
    q_keys = get_groq_keys()
    return {
        "has_gemini_key": bool(g_keys),
        "gemini_key_count": len(g_keys),
        "has_groq_key": bool(q_keys),
        "groq_key_count": len(q_keys),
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
    ui_g = _ui_gemini_keys(rt)
    env_g = _env_gemini_keys()
    all_g = _parse_api_keys([ui_g, env_g], provider="gemini")
    source = "ui+env" if (ui_g and env_g) else ("ui" if ui_g else ("env" if env_g else None))
    masked = _mask_key(all_g[0]) if all_g else None
    masked_list = [m for m in (_mask_key(k) for k in all_g) if m]

    ui_q = _ui_groq_keys(rt)
    env_q = _env_groq_keys()
    all_q = _parse_api_keys([ui_q, env_q], provider="groq")
    q_masked = _mask_key(all_q[0]) if all_q else None
    q_masked_list = [m for m in (_mask_key(k) for k in all_q) if m]

    bp = get_byteplus_tts()
    bp_secret = bp["api_key"] or bp["access_key"]
    bp_masked = _mask_key(bp_secret)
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
        "has_gemini_key": bool(all_g),
        "gemini_key_count": len(all_g),
        "ui_gemini_key_count": len(ui_g),
        "env_gemini_key_count": len(env_g),
        "key_source": source,
        "masked_key": masked,
        "masked_keys": masked_list,
        "model": get_gemini_model(),
        "groq": {
            "enabled": bool(all_q),
            "key_count": len(all_q),
            "ui_key_count": len(ui_q),
            "env_key_count": len(env_q),
            "masked_key": q_masked,
            "masked_keys": q_masked_list,
            "whisper_model": get_groq_whisper_model(),
            "llm_model": get_groq_llm_model(),
        },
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
