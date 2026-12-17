"""API + phục vụ giao diện. Chạy: uvicorn backend.app:app --host 0.0.0.0 --port 8000"""
import asyncio
from contextlib import asynccontextmanager
import logging
import os
import re
import shutil
import time

from fastapi import FastAPI, Header, HTTPException, Response
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, PlainTextResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from . import auth_store, config, separation, translator, tts
from .pipeline import Job, JobOptions

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
JOBS: dict[str, Job] = {}


@asynccontextmanager
async def lifespan(_: FastAPI):
    cutoff = time.time() - config.JOB_TTL_HOURS * 3600
    for d in config.DATA_DIR.iterdir():
        if d.is_dir() and re.fullmatch(r"[a-f0-9]{10}", d.name):
            if d.stat().st_mtime < cutoff:
                shutil.rmtree(d, ignore_errors=True)
            else:
                restored = Job.load_from_disk(d.name)
                if restored:
                    JOBS[restored.id] = restored
    loop = asyncio.get_running_loop()
    loop.run_in_executor(None, separation.warmup)
    if os.getenv("WARMUP_WHISPER", "1") == "1" and translator.whisper_available():
        loop.run_in_executor(None, translator._get_whisper)
    yield
    for j in list(JOBS.values()):
        if j.active:
            await j.stop()


app = FastAPI(title="Dịch Phim Live", lifespan=lifespan)
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_methods=["*"],
    allow_headers=["*"],
    expose_headers=["Content-Disposition", "Content-Length", "Content-Range", "Accept-Ranges"],
)


class CreateJob(BaseModel):
    url: str = Field(min_length=4, max_length=2000)
    target_lang: str = "vi"
    voice: str = "auto"
    female_voice: str = "hoaimy"
    male_voice: str = "namminh"
    ai_voice: str = "ai_review"
    dub_style: str = "natural"
    audio_mode: str = "separate"
    chunk_seconds: int = 15
    engine: str = "auto"
    gemini_api_key: str | None = None
    gemini_model: str | None = None


class UpdateJobVoice(BaseModel):
    voice: str | None = None
    female_voice: str | None = None
    male_voice: str | None = None
    ai_voice: str | None = None
    dub_style: str | None = None
    current_time: float = 0.0


class UpdateSettings(BaseModel):
    gemini_api_key: str | None = None
    gemini_model: str | None = None
    cookies_text: str | None = None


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


@app.head("/api/health")
async def health_head():
    return Response(status_code=200)


@app.get("/api/health")
async def health():
    pub = config.public_settings()
    return {
        "gemini": pub["has_gemini_key"],
        "whisper": translator.whisper_available(),
        "model": pub["model"],
        "demucs": separation.available(),
        "cookies": pub["has_cookies"],
        "max_jobs": config.MAX_ACTIVE_JOBS,
        "settings": pub,
        "voices": tts.public_voice_catalog(),
    }


@app.get("/api/voice-preview")
async def voice_preview(preset: str = "hoaimy", style: str = "natural"):
    try:
        mp3 = await tts.preview_mp3(preset, style)
    except Exception as e:
        raise HTTPException(502, f"Không tạo được mẫu giọng thử: {e}") from e
    if not mp3:
        raise HTTPException(502, "Không tạo được âm thanh nghe thử.")
    return Response(
        content=mp3,
        media_type="audio/mpeg",
        headers={"Cache-Control": "public, max-age=86400"},
    )


@app.get("/api/settings")
async def get_settings():
    return config.public_settings()


@app.post("/api/settings")
async def update_settings(body: UpdateSettings):
    config.save_runtime(
        gemini_api_key=body.gemini_api_key,
        gemini_model=body.gemini_model,
        cookies_text=body.cookies_text,
    )
    translator.reset_cooldown()
    return config.public_settings()


# ---------- Tài khoản tuỳ chọn (hoặc dùng dạng Khách) ----------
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


# ---------- Lịch sử xem & dịch ----------
@app.get("/api/history")
async def get_history(
    authorization: str | None = Header(default=None),
    x_client_id: str | None = Header(default=None),
):
    user = _current_user(authorization)
    return {"items": auth_store.list_history(user, x_client_id)}


@app.post("/api/history")
async def save_history(
    body: HistoryUpsert,
    authorization: str | None = Header(default=None),
    x_client_id: str | None = Header(default=None),
):
    user = _current_user(authorization)
    items = auth_store.upsert_history(user, x_client_id, body.model_dump())
    return {"items": items}


@app.delete("/api/history/{item_id}")
async def remove_history_item(
    item_id: str,
    authorization: str | None = Header(default=None),
    x_client_id: str | None = Header(default=None),
):
    user = _current_user(authorization)
    return {"items": auth_store.delete_history(user, x_client_id, item_id)}


@app.delete("/api/history")
async def clear_history(
    authorization: str | None = Header(default=None),
    x_client_id: str | None = Header(default=None),
):
    user = _current_user(authorization)
    return {"items": auth_store.delete_history(user, x_client_id, None)}


# ---------- Phiên dịch video trực tiếp ----------
@app.post("/api/jobs")
async def create_job(
    body: CreateJob,
    authorization: str | None = Header(default=None),
    x_client_id: str | None = Header(default=None),
):
    from .resolver import extract_first_url
    url = extract_first_url(body.url)
    if not re.match(r"^https?://", url, re.IGNORECASE):
        raise HTTPException(400, "Không tìm thấy đường dẫn hợp lệ (bắt đầu bằng http:// hoặc https://)")

    if body.gemini_api_key and body.gemini_api_key.strip() and not config.get_gemini_key():
        config.save_runtime(gemini_api_key=body.gemini_api_key.strip(), gemini_model=body.gemini_model)
        translator.reset_cooldown()
    elif body.gemini_model and body.gemini_model.strip() and body.gemini_model.strip() != config.get_gemini_model():
        config.save_runtime(gemini_model=body.gemini_model.strip())

    has_gemini = bool(config.get_gemini_key())
    has_whisper = translator.whisper_available()
    if body.engine == "gemini" and not has_gemini:
        raise HTTPException(503, "Chưa có GEMINI_API_KEY. Hãy nhập khoá trong mục «Cấu hình & API» hoặc chọn chế độ Tự động / Miễn phí.")
    if not has_gemini and not has_whisper:
        raise HTTPException(503, "Máy chủ chưa cấu hình GEMINI_API_KEY và chưa có mô hình dự phòng.")

    active = [j for j in JOBS.values() if j.active]
    if len(active) >= config.MAX_ACTIVE_JOBS:
        await min(active, key=lambda j: j.created).stop()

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
    )
    job = Job(url, opts)
    JOBS[job.id] = job
    asyncio.create_task(job.run())

    user = _current_user(authorization)
    auth_store.upsert_history(user, x_client_id, {
        "id": job.id, "job_id": job.id, "url": url, "title": "Đang lấy thông tin…",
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
    return job


@app.get("/api/jobs/{job_id}")
async def get_job(job_id: str, since: int = 0):
    return _job(job_id).to_dict(since)


@app.post("/api/jobs/{job_id}/voice")
async def update_job_voice(job_id: str, body: UpdateJobVoice):
    job = _job(job_id)
    return await job.update_voice(
        voice=body.voice,
        female_voice=body.female_voice,
        male_voice=body.male_voice,
        ai_voice=body.ai_voice,
        dub_style=body.dub_style,
        current_time=body.current_time,
    )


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
    cues = sorted(job.cues, key=lambda c: c["start"])
    out = ["WEBVTT", ""] if fmt == "vtt" else []
    sep = "." if fmt == "vtt" else ","
    for k, c in enumerate(cues, 1):
        if fmt == "srt":
            out.append(str(k))
        out.append(f"{_ts(c['start'], sep)} --> {_ts(c['end'], sep)}")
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
        r"(index\.m3u8|seg_\d{5}\.ts|bg_\d{5}\.mp3|voice_\d{5}(?:_[a-f0-9]{6,16})?\.mp3)", name
    ):
        raise HTTPException(404)
    path = config.DATA_DIR / job_id / "out" / name
    if not path.exists():
        raise HTTPException(404)
    if name.endswith(".m3u8"):
        return FileResponse(path, media_type="application/vnd.apple.mpegurl",
                            headers={"Cache-Control": "no-store"})
    if name.endswith(".mp3"):
        # File voice theo chữ ký giọng (voice_00000_<sig>.mp3) là bất biến nên trình duyệt có thể cache mượt mà
        cc = "public, max-age=3600" if ("_" in name[6:] or name.startswith("bg_")) else "no-cache"
        return FileResponse(path, media_type="audio/mpeg", headers={"Cache-Control": cc})
    return FileResponse(path, media_type="video/mp2t", headers={"Cache-Control": "public, max-age=3600"})


app.mount("/", StaticFiles(directory=config.FRONTEND_DIR, html=True), name="frontend")
