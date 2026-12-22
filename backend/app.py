"""API + phục vụ giao diện. Chạy: uvicorn backend.app:app --host 0.0.0.0 --port 8000"""
import asyncio
from collections import defaultdict
from concurrent.futures import ThreadPoolExecutor
from contextlib import asynccontextmanager
import hashlib
import hmac
import logging
import os
from pathlib import Path
import re
import shutil
import time
from urllib.parse import urlencode, urlparse
import uuid

import httpx
from fastapi import FastAPI, File, Form, Header, HTTPException, Request, Response, UploadFile
from fastapi.middleware.cors import CORSMiddleware
from fastapi.middleware.gzip import GZipMiddleware
from fastapi.responses import FileResponse, JSONResponse, PlainTextResponse, RedirectResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from . import auth_store, config, daily_samples, media, separation, translator, tts
from .pipeline import Job, JobOptions

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
logging.getLogger("httpx").setLevel(logging.WARNING)
logging.getLogger("httpcore").setLevel(logging.WARNING)
log = logging.getLogger("dichphim.app")
JOBS: dict[str, Job] = {}
_ADMIN_FAILS: dict[str, list[float]] = defaultdict(list)
_SCAN_HITS: dict[str, list[float]] = defaultdict(list)
_LAST_ACTIVITY_AT: float = time.time()


def _touch_activity() -> float:
    global _LAST_ACTIVITY_AT
    now = time.time()
    _LAST_ACTIVITY_AT = now
    return now


def _prune_jobs_and_memory(trim_heap: bool = True) -> None:
    """Dọn bớt phiên cũ khỏi RAM & ổ đĩa tạm + thu hồi heap C để tuyệt đối không tràn 512MB RAM trên Render Free."""
    now = time.time()
    cutoff = now - config.JOB_TTL_HOURS * 3600

    # 1. Xả mô hình Whisper nếu nhàn rỗi (thu hồi ~240MB RAM)
    translator.unload_whisper_if_idle(30.0 if config._IS_RENDER else 300.0)

    # 2. Giữ giới hạn số phiên không hoạt động trong RAM (vẫn khôi phục từ đĩa nếu người dùng mở lại)
    inactive = [j for j in JOBS.values() if not j.active]
    inactive.sort(key=lambda j: (getattr(j, "last_access", j.created), j.created), reverse=True)
    for j in inactive[config.MAX_CACHED_JOBS_IN_RAM:]:
        JOBS.pop(j.id, None)

    # 3. Xoá thư mục phiên quá hạn (hoặc dư quá nhiều trên Render Free) để giảm page-cache ổ đĩa tạm
    try:
        job_dirs = [
            d for d in config.DATA_DIR.iterdir()
            if d.is_dir() and re.fullmatch(r"[a-f0-9]{10}", d.name)
        ]
        job_dirs.sort(key=lambda d: d.stat().st_mtime, reverse=True)
        max_disk_dirs = 8 if config._IS_RENDER else 64
        for idx, d in enumerate(job_dirs):
            j_obj = JOBS.get(d.name)
            if j_obj is not None and j_obj.active:
                continue
            expired = d.stat().st_mtime < cutoff
            overflow = idx >= max_disk_dirs and (j_obj is None or (now - getattr(j_obj, "last_access", j_obj.created)) > 1800)
            if expired or overflow:
                JOBS.pop(d.name, None)
                shutil.rmtree(d, ignore_errors=True)
    except Exception:
        pass

    if trim_heap:
        media.trim_memory(collect_gc=True)


async def _keepalive_loop():
    """Giữ máy chủ Render không bị ngủ giữa chừng khi đang dịch/xem & định kỳ dọn bộ nhớ RAM mỗi 60 giây."""
    ext_url = (
        os.getenv("RENDER_EXTERNAL_URL")
        or config.PUBLIC_BACKEND_URL
        or ("https://dichphim-live.onrender.com" if os.getenv("RENDER") else "")
    ).strip().rstrip("/")
    ping_url = f"{ext_url}/api/ping" if ext_url else ""
    last_ping = 0.0
    while True:
        await asyncio.sleep(60)
        try:
            _prune_jobs_and_memory(trim_heap=True)
            now = time.time()
            if ping_url and (now - last_ping) >= 180:
                recent_activity = (now - _LAST_ACTIVITY_AT) < min(1800, config.KEEPALIVE_IDLE_SECONDS)
                keep_alive = recent_activity or any(
                    j.status in ("resolving", "processing")
                    or (j.status in ("paused", "done", "stopped") and (now - getattr(j, "last_access", j.created)) < config.KEEPALIVE_IDLE_SECONDS)
                    for j in JOBS.values()
                )
                if keep_alive:
                    last_ping = now
                    async with httpx.AsyncClient(timeout=10.0) as client:
                        await client.get(ping_url)
        except asyncio.CancelledError:
            raise
        except Exception:
            pass


@asynccontextmanager
async def lifespan(_: FastAPI):
    loop = asyncio.get_running_loop()
    # Giới hạn chặt số luồng ThreadPoolExecutor (trên Render tránh tạo 32 luồng sinh 32 glibc malloc arenas gây phình RAM!)
    executor = ThreadPoolExecutor(max_workers=2 if config._IS_RENDER else 6, thread_name_prefix="dp-worker")
    loop.set_default_executor(executor)

    cutoff = time.time() - config.JOB_TTL_HOURS * 3600
    restored_candidates: list[Path] = []
    for d in config.DATA_DIR.iterdir():
        if d.is_dir() and re.fullmatch(r"[a-f0-9]{10}", d.name):
            if d.stat().st_mtime < cutoff:
                shutil.rmtree(d, ignore_errors=True)
            else:
                restored_candidates.append(d)
    restored_candidates.sort(key=lambda d: d.stat().st_mtime, reverse=True)
    for d in restored_candidates[: config.MAX_CACHED_JOBS_IN_RAM]:
        restored = Job.load_from_disk(d.name)
        if restored:
            JOBS[restored.id] = restored

    loop.run_in_executor(None, separation.warmup)
    if os.getenv("WARMUP_WHISPER", "0" if config._IS_RENDER else "1") == "1" and translator.whisper_available():
        loop.run_in_executor(None, translator._get_whisper)
    media.trim_memory(collect_gc=True)
    rss_boot, hwm_boot = media.get_memory_mb()
    log.info("Khởi động hoàn tất: RSS=%.1fMB HWM=%.1fMB (Render=%s, max_jobs=%d, concurrency=%d)",
             rss_boot, hwm_boot, config._IS_RENDER, config.MAX_ACTIVE_JOBS, config.CONCURRENCY)
    keepalive_task = asyncio.create_task(_keepalive_loop())
    yield
    keepalive_task.cancel()
    try:
        await keepalive_task
    except asyncio.CancelledError:
        pass
    for j in list(JOBS.values()):
        if j.active:
            await j.stop()
    executor.shutdown(wait=False)


app = FastAPI(title="Dịch Phim Live · dquan169-dichphim", lifespan=lifespan)
app.add_middleware(
    CORSMiddleware,
    allow_origins=config.ALLOWED_ORIGINS,
    allow_credentials=False,
    allow_methods=["GET", "POST", "DELETE", "HEAD", "OPTIONS"],
    allow_headers=["Authorization", "Content-Type", "X-Client-Id", "X-Admin-Token", "Range"],
    expose_headers=["Content-Disposition", "Content-Length", "Content-Range", "Accept-Ranges"],
)
app.add_middleware(GZipMiddleware, minimum_size=500)


@app.middleware("http")
async def _security_headers(request: Request, call_next):
    response = await call_next(request)
    response.headers.setdefault("X-Content-Type-Options", "nosniff")
    response.headers.setdefault("Referrer-Policy", "strict-origin-when-cross-origin")
    response.headers.setdefault(
        "Content-Security-Policy",
        "frame-ancestors 'self' https://huggingface.co https://*.hf.space",
    )
    return response


class CreateJob(BaseModel):
    url: str = Field(min_length=4, max_length=2000)
    referer: str | None = Field(default=None, max_length=2000)
    target_lang: str = "vi"
    voice: str = "auto"
    female_voice: str = "hoaimy"
    male_voice: str = "namminh"
    ai_voice: str = "ai_review"
    dub_style: str = "natural"
    dub_speed: float = 1.0
    trans_style: str = "cinema"
    audio_mode: str = "separate"
    chunk_seconds: int = 10
    engine: str = "auto"
    start_at: float = 0.0
    start_time: float | None = None
    force_new: bool = False


class ScanWebRequest(BaseModel):
    url: str = Field(min_length=4, max_length=2000)
    referer: str | None = Field(default=None, max_length=2000)


class UpdateJobVoice(BaseModel):
    voice: str | None = None
    female_voice: str | None = None
    male_voice: str | None = None
    ai_voice: str | None = None
    dub_style: str | None = None
    dub_speed: float | None = None
    trans_style: str | None = None
    current_time: float = 0.0


class AdminLogin(BaseModel):
    password: str = Field(min_length=1, max_length=256)


class UpdateSettings(BaseModel):
    gemini_api_key: str | None = None
    gemini_api_keys: str | None = None
    gemini_keys_mode: str | None = None
    remove_gemini_key_fp: str | None = None
    gemini_model: str | None = None
    groq_api_key: str | None = None
    groq_api_keys: str | None = None
    groq_keys_mode: str | None = None
    remove_groq_key_fp: str | None = None
    groq_whisper_model: str | None = None
    groq_llm_model: str | None = None
    cookies_text: str | None = None
    google_client_id: str | None = None
    google_client_secret: str | None = None
    facebook_app_id: str | None = None
    facebook_app_secret: str | None = None
    byteplus_api_key: str | None = None
    byteplus_app_id: str | None = None
    byteplus_access_key: str | None = None
    byteplus_tts_url: str | None = None
    byteplus_resource_id: str | None = None
    new_admin_password: str | None = None


class AuthRegister(BaseModel):
    username: str = Field(min_length=3, max_length=32)
    password: str = Field(min_length=4, max_length=128)
    display_name: str = ""


class AuthLogin(BaseModel):
    username: str = Field(min_length=1, max_length=64)
    password: str = Field(min_length=1, max_length=128)


class HistoryUpsert(BaseModel):
    id: str = ""
    job_id: str = ""
    url: str = Field(min_length=4, max_length=2000)
    title: str = "Video"
    title_tr: str | None = None
    thumbnail: str | None = None
    extractor: str = "Web"
    language: str | None = None
    target_lang: str = "vi"
    duration: float | None = None
    published_duration: float = 0.0
    last_time: float = 0.0
    cue_count: int = 0
    updated_at: float | None = None


def _current_user(authorization: str | None) -> dict | None:
    if not authorization:
        return None
    tok = authorization.strip()
    if tok.lower().startswith("bearer "):
        tok = tok[7:].strip()
    return auth_store.verify_token(tok)


def _require_admin(x_admin_token: str | None) -> dict:
    admin = auth_store.verify_admin_token(x_admin_token)
    if not admin:
        raise HTTPException(403, "Chỉ chủ sở hữu trang web (Nguyễn Đình Quân) mới có quyền chỉnh sửa cấu hình & API.")
    return admin


def _client_ip(request: Request) -> str:
    """Lấy IP thực của người dùng sau Cloudflare / Render reverse proxy để tách lịch sử theo từng IP."""
    for h in ("cf-connecting-ip", "x-forwarded-for", "x-real-ip"):
        v = request.headers.get(h)
        if v and v.strip():
            return auth_store.normalize_ip(v)
    host = request.client.host if request.client else "0.0.0.0"
    return auth_store.normalize_ip(host)


def _backend_base_url(request: Request) -> str:
    if config.PUBLIC_BACKEND_URL:
        return config.PUBLIC_BACKEND_URL
    proto = (request.headers.get("x-forwarded-proto") or request.url.scheme or "https").split(",")[0].strip()
    host = (request.headers.get("x-forwarded-host") or request.headers.get("host") or request.url.netloc).split(",")[0].strip()
    return f"{proto}://{host}".rstrip("/")


def _oauth_redirect_with_hash(return_to: str, params: dict[str, str]) -> RedirectResponse:
    base = return_to.split("#", 1)[0]
    frag = urlencode(params)
    return RedirectResponse(url=f"{base}#{frag}", status_code=302)


@app.get("/dquan169-dichphim")
@app.get("/login")
async def login_portal_redirect():
    return RedirectResponse(url="/#login", status_code=302)


@app.get("/admin")
async def admin_portal_redirect():
    return RedirectResponse(url="/#admin", status_code=302)


@app.head("/api/health")
async def health_head():
    return Response(status_code=200)


@app.get("/api/ping")
async def ping():
    active = sum(1 for j in JOBS.values() if j.status in ("resolving", "processing"))
    rss_mb, hwm_mb = media.get_memory_mb()
    return {"ok": True, "active_jobs": active, "jobs_in_ram": len(JOBS), "rss_mb": rss_mb, "hwm_mb": hwm_mb}


@app.get("/api/health")
async def health():
    pub = config.public_settings()
    pool = translator.get_ai_pool_status()
    return {
        "gemini": pub["has_gemini_key"],
        "gemini_model": config.get_gemini_model(),
        "gemini_key_count": pub["gemini_key_count"],
        "gemini_ready_keys": pool["gemini_ready_keys"],
        "gemini_in_cooldown": pool["gemini_in_cooldown"],
        "groq": pub["has_groq_key"],
        "groq_key_count": pub["groq_key_count"],
        "groq_ready_keys": pool["groq_ready_keys"],
        "groq_in_cooldown": pool["groq_in_cooldown"],
        "active_ai_engine": pool["active_engine_hint"],
        "ai_diag": {
            "last_engine": pool.get("last_engine"),
            "last_model": pool.get("last_model"),
            "gemini_ok": pool.get("gemini_ok", 0),
            "groq_ok": pool.get("groq_ok", 0),
            "whisper_ok": pool.get("whisper_ok", 0),
            "empty_rescues": pool.get("empty_rescues", 0),
            "whisper_loaded": pool.get("whisper_loaded", False),
            "gemini_surfaces": pool.get("gemini_surfaces") or {},
            "gemini_dead_models": pool.get("gemini_dead_models") or [],
            "gemini_cooling_models": pool.get("gemini_cooling_models") or [],
            "gemini_model_errors": pool.get("gemini_model_errors") or {},
            "groq_dead_models": pool.get("groq_dead_models") or [],
            "groq_model_errors": pool.get("groq_model_errors") or {},
            "last_failover_reason": pool.get("last_failover_reason"),
            "sample_gemini_error": pool.get("sample_gemini_error"),
            "sample_groq_error": pool.get("sample_groq_error"),
        },
        "byteplus_tts": pub["has_byteplus_tts"],
        "whisper": translator.whisper_available(),
        "demucs": separation.available(),
        "vocal_separation": True,
        "separation_engine": separation.engine_name(),
        "cookies": pub["has_cookies"],
        "max_jobs": config.MAX_ACTIVE_JOBS,
        "max_upload_mb": config.MAX_UPLOAD_MB,
        "site_slug": config.SITE_SLUG,
        "admin_locked": True,
        "auth_providers": pub["auth_providers"],
        "settings": pub,
        "voices": tts.public_voice_catalog(),
        "trans_styles": translator.public_trans_styles(),
    }


@app.get("/api/voice-preview")
async def voice_preview(preset: str = "hoaimy", style: str = "natural", speed: float = 1.0):
    try:
        mp3 = await tts.preview_mp3(preset, style, dub_speed=speed)
    except Exception as e:
        raise HTTPException(502, f"Không tạo được mẫu giọng thử: {e}") from e
    if not mp3:
        raise HTTPException(502, "Không tạo được âm thanh nghe thử.")
    return Response(
        content=mp3,
        media_type="audio/mpeg",
        headers={"Cache-Control": "public, max-age=86400"},
    )


def _admin_settings_payload(request: Request) -> dict:
    data = config.admin_settings(_backend_base_url(request))
    data["ai_pool"] = translator.get_ai_pool_status()
    return data


# ---------- Khu vực Quản trị CHỈ DÀNH RIÊNG CHO CHỦ SỞ HỮU (khóa mọi truy cập sửa API từ khách) ----------
@app.get("/api/settings")
async def get_settings():
    return config.public_settings()


@app.post("/api/admin/login")
async def admin_login(body: AdminLogin, request: Request):
    ip = _client_ip(request)
    now = time.time()
    recent = [t for t in _ADMIN_FAILS[ip] if now - t < 300]
    _ADMIN_FAILS[ip] = recent
    if len(recent) >= 8:
        raise HTTPException(429, "Thử sai quá nhiều lần. Vui lòng đợi 5 phút rồi thử lại.")

    if not config.verify_admin_secret(body.password):
        _ADMIN_FAILS[ip].append(now)
        raise HTTPException(403, "Sai mật khẩu quản trị chủ web.")

    _ADMIN_FAILS.pop(ip, None)
    tok = auth_store.issue_admin_token()
    return {
        **tok,
        "settings": _admin_settings_payload(request),
    }


@app.get("/api/admin/settings")
async def get_admin_settings(
    request: Request,
    x_admin_token: str | None = Header(default=None),
):
    _require_admin(x_admin_token)
    return _admin_settings_payload(request)


_BYTEPLUS_ALLOWED_SUFFIXES = (".bytepluses.com", ".bytedance.com", ".volces.com", ".volcengine.com")


def _validate_byteplus_url(raw: str | None) -> str | None:
    if raw is None:
        return None
    val = raw.strip()
    if not val:
        return ""
    parsed = urlparse(val)
    host = (parsed.hostname or "").lower()
    if parsed.scheme != "https" or not any(host == s.lstrip(".") or host.endswith(s) for s in _BYTEPLUS_ALLOWED_SUFFIXES):
        raise ValueError("Endpoint BytePlus/Volcengine TTS phải dùng HTTPS thuộc tên miền chính thức (*.bytepluses.com, *.bytedance.com, *.volces.com, *.volcengine.com).")
    return val


@app.post("/api/admin/settings")
@app.post("/api/settings")
async def update_admin_settings(
    body: UpdateSettings,
    request: Request,
    x_admin_token: str | None = Header(default=None),
):
    _require_admin(x_admin_token)
    try:
        bp_url = _validate_byteplus_url(body.byteplus_tts_url)
        config.save_runtime(
            gemini_api_key=body.gemini_api_key,
            gemini_api_keys=body.gemini_api_keys,
            gemini_keys_mode=body.gemini_keys_mode,
            remove_gemini_key_fp=body.remove_gemini_key_fp,
            gemini_model=body.gemini_model,
            groq_api_key=body.groq_api_key,
            groq_api_keys=body.groq_api_keys,
            groq_keys_mode=body.groq_keys_mode,
            remove_groq_key_fp=body.remove_groq_key_fp,
            groq_whisper_model=body.groq_whisper_model,
            groq_llm_model=body.groq_llm_model,
            cookies_text=body.cookies_text,
            google_client_id=body.google_client_id,
            google_client_secret=body.google_client_secret,
            facebook_app_id=body.facebook_app_id,
            facebook_app_secret=body.facebook_app_secret,
            byteplus_api_key=body.byteplus_api_key,
            byteplus_app_id=body.byteplus_app_id,
            byteplus_access_key=body.byteplus_access_key,
            byteplus_tts_url=bp_url,
            byteplus_resource_id=body.byteplus_resource_id,
            new_admin_password=body.new_admin_password,
        )
    except ValueError as e:
        raise HTTPException(400, str(e)) from e
    translator.reset_cooldown()
    tts.reset_byteplus_state()
    return _admin_settings_payload(request)


@app.post("/api/admin/ai/test")
async def admin_test_ai_keys(
    request: Request,
    x_admin_token: str | None = Header(default=None),
):
    _require_admin(x_admin_token)
    report = await translator.verify_ai_keys()
    return {
        **report,
        "settings": _admin_settings_payload(request),
    }


@app.post("/api/admin/ai/reset-cooldown")
async def admin_reset_ai_cooldown(
    request: Request,
    x_admin_token: str | None = Header(default=None),
):
    _require_admin(x_admin_token)
    translator.reset_cooldown()
    return _admin_settings_payload(request)


# ---------- Tài khoản (Google, Facebook, đăng ký/đăng nhập thường hoặc Khách) ----------
@app.get("/api/auth/providers")
async def auth_providers():
    return config.oauth_public_status()


@app.post("/api/auth/register")
async def auth_register(body: AuthRegister):
    try:
        return auth_store.register(body.username, body.password, body.display_name)
    except ValueError as e:
        raise HTTPException(400, str(e)) from e


@app.post("/api/auth/login")
async def auth_login(body: AuthLogin):
    try:
        return auth_store.login(body.username, body.password)
    except ValueError as e:
        raise HTTPException(401, str(e)) from e


@app.get("/api/auth/me")
async def auth_me(authorization: str | None = Header(default=None)):
    user = _current_user(authorization)
    return {"authenticated": bool(user), "user": user}


@app.get("/api/auth/oauth/google/start")
async def oauth_google_start(request: Request, return_to: str = ""):
    cid, csec = config.get_google_oauth()
    safe_ret = return_to if auth_store.is_allowed_return_url(return_to) else config.PUBLIC_SITE_URL
    if not cid or not csec:
        return _oauth_redirect_with_hash(safe_ret, {
            "oauth_error": "Đăng nhập Google chưa được kích hoạt (chủ web cần gắn GOOGLE_CLIENT_ID & GOOGLE_CLIENT_SECRET).",
        })
    state = auth_store.create_oauth_state("google", safe_ret)
    redirect_uri = f"{_backend_base_url(request)}/api/auth/oauth/google/callback"
    qs = urlencode({
        "client_id": cid,
        "redirect_uri": redirect_uri,
        "response_type": "code",
        "scope": "openid email profile",
        "state": state,
        "prompt": "select_account",
    })
    return RedirectResponse(url=f"https://accounts.google.com/o/oauth2/v2/auth?{qs}", status_code=302)


@app.get("/api/auth/oauth/google/callback")
async def oauth_google_callback(
    request: Request,
    code: str = "",
    state: str = "",
    error: str = "",
):
    return_to = auth_store.verify_oauth_state(state, "google") or config.PUBLIC_SITE_URL
    if error:
        return _oauth_redirect_with_hash(return_to, {"oauth_error": "Bạn đã huỷ đăng nhập Google."})
    if not code or not auth_store.verify_oauth_state(state, "google"):
        return _oauth_redirect_with_hash(return_to, {"oauth_error": "Phiên đăng nhập Google không hợp lệ hoặc đã hết hạn."})

    cid, csec = config.get_google_oauth()
    if not cid or not csec:
        return _oauth_redirect_with_hash(return_to, {"oauth_error": "Máy chủ chưa cấu hình Google OAuth."})

    redirect_uri = f"{_backend_base_url(request)}/api/auth/oauth/google/callback"
    try:
        async with httpx.AsyncClient(timeout=15.0) as hc:
            tok_res = await hc.post(
                "https://oauth2.googleapis.com/token",
                data={
                    "code": code,
                    "client_id": cid,
                    "client_secret": csec,
                    "redirect_uri": redirect_uri,
                    "grant_type": "authorization_code",
                },
            )
            tok_data = tok_res.json()
            access_token = tok_data.get("access_token")
            if tok_res.status_code != 200 or not access_token:
                raise RuntimeError(tok_data.get("error_description") or tok_data.get("error") or "token_failed")

            u_res = await hc.get(
                "https://www.googleapis.com/oauth2/v3/userinfo",
                headers={"Authorization": f"Bearer {access_token}"},
            )
            u_info = u_res.json()
            if u_res.status_code != 200 or not u_info.get("sub"):
                raise RuntimeError("userinfo_failed")

        res = auth_store.upsert_oauth_user(
            "google",
            str(u_info["sub"]),
            display_name=str(u_info.get("name") or ""),
            email=str(u_info.get("email") or ""),
            avatar=str(u_info.get("picture") or ""),
        )
        return _oauth_redirect_with_hash(return_to, {"oauth_token": res["token"], "oauth_provider": "google"})
    except Exception as e:
        log.warning("Google OAuth callback failed: %s", e)
        return _oauth_redirect_with_hash(return_to, {"oauth_error": "Không xác thực được với Google. Vui lòng thử lại."})


_OAUTH_SECRET_JSON_RE = re.compile(
    r'("(?:access_token|client_secret|appsecret_proof)"\s*:\s*")([^"]*)(")',
    re.IGNORECASE,
)
_OAUTH_SECRET_QS_RE = re.compile(
    r'((?:access_token|client_secret|appsecret_proof)=)([^&\s"\']+)',
    re.IGNORECASE,
)


def _redact_oauth_log(text: str | None, *secrets: str) -> str:
    """Ẩn sạch access_token, client_secret và appsecret_proof trước khi ghi Render Logs."""
    out = str(text or "")
    for sec in secrets:
        s = str(sec or "").strip()
        if s and len(s) >= 4:
            out = out.replace(s, "[REDACTED]")
    out = _OAUTH_SECRET_JSON_RE.sub(r"\1[REDACTED]\3", out)
    out = _OAUTH_SECRET_QS_RE.sub(r"\1[REDACTED]", out)
    return out[:800]


@app.get("/api/auth/oauth/facebook/start")
async def oauth_facebook_start(request: Request, return_to: str = ""):
    fid, fsec = config.get_facebook_oauth()
    fid = (fid or "").strip()
    fsec = (fsec or "").strip()
    safe_ret = return_to if auth_store.is_allowed_return_url(return_to) else config.PUBLIC_SITE_URL
    if not fid or not fsec:
        return _oauth_redirect_with_hash(safe_ret, {
            "oauth_error": "Đăng nhập Facebook chưa được kích hoạt (chủ web cần gắn FACEBOOK_APP_ID & FACEBOOK_APP_SECRET).",
        })
    state = auth_store.create_oauth_state("facebook", safe_ret)
    redirect_uri = f"{_backend_base_url(request)}/api/auth/oauth/facebook/callback"
    qs = urlencode({
        "client_id": fid,
        "redirect_uri": redirect_uri,
        "response_type": "code",
        "scope": "public_profile,email",
        "state": state,
    })
    return RedirectResponse(url=f"https://www.facebook.com/v22.0/dialog/oauth?{qs}", status_code=302)


@app.get("/api/auth/oauth/facebook/callback")
async def oauth_facebook_callback(
    request: Request,
    code: str = "",
    state: str = "",
    error: str = "",
):
    return_to = auth_store.verify_oauth_state(state, "facebook") or config.PUBLIC_SITE_URL
    if error:
        log.warning("Facebook OAuth user/dialog error: error=%s", error)
        return _oauth_redirect_with_hash(return_to, {"oauth_error": "Bạn đã huỷ đăng nhập Facebook."})
    if not code or not auth_store.verify_oauth_state(state, "facebook"):
        log.warning("Facebook OAuth invalid/expired state or missing code")
        return _oauth_redirect_with_hash(return_to, {"oauth_error": "Phiên đăng nhập Facebook không hợp lệ hoặc đã hết hạn."})

    fid, fsec = config.get_facebook_oauth()
    fid = (fid or "").strip()
    fsec = (fsec or "").strip()
    if not fid or not fsec:
        return _oauth_redirect_with_hash(return_to, {"oauth_error": "Máy chủ chưa cấu hình Facebook OAuth."})

    redirect_uri = f"{_backend_base_url(request)}/api/auth/oauth/facebook/callback"
    access_token = ""
    appsecret_proof = ""
    try:
        async with httpx.AsyncClient(timeout=15.0) as hc:
            # Bước 1: Đổi code -> access_token bằng POST form body (không lộ client_secret trên URL), tự thử lại 1 lần sau 1s nếu 5xx
            tok_res: httpx.Response | None = None
            for attempt in range(2):
                try:
                    tok_res = await hc.post(
                        "https://graph.facebook.com/v22.0/oauth/access_token",
                        data={
                            "client_id": fid,
                            "client_secret": fsec,
                            "redirect_uri": redirect_uri,
                            "code": code.strip(),
                        },
                    )
                except Exception as exc:
                    log.exception(
                        "Facebook OAuth step 1 (token) exception attempt=%d/2 redirect_uri=%s err=%s",
                        attempt + 1,
                        redirect_uri,
                        _redact_oauth_log(str(exc), fsec),
                    )
                    if attempt == 0:
                        await asyncio.sleep(1.0)
                        continue
                    raise

                if tok_res.status_code >= 500:
                    log.warning(
                        "Facebook OAuth step 1 (token) 5xx attempt=%d/2 status=%s body=%s",
                        attempt + 1,
                        tok_res.status_code,
                        _redact_oauth_log(tok_res.text, fsec),
                    )
                    if attempt == 0:
                        await asyncio.sleep(1.0)
                        continue
                break

            assert tok_res is not None
            try:
                tok_data = tok_res.json()
            except Exception as exc:
                log.warning(
                    "Facebook OAuth step 1 (token) non-JSON status=%s body=%s err=%s",
                    tok_res.status_code,
                    _redact_oauth_log(tok_res.text, fsec),
                    exc,
                )
                raise RuntimeError(f"fb_token_invalid_json_{tok_res.status_code}") from exc

            access_token = str(tok_data.get("access_token") or "").strip()
            if tok_res.status_code != 200 or not access_token:
                log.warning(
                    "Facebook OAuth step 1 (token) failed status=%s body=%s",
                    tok_res.status_code,
                    _redact_oauth_log(tok_res.text, fsec, access_token),
                )
                raise RuntimeError(f"fb_token_failed_{tok_res.status_code}")

            log.info(
                "Facebook OAuth step 1 (token) ok status=%s body=%s",
                tok_res.status_code,
                _redact_oauth_log(tok_res.text, fsec, access_token),
            )

            # Bước 2: Gọi /v22.0/me?fields=id,name,email,picture kèm appsecret_proof (HMAC-SHA256) & Bearer token
            appsecret_proof = hmac.new(
                fsec.encode("utf-8"),
                access_token.encode("utf-8"),
                hashlib.sha256,
            ).hexdigest()
            try:
                u_res = await hc.get(
                    "https://graph.facebook.com/v22.0/me",
                    params={
                        "fields": "id,name,email,picture",
                        "appsecret_proof": appsecret_proof,
                    },
                    headers={"Authorization": f"Bearer {access_token}"},
                )
            except Exception as exc:
                log.exception(
                    "Facebook OAuth step 2 (/me) exception err=%s",
                    _redact_oauth_log(str(exc), fsec, access_token, appsecret_proof),
                )
                raise

            try:
                u_info = u_res.json()
            except Exception as exc:
                log.warning(
                    "Facebook OAuth step 2 (/me) non-JSON status=%s body=%s err=%s",
                    u_res.status_code,
                    _redact_oauth_log(u_res.text, fsec, access_token, appsecret_proof),
                    exc,
                )
                raise RuntimeError(f"fb_profile_invalid_json_{u_res.status_code}") from exc

            fb_id = str(u_info.get("id") or "").strip()
            if u_res.status_code != 200 or not fb_id:
                log.warning(
                    "Facebook OAuth step 2 (/me) failed status=%s body=%s",
                    u_res.status_code,
                    _redact_oauth_log(u_res.text, fsec, access_token, appsecret_proof),
                )
                raise RuntimeError(f"fb_profile_failed_{u_res.status_code}")

            log.info(
                "Facebook OAuth step 2 (/me) ok status=%s body=%s",
                u_res.status_code,
                _redact_oauth_log(u_res.text, fsec, access_token, appsecret_proof),
            )
            pic_raw = u_info.get("picture")
            if isinstance(pic_raw, dict):
                pic = str(((pic_raw.get("data") or {}).get("url") or "")).strip()
            elif isinstance(pic_raw, str):
                pic = pic_raw.strip()
            else:
                pic = ""
            fb_name = str(u_info.get("name") or "").strip() or f"Facebook {fb_id[-6:]}"
            fb_email = str(u_info.get("email") or "").strip()

        res = auth_store.upsert_oauth_user(
            "facebook",
            fb_id,
            display_name=fb_name,
            email=fb_email,
            avatar=pic,
        )
        return _oauth_redirect_with_hash(return_to, {"oauth_token": res["token"], "oauth_provider": "facebook"})
    except Exception as e:
        log.exception(
            "Facebook OAuth callback failed: %s",
            _redact_oauth_log(str(e), fsec, access_token, appsecret_proof),
        )
        return _oauth_redirect_with_hash(return_to, {"oauth_error": "Không xác thực được với Facebook. Vui lòng thử lại."})


# ---------- Lịch sử xem & dịch (tách riêng tuyệt đối theo từng IP và từng Tài khoản) ----------
@app.get("/api/history")
async def get_history(
    request: Request,
    authorization: str | None = Header(default=None),
):
    user = _current_user(authorization)
    ip = _client_ip(request)
    scope = auth_store.history_scope_info(user, ip)
    return {"items": auth_store.list_history(user, ip), **scope}


@app.post("/api/history")
async def save_history(
    body: HistoryUpsert,
    request: Request,
    authorization: str | None = Header(default=None),
):
    user = _current_user(authorization)
    ip = _client_ip(request)
    scope = auth_store.history_scope_info(user, ip)
    items = auth_store.upsert_history(user, ip, body.model_dump())
    return {"items": items, **scope}


@app.delete("/api/history/{item_id}")
async def remove_history_item(
    item_id: str,
    request: Request,
    authorization: str | None = Header(default=None),
):
    user = _current_user(authorization)
    ip = _client_ip(request)
    scope = auth_store.history_scope_info(user, ip)
    return {"items": auth_store.delete_history(user, ip, item_id), **scope}


@app.delete("/api/history")
async def clear_history(
    request: Request,
    authorization: str | None = Header(default=None),
):
    user = _current_user(authorization)
    ip = _client_ip(request)
    scope = auth_store.history_scope_info(user, ip)
    return {"items": auth_store.delete_history(user, ip, None), **scope}


# ---------- Phiên dịch video trực tiếp ----------
def _normalize_match_url(u: str) -> str:
    from . import resolver
    clean = resolver.normalize_url(u or "").strip().rstrip("/")
    yt_id = resolver.extract_youtube_id(clean)
    if yt_id:
        return f"yt:{yt_id}"
    return clean


def _pick_eviction_victim(active: list[Job]) -> Job:
    """Ưu tiên đóng phiên đang tạm dừng (paused) lâu không dùng trước, tránh cắt ngang phiên đang dịch."""
    return min(active, key=lambda j: (0 if j.status == "paused" else 1, j.last_access, j.created))


def _find_reusable_job(
    url: str,
    target_lang: str,
    start_at: float = 0.0,
    trans_style: str | None = None,
) -> Job | None:
    """Tìm phiên dịch đã có trên máy chủ (RAM hoặc đĩa) cho cùng link video & ngôn ngữ; luôn ưu tiên bản đầy đủ từ 00:00."""
    norm = _normalize_match_url(url)
    if not norm:
        return None
    want_start = max(0.0, float(start_at or 0.0))
    want_style = translator.normalize_trans_style(trans_style) if trans_style is not None else None

    def _matches(j: Job) -> bool:
        if j.status == "error" or j.source_type == "upload":
            return False
        if _normalize_match_url(j.url) != norm:
            return False
        if (j.opts.target_lang or "vi") != (target_lang or "vi"):
            return False
        if want_style is not None and translator.normalize_trans_style(getattr(j.opts, "trans_style", None)) != want_style:
            return False
        # Khi người dùng muốn xem từ đầu (want_start <= 2s), tuyệt đối KHÔNG trả phiên bị cắt đầu (time_offset > 1.5s)
        if want_start <= 2.0 and j.time_offset > 1.5:
            return False
        if j.time_offset > want_start + 2.0:
            return False
        if j.status == "stopped" and j.published <= 0:
            return False
        if j.published >= 2 and len(j.cues) == 0 and j.segments and all(
            s.get("status") == "failed" for s in j.segments[:j.published]
        ):
            return False
        return True

    candidates: list[Job] = [j for j in JOBS.values() if _matches(j)]

    # Nếu chưa có bản đầy đủ từ 00:00 trong RAM → quét thêm các phiên còn lưu trên đĩa (DATA_DIR/*/meta.json)
    if not any(j.time_offset <= 2.0 for j in candidates):
        try:
            cutoff = time.time() - config.JOB_TTL_HOURS * 3600
            for d in config.DATA_DIR.iterdir():
                if not d.is_dir() or d.name in JOBS or not re.fullmatch(r"[a-f0-9]{10}", d.name):
                    continue
                if d.stat().st_mtime < cutoff or not (d / "meta.json").exists():
                    continue
                restored = Job.load_from_disk(d.name)
                if restored and _matches(restored):
                    JOBS[restored.id] = restored
                    candidates.append(restored)
        except Exception:
            pass

    if not candidates:
        return None

    # Ưu tiên tuyệt đối bản đầy đủ từ 00:00 (xem lại được mọi đoạn trước đó), sau đó tới phiên đang chạy / đã dịch nhiều đoạn nhất
    def _rank(j: Job):
        full_from_start = 1 if j.time_offset <= 2.0 else 0
        active_score = 2 if j.status in ("resolving", "processing", "paused") else (1 if j.status == "done" else 0)
        return (full_from_start, active_score, j.published, j.created)
    return max(candidates, key=_rank)


@app.get("/api/jobs/match")
async def match_existing_job(
    url: str,
    target_lang: str = "vi",
    start_at: float = 0.0,
    trans_style: str | None = None,
):
    from .resolver import extract_first_url
    clean_url = extract_first_url(url)
    job = _find_reusable_job(clean_url, target_lang, start_at, trans_style=trans_style)
    if not job:
        return {"found": False, "job": None}
    job.last_access = time.time()
    return {"found": True, "job": job.to_dict()}


@app.post("/api/web/scan")
async def scan_web_videos(body: ScanWebRequest, request: Request):
    """Quét bất kỳ đường dẫn trang web nào để tìm danh sách video, luồng .m3u8/.mp4 và trình phát nhúng có thể dịch."""
    ip = _client_ip(request)
    now = time.time()
    recent = [t for t in _SCAN_HITS.get(ip, []) if now - t < 60.0]
    if len(recent) >= 20:
        raise HTTPException(429, "Bạn đang quét trang web quá nhanh. Vui lòng đợi khoảng 1 phút rồi thử lại.")
    recent.append(now)
    _SCAN_HITS[ip] = recent
    if len(_SCAN_HITS) > 256:
        for k in list(_SCAN_HITS.keys()):
            if not any(now - t < 60.0 for t in _SCAN_HITS[k]):
                _SCAN_HITS.pop(k, None)

    from . import resolver
    url = resolver.extract_first_url(body.url)
    if not re.match(r"^https?://", url, re.IGNORECASE):
        raise HTTPException(400, "Không tìm thấy đường dẫn hợp lệ (bắt đầu bằng http:// hoặc https://)")
    ref = resolver.extract_first_url(body.referer or "") if body.referer else None
    if ref and not re.match(r"^https?://", ref, re.IGNORECASE):
        ref = None
    try:
        data = await asyncio.to_thread(resolver.scan_webpage_videos, url, referer=ref)
    except resolver.ResolveError as e:
        status = 400 if e.code == "invalid_url" else (403 if e.code == "cloudflare_antibot" else 422)
        return JSONResponse(status_code=status, content={"detail": str(e), "code": e.code})
    except Exception as e:
        log.warning("scan_web_videos failed for %s: %s", url[:120], e)
        raise HTTPException(502, f"Không thể quét trang web nguồn lúc này: {str(e)[:200]}") from e
    return data


@app.get("/api/samples/daily")
async def api_daily_samples():
    """Trả về 6 video mẫu (2 Bilibili · 2 YouTube · 2 Douyin) tự động làm mới mỗi ngày lúc 00:00 giờ Việt Nam."""
    data = await daily_samples.get_daily_samples()
    return JSONResponse(
        content=data,
        headers={"Cache-Control": "public, max-age=300"},
    )


@app.get("/api/samples/thumb/{day_key}/{slot}")
async def api_daily_sample_thumb(day_key: str, slot: int):
    """Phục vụ ảnh bìa đã tải đệm của video mẫu trong ngày (chống lỗi 403 Referer Bilibili & hết hạn link ảnh Douyin)."""
    if not re.fullmatch(r"\d{4}-\d{2}-\d{2}", day_key) or not (0 <= slot < 12):
        raise HTTPException(404, "Không tìm thấy ảnh bìa.")
    hit = daily_samples.get_cached_thumb(day_key, slot)
    if hit is None:
        today = daily_samples.vietnam_day_info()["day_key"]
        if day_key == today:
            await daily_samples.get_daily_samples()
            hit = daily_samples.get_cached_thumb(day_key, slot)
    if hit is None:
        raise HTTPException(404, "Ảnh bìa đã hết hạn.")
    raw, mime = hit
    return Response(
        content=raw,
        media_type=mime,
        headers={"Cache-Control": "public, max-age=86400"},
    )


@app.post("/api/jobs")
async def create_job(
    body: CreateJob,
    request: Request,
    authorization: str | None = Header(default=None),
):
    from .resolver import extract_first_url
    url = extract_first_url(body.url)
    if not re.match(r"^https?://", url, re.IGNORECASE):
        raise HTTPException(400, "Không tìm thấy đường dẫn hợp lệ (bắt đầu bằng http:// hoặc https://)")
    referer = extract_first_url(body.referer or "") if body.referer else None
    if referer and not re.match(r"^https?://", referer, re.IGNORECASE):
        referer = None

    has_gemini = bool(config.get_gemini_keys())
    has_groq = config.has_groq_key()
    has_whisper = translator.whisper_available()
    if body.engine == "gemini" and not has_gemini:
        raise HTTPException(503, "Máy chủ chưa sẵn sàng Gemini AI. Vui lòng thử lại sau.")
    if body.engine == "groq" and not has_groq:
        raise HTTPException(503, "Máy chủ chưa cấu hình khoá Groq AI dự phòng.")
    if not has_gemini and not has_groq and not has_whisper:
        raise HTTPException(503, "Máy chủ AI đang bảo trì. Vui lòng thử lại sau.")

    raw_start = body.start_at if body.start_at > 0 else (body.start_time or 0.0)
    start_at = max(0.0, float(raw_start or 0.0))
    if not body.force_new:
        existing = _find_reusable_job(url, body.target_lang, start_at, trans_style=body.trans_style)
        if existing is not None:
            existing.last_access = time.time()
            # Nếu phiên cũ bị dừng giữa chừng nhưng vẫn còn dữ liệu đã dịch → tự nối tiếp luôn!
            if existing.status == "stopped":
                await existing.resume()
            return existing.to_dict()

    active = [j for j in JOBS.values() if j.active]
    if len(active) >= config.MAX_ACTIVE_JOBS:
        await _pick_eviction_victim(active).stop()
    _prune_jobs_and_memory(trim_heap=config._IS_RENDER)

    opts = JobOptions(
        target_lang=body.target_lang,
        voice=body.voice,
        audio_mode=body.audio_mode,
        chunk_seconds=body.chunk_seconds,
        engine=body.engine,
        female_voice=body.female_voice,
        male_voice=body.male_voice,
        ai_voice=body.ai_voice,
        dub_style=body.dub_style,
        dub_speed=body.dub_speed,
        trans_style=body.trans_style,
    )
    job = Job(url, opts, start_at=start_at, referer=referer)
    JOBS[job.id] = job
    _touch_activity()
    asyncio.create_task(job.run())

    user = _current_user(authorization)
    ip = _client_ip(request)
    auth_store.upsert_history(user, ip, {
        "id": job.id, "job_id": job.id, "url": url, "title": "Đang lấy thông tin…",
        "target_lang": opts.target_lang, "last_time": start_at,
    })
    return job.to_dict()


_ALLOWED_UPLOAD_EXTS = {
    ".mp4", ".mkv", ".webm", ".mov", ".m4v", ".avi", ".ts", ".flv", ".wmv", ".mpeg", ".mpg", ".3gp",
    ".mp3", ".m4a", ".wav", ".ogg", ".flac", ".aac", ".opus", ".wma",
}
_UPLOAD_MIME_EXTS = {
    "video/mp4": ".mp4",
    "video/webm": ".webm",
    "video/quicktime": ".mov",
    "video/x-matroska": ".mkv",
    "video/x-msvideo": ".avi",
    "video/mp2t": ".ts",
    "video/mpeg": ".mpeg",
    "video/3gpp": ".3gp",
    "audio/mpeg": ".mp3",
    "audio/mp4": ".m4a",
    "audio/x-m4a": ".m4a",
    "audio/wav": ".wav",
    "audio/x-wav": ".wav",
    "audio/ogg": ".ogg",
    "audio/flac": ".flac",
    "audio/aac": ".aac",
    "audio/opus": ".opus",
    "audio/webm": ".webm",
}


def _resolve_upload_ext(filename: str | None, content_type: str | None) -> str | None:
    ext = Path(filename or "").suffix.lower()
    if ext in _ALLOWED_UPLOAD_EXTS:
        return ext
    ctype = (content_type or "").split(";", 1)[0].strip().lower()
    return _UPLOAD_MIME_EXTS.get(ctype)


def _clean_upload_title(filename: str | None) -> str:
    raw = Path(filename or "").stem
    cleaned = re.sub(r"[\x00-\x1f\x7f]+", " ", raw)
    cleaned = re.sub(r"\s+", " ", cleaned).strip(" ._-")
    return cleaned[:140] if cleaned else "Video tải lên"


@app.post("/api/jobs/upload")
async def create_upload_job(
    request: Request,
    file: UploadFile = File(...),
    target_lang: str = Form("vi"),
    voice: str = Form("auto"),
    female_voice: str = Form("hoaimy"),
    male_voice: str = Form("namminh"),
    ai_voice: str = Form("ai_review"),
    dub_style: str = Form("natural"),
    dub_speed: float = Form(1.0),
    trans_style: str = Form("cinema"),
    audio_mode: str = Form("separate"),
    chunk_seconds: int = Form(10),
    engine: str = Form("auto"),
    authorization: str | None = Header(default=None),
):
    has_gemini = bool(config.get_gemini_keys())
    has_groq = config.has_groq_key()
    has_whisper = translator.whisper_available()
    if engine == "gemini" and not has_gemini:
        raise HTTPException(503, "Máy chủ chưa sẵn sàng Gemini AI. Vui lòng thử lại sau.")
    if engine == "groq" and not has_groq:
        raise HTTPException(503, "Máy chủ chưa cấu hình khoá Groq AI dự phòng.")
    if not has_gemini and not has_groq and not has_whisper:
        raise HTTPException(503, "Máy chủ AI đang bảo trì. Vui lòng thử lại sau.")

    ext = _resolve_upload_ext(file.filename, file.content_type)
    if not ext:
        raise HTTPException(
            400,
            "Định dạng tệp chưa được hỗ trợ. Hãy chọn tệp video/âm thanh như MP4, MKV, WebM, MOV, AVI, MP3, M4A, WAV, OGG hoặc FLAC.",
        )

    max_mb = max(1, config.MAX_UPLOAD_MB)
    max_bytes = max_mb * 1024 * 1024
    try:
        cl = int(request.headers.get("content-length") or "0")
    except ValueError:
        cl = 0
    if cl > max_bytes + 8 * 1024 * 1024:
        raise HTTPException(413, f"Tệp quá lớn. Giới hạn tối đa hiện tại là {max_mb} MB.")

    job_id = uuid.uuid4().hex[:10]
    job_dir = config.DATA_DIR / job_id
    raw_dir = job_dir / "raw"
    raw_dir.mkdir(parents=True, exist_ok=True)
    dest = raw_dir / f"source{ext}"

    total_bytes = 0
    try:
        with dest.open("wb") as out_f:
            while True:
                chunk = await file.read(256 * 1024)
                if not chunk:
                    break
                total_bytes += len(chunk)
                if total_bytes > max_bytes:
                    raise HTTPException(413, f"Tệp vượt quá giới hạn {max_mb} MB.")
                out_f.write(chunk)
    except HTTPException:
        shutil.rmtree(job_dir, ignore_errors=True)
        raise
    except Exception as e:
        shutil.rmtree(job_dir, ignore_errors=True)
        raise HTTPException(500, f"Không lưu được tệp tải lên: {e}") from e
    finally:
        await file.close()

    if total_bytes == 0:
        shutil.rmtree(job_dir, ignore_errors=True)
        raise HTTPException(400, "Tệp tải lên bị trống.")

    try:
        probed = await media.probe_media(dest, timeout=15.0)
    except RuntimeError as e:
        shutil.rmtree(job_dir, ignore_errors=True)
        raise HTTPException(400, f"Không đọc được tệp media tải lên ({e})") from e

    if not probed.get("has_video") and not probed.get("has_audio"):
        shutil.rmtree(job_dir, ignore_errors=True)
        raise HTTPException(400, "Tệp tải lên không có luồng hình ảnh hoặc âm thanh hợp lệ.")

    active = [j for j in JOBS.values() if j.active]
    if len(active) >= config.MAX_ACTIVE_JOBS:
        await _pick_eviction_victim(active).stop()
    _prune_jobs_and_memory(trim_heap=config._IS_RENDER)

    opts = JobOptions(
        target_lang=target_lang,
        voice=voice,
        audio_mode=audio_mode,
        chunk_seconds=chunk_seconds,
        engine=engine,
        female_voice=female_voice,
        male_voice=male_voice,
        ai_voice=ai_voice,
        dub_style=dub_style,
        dub_speed=dub_speed,
        trans_style=trans_style,
    )
    title = _clean_upload_title(file.filename)
    safe_slug = re.sub(r"[^A-Za-z0-9_-]+", "_", title).strip("_")[:48] or "media"
    pseudo_url = f"upload://{job_id}/{safe_slug}{ext}"

    job = Job(
        pseudo_url,
        opts,
        job_id=job_id,
        local_file=dest,
        local_title=title,
        local_probe=probed,
        source_type="upload",
    )
    JOBS[job.id] = job
    asyncio.create_task(job.run())

    user = _current_user(authorization)
    ip = _client_ip(request)
    auth_store.upsert_history(user, ip, {
        "id": job.id,
        "job_id": job.id,
        "url": pseudo_url,
        "title": title,
        "extractor": "Tệp tải lên",
        "duration": probed.get("duration"),
        "target_lang": opts.target_lang,
    })
    return job.to_dict()


def _job(job_id: str) -> Job:
    job = JOBS.get(job_id)
    if not job and re.fullmatch(r"[a-f0-9]{10}", job_id):
        job = Job.load_from_disk(job_id)
        if job:
            JOBS[job.id] = job
    if not job:
        raise HTTPException(404, "Không tìm thấy phiên dịch")
    job.last_access = _touch_activity()
    try:
        os.utime(config.DATA_DIR / job.id, None)
    except OSError:
        pass
    return job


@app.get("/api/jobs/{job_id}")
async def get_job(job_id: str, since: int = 0):
    job = _job(job_id)
    if (job.info or {}).get("title") and not job.info.get("title_tr") and not getattr(job, "_title_tr_started", False):
        asyncio.create_task(job._translate_video_title())
    return job.to_dict(since)


@app.post("/api/jobs/{job_id}/voice")
async def update_job_voice(job_id: str, body: UpdateJobVoice):
    job = _job(job_id)
    return await job.update_voice(
        voice=body.voice,
        female_voice=body.female_voice,
        male_voice=body.male_voice,
        ai_voice=body.ai_voice,
        dub_style=body.dub_style,
        dub_speed=body.dub_speed,
        trans_style=body.trans_style,
        current_time=body.current_time,
    )


@app.post("/api/jobs/{job_id}/pause")
async def pause_job(job_id: str):
    job = _job(job_id)
    await job.pause()
    return job.to_dict(since=len(job.cues))


@app.post("/api/jobs/{job_id}/resume")
async def resume_job(job_id: str, since: int | None = None):
    job = _job(job_id)
    resumed = await job.resume()
    cue_since = len(job.cues) if since is None else max(0, since)
    return {"ok": True, "resumed": resumed, "job": job.to_dict(since=cue_since)}


@app.post("/api/jobs/{job_id}/stop")
async def stop_job(job_id: str):
    job = _job(job_id)
    await job.stop()
    return {"ok": True}


def _ts(t: float, sep: str) -> str:
    h, rem = divmod(max(0.0, t), 3600)
    m, s = divmod(rem, 60)
    return f"{int(h):02d}:{int(m):02d}:{int(s):02d}{sep}{int(round((s % 1) * 1000)) % 1000:03d}"


@app.get("/api/jobs/{job_id}/subtitles.{fmt}")
async def subtitles(job_id: str, fmt: str, bilingual: bool = False):
    if fmt not in ("srt", "vtt"):
        raise HTTPException(404)
    job = _job(job_id)
    off = float(getattr(job, "time_offset", 0.0) or 0.0)
    cues = sorted(job.cues, key=lambda c: c["start"])
    out = ["WEBVTT", ""] if fmt == "vtt" else []
    sep = "." if fmt == "vtt" else ","
    for k, c in enumerate(cues, 1):
        if fmt == "srt":
            out.append(str(k))
        out.append(f"{_ts(off + c['start'], sep)} --> {_ts(off + c['end'], sep)}")
        out.append(c["tr"])
        if bilingual and c["text"]:
            out.append(c["text"])
        out.append("")
    name = re.sub(r"[^\w\-]+", "_", job.info.get("title") or job.id).strip("_")[:60] or job.id
    return PlainTextResponse("\n".join(out), media_type="text/plain; charset=utf-8",
                             headers={"Content-Disposition": f'attachment; filename="{name}.{fmt}"'})


@app.api_route("/media/{job_id}/{name}", methods=["GET", "HEAD"])
async def media_file(job_id: str, name: str):
    if not re.fullmatch(r"[a-f0-9]{10}", job_id) or not re.fullmatch(
        r"(index\.m3u8|seg_\d{5}\.ts|bg_\d{5}\.mp3|speech_\d{5}\.mp3|voice_\d{5}(?:_[a-f0-9]{6,16})?\.mp3)", name
    ):
        raise HTTPException(404)
    now = _touch_activity()
    j = JOBS.get(job_id)
    if j is not None:
        j.last_access = now
    path = config.DATA_DIR / job_id / "out" / name
    if not path.exists() and name.startswith("bg_") and name.endswith(".mp3"):
        # Trên Render, bg_*.mp3 được tách lười theo nhu cầu trực tiếp từ seg_*.ts (đã chứa sẵn kênh nền bg) để không tốn CPU cho 99% lượt xem!
        seg_ts = path.parent / f"seg_{name[3:-4]}.ts"
        if seg_ts.exists():
            tmp_mp3 = path.with_suffix(".mp3.tmp")
            try:
                async with media.get_cpu_sem():
                    await media.run([
                        "ffmpeg", "-v", "error", "-y", "-i", str(seg_ts),
                        "-vn", "-c:a", "libmp3lame", "-b:a", "48k", "-ac", "2", "-ar", "24000",
                        "-compression_level", "9", "-threads", "1", "-f", "mp3", str(tmp_mp3),
                    ], timeout=25)
                if tmp_mp3.exists():
                    tmp_mp3.replace(path)
            except Exception:
                tmp_mp3.unlink(missing_ok=True)
    if not path.exists():
        raise HTTPException(404)
    try:
        os.utime(path.parent.parent, None)
    except OSError:
        pass
    if name.endswith(".m3u8"):
        return FileResponse(path, media_type="application/vnd.apple.mpegurl",
                            headers={"Cache-Control": "no-store"})
    if name.endswith(".mp3"):
        cc = "public, max-age=3600" if ("_" in name[6:] or name.startswith(("bg_", "speech_"))) else "no-cache"
        return FileResponse(path, media_type="audio/mpeg", headers={"Cache-Control": cc})
    return FileResponse(path, media_type="video/mp2t", headers={"Cache-Control": "public, max-age=3600"})


class _CachedStaticFiles(StaticFiles):
    async def get_response(self, path: str, scope):
        resp = await super().get_response(path, scope)
        if resp.status_code == 200:
            p = (path or "").lstrip("/")
            if not p or p in ("index.html", "sw.js", "backend.json"):
                resp.headers["Cache-Control"] = "no-cache"
            elif p.startswith("dist/") or re.search(r"\.[0-9a-f]{8}\.min\.(?:js|css)$", p):
                resp.headers["Cache-Control"] = "public, max-age=31536000, immutable"
            elif p.startswith(("assets/", "icons/")) or p.endswith((".webp", ".png", ".ico", ".svg", ".woff2")):
                resp.headers["Cache-Control"] = "public, max-age=2592000"
            elif p.endswith((".js", ".css", ".webmanifest")):
                resp.headers["Cache-Control"] = "public, max-age=86400"
        return resp


app.mount("/", _CachedStaticFiles(directory=config.FRONTEND_DIR, html=True), name="frontend")
