"""Pipeline xử lý trực tiếp: luồng nguồn (có dự phòng yt-dlp pipe cho YouTube/FB/TikTok)
→ cắt đoạn → dịch AI → (Tách giọng Demucs ‖ Edge TTS) → xuất 2 kênh nền & thuyết minh
→ lưu trạng thái ra đĩa & hỗ trợ đổi giọng thuyết minh trực tiếp khi đang xem.
"""
import asyncio
import gc
import hashlib
import json
import logging
import math
import os
import shutil
import signal
import time
import uuid
from collections import deque
from dataclasses import asdict, dataclass
from pathlib import Path

import numpy as np

from . import config, media, separation, translator, tts
from .resolver import CLOUDFLARE_ANTIBOT_MESSAGE, ResolveError, invalidate_cache, is_cloudflare_antibot_error, resolve

log = logging.getLogger("dichphim.job")
SR = media.SR
VSR = media.VOICE_SR


@dataclass
class JobOptions:
    target_lang: str = "vi"
    voice: str = "auto"           # auto (nam & nữ) | female | male | ai | off (chỉ phụ đề)
    audio_mode: str = "separate"  # separate (tách giọng AI) | duck (giảm nhỏ) | mute (tắt tiếng gốc)
    chunk_seconds: int = 10
    engine: str = "auto"          # auto (ưu tiên Gemini) | gemini | free
    female_voice: str = "hoaimy"
    male_voice: str = "namminh"
    ai_voice: str = "ai_review"
    dub_style: str = "natural"    # natural | cinema | lively
    dub_speed: float = 1.0        # tốc độ giọng đọc thuyết minh (0.75x – 1.50x)
    trans_style: str = "cinema"   # cinema | historical | modern | drama | anime | review

    def normalize(self) -> "JobOptions":
        if self.target_lang not in tts.VOICES:
            self.target_lang = "vi"
        if self.voice not in ("auto", "female", "male", "ai", "off"):
            self.voice = "auto"
        if self.audio_mode not in ("separate", "duck", "mute"):
            self.audio_mode = "separate"
        if self.engine not in ("auto", "gemini", "groq", "free"):
            self.engine = "auto"
        if self.female_voice not in tts.VOICE_PRESETS or tts.VOICE_PRESETS[self.female_voice]["gender"] != "female":
            self.female_voice = "hoaimy"
        if self.male_voice not in tts.VOICE_PRESETS or tts.VOICE_PRESETS[self.male_voice]["gender"] != "male":
            self.male_voice = "namminh"
        if self.ai_voice not in tts.VOICE_PRESETS or tts.VOICE_PRESETS[self.ai_voice]["gender"] != "ai":
            self.ai_voice = "ai_review"
        if self.dub_style not in tts.DUB_STYLES:
            self.dub_style = "natural"
        self.trans_style = translator.normalize_trans_style(self.trans_style)
        try:
            self.dub_speed = round(min(1.50, max(0.75, float(self.dub_speed))), 2)
        except Exception:
            self.dub_speed = 1.0
        self.chunk_seconds = int(min(30, max(6, self.chunk_seconds)))
        return self

    def voice_sig(self) -> str:
        raw = f"{self.target_lang}|{self.voice}|{self.female_voice}|{self.male_voice}|{self.ai_voice}|{self.dub_style}|{self.dub_speed:.2f}"
        return hashlib.sha1(raw.encode("utf-8")).hexdigest()[:10]


class Job:
    def __init__(
        self,
        url: str,
        opts: JobOptions,
        job_id: str | None = None,
        restored: bool = False,
        local_file: Path | None = None,
        local_title: str | None = None,
        local_probe: dict | None = None,
        source_type: str = "url",
        start_at: float = 0.0,
        referer: str | None = None,
    ):
        self.id = job_id or uuid.uuid4().hex[:10]
        self.url = url
        self.referer: str | None = (referer or "").strip() or None
        self.opts = opts.normalize()
        self.time_offset: float = max(0.0, float(start_at or 0.0))
        self.local_file: Path | None = local_file
        self.local_title: str | None = local_title
        self.local_probe: dict | None = local_probe
        self.source_type: str = (
            "upload"
            if (local_file is not None or source_type == "upload" or (url or "").startswith("upload://"))
            else "url"
        )
        self.dir = config.DATA_DIR / self.id
        self.raw_dir, self.out_dir = self.dir / "raw", self.dir / "out"
        self.raw_dir.mkdir(parents=True, exist_ok=True)
        self.out_dir.mkdir(parents=True, exist_ok=True)
        self.status = "done" if restored else "resolving"
        self.message = (
            "Đã lưu"
            if restored
            else ("Đang đọc tệp video tải lên…" if local_file is not None else "Đang lấy link video từ trang nguồn…")
        )
        self.info: dict = {}
        self.error = self.warning = None
        self.error_code: str | None = None
        self.language = None
        if self.opts.engine == "gemini" or (
            self.opts.engine == "auto" and config.get_gemini_keys() and (not config.has_groq_key() or not translator.gemini_in_cooldown())
        ):
            self.active_engine = "gemini"
        elif self.opts.engine == "groq" or (self.opts.engine == "auto" and config.has_groq_key()):
            self.active_engine = "groq"
        else:
            self.active_engine = "whisper"
        self.active_engine_detail: str | None = None
        self.player_mode = "hls"  # "hls" | "youtube" (Gemini Native YouTube + trình phát YouTube HD chính thức)
        self.youtube_id: str | None = None
        self.cues: list[dict] = []
        self.segments: list[dict] = []
        self.ready: set[int] = set()
        self.published = 0
        self.logs: deque = deque(maxlen=80)
        self.context: deque = deque(maxlen=8)
        self.created = time.time()
        self.last_access = self.created
        self._last_snap_ts = 0.0
        self.t_first = None
        self.processed_seconds = 0.0
        self.stopped = restored
        self.paused = False
        self._pause_event = asyncio.Event()
        self._pause_event.set()
        self.proc = None
        self.pipe_proc = None
        self.proc_paused = False
        self.tasks: set[asyncio.Task] = set()
        self.redub_task: asyncio.Task | None = None
        self.continue_task: asyncio.Task | None = None
        self.voice_generation = 1
        self.sem = asyncio.Semaphore(config.CONCURRENCY)
        self.ffmpeg_err = ""
        self.use_demucs = (self.opts.voice != "off" and self.opts.audio_mode == "separate"
                           and separation.available())
        self.separation_engine = separation.engine_name()
        self._title_tr_started = False
        self._consecutive_ai_fails = 0
        if not restored:
            self.write_playlist()

    # ---------- lưu & khôi phục trạng thái bền vững trên đĩa ----------
    def save_snapshot(self, force: bool = True) -> None:
        now = time.time()
        if not force and self.published > 2 and (now - self._last_snap_ts) < 4.0:
            return
        self._last_snap_ts = now
        try:
            snap = {
                "id": self.id,
                "url": self.url,
                "referer": self.referer,
                "source_type": self.source_type,
                "time_offset": self.time_offset,
                "opts": asdict(self.opts),
                "status": self.status,
                "message": self.message,
                "error": self.error,
                "error_code": self.error_code,
                "warning": self.warning,
                "info": self.info,
                "language": self.language,
                "active_engine": self.active_engine,
                "player_mode": self.player_mode,
                "youtube_id": self.youtube_id,
                "use_demucs": self.use_demucs,
                "separation_engine": self.separation_engine,
                "published": self.published,
                "created": self.created,
                "voice_generation": self.voice_generation,
                "cues": self.cues,
                "segments": [
                    {
                        "index": s["index"],
                        "start": s["start"],
                        "duration": s["duration"],
                        "status": s["status"],
                        "file": s["file"],
                        "v_start": s.get("v_start"),
                        "discontinuity": bool(s.get("discontinuity")),
                        "has_voice": bool(s.get("has_voice")),
                        "has_bg": bool(s.get("has_bg")),
                        "has_embedded_bg": bool(s.get("has_embedded_bg")),
                        "has_speech": bool(s.get("has_speech")),
                        "voice_ver": int(s.get("voice_ver", 1)),
                        "voice_file": s.get("voice_file"),
                        "lines": s.get("lines") or [],
                    }
                    for s in self.segments
                ],
                "logs": list(self.logs)[-30:],
            }
            tmp = self.dir / "meta.json.tmp"
            tmp.write_text(json.dumps(snap, ensure_ascii=False), encoding="utf-8")
            tmp.replace(self.dir / "meta.json")
        except Exception as e:
            log.debug("[%s] save_snapshot ignored: %s", self.id, e)

    @classmethod
    def load_from_disk(cls, job_id: str) -> "Job | None":
        meta_path = config.DATA_DIR / job_id / "meta.json"
        if not meta_path.exists():
            return None
        try:
            d = json.loads(meta_path.read_text(encoding="utf-8"))
            raw_opts = d.get("opts") or {}
            opts = JobOptions(**{k: v for k, v in raw_opts.items() if k in JobOptions.__dataclass_fields__})
            job = cls(
                d.get("url") or "",
                opts,
                job_id=job_id,
                restored=True,
                source_type=d.get("source_type") or "url",
                start_at=float(d.get("time_offset") or 0.0),
                referer=d.get("referer"),
            )
            job.info = d.get("info") or {}
            job.language = d.get("language")
            job.active_engine = d.get("active_engine") or "gemini"
            job.player_mode = d.get("player_mode") or "hls"
            job.youtube_id = d.get("youtube_id") or job.info.get("youtube_id")
            job.use_demucs = bool(d.get("use_demucs", False))
            job.separation_engine = d.get("separation_engine") or ("demucs" if job.use_demucs else "stft")
            job.published = int(d.get("published") or 0)
            job.created = float(d.get("created") or time.time())
            job.last_access = time.time()
            job.voice_generation = int(d.get("voice_generation") or 1)
            job.cues = list(d.get("cues") or [])
            job.segments = list(d.get("segments") or [])
            for idx in range(min(job.published, len(job.segments))):
                job.segments[idx]["cues_published"] = True
            job.ready = {i for i in range(job.published)}
            for lg in d.get("logs") or []:
                job.logs.append(lg)
            st = d.get("status") or "stopped"
            job.status = "done" if st == "done" else ("error" if st == "error" else "stopped")
            job.message = "Hoàn tất" if job.status == "done" else ("Lỗi" if job.status == "error" else "Đã lưu trên máy chủ")
            job.error = d.get("error")
            job.error_code = d.get("error_code")
            job.warning = d.get("warning")
            if job.player_mode == "hls" and job.published > 0 and (job.out_dir / "index.m3u8").exists():
                job.write_playlist(final=True)
            return job
        except Exception as e:
            log.warning("Không khôi phục được phiên %s từ đĩa: %s", job_id, e)
            return None

    # ---------- tiện ích ----------
    def log(self, msg: str) -> None:
        self.logs.append({"t": time.time(), "msg": msg})
        log.info("[%s] %s", self.id, msg)

    @property
    def active(self) -> bool:
        return self.status in ("resolving", "processing", "paused")

    def _done_count(self) -> int:
        return sum(1 for s in self.segments if s["status"] in ("done", "failed"))

    def _sync_backpressure(self) -> None:
        """Tạm dừng ffmpeg trên VOD khi đã cắt trước đủ đoạn chờ để nhường CPU & RAM cho AI (tránh tràn RAM 512MB trên Render)."""
        if self.paused or not self.proc or self.proc.returncode is not None or self.info.get("is_live"):
            return
        pending = len(self.segments) - self._done_count()
        hi = 3 if config._IS_RENDER else 8
        lo = 1 if config._IS_RENDER else 4
        try:
            if not self.proc_paused and pending >= hi and not self.stopped:
                os.kill(self.proc.pid, signal.SIGSTOP)
                self.proc_paused = True
            elif self.proc_paused and (pending <= lo or self.stopped):
                os.kill(self.proc.pid, signal.SIGCONT)
                self.proc_paused = False
        except ProcessLookupError:
            self.proc_paused = False

    def _resume_proc(self) -> None:
        for p in (self.proc, self.pipe_proc):
            if p and p.returncode is None:
                try:
                    os.kill(p.pid, signal.SIGCONT)
                except ProcessLookupError:
                    pass
        self.proc_paused = False

    def write_playlist(self, final: bool = False) -> None:
        max_dur = max(
            [self.opts.chunk_seconds + 1]
            + [int(math.ceil(self.segments[i]["duration"])) for i in range(self.published)]
        )
        lines = ["#EXTM3U", "#EXT-X-VERSION:3",
                 f"#EXT-X-TARGETDURATION:{max_dur}",
                 "#EXT-X-MEDIA-SEQUENCE:0", "#EXT-X-PLAYLIST-TYPE:EVENT"]
        for i in range(self.published):
            if i > 0 and self.segments[i].get("discontinuity"):
                lines.append("#EXT-X-DISCONTINUITY")
            lines += [f"#EXTINF:{self.segments[i]['duration']:.3f},", f"seg_{i:05d}.ts"]
        if final:
            lines.append("#EXT-X-ENDLIST")
        tmp = self.out_dir / "index.m3u8.tmp"
        tmp.write_text("\n".join(lines) + "\n")
        tmp.replace(self.out_dir / "index.m3u8")

    # ---------- chạy segmenter (trực tiếp hoặc dự phòng pipe yt-dlp) ----------
    async def _run_direct_segmenter(
        self,
        info: dict,
        start_at: float = 0.0,
        segment_start_number: int = 0,
        base_offset: float = 0.0,
        mark_discontinuity: bool = False,
        csv_name: str = "segments.csv",
    ) -> int:
        if media.can_stream_copy_video(info["streams"]):
            self.log("Chế độ siêu tốc: copy nguyên luồng video H.264 gốc (không nén lại, giữ 100% chất lượng)")
        csv_path = self.raw_dir / csv_name
        if csv_path.exists():
            csv_path.unlink(missing_ok=True)
        cmd = media.build_segmenter_cmd(
            info["streams"],
            self.raw_dir,
            self.opts.chunk_seconds,
            info["is_live"],
            start_at=start_at,
            segment_start_number=segment_start_number,
            csv_name=csv_name,
            max_duration=info.get("duration"),
        )
        self.ffmpeg_err = ""
        self.proc = await asyncio.create_subprocess_exec(
            *cmd, stdin=asyncio.subprocess.DEVNULL, stdout=asyncio.subprocess.DEVNULL,
            stderr=asyncio.subprocess.PIPE)
        drain = asyncio.create_task(self._drain_stderr())
        waiter = asyncio.create_task(self.proc.wait())
        await self._watch_segments(
            waiter,
            csv_name=csv_name,
            base_offset=base_offset,
            mark_discontinuity=mark_discontinuity,
        )
        rc = await waiter
        await drain
        if rc != 0 and not self.segments and not self.stopped:
            invalidate_cache(self.url)
        return rc

    async def _run_pipe_segmenter_once(
        self,
        source_url: str,
        is_live: bool,
        *,
        copy_video: bool,
        start_at: float = 0.0,
        segment_start_number: int = 0,
        base_offset: float = 0.0,
        mark_discontinuity: bool = False,
        csv_name: str = "segments.csv",
    ) -> tuple[int, str]:
        csv_path = self.raw_dir / csv_name
        if csv_path.exists():
            csv_path.unlink(missing_ok=True)
        r_fd, w_fd = os.pipe()
        pipe_ref = self.referer or (self.info or {}).get("webpage_url")
        yt_cmd = media.build_ytdlp_pipe_cmd(source_url, referer=pipe_ref)
        ff_cmd = media.build_pipe_segmenter_cmd(
            self.raw_dir,
            self.opts.chunk_seconds,
            is_live,
            copy_video=copy_video,
            start_at=start_at,
            segment_start_number=segment_start_number,
            csv_name=csv_name,
            max_duration=(self.info or {}).get("duration"),
        )
        self.ffmpeg_err = ""
        yt_err_chunks: list[str] = []

        async def _drain_ytdlp():
            if not self.pipe_proc or not self.pipe_proc.stderr:
                return
            async for line in self.pipe_proc.stderr:
                yt_err_chunks.append(line.decode(errors="ignore"))
                if len(yt_err_chunks) > 40:
                    del yt_err_chunks[:10]

        try:
            self.pipe_proc = await asyncio.create_subprocess_exec(
                *yt_cmd, stdin=asyncio.subprocess.DEVNULL, stdout=w_fd, stderr=asyncio.subprocess.PIPE
            )
            self.proc = await asyncio.create_subprocess_exec(
                *ff_cmd, stdin=r_fd, stdout=asyncio.subprocess.DEVNULL, stderr=asyncio.subprocess.PIPE
            )
        finally:
            os.close(r_fd)
            os.close(w_fd)
        drain = asyncio.create_task(self._drain_stderr())
        drain_yt = asyncio.create_task(_drain_ytdlp())
        waiter = asyncio.create_task(self.proc.wait())
        await self._watch_segments(
            waiter,
            csv_name=csv_name,
            base_offset=base_offset,
            mark_discontinuity=mark_discontinuity,
        )
        rc = await waiter
        await drain
        if self.pipe_proc and self.pipe_proc.returncode is None:
            try:
                self.pipe_proc.terminate()
            except ProcessLookupError:
                pass
        await drain_yt
        return rc, "".join(yt_err_chunks)[-1200:]

    async def _run_pipe_segmenter(
        self,
        source_url: str,
        is_live: bool,
        start_at: float = 0.0,
        segment_start_number: int = 0,
        base_offset: float = 0.0,
        mark_discontinuity: bool = False,
        csv_name: str = "segments.csv",
    ) -> tuple[int, str]:
        """Dự phòng khi CDN (YouTube/FB/TikTok) trả 403 cho ffmpeg trực tiếp: bơm luồng từ yt-dlp sang ffmpeg qua pipe.
        Ưu tiên thử -c:v copy trước (giữ 100% chất lượng video gốc, nhanh gấp 20x), chỉ nén lại khi nguồn không phải H.264.
        """
        before_count = len(self.segments)
        rc, yt_err = await self._run_pipe_segmenter_once(
            source_url,
            is_live,
            copy_video=True,
            start_at=start_at,
            segment_start_number=segment_start_number,
            base_offset=base_offset,
            mark_discontinuity=mark_discontinuity,
            csv_name=csv_name,
        )
        if rc != 0 and len(self.segments) == before_count and not self.stopped:
            # Nếu luồng không tương thích -c:v copy (ví dụ chỉ có VP9/AV1) và không phải lỗi từ chối truy cập của yt-dlp → chuyển mã hoá tương thích
            low_yt = (yt_err or "").lower()
            if not any(k in low_yt for k in ("403", "forbidden", "sign in", "not a bot", "cookies", "cloudflare", "unavailable")):
                self.log("Luồng pipe cần chuyển mã tương thích → tự động kích hoạt chế độ dự phòng…")
                rc, yt_err2 = await self._run_pipe_segmenter_once(
                    source_url,
                    is_live,
                    copy_video=False,
                    start_at=start_at,
                    segment_start_number=segment_start_number,
                    base_offset=base_offset,
                    mark_discontinuity=mark_discontinuity,
                    csv_name=csv_name,
                )
                if yt_err2:
                    yt_err = yt_err2
        return rc, yt_err

    async def _run_youtube_native(self, vid: str, info: dict, start_at: float = 0.0, append: bool = False) -> None:
        """Chế độ YouTube AI trực tiếp: dịch từng đoạn bằng Gemini Native YouTube API
        + lồng tiếng Edge TTS/Tiếng AI đồng bộ với trình phát YouTube HD chính thức (không lỗi 403, không cần cookies).
        """
        self.player_mode = "youtube"
        self.youtube_id = vid
        self.use_demucs = False
        self.active_engine = "gemini"
        # Trình phát YouTube gốc luôn chạy theo mốc thời gian thực 0..duration của video gốc
        self.time_offset = 0.0
        self.message = "Đang dịch trực tiếp YouTube bằng Gemini AI…"
        if not append:
            self.log("Chuyển sang chế độ YouTube AI trực tiếp (Gemini Native + trình phát YouTube HD)")

        watch_url = f"https://www.youtube.com/watch?v={vid}"
        raw_dur = float(info.get("duration") or 0)
        total = min(raw_dur if raw_dur > 0 else 300.0, float(config.MAX_DURATION))
        first_chunk = float(min(10, max(8, self.opts.chunk_seconds)))
        next_chunk = float(min(18, max(15, self.opts.chunk_seconds + 6)))

        if append and self.published > 0:
            self.segments = self.segments[:self.published]
            self.ready = {i for i in range(self.published)}
            last_seg = self.segments[-1]
            cur = float(last_seg["start"]) + float(last_seg["duration"])
            idx = len(self.segments)
        else:
            self.segments = []
            self.ready = set()
            self.published = 0
            cur = min(max(0.0, float(start_at or 0.0)), max(0.0, total - first_chunk))
            idx = 0
        self.t_first = self.t_first or time.time()

        new_segs: list[dict] = []
        while cur < total - 0.5:
            c_len = first_chunk if not new_segs else next_chunk
            dur = min(c_len, total - cur)
            seg = {
                "index": idx,
                "start": round(cur, 2),
                "duration": round(dur, 2),
                "status": "queued",
                "file": f"yt_{idx:05d}",
                "v_start": round(cur, 2),
                "has_voice": False,
                "voice_ver": self.voice_generation,
                "voice_file": None,
                "lines": [],
            }
            self.segments.append(seg)
            new_segs.append(seg)
            cur += dur
            idx += 1
        self.save_snapshot()

        async def _proc_yt_seg(seg: dict) -> None:
            await self._pause_event.wait()
            async with self.sem:
                await self._pause_event.wait()
                if self.stopped:
                    return
                i = seg["index"]
                base = float(seg["start"])
                dur = float(seg["duration"])
                seg["status"] = "processing"
                t0 = time.time()
                try:
                    res = None
                    for yt_attempt in range(3):
                        try:
                            res = await translator.transcribe_translate_youtube_chunk(
                                watch_url,
                                base,
                                base + dur,
                                self.opts.target_lang,
                                list(self.context),
                                self.info.get("title"),
                                trans_style=self.opts.trans_style,
                            )
                            break
                        except Exception as yt_err:
                            if self.stopped or self.paused or yt_attempt >= 2:
                                raise
                            wait_s, _ = translator.earliest_recovery_wait(include_gemini=True, include_groq=False)
                            if wait_s is not None and wait_s > 25.0:
                                raise
                            retry_sleep = max(2.0 * (yt_attempt + 1), min(25.5, (wait_s or 0.0) + 0.6))
                            self.log(f"Đoạn {i + 1} (YouTube AI): thử lại lần {yt_attempt + 1} sau {retry_sleep:.0f}s ({str(yt_err)[:140]})")
                            await asyncio.sleep(retry_sleep)
                            if self.stopped:
                                return
                            await self._pause_event.wait()
                    res = res or {"segments": []}
                    if res.get("language"):
                        self.language = res["language"]

                    lines = []
                    max_st = max(0.0, dur - 0.32)
                    ordered_yt = sorted(
                        res.get("segments") or [],
                        key=lambda x: translator._parse_timestamp_sec(x.get("start", 0), dur),
                    )
                    for s in ordered_yt:
                        tr = (s.get("translation") or "").strip()
                        if not tr:
                            continue
                        raw_st = translator._parse_timestamp_sec(s.get("start", 0), dur)
                        raw_en = translator._parse_timestamp_sec(s.get("end", raw_st + 1.5), dur)
                        st = min(max(0.0, raw_st), max_st)
                        en = min(max(st + 0.3, raw_en), dur)
                        txt = (s.get("text") or "").strip()
                        g = s.get("gender") if s.get("gender") in ("male", "female") else "unknown"
                        tone = s.get("tone") if s.get("tone") in tts.TONE_PROSODY else "normal"
                        lines.append({
                            "start": st, "end": en, "text": txt, "tr": tr,
                            "gender": g, "tone": tone, "f0": 0.0, "rms": 0.06,
                        })

                    seg["lines"] = lines
                    for ln in lines:
                        self.context.append(ln)

                    opts_snap = JobOptions(**asdict(self.opts))
                    gen = self.voice_generation
                    sig = opts_snap.voice_sig()
                    n_samples_v = max(1, int(round(dur * VSR)))
                    voice_pcm, _, has_voice = await self._render_voice_track(lines, dur, n_samples_v, opts_snap)
                    if has_voice:
                        vf = f"voice_{i:05d}_{sig}.mp3"
                        await media.encode_mp3(voice_pcm, self.out_dir / vf, mono=True, bitrate="48k", src_sr=VSR)
                        seg["voice_file"] = vf
                    del voice_pcm
                    seg["has_voice"] = has_voice
                    seg["voice_ver"] = gen
                    seg["status"] = "done"
                    self._consecutive_ai_fails = 0
                    if self.warning and len(lines) > 0:
                        self.warning = None
                    self.log(f"Đoạn {i + 1} (YouTube AI): {len(lines)} câu · {time.time() - t0:.1f}s")
                except Exception as e:
                    log.warning("[%s] YouTube AI đoạn %d lỗi: %s", self.id, i + 1, e)
                    seg["status"] = "failed"
                    seg["has_voice"] = False
                    self._consecutive_ai_fails += 1
                    self.warning = str(e)[:180]
                    self.log(f"Đoạn {i + 1}: tạm bỏ qua ({str(e)[:120]})")
                    if self._consecutive_ai_fails >= 3 and not self.stopped and not self.paused:
                        self.warning = (
                            "Gemini YouTube tạm nghỉ hạn mức — đã tự tạm dừng dịch để tránh bỏ sót thoại. "
                            "Hãy đợi ít giây rồi bấm «Tiếp tục dịch»."
                        )
                        self.log(self.warning)
                        await self.pause()
                seg["took"] = round(time.time() - t0, 2)
                self.processed_seconds += dur
                self.ready.add(i)
                self._publish()
                if config._IS_RENDER and (i + 1) % 4 == 0:
                    media.trim_memory(collect_gc=True)

        seg_queue = deque(new_segs)

        async def _yt_worker() -> None:
            while seg_queue and not self.stopped:
                seg_item = seg_queue.popleft()
                await _proc_yt_seg(seg_item)

        n_workers = max(1, min(config.CONCURRENCY, len(new_segs)))
        tasks = [asyncio.create_task(_yt_worker()) for _ in range(n_workers)]
        for t in tasks:
            self.tasks.add(t)
            t.add_done_callback(self.tasks.discard)
        await asyncio.gather(*tasks, return_exceptions=True)

    async def _translate_video_title(self) -> None:
        raw_title = (self.info or {}).get("title")
        if not raw_title or self.info.get("title_tr") or self._title_tr_started:
            return
        self._title_tr_started = True
        tr = await translator.translate_title(raw_title, self.opts.target_lang, trans_style=self.opts.trans_style)
        if tr:
            self.info["title_tr"] = tr
            self.save_snapshot()

    async def _build_local_info(self) -> dict:
        assert self.local_file is not None
        probed = self.local_probe or await media.probe_media(self.local_file)
        if not probed.get("has_video") and not probed.get("has_audio"):
            raise ResolveError("Tệp tải lên không có luồng hình ảnh hoặc âm thanh hợp lệ.", code="invalid_media")
        return {
            "title": self.local_title or self.local_file.stem or "Video tải lên",
            "thumbnail": None,
            "duration": probed.get("duration"),
            "is_live": False,
            "extractor": "Tệp tải lên",
            "uploader": "Thiết bị cục bộ",
            "webpage_url": self.url,
            "resolved_url": str(self.local_file),
            "youtube_id": None,
            "streams": [{
                "url": str(self.local_file),
                "headers": {},
                "has_video": bool(probed.get("has_video")),
                "has_audio": bool(probed.get("has_audio")),
                "vcodec": probed.get("vcodec") or "",
                "acodec": probed.get("acodec") or "",
                "height": int(probed.get("height") or 0),
                "protocol": "file",
            }],
        }

    # ---------- vòng đời ----------
    async def run(self) -> None:
        try:
            is_local = self.local_file is not None
            info = (
                await self._build_local_info()
                if is_local
                else await asyncio.to_thread(resolve, self.url, 0, False, self.referer)
            )
            self.info = {k: v for k, v in info.items() if k != "streams"}
            self.status = "processing"
            self.message = "Đang tách đoạn tệp tải lên…" if is_local else "Đang nhận luồng video…"
            if self.time_offset > 1.0 and not info.get("is_live"):
                dur_cap = float(info.get("duration") or 0)
                if dur_cap > 10 and self.time_offset >= dur_cap - 4:
                    self.time_offset = max(0.0, dur_cap - max(12.0, float(self.opts.chunk_seconds)))
                self.log(f"Tiếp tục dịch trực tiếp từ mốc {int(self.time_offset // 60):02d}:{int(self.time_offset % 60):02d} (không phải dịch lại từ đầu)")
            else:
                self.time_offset = 0.0
            self.log(f"Nguồn: {info['extractor']} · {'LIVESTREAM' if info['is_live'] else 'video'} · {info['title']}")
            asyncio.create_task(self._translate_video_title())
            self.save_snapshot()
            if self.active_engine == "gemini":
                g_cnt = len(config.get_gemini_keys())
                q_cnt = len(config.get_groq_keys())
                if g_cnt > 1 or q_cnt > 0:
                    fb_txt = f" + dự phòng tự động Groq ({q_cnt} key)" if q_cnt > 0 else ""
                    self.log(f"Động cơ AI: Gemini xoay vòng {g_cnt} key{fb_txt}")
            elif self.active_engine == "groq":
                self.log(f"Động cơ AI: Groq Cloud ({len(config.get_groq_keys())} key · Whisper + LLM)")
            elif self.active_engine == "whisper" and self.opts.engine == "auto":
                self.log("Chưa có GEMINI_API_KEY / GROQ_API_KEY → dùng chế độ Whisper + Dịch tự động miễn phí")
            if self.opts.audio_mode == "separate" and self.opts.voice != "off" and not self.use_demucs:
                self.log("Đang dùng bộ tách giọng nói STFT siêu tốc → tách riêng giọng thoại, giữ nguyên 100% âm thanh nền")

            yt_id = info.get("youtube_id")
            if yt_id and not info.get("streams") and config.get_gemini_key() and not info.get("is_live"):
                await self._run_youtube_native(yt_id, info, start_at=self.time_offset)
            else:
                rc = await self._run_direct_segmenter(info, start_at=self.time_offset)
                direct_err = self.ffmpeg_err
                yt_err = ""

                if is_local:
                    if rc != 0 and not self.segments and not self.stopped:
                        detail = (direct_err or self.ffmpeg_err).strip()[-280:]
                        raise ResolveError(
                            "Không giải mã được tệp media tải lên. Hãy kiểm tra tệp có bị hỏng hoặc mã hoá DRM không. " + detail,
                            code="invalid_media",
                        )
                else:
                    # Với YouTube công khai bị 403 trên IP đám mây: chuyển ngay sang Gemini Native YouTube (không cần cookies!)
                    if rc != 0 and not self.segments and not self.stopped and yt_id and config.get_gemini_key() and not info.get("is_live") and not config.get_cookies_path():
                        await self._run_youtube_native(yt_id, info, start_at=self.time_offset)
                        rc = 0

                    # Các nền tảng khác (FB/TikTok/Bilibili/Douyin) hoặc YouTube có cookies: dự phòng qua yt-dlp pipe
                    if rc != 0 and not self.segments and not self.stopped:
                        self.log("Luồng trực tiếp bị CDN hạn chế → tự động chuyển sang chế độ truyền trực tiếp yt-dlp…")
                        source_url = info.get("resolved_url") or info.get("webpage_url") or self.url
                        rc, yt_err = await self._run_pipe_segmenter(source_url, bool(info.get("is_live")), start_at=self.time_offset)

                    # Nếu nguồn không hỗ trợ tua nhanh -ss từ giữa video → thử lại từ đầu (00:00) để không bao giờ lỗi
                    if rc != 0 and not self.segments and not self.stopped and self.time_offset > 1.0:
                        self.log("Nguồn không hỗ trợ tua trực tiếp → tự tải lại từ đầu để tiếp tục dịch…")
                        self.time_offset = 0.0
                        rc = await self._run_direct_segmenter(info, start_at=0.0)
                        if rc != 0 and not self.segments and not self.stopped:
                            source_url = info.get("resolved_url") or info.get("webpage_url") or self.url
                            rc, yt_err = await self._run_pipe_segmenter(source_url, bool(info.get("is_live")), start_at=0.0)

                    # Dự phòng cuối cùng cho YouTube nếu cả pipe cũng lỗi
                    if rc != 0 and not self.segments and not self.stopped and yt_id and config.get_gemini_key() and not info.get("is_live"):
                        await self._run_youtube_native(yt_id, info, start_at=self.time_offset)
                        rc = 0

                    if rc != 0 and not self.segments and not self.stopped:
                        combined = f"{direct_err}\n{yt_err}\n{self.ffmpeg_err}"
                        low = combined.lower()
                        if is_cloudflare_antibot_error(combined):
                            raise ResolveError(CLOUDFLARE_ANTIBOT_MESSAGE, code="cloudflare_antibot")
                        if any(k in low for k in ("403", "forbidden", "sign in", "not a bot", "cookies", "po token", "login")):
                            ext = info.get("extractor") or "Nền tảng"
                            raise ResolveError(
                                f"{ext} từ chối tải luồng từ IP máy chủ đám mây (HTTP 403 / yêu cầu xác thực). "
                                "Bạn có thể thử bấm «Quét web» / dùng Bookmarklet 1 chạm để gửi kèm Referer trang nguồn, hoặc chọn «Tải tệp video từ máy».",
                                code="auth_required",
                            )
                        detail = (yt_err or direct_err or self.ffmpeg_err).strip()[-280:]
                        raise RuntimeError("Không đọc được luồng video. " + detail)
            if self.tasks:
                await asyncio.gather(*list(self.tasks), return_exceptions=True)
            if self.player_mode == "hls":
                self.write_playlist(final=True)
            self.status = "stopped" if self.stopped else "done"
            self.message = "Đã dừng" if self.stopped else "Hoàn tất"
            self.log(self.message)
            self.save_snapshot()
        except Exception as e:
            log.exception("job %s failed", self.id)
            self.status, self.error = "error", str(e)
            self.error_code = getattr(e, "code", None) or (
                "cloudflare_antibot" if is_cloudflare_antibot_error(str(e)) else None
            )
            self.message = "Lỗi"
            self.write_playlist(final=True)
            self.save_snapshot()
        finally:
            self._resume_proc()
            for p in (self.proc, self.pipe_proc):
                if p and p.returncode is None:
                    try:
                        p.kill()
                    except ProcessLookupError:
                        pass
            if self.local_file and self.local_file.exists():
                try:
                    self.local_file.unlink(missing_ok=True)
                except OSError:
                    pass

    async def _continue_stopped(self) -> None:
        """Tiếp tục dịch tiếp một phiên đã lưu/bị dừng giữa chừng ngay từ đoạn đã dịch cuối cùng (giữ nguyên toàn bộ đoạn cũ!)."""
        try:
            self.segments = self.segments[:self.published]
            self.ready = {i for i in range(self.published)}
            cum_dur = sum(float(s["duration"]) for s in self.segments)
            next_start = self.time_offset + cum_dur
            total_dur = float((self.info or {}).get("duration") or 0)
            if total_dur > 0 and next_start >= total_dur - 2.0:
                self.status = "done"
                self.message = "Hoàn tất"
                if self.player_mode == "hls":
                    self.write_playlist(final=True)
                self.save_snapshot()
                return

            if self.player_mode == "hls":
                self.write_playlist(final=False)
            self.log(f"Đang nối tiếp dịch từ mốc {int(next_start // 60):02d}:{int(next_start % 60):02d} (giữ nguyên {self.published} đoạn đã dịch)…")
            info = await asyncio.to_thread(resolve, self.url, 0, False, self.referer)
            self.info = {**self.info, **{k: v for k, v in info.items() if k != "streams"}}
            self.save_snapshot()

            if self.player_mode == "youtube" and (self.youtube_id or info.get("youtube_id")):
                yt_id = self.youtube_id or info.get("youtube_id")
                await self._run_youtube_native(yt_id, info, append=True)
            else:
                csv_name = f"segments_cont_{self.published}.csv"
                before_count = len(self.segments)
                rc = await self._run_direct_segmenter(
                    info,
                    start_at=next_start,
                    segment_start_number=self.published,
                    base_offset=cum_dur,
                    mark_discontinuity=(self.published > 0),
                    csv_name=csv_name,
                )
                if rc != 0 and len(self.segments) == before_count and not self.stopped:
                    source_url = info.get("resolved_url") or info.get("webpage_url") or self.url
                    rc, _ = await self._run_pipe_segmenter(
                        source_url,
                        bool(info.get("is_live")),
                        start_at=next_start,
                        segment_start_number=self.published,
                        base_offset=cum_dur,
                        mark_discontinuity=(self.published > 0),
                        csv_name=csv_name,
                    )
            if self.tasks:
                await asyncio.gather(*list(self.tasks), return_exceptions=True)
            if self.player_mode == "hls":
                self.write_playlist(final=True)
            self.status = "stopped" if self.stopped else "done"
            self.message = "Đã dừng" if self.stopped else "Hoàn tất"
            self.log(self.message)
            self.save_snapshot()
        except Exception as e:
            log.exception("continue_stopped %s failed", self.id)
            self.warning = f"Chưa nối tiếp được: {str(e)[:160]}"
            self.status = "stopped"
            self.message = "Đã lưu trên máy chủ"
            if self.player_mode == "hls":
                self.write_playlist(final=True)
            self.save_snapshot()
        finally:
            self._resume_proc()
            for p in (self.proc, self.pipe_proc):
                if p and p.returncode is None:
                    try:
                        p.kill()
                    except ProcessLookupError:
                        pass

    async def pause(self) -> None:
        if self.stopped or self.status not in ("resolving", "processing"):
            return
        self.paused = True
        self._pause_event.clear()
        for p in (self.proc, self.pipe_proc):
            if p and p.returncode is None:
                try:
                    os.kill(p.pid, signal.SIGSTOP)
                except ProcessLookupError:
                    pass
        self.proc_paused = True
        self.status = "paused"
        self.message = "Đã tạm dừng dịch"
        self.log("Đã tạm dừng dịch video (bấm «Tiếp tục dịch» để dịch tiếp)")
        self.save_snapshot()

    async def resume(self) -> bool:
        self.last_access = time.time()
        self._consecutive_ai_fails = 0
        self.warning = None
        if not self.stopped and self.paused:
            self.paused = False
            self._resume_proc()
            self.status = "processing"
            self.message = "Đang tiếp tục dịch và lồng tiếng…"
            self.log("Tiếp tục dịch video…")
            self._pause_event.set()
            self.save_snapshot()
            return True
        if self.stopped and self.source_type != "upload" and not (self.info or {}).get("is_live"):
            if self.continue_task and not self.continue_task.done():
                return True
            self.stopped = False
            self.paused = False
            self._pause_event.set()
            self.status = "processing"
            self.message = "Đang nối tiếp dịch từ đoạn đã lưu…"
            self.save_snapshot()
            self.continue_task = asyncio.create_task(self._continue_stopped())
            return True
        return False

    async def stop(self) -> None:
        self.stopped = True
        self.paused = False
        self._pause_event.set()
        self._resume_proc()
        for p in (self.proc, self.pipe_proc):
            if p and p.returncode is None:
                try:
                    p.terminate()
                except ProcessLookupError:
                    pass
        for t in list(self.tasks):
            if not t.done():
                t.cancel()
        if self.redub_task and not self.redub_task.done():
            self.redub_task.cancel()
        if self.continue_task and not self.continue_task.done():
            self.continue_task.cancel()

    async def _drain_stderr(self) -> None:
        assert self.proc and self.proc.stderr
        async for line in self.proc.stderr:
            self.ffmpeg_err = (self.ffmpeg_err + line.decode(errors="ignore"))[-2000:]

    async def _watch_segments(
        self,
        waiter: asyncio.Task,
        csv_name: str = "segments.csv",
        base_offset: float = 0.0,
        mark_discontinuity: bool = False,
    ) -> None:
        csv, pos, buf = self.raw_dir / csv_name, 0, ""
        need_disc = bool(mark_discontinuity)
        while True:
            if self.paused and not self.stopped:
                await asyncio.sleep(0.35)
                continue
            finished = waiter.done()
            if csv.exists():
                with open(csv) as f:
                    f.seek(pos)
                    buf += f.read()
                    pos = f.tell()
                *lines, buf = buf.split("\n")
                for line in lines:
                    parts = line.strip().split(",")
                    if len(parts) >= 3:
                        self._schedule(
                            parts[0],
                            float(parts[1]),
                            float(parts[2]),
                            base_offset=base_offset,
                            discontinuity=need_disc,
                        )
                        need_disc = False
            self._sync_backpressure()
            if finished:
                return
            await asyncio.sleep(0.10)

    def _schedule(
        self,
        name: str,
        start: float,
        end: float,
        base_offset: float = 0.0,
        discontinuity: bool = False,
    ) -> None:
        seg = {
            "index": len(self.segments),
            "start": round(base_offset + start, 4),
            "duration": max(0.1, end - start),
            "status": "queued",
            "file": name,
            "discontinuity": bool(discontinuity),
            "voice_ver": self.voice_generation,
            "lines": [],
        }
        self.segments.append(seg)
        if self.t_first is None:
            self.t_first = time.time()
            self.message = "Đang dịch và lồng tiếng…"
        t = asyncio.create_task(self._process(seg))
        self.tasks.add(t)
        t.add_done_callback(self.tasks.discard)

    def _hls_segment_start(self, target_idx: int) -> float:
        """Tính chính xác mốc bắt đầu trên trục thời gian trình phát HLS (khớp 100% với video.currentTime & segments_audio)."""
        if target_idx < 0 or target_idx >= len(self.segments):
            return 0.0
        if self.player_mode == "youtube":
            return float(self.segments[target_idx]["start"])
        run_base = 0.0
        run_v0 = self.segments[0].get("v_start")
        cum_dur = 0.0
        for idx in range(target_idx + 1):
            s = self.segments[idx]
            if idx > 0 and s.get("discontinuity"):
                run_base = cum_dur
                run_v0 = s.get("v_start")
            if idx == target_idx:
                if run_v0 is not None and s.get("v_start") is not None:
                    return run_base + max(0.0, float(s["v_start"]) - float(run_v0))
                return float(s["start"])
            cum_dur += float(s["duration"])
        return float(self.segments[target_idx]["start"])

    def _publish(self) -> None:
        while self.published in self.ready:
            idx = self.published
            seg = self.segments[idx]
            if not seg.get("cues_published"):
                seg["cues_published"] = True
                base_hls = self._hls_segment_start(idx)
                for ln in seg.get("lines") or []:
                    self.cues.append({
                        "start": round(base_hls + float(ln["start"]), 2),
                        "end": round(base_hls + float(ln["end"]), 2),
                        "text": ln["text"],
                        "tr": ln["tr"],
                        "gender": ln["gender"],
                        "tone": ln["tone"],
                    })
            self.published += 1
        self.write_playlist()
        self.save_snapshot(force=(self.published <= 2))
        self._sync_backpressure()

    # ---------- tổng hợp kênh giọng thuyết minh 24kHz mono cho 1 đoạn (dùng chung cho xử lý mới & đổi giọng trực tiếp) ----------
    async def _render_voice_track(
        self,
        lines: list[dict],
        dur: float,
        n_samples: int,
        opts_snapshot: JobOptions,
    ) -> tuple[np.ndarray, list[bool], bool]:
        if opts_snapshot.voice == "off" or not lines:
            return np.zeros((n_samples,), np.float32), [], False

        # Xác định trước cấu hình giọng từng câu để gộp hiệu ứng AI không đổi trục thời gian (EQ/nén/âm sắc)
        # chạy DUY NHẤT 1 lần cho cả đoạn thay vì chạy lặp lại 5–10 lần theo từng câu!
        line_profiles = [
            tts.pick_voice_profile(
                opts_snapshot.target_lang,
                opts_snapshot.voice,
                ln.get("gender", "unknown"),
                opts_snapshot.female_voice,
                opts_snapshot.male_voice,
                opts_snapshot.ai_voice,
            )
            for ln in lines
        ]
        fx_set = {prof[4] for prof in line_profiles}
        shared_fx: str | None = None
        if len(fx_set) == 1 and not config.has_byteplus_tts():
            cand_fx = next(iter(fx_set))
            if media.fx_is_time_invariant(cand_fx):
                shared_fx = cand_fx

        async def synth(k: int, ln: dict):
            nxt = lines[k + 1]["start"] if k + 1 < len(lines) else dur
            orig_dur = max(0.32, ln["end"] - ln["start"])
            gap_to_next = max(0.32, nxt - ln["start"] - 0.02)
            # Khớp sát khẩu hình: không kéo dài tràn sang câu sau để không đẩy dồn trễ cả đoạn
            lip_pad = 0.16 if opts_snapshot.dub_speed < 0.96 else 0.07
            avail = min(gap_to_next, max(orig_dur + lip_pad, orig_dur * 1.04))
            v, base_pitch, base_rate, _, ai_fx = line_profiles[k]
            bv_speaker = tts.pick_bv_speaker(
                opts_snapshot.voice,
                opts_snapshot.ai_voice,
                ln.get("gender", "unknown"),
            )
            pitch_hz = tts.compute_pitch_hz(
                ln.get("gender", "unknown"),
                float(ln.get("f0", 0.0)),
                opts_snapshot.voice,
                base_pitch=base_pitch,
                dub_style=opts_snapshot.dub_style,
                tone=ln.get("tone", "normal"),
            )
            try:
                pcm = await tts.synth_fit(
                    ln["tr"], v, avail,
                    orig_dur=orig_dur,
                    lang=opts_snapshot.target_lang,
                    pitch_hz=pitch_hz,
                    base_rate=base_rate,
                    dub_style=opts_snapshot.dub_style,
                    dub_speed=opts_snapshot.dub_speed,
                    tone=ln.get("tone", "normal"),
                    ai_fx=ai_fx,
                    bv_speaker=bv_speaker,
                    defer_fx=bool(shared_fx),
                )
                return k, pcm
            except Exception as exc:
                log.warning("[%s] TTS câu %d lỗi sau khi thử lại (%s) → giữ câu gốc", self.id, k + 1, exc)
                return k, None

        synth_results = list(await asyncio.gather(*(synth(k, ln) for k, ln in enumerate(lines))))

        rms_vals = [float(ln.get("rms", 0.0)) for ln in lines if float(ln.get("rms", 0.0)) > 0.008]
        med_rms = float(np.median(rms_vals)) if rms_vals else 0.06

        voice = np.zeros((n_samples,), np.float32)
        ok_flags = [False] * len(lines)
        dubbed_count = 0
        cursor = 0
        for idx_r in range(len(synth_results)):
            k, pcm = synth_results[idx_r]
            synth_results[idx_r] = (k, None)
            if pcm is None or len(pcm) == 0:
                continue
            ok_flags[k] = True
            dubbed_count += 1
            # Bù sớm 60ms (khớp độ trễ phát âm & mở loa WebAudio) để tiếng thuyết minh chạm tai đúng lúc nhân vật mở miệng!
            lead_start = max(0.0, float(lines[k]["start"]) - 0.06) if lines[k]["start"] >= 0.06 else float(lines[k]["start"])
            off = int(lead_start * VSR)
            if off < cursor:
                # Khống chế trễ dồn tối đa 30ms kèm crossfade êm để không bao giờ bị kéo chậm dây chuyền các câu kế tiếp
                shifted = min(cursor, off + int(0.03 * VSR))
                if shifted < cursor:
                    ov = cursor - shifted
                    w = np.linspace(1.0, 0.0, ov, dtype=np.float32)
                    voice[shifted:cursor] *= w
                off = shifted
            end = min(n_samples, off + len(pcm))
            if end > off:
                dyn = float(np.clip((max(float(lines[k].get("rms", 0.06)), 0.015) / max(med_rms, 0.02)) ** 0.25, 0.88, 1.14))
                t_scale = tts.tone_volume_scale(lines[k].get("tone", "normal"))
                clip = pcm[: end - off]
                if end - off < len(pcm):
                    clip = media.fade_out(clip.copy(), seconds=0.04, sr=VSR)
                voice[off:end] += clip * (dyn * t_scale)
                cursor = end + int(0.008 * VSR)
            del pcm
        synth_results.clear()

        if dubbed_count > 0:
            if shared_fx:
                voice = await media.apply_ai_voice_fx(voice, shared_fx, sr=VSR)
                if len(voice) > n_samples:
                    voice = voice[:n_samples]
                elif len(voice) < n_samples:
                    voice = np.pad(voice, (0, n_samples - len(voice)))
            voice = media.master_voice_pcm(voice, target_rms=0.21, peak_limit=0.94)
        v_peak = float(np.abs(voice).max()) if len(voice) else 0.0
        has_voice = dubbed_count > 0 and v_peak > 1e-4
        return voice, ok_flags, has_voice

    # ---------- đổi giọng thuyết minh & phong cách dịch phim trực tiếp trong lúc đang xem ----------
    async def update_voice(
        self,
        *,
        voice: str | None = None,
        female_voice: str | None = None,
        male_voice: str | None = None,
        ai_voice: str | None = None,
        dub_style: str | None = None,
        dub_speed: float | None = None,
        trans_style: str | None = None,
        current_time: float = 0.0,
    ) -> dict:
        prev_voice_sig = self.opts.voice_sig()
        prev_voice_mode = self.opts.voice
        prev_trans_style = self.opts.trans_style

        if voice is not None:
            self.opts.voice = voice
        if female_voice is not None:
            self.opts.female_voice = female_voice
        if male_voice is not None:
            self.opts.male_voice = male_voice
        if ai_voice is not None:
            self.opts.ai_voice = ai_voice
        if dub_style is not None:
            self.opts.dub_style = dub_style
        if dub_speed is not None:
            self.opts.dub_speed = dub_speed
        if trans_style is not None:
            self.opts.trans_style = trans_style
        self.opts.normalize()

        voice_changed = (self.opts.voice_sig() != prev_voice_sig) or (self.opts.voice != prev_voice_mode)
        trans_changed = self.opts.trans_style != prev_trans_style

        if trans_changed:
            st_meta = translator.TRANS_STYLES.get(self.opts.trans_style, {})
            self.log(f"Đổi phong cách dịch phim trực tiếp: {st_meta.get('short') or self.opts.trans_style} (áp dụng từ đoạn kế tiếp)")

        # Nếu chỉ đổi phong cách dịch phim (giữ nguyên giọng & tốc độ) → lưu ngay và áp dụng cho các đoạn dịch tiếp theo mà không ngắt tiếng hiện tại!
        if trans_changed and not voice_changed:
            self.save_snapshot()
            return self.to_dict(since=len(self.cues))

        self.voice_generation += 1
        gen = self.voice_generation
        opts_snap = JobOptions(**asdict(self.opts))
        sig = opts_snap.voice_sig()
        self.log(f"Đổi giọng trực tiếp: {opts_snap.voice} · phong cách {opts_snap.dub_style} · tốc độ {opts_snap.dub_speed:.2f}x")

        if self.redub_task and not self.redub_task.done():
            self.redub_task.cancel()

        # Khi tắt giọng: KHÔNG xoá has_voice / voice_file cũ để bật lại tức thì trong 0ms!
        if opts_snap.voice == "off":
            self.save_snapshot()
            return self.to_dict(since=len(self.cues))

        # Ưu tiên lồng tiếng lại từ đoạn người dùng đang xem trở đi, sau đó mới tới các đoạn trước đó
        eligible = [s for s in self.segments[:self.published] if s.get("lines")]
        cur_idx = 0
        for s in eligible:
            if s["start"] <= current_time < s["start"] + s["duration"]:
                cur_idx = s["index"]
                break
        eligible.sort(key=lambda s: (0 if s["index"] >= cur_idx else 1, abs(s["index"] - cur_idx)))

        # Đoạn nào đã có sẵn bản cache đĩa cho chữ ký giọng này → chuyển NGAY TỨC THÌ 0ms!
        need_synth: list[dict] = []
        for seg in eligible:
            idx = seg["index"]
            vf = f"voice_{idx:05d}_{sig}.mp3"
            cached = self.out_dir / vf
            if cached.exists() and cached.stat().st_size > 200:
                seg["voice_file"] = vf
                seg["has_voice"] = True
                seg["voice_ver"] = gen
            else:
                need_synth.append(seg)

        async def _redub_one(seg: dict) -> None:
            if gen != self.voice_generation:
                return
            idx = seg["index"]
            dur = float(seg["duration"])
            n_samples_v = max(1, int(round(dur * VSR)))
            try:
                voice_pcm, _, has_voice = await self._render_voice_track(seg["lines"], dur, n_samples_v, opts_snap)
                if gen != self.voice_generation:
                    return
                if has_voice:
                    vf = f"voice_{idx:05d}_{sig}.mp3"
                    final_path = self.out_dir / vf
                    tmp_path = self.out_dir / f"voice_{idx:05d}_{sig}.tmp.mp3"
                    await media.encode_mp3(voice_pcm, tmp_path, mono=True, bitrate="48k", src_sr=VSR)
                    tmp_path.replace(final_path)
                    seg["voice_file"] = vf
                    seg["has_voice"] = True
                    seg["voice_ver"] = gen
                    self.save_snapshot(force=False)
            except asyncio.CancelledError:
                raise
            except Exception as e:
                log.warning("[%s] Đổi giọng đoạn %d lỗi: %s", self.id, idx + 1, e)

        async def _redub_worker():
            if not need_synth:
                return
            try:
                # Xử lý đoạn người dùng đang xem TRƯỚC TIÊN để chuyển giọng nhanh nhất có thể
                await _redub_one(need_synth[0])
                rest = need_synth[1:]
                if rest and gen == self.voice_generation:
                    rsem = asyncio.Semaphore(2 if config._IS_RENDER else 4)

                    async def _run_rest(s: dict):
                        async with rsem:
                            await _redub_one(s)

                    await asyncio.gather(*(_run_rest(s) for s in rest))
                if gen == self.voice_generation:
                    self.save_snapshot(force=True)
            except asyncio.CancelledError:
                return
            finally:
                if config._IS_RENDER:
                    media.trim_memory(collect_gc=True)

        if need_synth:
            self.redub_task = asyncio.create_task(_redub_worker())
        self.save_snapshot()
        return self.to_dict(since=len(self.cues))

    # ---------- xử lý từng đoạn ----------
    async def _process(self, seg: dict) -> None:
        await self._pause_event.wait()
        async with self.sem:
            await self._pause_event.wait()
            if self.stopped:
                return
            i = seg["index"]
            raw = self.raw_dir / seg["file"]
            out = self.out_dir / f"seg_{i:05d}.ts"
            seg["status"] = "processing"
            t0 = time.time()
            try:
                n_lines = 0
                for attempt in range(3):
                    try:
                        n_lines = await self._process_inner(seg, raw, out)
                        break
                    except Exception as step_err:
                        if self.stopped or self.paused or attempt >= 2:
                            raise
                        wait_s, _ = translator.earliest_recovery_wait(
                            include_gemini=bool(config.get_gemini_keys()),
                            include_groq=config.has_groq_key(),
                        )
                        # Thử lại thông minh tối đa 2 lần cho lỗi tạm thời hoặc cooldown ngắn (<= 25s) để tuyệt đối không tạo lỗ hổng mất dịch giữa video
                        if wait_s is not None and wait_s > 25.0:
                            raise
                        base_wait = 2.0 * (attempt + 1)
                        retry_sleep = max(base_wait, min(25.5, (wait_s or 0.0) + 0.6))
                        self.log(f"Đoạn {i + 1}: thử lại lần {attempt + 1} sau {retry_sleep:.0f}s ({str(step_err)[:160]})")
                        await asyncio.sleep(retry_sleep)
                        if self.stopped:
                            return
                        await self._pause_event.wait()
                seg["status"] = "done"
                self._consecutive_ai_fails = 0
                if self.warning and n_lines > 0:
                    self.warning = None
                t_detail = f" ({seg['timings']})" if seg.get("timings") else ""
                self.log(f"Đoạn {i + 1}: {n_lines} câu thoại · {time.time() - t0:.1f}s{t_detail}")
            except Exception as e:
                log.exception("segment %s failed", i)
                seg["status"] = "failed"
                seg["has_voice"] = False
                seg["has_embedded_bg"] = True
                self._consecutive_ai_fails += 1
                err_msg = str(e).strip() or e.__class__.__name__
                self.warning = err_msg[:220]
                self.log(f"Đoạn {i + 1}: lỗi ({err_msg[:200]}) → giữ âm thanh gốc")
                shutil.copyfile(raw, out)
                if self._consecutive_ai_fails >= 3 and not self.stopped and not self.paused:
                    self.warning = (
                        "AI đám mây tạm nghỉ hạn mức — đã tự tạm dừng dịch để không bỏ sót thoại & thuyết minh. "
                        "Hãy đợi ít giây rồi bấm «Tiếp tục dịch»."
                    )
                    self.log(self.warning)
                    await self.pause()
            finally:
                # Xoá đoạn thô raw/seg_*.ts ngay sau khi đã xuất sang out/ để tiết kiệm 50% RAM page-cache & ổ đĩa tạm trên Render
                if raw.name.startswith("seg_") and out.exists():
                    try:
                        raw.unlink(missing_ok=True)
                    except OSError:
                        pass
            seg["took"] = round(time.time() - t0, 2)
            self.processed_seconds += seg["duration"]
            self.ready.add(i)
            self._publish()
            if config._IS_RENDER:
                rss_now, _ = media.get_memory_mb()
                if (i + 1) % 3 == 0 or rss_now >= 240.0:
                    media.trim_memory(collect_gc=True)

    async def _process_inner(self, seg: dict, raw, out) -> int:
        i = seg["index"]
        dur = seg["duration"]
        opts_snap = JobOptions(**asdict(self.opts))
        gen = self.voice_generation

        allow_whisper_fb = translator.whisper_available() and (not config._IS_RENDER or config.ALLOW_RENDER_WHISPER_FALLBACK)
        has_gemini = bool(config.get_gemini_keys())
        has_groq = config.has_groq_key()
        use_gemini = (opts_snap.engine == "gemini") or (
            opts_snap.engine == "auto" and has_gemini and (not (has_groq or allow_whisper_fb) or not translator.gemini_in_cooldown())
        )
        use_groq = (opts_snap.engine == "groq") or (
            opts_snap.engine == "auto" and has_groq and not translator.groq_in_cooldown()
        )
        # Luôn nén sẵn MP3 16k (~40KB, <20ms) khi có khoá Gemini/Groq để kể cả lúc vừa thoát cooldown ngắn vẫn gọi đám mây tức thì!
        need_ai_mp3 = (opts_snap.engine != "free") and (has_gemini or has_groq)

        seg["stage"] = "extract"
        t_ext0 = time.time()
        audio, mp3, v_start, a_start = await media.extract_segment_audio(raw, need_ai_mp3=need_ai_mp3)
        t_ext = time.time() - t_ext0
        av_shift = 0.0
        if a_start is not None and len(audio) > 0:
            diff = float(a_start - v_start)
            if 0.015 < diff < 6.0:
                av_shift = diff
                pad_n = int(round(diff * SR))
                if pad_n > 0:
                    audio = np.concatenate([np.zeros((pad_n, 2), np.float32), audio], axis=0)
            elif -6.0 < diff < -0.015:
                av_shift = diff
                trim_n = int(round((-diff) * SR))
                if 0 < trim_n < len(audio):
                    audio = np.ascontiguousarray(audio[trim_n:])

        seg["v_start"] = v_start
        audio_peak = float(np.abs(audio).max()) if len(audio) > 0 else 0.0
        n = int(round(dur * SR)) if len(audio) == 0 else len(audio)
        if len(audio) == 0:
            audio = np.zeros((n, 2), np.float32)

        seg["stage"] = "ai"
        t_ai0 = time.time()
        if audio_peak < 0.002:
            # Đoạn hoàn toàn im lặng (intro đen / chuyển cảnh / cuối phim): bỏ qua gọi AI tiết kiệm 2–4s!
            idle_eng = "gemini" if use_gemini else ("groq" if use_groq else "whisper")
            res = {"language": None, "segments": [], "engine": idle_eng}
        else:
            res = await translator.transcribe_translate(
                mp3 if need_ai_mp3 else b"", dur, opts_snap.target_lang, list(self.context),
                self.info.get("title"), engine=opts_snap.engine, pcm_stereo=audio,
                trans_style=opts_snap.trans_style,
            )
        t_ai = time.time() - t_ai0
        mp3 = b""

        if res.get("engine_detail"):
            self.active_engine_detail = str(res["engine_detail"])
        if res.get("engine"):
            prev_eng = self.active_engine
            self.active_engine = res["engine"]
            if prev_eng != self.active_engine:
                detail_tag = f" ({self.active_engine_detail})" if self.active_engine_detail else ""
                if self.active_engine == "groq":
                    self.log(f"Gemini chạm hạn mức → đã tự động dự phòng sang Groq AI{detail_tag}")
                elif self.active_engine == "gemini" and prev_eng == "groq":
                    self.log(f"Khoá Gemini đã sẵn sàng trở lại → tự động quay về Gemini AI{detail_tag}")
        if res.get("language") and (res.get("segments") or not self.language):
            self.language = res["language"]

        need_prosody = opts_snap.voice != "off" and audio_peak >= 0.002

        def _build_lines() -> list[dict]:
            built = []
            max_st = max(0.0, dur - 0.32)
            ordered = sorted(
                res["segments"],
                key=lambda x: translator._parse_timestamp_sec(x.get("start", 0), dur),
            )
            for s in ordered:
                tr = (s.get("translation") or "").strip()
                raw_st = translator._parse_timestamp_sec(s.get("start", 0), dur)
                raw_en = translator._parse_timestamp_sec(s.get("end", raw_st + 1.2), dur)
                st = min(max(0.0, raw_st + av_shift), max_st)
                en = min(max(st + 0.28, raw_en + av_shift), dur)
                if not tr or not translator._has_speakable_text(tr):
                    continue
                prev_end = built[-1]["end"] if built else 0.0
                # Căn chỉnh mốc mở/khép khẩu hình theo năng lượng khởi phát giọng nói thực tế trong PCM (kéo lùi nếu AI báo trễ)
                if len(audio) > 0:
                    st, en = media.align_lip_sync_span(audio, st, en, dur, min_start=prev_end)
                if built and st < built[-1]["end"]:
                    st = round(min(max_st, max(0.0, min(en - 0.24, built[-1]["end"]))), 3)
                    if en - st < 0.24:
                        en = round(min(dur, st + 0.28), 3)
                txt = (s.get("text") or "").strip()
                if "f0" in s and "rms" in s:
                    f0_val, rms_val, ac_gender = float(s["f0"]), float(s["rms"]), s.get("gender", "unknown")
                elif need_prosody:
                    sl = audio[int(st * SR): int(en * SR)]
                    pros = translator.analyze_voice_prosody(sl, txt, need_f0=True)
                    f0_val, rms_val, ac_gender = pros["f0"], pros["rms"], pros["gender"]
                else:
                    f0_val, rms_val, ac_gender = 0.0, 0.06, "unknown"
                g = s.get("gender", "unknown")
                if g not in ("male", "female"):
                    g = ac_gender
                tone = s.get("tone") or "normal"
                if tone not in tts.TONE_PROSODY:
                    tone = "normal"
                built.append({
                    "start": st, "end": en, "text": txt, "tr": tr,
                    "gender": g, "tone": tone, "f0": f0_val, "rms": rms_val,
                })
            return built

        lines = await asyncio.to_thread(_build_lines) if res.get("segments") else []

        seg["lines"] = lines
        for ln in lines:
            self.context.append(ln)

        # Đọc lại tuỳ chọn giọng mới nhất phòng trường hợp người dùng vừa đổi giọng khi đang dịch
        opts_snap = JobOptions(**asdict(self.opts))
        gen = self.voice_generation
        sig = opts_snap.voice_sig()

        if opts_snap.voice == "off" or not lines:
            # Đoạn chỉ có nhạc nền / đoạn hát nền (0 câu thoại) hoặc đang tắt giọng:
            # copy thẳng tệp gốc (0.002s, 0% CPU!) thay vì mã hoá lại bằng ffmpeg — bg_*.mp3 sẽ tách lười nếu iOS kéo âm lượng <70%!
            seg["stage"] = "copy"
            seg["has_voice"] = False
            seg["has_bg"] = True
            seg["has_embedded_bg"] = True
            seg["has_speech"] = False
            seg["voice_ver"] = gen
            t_mux0 = time.time()
            await asyncio.to_thread(shutil.copyfile, raw, out)
            if not config._IS_RENDER:
                await media.encode_mp3(audio, self.out_dir / f"bg_{i:05d}.mp3", mono=False, bitrate="64k", src_sr=SR)
            t_mux = time.time() - t_mux0
            seg["stage"] = "done"
            seg["timings"] = f"đọc {t_ext:.1f}s · AI {t_ai:.1f}s · copy {t_mux:.1f}s · {res.get('engine_detail') or res.get('engine') or ''}"
            del audio
            return len(lines)

        seg["stage"] = "tts+sep"
        t_tts0 = time.time()
        t_tts_only = 0.0
        t_sep_only = 0.0
        spans = [(l["start"], l["end"]) for l in lines]
        n_voice = max(1, int(round((n / SR) * VSR)))

        async def _run_tts():
            nonlocal t_tts_only
            t0_t = time.time()
            res_t = await self._render_voice_track(lines, dur, n_voice, opts_snap)
            t_tts_only = time.time() - t0_t
            return res_t

        async def _run_sep():
            nonlocal t_sep_only
            t0_s = time.time()
            async with media.get_cpu_sem():
                res_s = await asyncio.to_thread(separation.separate_dialogue, audio, spans)
            t_sep_only = time.time() - t0_s
            return res_s

        if opts_snap.audio_mode == "separate":
            # Mặc định: chỉ tách riêng giọng nói gốc sang orig_speech, giữ nguyên 100% âm thanh nền & nhạc hát
            (voice, ok_flags, has_voice), (bg, orig_speech) = await asyncio.gather(_run_tts(), _run_sep())
            bg = bg[:n] if len(bg) >= n else np.pad(bg, ((0, n - len(bg)), (0, 0)))
            orig_speech = orig_speech[:n] if len(orig_speech) >= n else np.pad(orig_speech, ((0, n - len(orig_speech)), (0, 0)))
            for k, ok in enumerate(ok_flags):
                if not ok:
                    a = max(0, int(lines[k]["start"] * SR))
                    b = min(n, int(lines[k]["end"] * SR))
                    if b > a:
                        bg[a:b] = audio[a:b]
                        orig_speech[a:b] = 0.0
        else:
            voice, ok_flags, has_voice = await _run_tts()
            t0_s = time.time()
            ok_spans = [
                (lines[k]["start"], lines[k]["end"])
                for k, ok in enumerate(ok_flags)
                if ok
            ]
            if opts_snap.audio_mode == "mute":
                bg = np.zeros_like(audio)
                orig_speech = audio.copy()
            elif opts_snap.audio_mode == "duck" and ok_spans:
                bg = media.duck(audio, ok_spans, level=0.22)
                orig_speech = (audio - bg).astype(np.float32)
            else:
                bg = audio.copy()
                orig_speech = np.zeros_like(audio)
            t_sep_only = time.time() - t0_s
        t_tts = time.time() - t_tts0

        # Giải phóng mảng audio gốc (~4.5MB) ngay trước khi ghép luồng & nén MP3
        del audio

        bg_peak = float(np.abs(bg).max()) if len(bg) else 0.0
        if bg_peak > 0.99:
            bg *= 0.99 / bg_peak

        sp_mono = (0.5 * (orig_speech[:, 0] + orig_speech[:, 1])).astype(np.float32) if len(orig_speech) else np.zeros((0,), np.float32)
        del orig_speech
        sp_peak = float(np.abs(sp_mono).max()) if len(sp_mono) else 0.0
        if sp_peak > 0.99:
            sp_mono *= 0.99 / sp_peak
        has_speech = sp_peak > 1e-4

        seg["has_voice"] = has_voice
        seg["has_bg"] = True
        seg["has_embedded_bg"] = True
        seg["has_speech"] = has_speech
        seg["voice_ver"] = gen
        vf = f"voice_{i:05d}_{sig}.mp3" if has_voice else None
        if vf:
            seg["voice_file"] = vf

        # Ghép trực tiếp âm thanh nền gốc (bg) vào seg_*.ts để phát phần cứng siêu bền trên iPhone (không bao giờ mất tiếng gốc!).
        # Trên Render (0.1 vCPU), KHÔNG nén trước bg_*.mp3 thừa vì bg đã nằm sẵn trong seg_*.ts (chỉ tách lười khi iOS kéo âm lượng <70%)!
        seg["stage"] = "mux"
        t_mux0 = time.time()
        await media.mux(raw, bg, out, start=v_start)
        if not config._IS_RENDER:
            await media.encode_mp3(bg, self.out_dir / f"bg_{i:05d}.mp3", mono=False, bitrate="64k", src_sr=SR)
        del bg
        if has_speech:
            await media.encode_mp3(sp_mono, self.out_dir / f"speech_{i:05d}.mp3", mono=True, bitrate="32k" if config._IS_RENDER else "48k", src_sr=SR)
        del sp_mono
        if has_voice and vf:
            await media.encode_mp3(voice, self.out_dir / vf, mono=True, bitrate="48k", src_sr=VSR)
        del voice
        t_mux = time.time() - t_mux0
        seg["stage"] = "done"
        seg["timings"] = f"đọc {t_ext:.1f}s · AI {t_ai:.1f}s · TTS {t_tts_only:.1f}s · tách {t_sep_only:.1f}s · ghép {t_mux:.1f}s · {res.get('engine_detail') or res.get('engine') or ''}"
        return len(lines)

    # ---------- trạng thái cho frontend ----------
    def to_dict(self, since: int = 0) -> dict:
        done = self._done_count()
        speed = None
        if self.t_first and self.processed_seconds > 0:
            speed = round(self.processed_seconds / max(1e-3, time.time() - self.t_first), 2)
        if self.player_mode == "youtube" and self.published > 0:
            last_pub = self.segments[self.published - 1]
            pub_dur = float(last_pub["start"]) + float(last_pub["duration"])
        else:
            pub_dur = sum(self.segments[i]["duration"] for i in range(self.published))
        est_total = None
        if self.player_mode == "youtube" and self.segments:
            est_total = len(self.segments)
        elif self.info.get("duration") and not self.info.get("is_live"):
            rem_dur = max(1.0, min(float(self.info["duration"]), float(config.MAX_DURATION)) - self.time_offset)
            steady_c = media.steady_chunk_seconds(self.opts.chunk_seconds, is_live=False)
            est_total = max(len(self.segments), 1, int(-(-rem_dur // steady_c)))

        segments_audio = []
        if self.player_mode == "youtube":
            for idx in range(self.published):
                s = self.segments[idx]
                segments_audio.append({
                    "i": idx,
                    "start": round(float(s["start"]), 4),
                    "dur": round(float(s["duration"]), 4),
                    "voice": bool(s.get("has_voice")),
                    "bg": bool(s.get("has_bg")),
                    "speech": bool(s.get("has_speech")),
                    "v": int(s.get("voice_ver", 1)),
                    "vf": s.get("voice_file") or f"voice_{idx:05d}.mp3",
                })
        else:
            run_base = 0.0
            run_v0 = self.segments[0].get("v_start") if self.published > 0 else None
            cum_dur = 0.0
            for idx in range(self.published):
                s = self.segments[idx]
                if idx > 0 and s.get("discontinuity"):
                    run_base = cum_dur
                    run_v0 = s.get("v_start")
                if run_v0 is not None and s.get("v_start") is not None:
                    st_val = run_base + max(0.0, float(s["v_start"]) - float(run_v0))
                else:
                    st_val = float(s["start"])
                segments_audio.append({
                    "i": idx,
                    "start": round(st_val, 4),
                    "dur": round(float(s["duration"]), 4),
                    "voice": bool(s.get("has_voice")),
                    "bg": bool(s.get("has_bg")),
                    "speech": bool(s.get("has_speech")),
                    "v": int(s.get("voice_ver", 1)),
                    "vf": s.get("voice_file") or f"voice_{idx:05d}.mp3",
                })
                cum_dur += float(s["duration"])

        all_embedded_bg = (
            self.player_mode == "hls"
            and self.published > 0
            and all(bool(self.segments[idx].get("has_embedded_bg")) for idx in range(self.published))
        )
        all_silent = (
            not all_embedded_bg
            and self.player_mode == "hls"
            and self.published > 0
            and all(bool(self.segments[idx].get("has_bg")) for idx in range(self.published))
        )
        return {
            "id": self.id, "url": self.url, "referer": self.referer, "source_type": self.source_type,
            "time_offset": round(self.time_offset, 2),
            "status": self.status, "message": self.message,
            "error": self.error, "error_code": self.error_code, "warning": self.warning,
            "info": self.info, "options": asdict(self.opts),
            "language": self.language, "engine": self.active_engine,
            "engine_detail": self.active_engine_detail,
            "demucs": self.use_demucs,
            "vocal_separation": True,
            "separation_engine": self.separation_engine,
            "player_mode": self.player_mode,
            "youtube_id": self.youtube_id,
            "dual_audio": True,
            "embedded_bg_track": all_embedded_bg,
            "silent_video_track": all_silent,
            "voice_generation": self.voice_generation,
            "redubbing": bool(self.redub_task and not self.redub_task.done()),
            "segments_received": len(self.segments), "segments_done": done, "segments_total": est_total,
            "seg_stages": [f"{s['index']}:{s.get('stage') or s.get('status')}" for s in self.segments[:6]],
            "published": self.published, "published_duration": round(pub_dur, 2),
            "received_duration": round(sum(s["duration"] for s in self.segments), 2),
            "speed": speed, "cue_count": len(self.cues), "cues": self.cues[since:],
            "segments_audio": segments_audio,
            "logs": list(self.logs)[-15:],
            "playlist": f"/media/{self.id}/index.m3u8",
        }
