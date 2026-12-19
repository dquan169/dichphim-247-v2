"""Các tiện ích ffmpeg: cắt luồng thành đoạn, giải mã/ghép âm thanh, mux lại video."""
import asyncio
import json
import os
import subprocess
from pathlib import Path

import numpy as np

from . import config

SR = config.SAMPLE_RATE


def _parse_ffprobe_payload(payload: dict) -> dict:
    fmt = payload.get("format") or {}
    streams = payload.get("streams") or []
    v_stream = None
    a_stream = None
    for s in streams:
        ctype = (s.get("codec_type") or "").lower()
        disp = s.get("disposition") or {}
        if ctype == "video" and not disp.get("attached_pic") and v_stream is None:
            v_stream = s
        elif ctype == "audio" and a_stream is None:
            a_stream = s

    duration: float | None = None
    for cand in (
        fmt.get("duration"),
        (v_stream or {}).get("duration"),
        (a_stream or {}).get("duration"),
    ):
        try:
            val = float(cand)
            if val > 0 and val < 86400 * 7:
                duration = round(val, 2)
                break
        except (TypeError, ValueError):
            continue

    fmt_name = (fmt.get("format_name") or "").lower()
    is_live = bool("hls" in fmt_name and duration is None)
    return {
        "duration": duration,
        "has_video": v_stream is not None,
        "has_audio": a_stream is not None,
        "vcodec": (v_stream or {}).get("codec_name") or "",
        "acodec": (a_stream or {}).get("codec_name") or "",
        "height": int((v_stream or {}).get("height") or 0),
        "is_live": is_live,
    }


def probe_media_sync(target: str | Path, timeout: float = 15.0) -> dict:
    """Đọc thông tin luồng hình/tiếng bằng ffprobe cho tệp cục bộ hoặc URL media trực tiếp."""
    cmd = [
        "ffprobe", "-v", "error",
        "-show_format", "-show_streams",
        "-of", "json",
        str(target),
    ]
    try:
        res = subprocess.run(
            cmd,
            stdin=subprocess.DEVNULL,
            capture_output=True,
            timeout=timeout,
            check=False,
        )
    except FileNotFoundError as e:
        raise RuntimeError("Không tìm thấy công cụ ffprobe trên máy chủ.") from e
    except subprocess.TimeoutExpired as e:
        raise RuntimeError("ffprobe quá thời gian khi kiểm tra tệp/luồng media.") from e
    if res.returncode != 0:
        err = res.stderr.decode(errors="ignore").strip()[-600:]
        raise RuntimeError(f"ffprobe lỗi: {err or 'Không đọc được định dạng media.'}")
    try:
        payload = json.loads(res.stdout.decode(errors="ignore") or "{}")
    except json.JSONDecodeError as e:
        raise RuntimeError("ffprobe trả về dữ liệu không hợp lệ.") from e
    return _parse_ffprobe_payload(payload)


async def probe_media(target: str | Path, timeout: float = 15.0) -> dict:
    return await asyncio.to_thread(probe_media_sync, target, timeout)


async def run(cmd: list[str], input: bytes | None = None, timeout: float | None = 300) -> bytes:
    proc = await asyncio.create_subprocess_exec(
        *cmd,
        stdin=asyncio.subprocess.PIPE if input is not None else asyncio.subprocess.DEVNULL,
        stdout=asyncio.subprocess.PIPE,
        stderr=asyncio.subprocess.PIPE,
    )
    try:
        out, err = await asyncio.wait_for(proc.communicate(input), timeout)
    except asyncio.TimeoutError:
        proc.kill()
        await proc.wait()
        raise RuntimeError(f"{cmd[0]} quá thời gian")
    if proc.returncode != 0:
        raise RuntimeError(f"{cmd[0]} lỗi: {err.decode(errors='ignore')[-600:]}")
    return out


def _is_h264(vcodec: str | None) -> bool:
    vc = (vcodec or "").lower()
    return vc.startswith(("avc", "h264", "h.264"))


def _is_aac(acodec: str | None) -> bool:
    ac = (acodec or "").lower()
    return ac.startswith(("mp4a", "aac"))


def can_stream_copy_video(streams: list[dict]) -> bool:
    """Kiểm tra xem luồng video gốc đã là H.264 chuẩn <= 1080p chưa để dùng -c:v copy (nhanh gấp 20–50 lần, gần như 0% CPU)."""
    for s in streams:
        if s.get("has_video"):
            h = int(s.get("height") or 0)
            return _is_h264(s.get("vcodec")) and (h == 0 or h <= 1080)
    return False


def build_segmenter_cmd(
    streams: list[dict],
    out_dir: Path,
    chunk: int,
    is_live: bool,
    start_at: float = 0.0,
    segment_start_number: int = 0,
    csv_name: str = "segments.csv",
) -> list[str]:
    """Một tiến trình ffmpeg đọc luồng nguồn (VOD, live, link media trực tiếp hoặc tệp tải lên) và cắt thành các đoạn .ts đều nhau.
    Ưu tiên -c:v copy khi luồng gốc đã là H.264 (không mã hoá lại video -> giảm >95% tải CPU và tăng tốc 20x trên Render Free).
    Hỗ trợ tua nhanh bằng -ss trước -i (HTTP Range) để dịch tiếp đúng đoạn đang xem thay vì dịch lại từ 00:00.
    Nếu nguồn chỉ có âm thanh (MP3/M4A/WAV...), tự tạo nền hình đen nhẹ để trình phát HLS phát mượt kèm phụ đề.
    """
    seek_sec = max(0.0, float(start_at or 0.0)) if not is_live else 0.0
    cmd = ["ffmpeg", "-hide_banner", "-loglevel", "error", "-nostdin"]
    v_idx = a_idx = None
    for i, s in enumerate(streams):
        is_http = s["url"].startswith(("http://", "https://"))
        if is_http:
            headers = dict(s.get("headers") or {})
            ua = headers.pop("User-Agent", None) or headers.pop("user-agent", None)
            ref = headers.pop("Referer", None) or headers.pop("referer", None)
            if ua:
                cmd += ["-user_agent", ua]
            if ref:
                cmd += ["-referer", ref]
            # Chỉ giữ các header xác thực media (Cookie, Origin, Authorization), bỏ Sec-Fetch-Mode: navigate gây lỗi 403 trên CDN Bilibili
            keep = {
                k: v for k, v in headers.items()
                if v and k.lower() in ("cookie", "origin", "authorization")
            }
            hdr = "".join(f"{k}: {v}\r\n" for k, v in keep.items())
            if hdr:
                cmd += ["-headers", hdr]
            if "m3u8" not in (s.get("protocol") or ""):
                cmd += ["-reconnect", "1", "-reconnect_streamed", "1", "-reconnect_delay_max", "5"]
        if seek_sec > 1.0:
            cmd += ["-ss", f"{seek_sec:.3f}"]
        cmd += ["-i", s["url"]]
        if s.get("has_video") and v_idx is None:
            v_idx = i
        if s.get("has_audio") and (a_idx is None or a_idx == v_idx):
            a_idx = i

    audio_only = v_idx is None
    if audio_only:
        synth_idx = len(streams)
        cmd += ["-f", "lavfi", "-i", "color=c=0x10141d:s=854x480:r=10"]
        a_idx = 0 if a_idx is None else a_idx
        cmd += ["-map", f"{synth_idx}:v:0", "-map", f"{a_idx}:a:0", "-shortest"]
    else:
        a_idx = v_idx if a_idx is None else a_idx
        cmd += ["-map", f"{v_idx}:V:0", "-map", f"{a_idx}:a:0?"]

    if not is_live:
        cmd += ["-t", str(config.MAX_DURATION)]

    v_stream = streams[v_idx] if (v_idx is not None and v_idx < len(streams)) else {}
    a_stream = streams[a_idx] if a_idx < len(streams) else {}
    v_h = int(v_stream.get("height") or 0)
    copy_v = (not audio_only) and _is_h264(v_stream.get("vcodec")) and (v_h == 0 or v_h <= 1080)
    copy_a = _is_aac(a_stream.get("acodec"))

    if audio_only:
        cmd += [
            "-c:v", "libx264", "-preset", "ultrafast", "-tune", "stillimage",
            "-crf", "32", "-pix_fmt", "yuv420p", "-threads", "1",
            "-g", "30", "-keyint_min", "10",
            "-force_key_frames", f"expr:gte(t,n_forced*{chunk})", "-sc_threshold", "0",
        ]
    elif copy_v:
        cmd += ["-c:v", "copy"]
    else:
        enc_threads = "2" if (os.cpu_count() or 2) <= 2 else "3"
        cmd += [
            "-vf", f"scale=-2:'min({config.MAX_HEIGHT},ih)',format=yuv420p",
            "-c:v", "libx264", "-preset", config.X264_PRESET, "-tune", "zerolatency",
            "-crf", "26", "-threads", enc_threads,
            "-g", "60", "-keyint_min", "30",
            "-force_key_frames", f"expr:gte(t,n_forced*{chunk})", "-sc_threshold", "0",
        ]

    if copy_a:
        cmd += ["-c:a", "copy"]
    else:
        cmd += ["-c:a", "aac", "-b:a", "96k", "-ar", str(SR), "-ac", "2"]

    if seek_sec > 1.0:
        cmd += ["-avoid_negative_ts", "make_zero"]

    cmd += [
        "-muxdelay", "0", "-muxpreload", "0",
        "-f", "segment", "-segment_time", str(chunk), "-segment_format", "mpegts",
        "-segment_list", str(out_dir / csv_name), "-segment_list_type", "csv",
        "-segment_list_flags", "+live",
    ]
    if segment_start_number > 0:
        cmd += ["-segment_start_number", str(int(segment_start_number))]
    cmd.append(str(out_dir / "seg_%05d.ts"))
    return cmd


def build_ytdlp_pipe_cmd(url: str) -> list[str]:
    """Dùng chính yt-dlp đọc luồng có chữ ký/cookie phức tạp (YouTube/FB/TikTok) rồi đẩy ra stdout cho ffmpeg."""
    h = config.MAX_HEIGHT
    fmt = f"b[height<={h}][vcodec^=avc1]/b[height<={h}]/b/bv*[height<={h}][vcodec^=avc1]+ba/bv*[height<={h}]+ba/bv*+ba"
    cmd = [
        "yt-dlp", "--no-playlist", "--no-warnings", "--no-progress",
        "--js-runtimes", "node",
        "-f", fmt,
        "-o", "-",
    ]
    cookies_path = config.get_cookies_path()
    if cookies_path:
        cmd += ["--cookies", cookies_path]
    cmd.append(url)
    return cmd


def build_pipe_segmenter_cmd(
    out_dir: Path,
    chunk: int,
    is_live: bool,
    copy_video: bool = False,
    start_at: float = 0.0,
    segment_start_number: int = 0,
    csv_name: str = "segments.csv",
) -> list[str]:
    """Đọc luồng media trực tiếp từ stdin (do yt-dlp bơm vào) và cắt phân đoạn HLS."""
    seek_sec = max(0.0, float(start_at or 0.0)) if not is_live else 0.0
    enc_threads = "2" if (os.cpu_count() or 2) <= 2 else "3"
    cmd = [
        "ffmpeg", "-hide_banner", "-loglevel", "error",
        "-i", "pipe:0",
    ]
    if seek_sec > 1.0:
        cmd += ["-ss", f"{seek_sec:.3f}"]
    cmd += [
        "-map", "0:v:0", "-map", "0:a:0?",
    ]
    if not is_live:
        cmd += ["-t", str(config.MAX_DURATION)]
    if copy_video:
        cmd += ["-c:v", "copy", "-c:a", "aac", "-b:a", "96k", "-ar", str(SR), "-ac", "2"]
    else:
        cmd += [
            "-vf", f"scale=-2:'min({config.MAX_HEIGHT},ih)',format=yuv420p",
            "-c:v", "libx264", "-preset", config.X264_PRESET, "-tune", "zerolatency",
            "-crf", "26", "-threads", enc_threads,
            "-g", "60", "-keyint_min", "30",
            "-force_key_frames", f"expr:gte(t,n_forced*{chunk})", "-sc_threshold", "0",
            "-c:a", "aac", "-b:a", "96k", "-ar", str(SR), "-ac", "2",
        ]
    if seek_sec > 1.0:
        cmd += ["-avoid_negative_ts", "make_zero"]
    cmd += [
        "-muxdelay", "0", "-muxpreload", "0",
        "-f", "segment", "-segment_time", str(chunk), "-segment_format", "mpegts",
        "-segment_list", str(out_dir / csv_name), "-segment_list_type", "csv",
        "-segment_list_flags", "+live",
    ]
    if segment_start_number > 0:
        cmd += ["-segment_start_number", str(int(segment_start_number))]
    cmd.append(str(out_dir / "seg_%05d.ts"))
    return cmd


async def decode_audio(src: Path | bytes) -> np.ndarray:
    """Giải mã về PCM float32 stereo 44.1kHz, shape (n, 2)."""
    if isinstance(src, (bytes, bytearray)):
        out = await run(["ffmpeg", "-v", "error", "-i", "pipe:0", "-f", "f32le", "-ac", "2", "-ar", str(SR), "-"],
                        input=bytes(src))
    else:
        try:
            out = await run(["ffmpeg", "-v", "error", "-i", str(src), "-vn", "-map", "0:a:0",
                             "-f", "f32le", "-ac", "2", "-ar", str(SR), "-"])
        except RuntimeError:
            out = b""  # nguồn không có âm thanh
    return np.frombuffer(out, dtype=np.float32).reshape(-1, 2).copy()


async def encode_for_ai(pcm: np.ndarray) -> bytes:
    """Nén âm thanh mono 16kHz 32k mp3 để gửi cho AI (nhẹ, nhanh)."""
    return await run(["ffmpeg", "-v", "error", "-f", "f32le", "-ar", str(SR), "-ac", "2", "-i", "pipe:0",
                      "-ac", "1", "-ar", "16000", "-c:a", "libmp3lame", "-b:a", "32k", "-f", "mp3", "-"],
                     input=pcm.astype(np.float32).tobytes())


async def encode_for_ai_from_file(raw_ts: Path) -> bytes:
    """Trích trực tiếp âm thanh mono 16kHz 32k MP3 từ file đoạn .ts (không cần giải mã PCM trước → gửi Gemini ngay lập tức!)."""
    try:
        return await run([
            "ffmpeg", "-v", "error", "-i", str(raw_ts), "-vn", "-map", "0:a:0",
            "-ac", "1", "-ar", "16000", "-c:a", "libmp3lame", "-b:a", "32k", "-f", "mp3", "-",
        ])
    except RuntimeError:
        return b""


async def atempo(pcm: np.ndarray, tempo: float) -> np.ndarray:
    out = await run(["ffmpeg", "-v", "error", "-f", "f32le", "-ar", str(SR), "-ac", "2", "-i", "pipe:0",
                     "-filter:a", f"atempo={tempo:.4f}", "-f", "f32le", "-ac", "2", "-ar", str(SR), "-"],
                    input=pcm.astype(np.float32).tobytes())
    return np.frombuffer(out, dtype=np.float32).reshape(-1, 2).copy()


AI_FX_CHAINS = {
    "crisp": "highpass=f=95,equalizer=f=3200:t=q:w=1.6:g=2.4,acompressor=threshold=-16dB:ratio=2.4:attack=10:release=110",
    "review": "highpass=f=110,equalizer=f=2800:t=q:w=1.4:g=3.6,equalizer=f=180:t=q:w=1.2:g=1.8,acompressor=threshold=-18dB:ratio=3.5:attack=6:release=85",
    "review_fast": "highpass=f=115,equalizer=f=3100:t=q:w=1.4:g=4.0,equalizer=f=220:t=q:w=1.2:g=1.4,acompressor=threshold=-18dB:ratio=3.8:attack=5:release=75",
    "sweet": "highpass=f=85,equalizer=f=260:t=q:w=1.2:g=2.2,equalizer=f=5200:t=q:w=1.8:g=2.0,acompressor=threshold=-18dB:ratio=2.2:attack=14:release=140",
    "bright": "highpass=f=120,equalizer=f=3600:t=q:w=1.4:g=3.2,equalizer=f=6500:t=q:w=1.5:g=2.2,acompressor=threshold=-17dB:ratio=2.8:attack=8:release=95",
    "warm": "highpass=f=70,equalizer=f=170:t=q:w=1.1:g=3.4,equalizer=f=2600:t=q:w=1.5:g=1.6,acompressor=threshold=-17dB:ratio=2.6:attack=12:release=130",
    "chibi": f"asetrate={int(SR * 1.26)},aresample={SR},atempo=0.7937,highpass=f=140,equalizer=f=3800:t=q:w=1.5:g=2.5,acompressor=threshold=-17dB:ratio=2.5:attack=8:release=95",
    "cartoon": f"asetrate={int(SR * 1.38)},aresample={SR},atempo=0.7246,highpass=f=160,equalizer=f=4000:t=q:w=1.5:g=2.8,acompressor=threshold=-17dB:ratio=2.8:attack=7:release=90",
    "mystery": f"asetrate={int(SR * 0.90)},aresample={SR},atempo=1.1111,highpass=f=65,equalizer=f=150:t=q:w=1.0:g=4.0,lowpass=f=5200,aecho=0.85:0.78:42:0.18,acompressor=threshold=-18dB:ratio=3.0:attack=10:release=140",
    "robot": "highpass=f=180,lowpass=f=4200,flanger=delay=4:depth=2.5:regen=35:speed=2.2,equalizer=f=1800:t=q:w=1.2:g=4.0,acompressor=threshold=-18dB:ratio=3.6:attack=5:release=80",
    "digital": "highpass=f=180,lowpass=f=4200,flanger=delay=4:depth=2.5:regen=35:speed=2.2,equalizer=f=1800:t=q:w=1.2:g=4.0,acompressor=threshold=-18dB:ratio=3.6:attack=5:release=80",
    "gtts": "highpass=f=100,equalizer=f=3000:t=q:w=1.5:g=2.6,acompressor=threshold=-17dB:ratio=2.8:attack=8:release=95",
    "news": "highpass=f=105,equalizer=f=2400:t=q:w=1.5:g=2.8,equalizer=f=5500:t=q:w=1.8:g=1.4,acompressor=threshold=-16dB:ratio=3.0:attack=7:release=95",
    "trailer": f"asetrate={int(SR * 0.94)},aresample={SR},atempo=1.0638,highpass=f=55,equalizer=f=125:t=q:w=1.0:g=4.5,equalizer=f=2800:t=q:w=1.5:g=2.4,aecho=0.88:0.72:28:0.16,acompressor=threshold=-18dB:ratio=3.4:attack=8:release=120",
    "deep_king": f"asetrate={int(SR * 0.88)},aresample={SR},atempo=1.1364,highpass=f=60,equalizer=f=140:t=q:w=1.0:g=4.2,equalizer=f=2400:t=q:w=1.4:g=2.2,acompressor=threshold=-17dB:ratio=3.2:attack=8:release=115",
    "demon": f"asetrate={int(SR * 0.78)},aresample={SR},atempo=1.2821,highpass=f=50,lowpass=f=4200,equalizer=f=120:t=q:w=0.9:g=5.0,aecho=0.82:0.75:35:0.24,acompressor=threshold=-18dB:ratio=3.8:attack=6:release=110",
    "vibrato": "highpass=f=100,vibrato=f=7.2:d=0.62,equalizer=f=3000:t=q:w=1.5:g=2.8,acompressor=threshold=-17dB:ratio=2.8:attack=8:release=95",
    "asmr": "highpass=f=90,equalizer=f=190:t=q:w=1.1:g=2.6,equalizer=f=6800:t=q:w=1.6:g=3.4,acompressor=threshold=-22dB:ratio=2.0:attack=16:release=160",
    "teen": f"asetrate={int(SR * 1.08)},aresample={SR},atempo=0.9259,highpass=f=115,equalizer=f=3600:t=q:w=1.5:g=2.6,acompressor=threshold=-17dB:ratio=2.5:attack=9:release=100",
    "elder_f": f"asetrate={int(SR * 0.93)},aresample={SR},atempo=1.0753,highpass=f=85,lowpass=f=6200,equalizer=f=240:t=q:w=1.2:g=2.6,acompressor=threshold=-18dB:ratio=2.4:attack=12:release=135",
    "elder_m": f"asetrate={int(SR * 0.87)},aresample={SR},atempo=1.1494,highpass=f=65,lowpass=f=5400,equalizer=f=180:t=q:w=1.1:g=3.6,acompressor=threshold=-18dB:ratio=2.6:attack=12:release=140",
    "sarcastic": "highpass=f=130,equalizer=f=2600:t=q:w=1.3:g=4.0,equalizer=f=4800:t=q:w=1.5:g=2.2,acompressor=threshold=-18dB:ratio=3.6:attack=5:release=80",
    "zen": "highpass=f=75,lowpass=f=7200,equalizer=f=210:t=q:w=1.1:g=2.8,aecho=0.90:0.65:22:0.12,acompressor=threshold=-20dB:ratio=2.1:attack=16:release=170",
    "reporter": "highpass=f=140,lowpass=f=7500,equalizer=f=2900:t=q:w=1.3:g=3.8,acompressor=threshold=-18dB:ratio=3.6:attack=5:release=80",
    "narrator": "highpass=f=72,equalizer=f=165:t=q:w=1.1:g=3.2,equalizer=f=2900:t=q:w=1.5:g=2.2,acompressor=threshold=-17dB:ratio=2.8:attack=10:release=125",
    "southern": "highpass=f=88,equalizer=f=280:t=q:w=1.2:g=2.4,equalizer=f=3400:t=q:w=1.5:g=2.2,acompressor=threshold=-17dB:ratio=2.4:attack=11:release=120",
}


async def decode_audio_with_fx(
    src: bytes,
    ai_fx: str | None = None,
    tempo: float | None = None,
) -> np.ndarray:
    """Gộp giải mã MP3 + hiệu ứng CapCut AI + chỉnh tốc độ atempo vào DUY NHẤT 1 tiến trình ffmpeg (giảm 2–3 lần số tiến trình/câu)."""
    if not src:
        return np.zeros((0, 2), np.float32)
    filters: list[str] = []
    if ai_fx:
        flt = AI_FX_CHAINS.get(ai_fx, AI_FX_CHAINS["crisp"])
        if "asetrate=" in flt:
            filters.append(f"aresample={SR}")
        filters.append(flt)
    if tempo is not None and abs(tempo - 1.0) > 0.02:
        t_val = max(0.5, min(2.0, float(tempo)))
        filters.append(f"atempo={t_val:.4f}")
    cmd = ["ffmpeg", "-v", "error", "-i", "pipe:0"]
    if filters:
        cmd += ["-filter:a", ",".join(filters)]
    cmd += ["-f", "f32le", "-ac", "2", "-ar", str(SR), "-"]
    out = await run(cmd, input=bytes(src))
    return np.frombuffer(out, dtype=np.float32).reshape(-1, 2).copy()


async def apply_ai_voice_fx(pcm: np.ndarray, mode: str = "crisp") -> np.ndarray:
    """Xử lý âm sắc chuyên sâu theo bộ giọng AI & CapCut (Review phim, Chị Google, Ngọt ngào, Hoạt bát,
    Chàng trai ấm áp, Em bé Chibi, Sóc chuột hoạt hình, Đêm khuya ma mị, Robot kỹ thuật số).
    """
    if len(pcm) == 0:
        return pcm
    flt = AI_FX_CHAINS.get(mode, AI_FX_CHAINS["crisp"])
    out = await run(["ffmpeg", "-v", "error", "-f", "f32le", "-ar", str(SR), "-ac", "2", "-i", "pipe:0",
                     "-filter:a", flt, "-f", "f32le", "-ac", "2", "-ar", str(SR), "-"],
                    input=pcm.astype(np.float32).tobytes())
    return np.frombuffer(out, dtype=np.float32).reshape(-1, 2).copy()


async def video_start_time(path: Path) -> float:
    out = await run(["ffprobe", "-v", "error", "-select_streams", "v:0", "-show_entries", "stream=start_time",
                     "-of", "json", str(path)])
    try:
        return float(json.loads(out)["streams"][0]["start_time"])
    except Exception:
        return 0.0


async def stream_start_times(path: Path) -> tuple[float, float | None]:
    """Đọc start_time của cả video và audio trong 1 lần gọi ffprobe để đồng bộ chính xác sau khi tua nhanh -ss."""
    out = await run([
        "ffprobe", "-v", "error",
        "-show_entries", "stream=codec_type,start_time",
        "-of", "json", str(path),
    ])
    v_start = 0.0
    a_start: float | None = None
    try:
        for s in json.loads(out).get("streams") or []:
            ctype = (s.get("codec_type") or "").lower()
            st = s.get("start_time")
            if st is None:
                continue
            val = float(st)
            if ctype == "video" and v_start == 0.0:
                v_start = val
            elif ctype == "audio" and a_start is None:
                a_start = val
    except Exception:
        pass
    return v_start, a_start


async def mux(raw_ts: Path, pcm: np.ndarray, out_ts: Path, start: float | None = None) -> float:
    """Giữ nguyên hình (copy), ghép kênh âm thanh nền/gốc; giữ timestamp liên tục cho HLS."""
    if start is None:
        start = await video_start_time(raw_ts)
    await run([
        "ffmpeg", "-v", "error", "-y", "-copyts",
        "-i", str(raw_ts),
        "-f", "f32le", "-ar", str(SR), "-ac", "2", "-itsoffset", f"{start:.6f}", "-i", "pipe:0",
        "-map", "0:v:0", "-map", "1:a:0", "-c:v", "copy",
        "-c:a", "aac", "-b:a", "96k",
        "-muxdelay", "0", "-muxpreload", "0", "-f", "mpegts", str(out_ts),
    ], input=pcm.astype(np.float32).tobytes())
    return start


async def mux_silent(raw_ts: Path, duration: float, out_ts: Path, start: float | None = None) -> float:
    """Ghép siêu tốc luồng âm thanh tĩnh siêu nhẹ (16k mono AAC từ anullsrc) vào video -c:v copy:
    không tốn RAM tạo PCM, không truyền pipe 5MB, mã hoá nhanh gấp 8 lần & giảm ~250KB tải về trên điện thoại/đoạn!
    """
    if start is None:
        start = await video_start_time(raw_ts)
    dur = max(0.2, float(duration))
    await run([
        "ffmpeg", "-v", "error", "-y", "-copyts",
        "-i", str(raw_ts),
        "-f", "lavfi", "-t", f"{dur + 0.5:.3f}", "-itsoffset", f"{start:.6f}",
        "-i", "anullsrc=r=24000:cl=mono",
        "-map", "0:v:0", "-map", "1:a:0", "-c:v", "copy",
        "-c:a", "aac", "-b:a", "16k", "-ac", "1", "-ar", "24000", "-shortest",
        "-muxdelay", "0", "-muxpreload", "0", "-f", "mpegts", str(out_ts),
    ])
    return start


async def encode_mp3(pcm: np.ndarray, out_path: Path, mono: bool = False, bitrate: str = "48k") -> None:
    """Xuất nhanh kênh âm thanh riêng (thuyết minh hoặc nền) ra MP3 nhẹ để trình duyệt trộn âm lượng trực tiếp."""
    tmp = out_path.with_suffix(".mp3.tmp")
    ac = "1" if mono else "2"
    ar = "24000" if mono else str(SR)
    await run([
        "ffmpeg", "-v", "error", "-y",
        "-f", "f32le", "-ar", str(SR), "-ac", "2", "-i", "pipe:0",
        "-ac", ac, "-ar", ar, "-c:a", "libmp3lame", "-b:a", bitrate,
        "-f", "mp3", str(tmp),
    ], input=pcm.astype(np.float32).tobytes())
    tmp.replace(out_path)


def trim_silence(pcm: np.ndarray, thresh: float = 0.004, pad: float = 0.015) -> np.ndarray:
    if len(pcm) == 0:
        return pcm
    amp = np.abs(pcm).max(axis=1)
    idx = np.where(amp > thresh)[0]
    if len(idx) == 0:
        return pcm[:0]
    p_lead = int(pad * SR)
    p_tail = int(max(pad, 0.03) * SR)
    return pcm[max(0, idx[0] - p_lead): min(len(pcm), idx[-1] + p_tail)].copy()


def master_voice_pcm(voice: np.ndarray, target_rms: float = 0.20, peak_limit: float = 0.94) -> np.ndarray:
    """Chuẩn hoá độ lớn giọng thuyết minh chuẩn phát thanh (-14 dB RMS hoạt động) với soft-limiter mượt,
    đảm bảo tiếng thuyết minh luôn rõ nét, nổi trội hơn hẳn âm thanh nền mà không bị rè/vỡ tiếng.
    """
    if len(voice) == 0:
        return voice
    amp = np.abs(voice).max(axis=1)
    active = amp > 0.012
    if not np.any(active):
        return voice
    active_rms = float(np.sqrt(np.mean(voice[active] ** 2)))
    if active_rms < 1e-4:
        return voice
    gain = float(np.clip(target_rms / active_rms, 0.95, 3.2))
    out = (voice * gain).astype(np.float32)
    # Soft-knee tanh limiter giữ độ ấm và tránh vỡ tiếng khi kéo âm lượng lớn
    pk = float(np.abs(out).max())
    if pk > peak_limit:
        drive = 1.0 / peak_limit
        out = (np.tanh(out * drive) * peak_limit).astype(np.float32)
    return out


def fade_out(pcm: np.ndarray, seconds: float = 0.08) -> np.ndarray:
    n = min(len(pcm), int(seconds * SR))
    if n > 0:
        w = 0.5 * (1.0 + np.cos(np.linspace(0, np.pi, n, dtype=np.float32)))
        pcm[-n:] *= w[:, None]
    return pcm


def shape_voice_clip(pcm: np.ndarray, fade_in_s: float = 0.012, fade_out_s: float = 0.042) -> np.ndarray:
    """Vuốt mượt đầu và cuối mỗi câu thoại thuyết minh bằng đường cong cosine để không bị gắt hoặc khựng."""
    if len(pcm) == 0:
        return pcm
    out = pcm.copy()
    n_in = min(len(out) // 3, int(fade_in_s * SR))
    if n_in > 0:
        w_in = 0.5 * (1.0 - np.cos(np.linspace(0, np.pi, n_in, dtype=np.float32)))
        out[:n_in] *= w_in[:, None]
    n_out = min(len(out) // 2, int(fade_out_s * SR))
    if n_out > 0:
        w_out = 0.5 * (1.0 + np.cos(np.linspace(0, np.pi, n_out, dtype=np.float32)))
        out[-n_out:] *= w_out[:, None]
    return out


def duck(audio: np.ndarray, spans: list[tuple[float, float]], level: float = 0.28) -> np.ndarray:
    """Giảm mượt âm thanh gốc trong các khoảng có lời thoại để giọng thuyết minh nổi bật rõ ràng."""
    n = len(audio)
    env = np.ones(n, dtype=np.float32)
    for s, e in spans:
        a, b = max(0, int((s - 0.14) * SR)), min(n, int((e + 0.18) * SR))
        env[a:b] = level
    k = int(0.14 * SR)
    if n > k > 0:
        c = np.cumsum(np.concatenate([[0], env]), dtype=np.float64)
        sm = (c[k:] - c[:-k]) / k
        env[k // 2: k // 2 + len(sm)] = sm.astype(np.float32)
    return audio * env[:, None]


def align_lip_sync_span(audio: np.ndarray, start: float, end: float, dur: float) -> tuple[float, float]:
    """Căn chỉnh mốc mở/đóng khẩu hình [start, end] theo năng lượng khởi phát giọng nói thực tế trong PCM.
    Loại bỏ khoảng lặng thừa ở đầu/cuối mốc AI trả về (tối đa ±0.22s) để giọng thuyết minh khớp sát khẩu hình.
    """
    st = max(0.0, min(float(start), dur))
    en = max(st + 0.28, min(float(end), dur))
    if audio is None or len(audio) < int(0.1 * SR):
        return round(st, 3), round(en, 3)

    n = len(audio)
    pad = 0.08
    w0 = max(0, int((st - pad) * SR))
    w1 = min(n, int((en + pad) * SR))
    if w1 - w0 < int(0.12 * SR):
        return round(st, 3), round(en, 3)

    seg = audio[w0:w1]
    mid = (0.5 * (seg[:, 0] + seg[:, 1])).astype(np.float32)
    # Lọc nhấn tần số cao nhẹ (pre-emphasis) để tách phụ âm giọng nói khỏi tiếng trầm/nhạc nền
    emph = np.empty_like(mid)
    emph[0] = mid[0]
    emph[1:] = mid[1:] - 0.92 * mid[:-1]

    hop = max(1, int(0.015 * SR))  # khung 15ms
    n_frames = len(emph) // hop
    if n_frames < 4:
        return round(st, 3), round(en, 3)
    frames = emph[: n_frames * hop].reshape(n_frames, hop)
    rms = np.sqrt(np.mean(frames * frames, axis=1))
    pk = float(rms.max())
    if pk < 0.008:
        return round(st, 3), round(en, 3)

    # Chỉ tinh chỉnh trong vùng lân cận quanh mốc gốc
    thresh = max(0.009, pk * 0.16)
    active = np.where(rms >= thresh)[0]
    if len(active) == 0:
        return round(st, 3), round(en, 3)

    t_base = w0 / SR
    det_st = t_base + active[0] * (hop / SR)
    det_en = t_base + (active[-1] + 1) * (hop / SR)

    new_st = det_st if abs(det_st - st) <= 0.22 else st
    new_en = det_en if abs(det_en - en) <= 0.22 else en
    new_st = max(0.0, min(new_st, dur - 0.28))
    new_en = max(new_st + 0.28, min(new_en, dur))
    return round(new_st, 3), round(new_en, 3)
