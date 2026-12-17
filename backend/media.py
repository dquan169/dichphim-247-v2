"""Các tiện ích ffmpeg: cắt luồng thành đoạn, giải mã/ghép âm thanh, mux lại video."""
import asyncio
import json
import os
from pathlib import Path

import numpy as np

from . import config

SR = config.SAMPLE_RATE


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


def build_segmenter_cmd(streams: list[dict], out_dir: Path, chunk: int, is_live: bool) -> list[str]:
    """Một tiến trình ffmpeg đọc luồng nguồn (VOD hoặc live) và cắt thành các đoạn .ts đều nhau."""
    cmd = ["ffmpeg", "-hide_banner", "-loglevel", "error", "-nostdin"]
    v_idx = a_idx = None
    for i, s in enumerate(streams):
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
        if "m3u8" not in (s.get("protocol") or "") and s["url"].startswith("http"):
            cmd += ["-reconnect", "1", "-reconnect_streamed", "1", "-reconnect_delay_max", "5"]
        cmd += ["-i", s["url"]]
        if s["has_video"] and v_idx is None:
            v_idx = i
        if s["has_audio"] and (a_idx is None or a_idx == v_idx):
            a_idx = i
    v_idx = 0 if v_idx is None else v_idx
    a_idx = v_idx if a_idx is None else a_idx
    cmd += ["-map", f"{v_idx}:v:0", "-map", f"{a_idx}:a:0?"]
    if not is_live:
        cmd += ["-t", str(config.MAX_DURATION)]
    enc_threads = "2" if (os.cpu_count() or 2) <= 2 else "3"
    cmd += [
        "-vf", f"scale=-2:'min({config.MAX_HEIGHT},ih)',format=yuv420p",
        "-c:v", "libx264", "-preset", "superfast", "-crf", "24", "-threads", enc_threads,
        "-g", "60", "-keyint_min", "30",
        "-force_key_frames", f"expr:gte(t,n_forced*{chunk})", "-sc_threshold", "0",
        "-c:a", "aac", "-b:a", "128k", "-ar", str(SR), "-ac", "2",
        "-muxdelay", "0", "-muxpreload", "0",
        "-f", "segment", "-segment_time", str(chunk), "-segment_format", "mpegts",
        "-segment_list", str(out_dir / "segments.csv"), "-segment_list_type", "csv",
        "-segment_list_flags", "+live",
        str(out_dir / "seg_%05d.ts"),
    ]
    return cmd


def build_ytdlp_pipe_cmd(url: str) -> list[str]:
    """Dùng chính yt-dlp đọc luồng có chữ ký/cookie phức tạp (YouTube/FB/TikTok) rồi đẩy ra stdout cho ffmpeg."""
    h = config.MAX_HEIGHT
    fmt = f"b[height<={h}]/b/bv*[height<={h}]+ba/bv*+ba"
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


def build_pipe_segmenter_cmd(out_dir: Path, chunk: int, is_live: bool) -> list[str]:
    """Đọc luồng media trực tiếp từ stdin (do yt-dlp bơm vào) và cắt phân đoạn HLS."""
    enc_threads = "2" if (os.cpu_count() or 2) <= 2 else "3"
    cmd = [
        "ffmpeg", "-hide_banner", "-loglevel", "error",
        "-i", "pipe:0",
        "-map", "0:v:0", "-map", "0:a:0?",
    ]
    if not is_live:
        cmd += ["-t", str(config.MAX_DURATION)]
    cmd += [
        "-vf", f"scale=-2:'min({config.MAX_HEIGHT},ih)',format=yuv420p",
        "-c:v", "libx264", "-preset", "superfast", "-crf", "24", "-threads", enc_threads,
        "-g", "60", "-keyint_min", "30",
        "-force_key_frames", f"expr:gte(t,n_forced*{chunk})", "-sc_threshold", "0",
        "-c:a", "aac", "-b:a", "128k", "-ar", str(SR), "-ac", "2",
        "-muxdelay", "0", "-muxpreload", "0",
        "-f", "segment", "-segment_time", str(chunk), "-segment_format", "mpegts",
        "-segment_list", str(out_dir / "segments.csv"), "-segment_list_type", "csv",
        "-segment_list_flags", "+live",
        str(out_dir / "seg_%05d.ts"),
    ]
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
    """Nén âm thanh mono 16kHz mp3 để gửi cho AI (nhẹ, nhanh)."""
    return await run(["ffmpeg", "-v", "error", "-f", "f32le", "-ar", str(SR), "-ac", "2", "-i", "pipe:0",
                      "-ac", "1", "-ar", "16000", "-c:a", "libmp3lame", "-b:a", "48k", "-f", "mp3", "-"],
                     input=pcm.astype(np.float32).tobytes())


async def atempo(pcm: np.ndarray, tempo: float) -> np.ndarray:
    out = await run(["ffmpeg", "-v", "error", "-f", "f32le", "-ar", str(SR), "-ac", "2", "-i", "pipe:0",
                     "-filter:a", f"atempo={tempo:.4f}", "-f", "f32le", "-ac", "2", "-ar", str(SR), "-"],
                    input=pcm.astype(np.float32).tobytes())
    return np.frombuffer(out, dtype=np.float32).reshape(-1, 2).copy()


async def apply_ai_voice_fx(pcm: np.ndarray, mode: str = "crisp") -> np.ndarray:
    """Xử lý âm sắc chuyên sâu theo bộ giọng AI & CapCut (Review phim, Chị Google, Ngọt ngào, Hoạt bát,
    Chàng trai ấm áp, Em bé Chibi, Sóc chuột hoạt hình, Đêm khuya ma mị, Robot kỹ thuật số).
    """
    if len(pcm) == 0:
        return pcm
    chains = {
        "crisp": "highpass=f=95,equalizer=f=3200:t=q:w=1.6:g=2.4,acompressor=threshold=-16dB:ratio=2.4:attack=10:release=110",
        "review": "highpass=f=110,equalizer=f=2800:t=q:w=1.4:g=3.6,equalizer=f=180:t=q:w=1.2:g=1.8,acompressor=threshold=-18dB:ratio=3.5:attack=6:release=85",
        "sweet": "highpass=f=85,equalizer=f=260:t=q:w=1.2:g=2.2,equalizer=f=5200:t=q:w=1.8:g=2.0,acompressor=threshold=-18dB:ratio=2.2:attack=14:release=140",
        "bright": "highpass=f=120,equalizer=f=3600:t=q:w=1.4:g=3.2,equalizer=f=6500:t=q:w=1.5:g=2.2,acompressor=threshold=-17dB:ratio=2.8:attack=8:release=95",
        "warm": "highpass=f=70,equalizer=f=170:t=q:w=1.1:g=3.4,equalizer=f=2600:t=q:w=1.5:g=1.6,acompressor=threshold=-17dB:ratio=2.6:attack=12:release=130",
        "chibi": f"asetrate={int(SR * 1.26)},aresample={SR},atempo=0.7937,highpass=f=140,equalizer=f=3800:t=q:w=1.5:g=2.5,acompressor=threshold=-17dB:ratio=2.5:attack=8:release=95",
        "cartoon": f"asetrate={int(SR * 1.38)},aresample={SR},atempo=0.7246,highpass=f=160,equalizer=f=4000:t=q:w=1.5:g=2.8,acompressor=threshold=-17dB:ratio=2.8:attack=7:release=90",
        "mystery": f"asetrate={int(SR * 0.90)},aresample={SR},atempo=1.1111,highpass=f=65,equalizer=f=150:t=q:w=1.0:g=4.0,lowpass=f=5200,aecho=0.85:0.78:42:0.18,acompressor=threshold=-18dB:ratio=3.0:attack=10:release=140",
        "robot": "highpass=f=180,lowpass=f=4200,flanger=delay=4:depth=2.5:regen=35:speed=2.2,equalizer=f=1800:t=q:w=1.2:g=4.0,acompressor=threshold=-18dB:ratio=3.6:attack=5:release=80",
        "digital": "highpass=f=180,lowpass=f=4200,flanger=delay=4:depth=2.5:regen=35:speed=2.2,equalizer=f=1800:t=q:w=1.2:g=4.0,acompressor=threshold=-18dB:ratio=3.6:attack=5:release=80",
        "gtts": "highpass=f=100,equalizer=f=3000:t=q:w=1.5:g=2.6,acompressor=threshold=-17dB:ratio=2.8:attack=8:release=95",
    }
    flt = chains.get(mode, chains["crisp"])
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


async def mux(raw_ts: Path, pcm: np.ndarray, out_ts: Path, start: float | None = None) -> float:
    """Giữ nguyên hình (copy), ghép kênh âm thanh nền/gốc; giữ timestamp liên tục cho HLS."""
    if start is None:
        start = await video_start_time(raw_ts)
    await run([
        "ffmpeg", "-v", "error", "-y", "-copyts",
        "-i", str(raw_ts),
        "-f", "f32le", "-ar", str(SR), "-ac", "2", "-itsoffset", f"{start:.6f}", "-i", "pipe:0",
        "-map", "0:v:0", "-map", "1:a:0", "-c:v", "copy",
        "-c:a", "aac", "-b:a", "160k",
        "-muxdelay", "0", "-muxpreload", "0", "-f", "mpegts", str(out_ts),
    ], input=pcm.astype(np.float32).tobytes())
    return start


async def encode_mp3(pcm: np.ndarray, out_path: Path, mono: bool = False, bitrate: str = "64k") -> None:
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
