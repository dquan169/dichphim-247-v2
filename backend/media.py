"""Các tiện ích media siêu tốc: PyAV in-process (giải mã/lọc âm thanh/nén MP3 không spawn subprocess)
kèm dự phòng ffmpeg, cắt luồng copy H.264 giữ nguyên 100% chất lượng hình ảnh gốc & phân đoạn thích ứng khởi phát nhanh.
"""
import asyncio
import ctypes
import gc
import io
import json
import logging
import os
import subprocess
from pathlib import Path

import numpy as np

from . import config

try:
    import av  # type: ignore
    _HAS_AV = True
except Exception:
    av = None
    _HAS_AV = False

log = logging.getLogger("dichphim.media")
SR = config.SAMPLE_RATE
VOICE_SR = config.VOICE_SAMPLE_RATE

_CPU_SEM: asyncio.Semaphore | None = None
_CPU_SEM_LOOP = None
_LIBC = None


def _get_libc():
    global _LIBC
    if _LIBC is None:
        try:
            _LIBC = ctypes.CDLL("libc.so.6")
        except Exception:
            _LIBC = False
    return _LIBC or None


def get_memory_mb() -> tuple[float, float]:
    """Trả về (VmRSS_MB, VmHWM_MB) thực tế của tiến trình Python hiện tại trên Linux."""
    rss = hwm = 0.0
    try:
        with open("/proc/self/status", "r", encoding="utf-8", errors="ignore") as f:
            for line in f:
                if line.startswith("VmRSS:"):
                    rss = int(line.split()[1]) / 1024.0
                elif line.startswith("VmHWM:"):
                    hwm = int(line.split()[1]) / 1024.0
    except Exception:
        pass
    return round(rss, 1), round(hwm, 1)


def trim_memory(collect_gc: bool = True) -> None:
    """Thu gom rác Python và gọi glibc malloc_trim(0) để trả ngay bộ nhớ heap C (PyAV/numpy) về hệ điều hành."""
    if collect_gc:
        gc.collect()
    libc = _get_libc()
    if libc is not None:
        try:
            libc.malloc_trim(0)
        except Exception:
            pass


def get_cpu_sem() -> asyncio.Semaphore:
    """Giới hạn số tác vụ CPU nặng (giải mã/tách giọng/nén MP3) chạy song song để tránh nghẽn container ít nhân."""
    global _CPU_SEM, _CPU_SEM_LOOP
    loop = asyncio.get_running_loop()
    if _CPU_SEM is None or _CPU_SEM_LOOP is not loop:
        _CPU_SEM = asyncio.Semaphore(max(1, config.CPU_CONCURRENCY))
        _CPU_SEM_LOOP = loop
    return _CPU_SEM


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


def _sanitize_header_val(val: str | None) -> str:
    """Loại bỏ ký tự xuống dòng để tránh chèn header giả khi truyền cho ffmpeg/ffprobe/yt-dlp."""
    return str(val or "").replace("\r", " ").replace("\n", " ").strip()


def _ffmpeg_http_header_args(headers: dict | None, *, include_accept: bool = False) -> list[str]:
    """Tạo danh sách cờ HTTP header sạch cho ffmpeg/ffprobe từ dict headers."""
    if not headers:
        return []
    args: list[str] = []
    h = dict(headers)
    ua = _sanitize_header_val(h.pop("User-Agent", None) or h.pop("user-agent", None))
    ref = _sanitize_header_val(h.pop("Referer", None) or h.pop("referer", None))
    if ua:
        args += ["-user_agent", ua]
    if ref:
        args += ["-referer", ref]
    allowed = ("cookie", "origin", "authorization", "accept") if include_accept else ("cookie", "origin", "authorization")
    keep = {
        k: _sanitize_header_val(v)
        for k, v in h.items()
        if v and k.lower() in allowed and _sanitize_header_val(v)
    }
    hdr = "".join(f"{k}: {v}\r\n" for k, v in keep.items())
    if hdr:
        args += ["-headers", hdr]
    return args


def probe_media_sync(target: str | Path, timeout: float = 15.0, headers: dict | None = None) -> dict:
    """Đọc thông tin luồng hình/tiếng bằng ffprobe cho tệp cục bộ hoặc URL media trực tiếp."""
    target_str = str(target)
    cmd = ["ffprobe", "-v", "error"]
    if target_str.startswith(("http://", "https://")):
        rw_us = str(int(max(4.0, min(timeout, 25.0)) * 1_000_000))
        cmd += ["-rw_timeout", rw_us]
        cmd += _ffmpeg_http_header_args(headers, include_accept=True)
    cmd += [
        "-show_format", "-show_streams",
        "-of", "json",
        target_str,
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


async def probe_media(target: str | Path, timeout: float = 15.0, headers: dict | None = None) -> dict:
    return await asyncio.to_thread(probe_media_sync, target, timeout, headers)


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


def _is_ts_copyable_audio(acodec: str | None) -> bool:
    """Các định dạng âm thanh tương thích trực tiếp với MPEG-TS để dùng -c:a copy không cần mã hoá lại."""
    ac = (acodec or "").lower()
    return ac.startswith(("mp4a", "aac", "mp3", "ac3", "ac-3", "eac3", "ec-3"))


def can_stream_copy_video(streams: list[dict]) -> bool:
    """Kiểm tra luồng video gốc có phải H.264 không để dùng -c:v copy ở MỌI độ phân giải
    (nhanh gấp 20–50 lần, gần như 0% CPU, giữ nguyên 100% độ phân giải & bitrate gốc).
    """
    for s in streams:
        if s.get("has_video"):
            return _is_h264(s.get("vcodec"))
    return False


def steady_chunk_seconds(chunk: int, is_live: bool = False) -> int:
    """Độ dài đoạn ổn định sau giai đoạn khởi phát nhanh (12s giúp mốc thời gian Gemini chuẩn xác, không bị trễ ở nửa cuối đoạn và cực nhẹ RAM)."""
    c = int(min(30, max(6, chunk)))
    if is_live:
        return c
    if c <= 12:
        return 12
    return c


def build_adaptive_segment_times(chunk: int, max_duration: float | None = None) -> str:
    """Phân đoạn thích ứng cho VOD: đoạn 1 ngắn 8s để phát ngay tức thì, từ đoạn 2 trở đi dài 12s
    (hoặc theo tuỳ chọn người dùng) giúp vừa nhanh vừa giữ mốc phụ đề/thuyết minh bám sát khẩu hình.
    """
    c = int(min(30, max(6, chunk)))
    first = min(8, c)
    steady = steady_chunk_seconds(c, is_live=False)
    cap = float(config.MAX_DURATION)
    if max_duration and max_duration > 0:
        cap = min(cap, max(60.0, float(max_duration) + 60.0))

    pts: list[int] = [first]
    cur = first
    if steady >= 15 and cur + 12 < cap:
        cur += 12
        pts.append(cur)
    while cur + steady < cap:
        cur += steady
        pts.append(cur)
    return ",".join(str(p) for p in pts)


def build_segmenter_cmd(
    streams: list[dict],
    out_dir: Path,
    chunk: int,
    is_live: bool,
    start_at: float = 0.0,
    segment_start_number: int = 0,
    csv_name: str = "segments.csv",
    max_duration: float | None = None,
) -> list[str]:
    """Một tiến trình ffmpeg đọc luồng nguồn (VOD, live, link media trực tiếp hoặc tệp tải lên) và cắt thành các đoạn .ts.
    Luôn ưu tiên -c:v copy khi luồng gốc là H.264 ở MỌI độ phân giải (giữ nguyên 100% chất lượng gốc, nhanh gấp 20–50 lần).
    Hỗ trợ phân đoạn thích ứng khởi phát nhanh (8s → 12s → 15s) trên VOD và tua nhanh -ss trước -i (HTTP Range).
    """
    seek_sec = max(0.0, float(start_at or 0.0)) if not is_live else 0.0
    cmd = ["ffmpeg", "-hide_banner", "-loglevel", "error", "-nostdin"]
    if config._IS_RENDER:
        cmd += ["-probesize", "1000000", "-analyzeduration", "1000000"]
    v_idx = a_idx = None
    for i, s in enumerate(streams):
        is_http = s["url"].startswith(("http://", "https://"))
        if is_http:
            # Chỉ giữ các header xác thực media (User-Agent, Referer, Cookie, Origin, Authorization),
            # bỏ Sec-Fetch-Mode: navigate gây lỗi 403 trên CDN Bilibili
            cmd += ["-rw_timeout", "12000000", "-fflags", "+discardcorrupt"]
            cmd += _ffmpeg_http_header_args(s.get("headers"), include_accept=False)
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
    copy_v = (not audio_only) and _is_h264(v_stream.get("vcodec"))
    copy_a = _is_ts_copyable_audio(a_stream.get("acodec"))

    if audio_only:
        cmd += [
            "-c:v", "libx264", "-preset", "ultrafast", "-tune", "stillimage",
            "-crf", "32", "-pix_fmt", "yuv420p", "-threads", "1",
            "-g", "20", "-keyint_min", "10", "-sc_threshold", "0",
        ]
    elif copy_v:
        cmd += ["-c:v", "copy"]
    else:
        enc_threads = "1" if os.getenv("RENDER") else ("2" if (os.cpu_count() or 2) <= 2 else "3")
        cmd += [
            "-vf", f"scale=-2:'min({config.MAX_HEIGHT},ih)',format=yuv420p",
            "-c:v", "libx264", "-preset", config.X264_PRESET, "-tune", "zerolatency",
            "-crf", "24", "-threads", enc_threads,
            "-g", "60", "-keyint_min", "30", "-sc_threshold", "0",
        ]

    if copy_a:
        cmd += ["-c:a", "copy"]
    else:
        cmd += ["-c:a", "aac", "-b:a", "96k", "-ar", str(SR), "-ac", "2"]

    if seek_sec > 1.0:
        cmd += ["-avoid_negative_ts", "make_zero"]

    cmd += ["-muxdelay", "0", "-muxpreload", "0", "-f", "segment"]
    if not is_live:
        rem_dur = max(60.0, float(max_duration) - seek_sec) if (max_duration and max_duration > 0) else None
        cmd += ["-segment_times", build_adaptive_segment_times(chunk, max_duration=rem_dur)]
    else:
        cmd += ["-segment_time", str(chunk)]
    cmd += [
        "-segment_format", "mpegts",
        "-segment_list", str(out_dir / csv_name), "-segment_list_type", "csv",
        "-segment_list_flags", "+live",
    ]
    if segment_start_number > 0:
        cmd += ["-segment_start_number", str(int(segment_start_number))]
    cmd.append(str(out_dir / "seg_%05d.ts"))
    return cmd


def build_ytdlp_pipe_cmd(url: str, referer: str | None = None, headers: dict | None = None) -> list[str]:
    """Dùng chính yt-dlp đọc luồng có chữ ký/cookie phức tạp (YouTube/FB/TikTok/web ngoài) rồi đẩy ra stdout cho ffmpeg.
    Ưu tiên cao nhất luồng H.264 (avc/h264) để ffmpeg phía sau dùng -c:v copy (giữ nguyên chất lượng, nhanh gấp 20x).
    """
    h = config.MAX_HEIGHT
    fmt = (
        f"b[height<={h}][vcodec^=avc]/"
        f"b[height<={h}][vcodec*=h264]/"
        f"bv*[height<={h}][vcodec^=avc]+ba/"
        f"bv*[height<={h}][vcodec*=h264]+ba/"
        f"b[height<={h}]/b/"
        f"bv*[height<={h}]+ba/bv*+ba"
    )
    cmd = [
        "yt-dlp", "--no-playlist", "--no-warnings", "--no-progress",
        "--js-runtimes", "node",
        "-f", fmt,
        "-o", "-",
    ]
    ref_clean = _sanitize_header_val(referer)
    if ref_clean and ref_clean.startswith(("http://", "https://")):
        cmd += ["--referer", ref_clean]
    if headers:
        for k, v in headers.items():
            kl = k.lower()
            vc = _sanitize_header_val(v)
            if not vc:
                continue
            if kl == "user-agent":
                cmd += ["--user-agent", vc]
            elif kl in ("origin", "cookie", "authorization"):
                cmd += ["--add-header", f"{k}: {vc}"]
    cookies_path = config.get_cookies_path()
    if cookies_path:
        cmd += ["--cookies", cookies_path]
    cmd.append(url)
    return cmd


def build_pipe_segmenter_cmd(
    out_dir: Path,
    chunk: int,
    is_live: bool,
    copy_video: bool = True,
    start_at: float = 0.0,
    segment_start_number: int = 0,
    csv_name: str = "segments.csv",
    max_duration: float | None = None,
) -> list[str]:
    """Đọc luồng media trực tiếp từ stdin (do yt-dlp bơm vào) và cắt phân đoạn HLS.
    Mặc định thử -c:v copy trước (giữ nguyên 100% chất lượng hình gốc, nhanh gấp 20x) rồi mới dự phòng nén lại nếu cần.
    """
    seek_sec = max(0.0, float(start_at or 0.0)) if not is_live else 0.0
    enc_threads = "1" if os.getenv("RENDER") else ("2" if (os.cpu_count() or 2) <= 2 else "3")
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
            "-crf", "24", "-threads", enc_threads,
            "-g", "60", "-keyint_min", "30", "-sc_threshold", "0",
            "-c:a", "aac", "-b:a", "96k", "-ar", str(SR), "-ac", "2",
        ]
    if seek_sec > 1.0:
        cmd += ["-avoid_negative_ts", "make_zero"]
    cmd += ["-muxdelay", "0", "-muxpreload", "0", "-f", "segment"]
    if not is_live:
        rem_dur = max(60.0, float(max_duration) - seek_sec) if (max_duration and max_duration > 0) else None
        cmd += ["-segment_times", build_adaptive_segment_times(chunk, max_duration=rem_dur)]
    else:
        cmd += ["-segment_time", str(chunk)]
    cmd += [
        "-segment_format", "mpegts",
        "-segment_list", str(out_dir / csv_name), "-segment_list_type", "csv",
        "-segment_list_flags", "+live",
    ]
    if segment_start_number > 0:
        cmd += ["-segment_start_number", str(int(segment_start_number))]
    cmd.append(str(out_dir / "seg_%05d.ts"))
    return cmd


def _parse_bitrate(bitrate: str | int, default: int = 48000) -> int:
    if isinstance(bitrate, (int, float)):
        return max(8000, int(bitrate))
    s = str(bitrate or "").strip().lower()
    if s.endswith("k"):
        try:
            return max(8000, int(float(s[:-1]) * 1000))
        except ValueError:
            return default
    try:
        return max(8000, int(s))
    except ValueError:
        return default


def _pcm_to_s16le_bytes(pcm: np.ndarray) -> bytes:
    """Chuyển PCM float32 [-1, 1] sang int16 (s16le) gọn gấp 2x cho pipe ffmpeg dự phòng."""
    clipped = np.clip(pcm, -1.0, 1.0)
    return (clipped * 32767.0).astype("<i2").tobytes()


def _pyav_stream_start_times_sync(path: Path) -> tuple[float, float | None]:
    v_start = 0.0
    a_start: float | None = None
    with av.open(str(path)) as c:
        for s in c.streams:
            if s.start_time is None or s.time_base is None:
                continue
            val = float(s.start_time * s.time_base)
            if s.type == "video" and v_start == 0.0:
                v_start = val
            elif s.type == "audio" and a_start is None:
                a_start = val
    return v_start, a_start


def _prepare_mono_for_ai(pcm: np.ndarray) -> np.ndarray:
    """Chuyển PCM sang mono cho AI nhận diện giọng nói:
    - Tự phát hiện đảo pha stereo (L + R tự triệt tiêu nhau) để chọn kênh rõ hơn thay vì gửi khoảng lặng giả.
    - Khuếch đại nhẹ đoạn thoại nhỏ / thì thầm (peak < 0.35) CHỈ trên bản gửi AI (không đổi âm thanh gốc phát cho người xem).
    """
    if pcm is None or len(pcm) == 0:
        return np.zeros((0,), np.float32)
    if pcm.ndim == 2 and pcm.shape[1] >= 2:
        left = pcm[:, 0]
        right = pcm[:, 1]
        mono = (0.5 * (left + right)).astype(np.float32)
        rms_l = float(np.sqrt(np.mean(left * left)))
        rms_r = float(np.sqrt(np.mean(right * right)))
        rms_m = float(np.sqrt(np.mean(mono * mono)))
        max_ch = max(rms_l, rms_r)
        if max_ch > 0.008 and rms_m < 0.15 * max_ch:
            mono = (left if rms_l >= rms_r else right).astype(np.float32, copy=True)
    else:
        mono = np.asarray(pcm, dtype=np.float32).reshape(-1)
    peak = float(np.abs(mono).max()) if len(mono) else 0.0
    rms = float(np.sqrt(np.mean(mono * mono))) if len(mono) else 0.0
    # Chỉ khuếch đại nhẹ khi có tín hiệu thoại thật (peak >= 0.010 & rms >= 0.0045) để KHÔNG kích tiếng sôi/phòng im lặng lên 14x gây ảo giác AI!
    if 0.010 <= peak < 0.35 and rms >= 0.0045:
        gain = min(11.0, 0.50 / peak)
        mono = np.clip(mono * gain, -0.96, 0.96).astype(np.float32, copy=False)
    return mono


def _pyav_extract_segment_audio_sync(raw_ts: Path, need_ai_mp3: bool = True) -> tuple[np.ndarray, bytes, float, float | None]:
    """Đọc 1 lượt duy nhất bằng PyAV in-process: lấy (v_start, a_start), giải mã 44.1kHz stereo PCM
    và căn khớp chính xác mẫu âm thanh theo v_start (cắt bỏ phần audio thừa trước khung hình đầu hoặc đệm lặng nếu audio đến sau),
    rồi nén MP3 16kHz gửi Gemini từ chính tín hiệu đã đồng bộ → triệt tiêu hoàn toàn độ trễ chữ sub & giọng dịch!
    """
    v_start = 0.0
    a_start: float | None = None
    pcm_chunks: list[np.ndarray] = []

    with av.open(str(raw_ts)) as c:
        a_stream = None
        for s in c.streams:
            if s.type == "video" and v_start == 0.0 and s.start_time is not None and s.time_base is not None:
                v_start = float(s.start_time * s.time_base)
            elif s.type == "audio" and a_stream is None:
                a_stream = s
                if s.start_time is not None and s.time_base is not None:
                    a_start = float(s.start_time * s.time_base)
        if a_stream is None:
            return np.zeros((0, 2), np.float32), b"", v_start, None

        res_44 = av.AudioResampler(format="flt", layout="stereo", rate=SR)
        for frame in c.decode(a_stream):
            if a_start is None and frame.pts is not None and a_stream.time_base is not None:
                a_start = float(frame.pts * a_stream.time_base)
            for rf in res_44.resample(frame):
                raw_b = bytes(rf.planes[0])[: rf.samples * 8]
                if raw_b:
                    pcm_chunks.append(np.frombuffer(raw_b, dtype=np.float32).reshape(-1, 2).copy())
        for rf in res_44.resample(None):
            raw_b = bytes(rf.planes[0])[: rf.samples * 8]
            if raw_b:
                pcm_chunks.append(np.frombuffer(raw_b, dtype=np.float32).reshape(-1, 2).copy())

    audio = np.concatenate(pcm_chunks, axis=0) if pcm_chunks else np.zeros((0, 2), np.float32)
    pcm_chunks.clear()

    # Căn khớp chặt audio[0] == v_start (cả chiều a_start < v_start do cắt keyframe -c:v copy lẫn chiều a_start > v_start)
    if a_start is not None and len(audio) > 0:
        diff = float(a_start - v_start)
        if -6.0 < diff < -0.015:
            trim_n = int(round((-diff) * SR))
            if 0 < trim_n < len(audio):
                audio = np.ascontiguousarray(audio[trim_n:])
        elif 0.015 < diff < 6.0:
            pad_n = int(round(diff * SR))
            if pad_n > 0:
                audio = np.concatenate([np.zeros((pad_n, 2), np.float32), audio], axis=0)
        a_start = v_start

    mp3 = b""
    if need_ai_mp3 and len(audio) > 0:
        mono = _prepare_mono_for_ai(audio)
        out_buf = io.BytesIO()
        _pyav_encode_mp3_sync(mono, out_buf, mono=True, bitrate="32k", src_sr=SR, out_sr=16000)
        mp3 = out_buf.getvalue()
        del mono, out_buf
    return audio, mp3, v_start, a_start


async def extract_segment_audio(raw_ts: Path, need_ai_mp3: bool = True) -> tuple[np.ndarray, bytes, float, float | None]:
    """Trích xuất đồng bộ (audio_44k_stereo, mp3_16k_for_ai, v_start, a_start) chỉ trong 1 lượt đọc."""
    if _HAS_AV:
        try:
            async with get_cpu_sem():
                return await asyncio.to_thread(_pyav_extract_segment_audio_sync, raw_ts, need_ai_mp3)
        except Exception as e:
            log.debug("PyAV extract_segment_audio fallback ffmpeg: %s", e)

    if need_ai_mp3:
        mp3, audio, (v_start, a_start) = await asyncio.gather(
            encode_for_ai_from_file(raw_ts),
            decode_audio(raw_ts),
            stream_start_times(raw_ts),
        )
        return audio, mp3, v_start, a_start
    audio, (v_start, a_start) = await asyncio.gather(
        decode_audio(raw_ts),
        stream_start_times(raw_ts),
    )
    return audio, b"", v_start, a_start


def _pyav_decode_sync(src: Path | bytes, sr: int = SR, mono: bool = False, filter_chain: str | None = None) -> np.ndarray:
    layout = "mono" if mono else "stereo"
    bps = 4 if mono else 8
    src_obj = io.BytesIO(bytes(src)) if isinstance(src, (bytes, bytearray)) else str(src)
    chunks: list[bytes] = []

    with av.open(src_obj) as c:
        a_stream = next((s for s in c.streams if s.type == "audio"), None)
        if a_stream is None:
            return np.zeros((0,) if mono else (0, 2), np.float32)

        if not filter_chain:
            res = av.AudioResampler(format="flt", layout=layout, rate=sr)
            for frame in c.decode(a_stream):
                for rf in res.resample(frame):
                    if rf.samples > 0:
                        chunks.append(bytes(rf.planes[0])[: rf.samples * bps])
            for rf in res.resample(None):
                if rf.samples > 0:
                    chunks.append(bytes(rf.planes[0])[: rf.samples * bps])
        else:
            g = av.filter.Graph()
            prev = g.add_abuffer(sample_rate=sr, format="fltp", layout=layout)
            for part in filter_chain.split(","):
                part = part.strip()
                if not part:
                    continue
                fname, _, fargs = part.partition("=")
                node = g.add(fname.strip(), fargs.strip() if fargs else None)
                prev.link_to(node)
                prev = node
            aformat = g.add("aformat", f"sample_fmts=flt:sample_rates={sr}:channel_layouts={layout}")
            prev.link_to(aformat)
            sink = g.add("abuffersink")
            aformat.link_to(sink)
            g.configure()

            res = av.AudioResampler(format="fltp", layout=layout, rate=sr)
            pts = 0
            for frame in c.decode(a_stream):
                for rf in res.resample(frame):
                    if rf.samples <= 0:
                        continue
                    rf.pts = pts
                    pts += rf.samples
                    g.push(rf)
                    while True:
                        try:
                            pf = sink.pull()
                            if pf.samples > 0:
                                chunks.append(bytes(pf.planes[0])[: pf.samples * bps])
                        except Exception:
                            break
            for rf in res.resample(None):
                if rf.samples <= 0:
                    continue
                rf.pts = pts
                pts += rf.samples
                g.push(rf)
                while True:
                    try:
                        pf = sink.pull()
                        if pf.samples > 0:
                            chunks.append(bytes(pf.planes[0])[: pf.samples * bps])
                    except Exception:
                        break
            g.push(None)
            while True:
                try:
                    pf = sink.pull()
                    if pf.samples > 0:
                        chunks.append(bytes(pf.planes[0])[: pf.samples * bps])
                except Exception:
                    break

    raw_bytes = b"".join(chunks)
    chunks.clear()
    if not raw_bytes:
        return np.zeros((0,) if mono else (0, 2), np.float32)
    arr = np.frombuffer(raw_bytes, dtype=np.float32)
    return arr.copy() if mono else arr.reshape(-1, 2).copy()


def _pyav_filter_pcm_sync(pcm: np.ndarray, sr: int, filter_chain: str) -> np.ndarray:
    if len(pcm) == 0:
        return pcm
    mono = pcm.ndim == 1
    layout = "mono" if mono else "stereo"
    bps = 4 if mono else 8
    arr_in = np.ascontiguousarray(pcm, dtype=np.float32)
    raw_view = memoryview(arr_in).cast("B")
    total_samples = len(arr_in)

    g = av.filter.Graph()
    prev = g.add_abuffer(sample_rate=sr, format="fltp", layout=layout)
    for part in filter_chain.split(","):
        part = part.strip()
        if not part:
            continue
        fname, _, fargs = part.partition("=")
        node = g.add(fname.strip(), fargs.strip() if fargs else None)
        prev.link_to(node)
        prev = node
    aformat = g.add("aformat", f"sample_fmts=flt:sample_rates={sr}:channel_layouts={layout}")
    prev.link_to(aformat)
    sink = g.add("abuffersink")
    aformat.link_to(sink)
    g.configure()

    res = av.AudioResampler(format="fltp", layout=layout, rate=sr)
    chunks: list[bytes] = []
    pts = 0
    step = 4096
    for off in range(0, total_samples, step):
        cnt = min(step, total_samples - off)
        fr = av.AudioFrame(format="flt", layout=layout, samples=cnt)
        fr.sample_rate = sr
        fr.planes[0].update(raw_view[off * bps : (off + cnt) * bps])
        for rf in res.resample(fr):
            if rf.samples <= 0:
                continue
            rf.pts = pts
            pts += rf.samples
            g.push(rf)
            while True:
                try:
                    pf = sink.pull()
                    if pf.samples > 0:
                        chunks.append(bytes(pf.planes[0])[: pf.samples * bps])
                except Exception:
                    break
    for rf in res.resample(None):
        if rf.samples <= 0:
            continue
        rf.pts = pts
        pts += rf.samples
        g.push(rf)
        while True:
            try:
                pf = sink.pull()
                if pf.samples > 0:
                    chunks.append(bytes(pf.planes[0])[: pf.samples * bps])
            except Exception:
                break
    g.push(None)
    while True:
        try:
            pf = sink.pull()
            if pf.samples > 0:
                chunks.append(bytes(pf.planes[0])[: pf.samples * bps])
        except Exception:
            break

    raw_bytes = b"".join(chunks)
    chunks.clear()
    if not raw_bytes:
        return np.zeros((0,) if mono else (0, 2), np.float32)
    arr = np.frombuffer(raw_bytes, dtype=np.float32)
    return arr.copy() if mono else arr.reshape(-1, 2).copy()


async def decode_audio(src: Path | bytes, *, sr: int = SR, mono: bool = False) -> np.ndarray:
    """Giải mã về PCM float32 (stereo 44.1kHz mặc định hoặc mono 24kHz siêu nhẹ) bằng PyAV in-process."""
    if isinstance(src, (bytes, bytearray)) and not src:
        return np.zeros((0,) if mono else (0, 2), np.float32)
    if _HAS_AV:
        try:
            async with get_cpu_sem():
                return await asyncio.to_thread(_pyav_decode_sync, src, sr, mono, None)
        except Exception as e:
            log.debug("PyAV decode_audio fallback ffmpeg: %s", e)

    ac = "1" if mono else "2"
    if isinstance(src, (bytes, bytearray)):
        out = await run(["ffmpeg", "-v", "error", "-i", "pipe:0", "-f", "f32le", "-ac", ac, "-ar", str(sr), "-"],
                        input=bytes(src))
    else:
        try:
            out = await run(["ffmpeg", "-v", "error", "-i", str(src), "-vn", "-map", "0:a:0",
                             "-f", "f32le", "-ac", ac, "-ar", str(sr), "-"])
        except RuntimeError:
            out = b""  # nguồn không có âm thanh
    arr = np.frombuffer(out, dtype=np.float32)
    return arr.copy() if mono else arr.reshape(-1, 2).copy()


async def encode_for_ai(pcm: np.ndarray) -> bytes:
    """Nén âm thanh mono 16kHz 32k mp3 để gửi cho AI (nhẹ, nhanh, tự khuếch đại đoạn thoại nhỏ)."""
    mono = _prepare_mono_for_ai(pcm)
    if len(mono) == 0:
        return b""
    if _HAS_AV:
        try:
            return await encode_mp3_bytes(mono, mono=True, bitrate="32k", out_sr=16000)
        except Exception:
            pass
    return await run([
        "ffmpeg", "-v", "error", "-f", "s16le", "-ar", str(SR), "-ac", "1", "-i", "pipe:0",
        "-ac", "1", "-ar", "16000", "-c:a", "libmp3lame", "-b:a", "32k", "-compression_level", "7",
        "-threads", "1", "-f", "mp3", "-",
    ], input=_pcm_to_s16le_bytes(mono))


async def encode_for_ai_from_file(raw_ts: Path) -> bytes:
    """Trích trực tiếp âm thanh mono 16kHz 32k MP3 từ file đoạn .ts."""
    try:
        return await run([
            "ffmpeg", "-v", "error", "-i", str(raw_ts), "-vn", "-map", "0:a:0",
            "-ac", "1", "-ar", "16000", "-c:a", "libmp3lame", "-b:a", "32k",
            "-compression_level", "7", "-threads", "1", "-f", "mp3", "-",
        ])
    except RuntimeError:
        return b""


async def atempo(pcm: np.ndarray, tempo: float, *, sr: int = SR) -> np.ndarray:
    """Chỉnh tốc độ lời đọc giữ nguyên cao độ bằng PyAV filter graph in-process (hỗ trợ cả mono 1D & stereo 2D)."""
    if len(pcm) == 0:
        return pcm
    t_val = max(0.5, min(2.0, float(tempo)))
    if abs(t_val - 1.0) <= 0.015:
        return pcm
    if _HAS_AV:
        try:
            async with get_cpu_sem():
                return await asyncio.to_thread(_pyav_filter_pcm_sync, pcm, sr, f"atempo={t_val:.4f}")
        except Exception as e:
            log.debug("PyAV atempo fallback ffmpeg: %s", e)

    mono = pcm.ndim == 1
    ac = "1" if mono else "2"
    out = await run([
        "ffmpeg", "-v", "error", "-f", "f32le", "-ar", str(sr), "-ac", ac, "-i", "pipe:0",
        "-filter:a", f"atempo={t_val:.4f}", "-f", "f32le", "-ac", ac, "-ar", str(sr), "-",
    ], input=np.ascontiguousarray(pcm, dtype=np.float32).tobytes())
    arr = np.frombuffer(out, dtype=np.float32)
    return arr.copy() if mono else arr.reshape(-1, 2).copy()


_AI_FX_TEMPLATES: dict[str, tuple[float | None, str]] = {
    "crisp": (None, "highpass=f=95,equalizer=f=3200:t=q:w=1.6:g=2.4,acompressor=threshold=-16dB:ratio=2.4:attack=10:release=110"),
    "review": (None, "highpass=f=110,equalizer=f=2800:t=q:w=1.4:g=3.6,equalizer=f=180:t=q:w=1.2:g=1.8,acompressor=threshold=-18dB:ratio=3.5:attack=6:release=85"),
    "review_fast": (None, "highpass=f=115,equalizer=f=3100:t=q:w=1.4:g=4.0,equalizer=f=220:t=q:w=1.2:g=1.4,acompressor=threshold=-18dB:ratio=3.8:attack=5:release=75"),
    "sweet": (None, "highpass=f=85,equalizer=f=260:t=q:w=1.2:g=2.2,equalizer=f=5200:t=q:w=1.8:g=2.0,acompressor=threshold=-18dB:ratio=2.2:attack=14:release=140"),
    "bright": (None, "highpass=f=120,equalizer=f=3600:t=q:w=1.4:g=3.2,equalizer=f=6500:t=q:w=1.5:g=2.2,acompressor=threshold=-17dB:ratio=2.8:attack=8:release=95"),
    "warm": (None, "highpass=f=70,equalizer=f=170:t=q:w=1.1:g=3.4,equalizer=f=2600:t=q:w=1.5:g=1.6,acompressor=threshold=-17dB:ratio=2.6:attack=12:release=130"),
    "chibi": (1.26, "highpass=f=140,equalizer=f=3800:t=q:w=1.5:g=2.5,acompressor=threshold=-17dB:ratio=2.5:attack=8:release=95"),
    "cartoon": (1.38, "highpass=f=160,equalizer=f=4000:t=q:w=1.5:g=2.8,acompressor=threshold=-17dB:ratio=2.8:attack=7:release=90"),
    "mystery": (0.90, "highpass=f=65,equalizer=f=150:t=q:w=1.0:g=4.0,lowpass=f=5200,aecho=0.85:0.78:42:0.18,acompressor=threshold=-18dB:ratio=3.0:attack=10:release=140"),
    "robot": (None, "highpass=f=180,lowpass=f=4200,flanger=delay=4:depth=2.5:regen=35:speed=2.2,equalizer=f=1800:t=q:w=1.2:g=4.0,acompressor=threshold=-18dB:ratio=3.6:attack=5:release=80"),
    "digital": (None, "highpass=f=180,lowpass=f=4200,flanger=delay=4:depth=2.5:regen=35:speed=2.2,equalizer=f=1800:t=q:w=1.2:g=4.0,acompressor=threshold=-18dB:ratio=3.6:attack=5:release=80"),
    "gtts": (None, "highpass=f=100,equalizer=f=3000:t=q:w=1.5:g=2.6,acompressor=threshold=-17dB:ratio=2.8:attack=8:release=95"),
    "news": (None, "highpass=f=105,equalizer=f=2400:t=q:w=1.5:g=2.8,equalizer=f=5500:t=q:w=1.8:g=1.4,acompressor=threshold=-16dB:ratio=3.0:attack=7:release=95"),
    "trailer": (0.94, "highpass=f=55,equalizer=f=125:t=q:w=1.0:g=4.5,equalizer=f=2800:t=q:w=1.5:g=2.4,aecho=0.88:0.72:28:0.16,acompressor=threshold=-18dB:ratio=3.4:attack=8:release=120"),
    "deep_king": (0.88, "highpass=f=60,equalizer=f=140:t=q:w=1.0:g=4.2,equalizer=f=2400:t=q:w=1.4:g=2.2,acompressor=threshold=-17dB:ratio=3.2:attack=8:release=115"),
    "demon": (0.78, "highpass=f=50,lowpass=f=4200,equalizer=f=120:t=q:w=0.9:g=5.0,aecho=0.82:0.75:35:0.24,acompressor=threshold=-18dB:ratio=3.8:attack=6:release=110"),
    "vibrato": (None, "highpass=f=100,vibrato=f=7.2:d=0.62,equalizer=f=3000:t=q:w=1.5:g=2.8,acompressor=threshold=-17dB:ratio=2.8:attack=8:release=95"),
    "asmr": (None, "highpass=f=90,equalizer=f=190:t=q:w=1.1:g=2.6,equalizer=f=6800:t=q:w=1.6:g=3.4,acompressor=threshold=-22dB:ratio=2.0:attack=16:release=160"),
    "teen": (1.08, "highpass=f=115,equalizer=f=3600:t=q:w=1.5:g=2.6,acompressor=threshold=-17dB:ratio=2.5:attack=9:release=100"),
    "elder_f": (0.93, "highpass=f=85,lowpass=f=6200,equalizer=f=240:t=q:w=1.2:g=2.6,acompressor=threshold=-18dB:ratio=2.4:attack=12:release=135"),
    "elder_m": (0.87, "highpass=f=65,lowpass=f=5400,equalizer=f=180:t=q:w=1.1:g=3.6,acompressor=threshold=-18dB:ratio=2.6:attack=12:release=140"),
    "sarcastic": (None, "highpass=f=130,equalizer=f=2600:t=q:w=1.3:g=4.0,equalizer=f=4800:t=q:w=1.5:g=2.2,acompressor=threshold=-18dB:ratio=3.6:attack=5:release=80"),
    "zen": (None, "highpass=f=75,lowpass=f=7200,equalizer=f=210:t=q:w=1.1:g=2.8,aecho=0.90:0.65:22:0.12,acompressor=threshold=-20dB:ratio=2.1:attack=16:release=170"),
    "reporter": (None, "highpass=f=140,lowpass=f=7500,equalizer=f=2900:t=q:w=1.3:g=3.8,acompressor=threshold=-18dB:ratio=3.6:attack=5:release=80"),
    "narrator": (None, "highpass=f=72,equalizer=f=165:t=q:w=1.1:g=3.2,equalizer=f=2900:t=q:w=1.5:g=2.2,acompressor=threshold=-17dB:ratio=2.8:attack=10:release=125"),
    "southern": (None, "highpass=f=88,equalizer=f=280:t=q:w=1.2:g=2.4,equalizer=f=3400:t=q:w=1.5:g=2.2,acompressor=threshold=-17dB:ratio=2.4:attack=11:release=120"),
}


def build_ai_fx_chain(mode: str, sr: int = SR) -> str:
    """Xây dựng chuỗi bộ lọc âm sắc CapCut AI chính xác theo tần số lấy mẫu sr (24kHz hoặc 44.1kHz)."""
    ratio, tail = _AI_FX_TEMPLATES.get(mode, _AI_FX_TEMPLATES["crisp"])
    if ratio is not None:
        return f"asetrate={int(round(sr * ratio))},aresample={sr},atempo={1.0 / ratio:.4f},{tail}"
    return tail


def fx_is_time_invariant(mode: str | None) -> bool:
    """True nếu hiệu ứng chỉ xử lý EQ/nén/âm sắc không dịch chuyển trục thời gian (có thể áp dụng 1 lần cho cả đoạn)."""
    if not mode:
        return False
    ratio, _ = _AI_FX_TEMPLATES.get(mode, _AI_FX_TEMPLATES["crisp"])
    return ratio is None


AI_FX_CHAINS = {k: build_ai_fx_chain(k, SR) for k in _AI_FX_TEMPLATES}


async def decode_audio_with_fx(
    src: bytes,
    ai_fx: str | None = None,
    tempo: float | None = None,
    *,
    sr: int = SR,
    mono: bool = False,
) -> np.ndarray:
    """Gộp giải mã MP3 + hiệu ứng CapCut AI + chỉnh tốc độ atempo trực tiếp trong bộ nhớ bằng PyAV (0 tiến trình phụ!)."""
    if not src:
        return np.zeros((0,) if mono else (0, 2), np.float32)
    filters: list[str] = []
    if ai_fx:
        flt = build_ai_fx_chain(ai_fx, sr=sr)
        filters.append(flt)
    if tempo is not None and abs(tempo - 1.0) > 0.02:
        t_val = max(0.5, min(2.0, float(tempo)))
        filters.append(f"atempo={t_val:.4f}")
    chain = ",".join(filters) if filters else None

    if _HAS_AV:
        try:
            async with get_cpu_sem():
                return await asyncio.to_thread(_pyav_decode_sync, src, sr, mono, chain)
        except Exception as e:
            log.debug("PyAV decode_audio_with_fx fallback ffmpeg: %s", e)

    ff_filters = list(filters)
    if ai_fx and "asetrate=" in (filters[0] if filters else ""):
        ff_filters.insert(0, f"aresample={sr}")
    ac = "1" if mono else "2"
    cmd = ["ffmpeg", "-v", "error", "-i", "pipe:0"]
    if ff_filters:
        cmd += ["-filter:a", ",".join(ff_filters)]
    cmd += ["-f", "f32le", "-ac", ac, "-ar", str(sr), "-"]
    out = await run(cmd, input=bytes(src))
    arr = np.frombuffer(out, dtype=np.float32)
    return arr.copy() if mono else arr.reshape(-1, 2).copy()


async def apply_ai_voice_fx(pcm: np.ndarray, mode: str = "crisp", *, sr: int = SR) -> np.ndarray:
    """Xử lý âm sắc chuyên sâu theo bộ giọng AI & CapCut bằng PyAV in-process (hỗ trợ cả 1D mono & 2D stereo)."""
    if len(pcm) == 0:
        return pcm
    flt = build_ai_fx_chain(mode, sr=sr)
    if _HAS_AV:
        try:
            async with get_cpu_sem():
                return await asyncio.to_thread(_pyav_filter_pcm_sync, pcm, sr, flt)
        except Exception as e:
            log.debug("PyAV apply_ai_voice_fx fallback ffmpeg: %s", e)

    mono = pcm.ndim == 1
    ac = "1" if mono else "2"
    out = await run([
        "ffmpeg", "-v", "error", "-f", "f32le", "-ar", str(sr), "-ac", ac, "-i", "pipe:0",
        "-filter:a", flt, "-f", "f32le", "-ac", ac, "-ar", str(sr), "-",
    ], input=np.ascontiguousarray(pcm, dtype=np.float32).tobytes())
    arr = np.frombuffer(out, dtype=np.float32)
    return arr.copy() if mono else arr.reshape(-1, 2).copy()


async def video_start_time(path: Path) -> float:
    v_start, _ = await stream_start_times(path)
    return v_start


async def stream_start_times(path: Path) -> tuple[float, float | None]:
    """Đọc start_time của cả video và audio siêu tốc bằng PyAV (~0.3ms, dự phòng ffprobe)."""
    if _HAS_AV:
        try:
            return await asyncio.to_thread(_pyav_stream_start_times_sync, path)
        except Exception:
            pass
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
    """Giữ nguyên hình (-c:v copy), ghép trực tiếp kênh âm thanh nền gốc (64k stereo AAC) vào MPEG-TS
    để iOS/Android/Desktop luôn phát tiếng gốc trực tiếp bằng bộ giải mã phần cứng (không phụ thuộc WebAudio
    hay bị tắt bởi công tắc im lặng iPhone), tuần tự qua get_cpu_sem() + s16le tiết kiệm 50% RAM ống dẫn."""
    if start is None:
        start = await video_start_time(raw_ts)
    if pcm.ndim == 1:
        pcm2 = np.stack([pcm, pcm], axis=1)
    elif pcm.shape[1] == 1:
        pcm2 = np.repeat(pcm, 2, axis=1)
    else:
        pcm2 = pcm[:, :2]
    pcm_i16 = (np.clip(pcm2, -1.0, 1.0) * 32767.0).astype(np.int16, copy=False)
    raw_bytes = pcm_i16.tobytes()
    del pcm_i16
    async with get_cpu_sem():
        await run([
            "ffmpeg", "-v", "error", "-y", "-copyts",
            "-probesize", "1000000", "-analyzeduration", "1000000",
            "-i", str(raw_ts),
            "-f", "s16le", "-ar", str(SR), "-ac", "2", "-itsoffset", f"{start:.6f}", "-i", "pipe:0",
            "-map", "0:v:0", "-map", "1:a:0", "-c:v", "copy",
            "-c:a", "aac", "-b:a", "64k", "-ac", "2", "-ar", str(SR), "-shortest",
            "-threads", "1",
            "-muxdelay", "0", "-muxpreload", "0", "-f", "mpegts", str(out_ts),
        ], input=raw_bytes)
    return start


async def mux_silent(raw_ts: Path, duration: float, out_ts: Path, start: float | None = None) -> float:
    """Ghép siêu tốc luồng âm thanh tĩnh siêu nhẹ (16k mono AAC từ anullsrc) vào video -c:v copy:
    giữ nguyên 100% khung hình & bitrate video gốc, tuần tự qua get_cpu_sem để không sinh nhiều tiến trình ffmpeg gây tràn RAM Render!
    """
    if start is None:
        start = await video_start_time(raw_ts)
    dur = max(0.2, float(duration))
    async with get_cpu_sem():
        await run([
            "ffmpeg", "-v", "error", "-y", "-copyts",
            "-probesize", "1000000", "-analyzeduration", "1000000",
            "-i", str(raw_ts),
            "-f", "lavfi", "-t", f"{dur + 0.5:.3f}", "-itsoffset", f"{start:.6f}",
            "-i", "anullsrc=r=24000:cl=mono",
            "-map", "0:v:0", "-map", "1:a:0", "-c:v", "copy",
            "-c:a", "aac", "-b:a", "16k", "-ac", "1", "-ar", "24000", "-shortest",
            "-threads", "1",
            "-muxdelay", "0", "-muxpreload", "0", "-f", "mpegts", str(out_ts),
        ])
    return start


def _pyav_encode_mp3_sync(
    pcm: np.ndarray,
    out_target: Path | io.BytesIO,
    *,
    mono: bool,
    bitrate: str,
    src_sr: int,
    out_sr: int,
) -> None:
    in_mono = pcm.ndim == 1
    in_layout = "mono" if in_mono else "stereo"
    out_layout = "mono" if mono else "stereo"
    bps = 4 if in_mono else 8
    arr = np.ascontiguousarray(pcm, dtype=np.float32)
    # Bù trễ giải mã LAME (529 mẫu ở tần số đầu ra, đo thực tế +33ms @16kHz): bỏ đúng lượng mẫu đầu tương ứng
    # để sau khi giải mã, mốc thời gian MP3 trùng khít mẫu PCM gốc (chữ sub & giọng dịch không bị trễ).
    lame_skip = int(round(529 * src_sr / max(1, out_sr)))
    if len(arr) > lame_skip * 4:
        arr = np.ascontiguousarray(arr[lame_skip:])
    if len(arr) == 0:
        arr = np.zeros((1152,) if in_mono else (1152, 2), dtype=np.float32)
    raw_view = memoryview(arr).cast("B")
    total_samples = len(arr)
    br = _parse_bitrate(bitrate, default=48000)

    res = av.AudioResampler(format="fltp", layout=out_layout, rate=out_sr)
    target_arg = str(out_target) if isinstance(out_target, Path) else out_target
    with av.open(target_arg, mode="w", format="mp3") as oc:
        os_ = oc.add_stream("libmp3lame", rate=out_sr)
        os_.layout = out_layout
        os_.bit_rate = br
        os_.options = {"compression_level": "9"}
        step = 4608
        for off in range(0, total_samples, step):
            cnt = min(step, total_samples - off)
            fr = av.AudioFrame(format="flt", layout=in_layout, samples=cnt)
            fr.sample_rate = src_sr
            fr.planes[0].update(raw_view[off * bps : (off + cnt) * bps])
            for rf in res.resample(fr):
                rf.pts = None
                for pkt in os_.encode(rf):
                    oc.mux(pkt)
        for rf in res.resample(None):
            rf.pts = None
            for pkt in os_.encode(rf):
                oc.mux(pkt)
        for pkt in os_.encode(None):
            oc.mux(pkt)


async def encode_mp3_bytes(
    pcm: np.ndarray,
    *,
    mono: bool = True,
    bitrate: str = "48k",
    src_sr: int | None = None,
    out_sr: int | None = None,
) -> bytes:
    """Nén nhanh PCM (1D mono hoặc 2D stereo) thành bytes MP3 trong bộ nhớ bằng PyAV (dự phòng ffmpeg)."""
    in_mono = pcm.ndim == 1
    in_sr = int(src_sr or (VOICE_SR if in_mono else SR))
    target_sr = int(out_sr or (VOICE_SR if mono else SR))
    if _HAS_AV:
        try:
            def _do() -> bytes:
                buf = io.BytesIO()
                _pyav_encode_mp3_sync(pcm, buf, mono=mono, bitrate=bitrate, src_sr=in_sr, out_sr=target_sr)
                return buf.getvalue()
            async with get_cpu_sem():
                return await asyncio.to_thread(_do)
        except Exception as e:
            log.debug("PyAV encode_mp3_bytes fallback ffmpeg: %s", e)

    in_ac = "1" if in_mono else "2"
    out_ac = "1" if mono else "2"
    return await run([
        "ffmpeg", "-v", "error", "-f", "s16le", "-ar", str(in_sr), "-ac", in_ac, "-i", "pipe:0",
        "-ac", out_ac, "-ar", str(target_sr), "-c:a", "libmp3lame", "-b:a", bitrate,
        "-compression_level", "7", "-threads", "1", "-f", "mp3", "-",
    ], input=_pcm_to_s16le_bytes(pcm))


async def encode_mp3(
    pcm: np.ndarray,
    out_path: Path,
    mono: bool = False,
    bitrate: str = "48k",
    *,
    src_sr: int | None = None,
    out_sr: int | None = None,
) -> None:
    """Xuất siêu tốc kênh âm thanh riêng (thuyết minh/nền/giọng gốc) ra MP3 bằng PyAV in-process (~4.4x nhanh hơn ffmpeg pipe)."""
    tmp = out_path.with_suffix(".mp3.tmp")
    in_mono = pcm.ndim == 1
    in_sr = int(src_sr or (VOICE_SR if in_mono else SR))
    target_sr = int(out_sr or (VOICE_SR if mono else SR))
    if _HAS_AV:
        try:
            async with get_cpu_sem():
                await asyncio.to_thread(
                    _pyav_encode_mp3_sync,
                    pcm,
                    tmp,
                    mono=mono,
                    bitrate=bitrate,
                    src_sr=in_sr,
                    out_sr=target_sr,
                )
            tmp.replace(out_path)
            return
        except Exception as e:
            log.debug("PyAV encode_mp3 fallback ffmpeg: %s", e)

    in_ac = "1" if in_mono else "2"
    out_ac = "1" if mono else "2"
    await run([
        "ffmpeg", "-v", "error", "-y",
        "-f", "s16le", "-ar", str(in_sr), "-ac", in_ac, "-i", "pipe:0",
        "-ac", out_ac, "-ar", str(target_sr), "-c:a", "libmp3lame", "-b:a", bitrate,
        "-compression_level", "7", "-threads", "1",
        "-f", "mp3", str(tmp),
    ], input=_pcm_to_s16le_bytes(pcm))
    tmp.replace(out_path)


def trim_silence(pcm: np.ndarray, thresh: float = 0.004, pad: float = 0.015, *, sr: int = SR) -> np.ndarray:
    if len(pcm) == 0:
        return pcm
    amp = np.abs(pcm) if pcm.ndim == 1 else np.abs(pcm).max(axis=1)
    idx = np.where(amp > thresh)[0]
    if len(idx) == 0:
        return pcm[:0]
    p_lead = int(pad * sr)
    p_tail = int(max(pad, 0.03) * sr)
    return pcm[max(0, idx[0] - p_lead): min(len(pcm), idx[-1] + p_tail)].copy()


def master_voice_pcm(voice: np.ndarray, target_rms: float = 0.20, peak_limit: float = 0.94) -> np.ndarray:
    """Chuẩn hoá độ lớn giọng thuyết minh chuẩn phát thanh (-14 dB RMS hoạt động) với soft-limiter mượt,
    hỗ trợ cả 1D mono (24kHz) và 2D stereo (44.1kHz).
    """
    if len(voice) == 0:
        return voice
    amp = np.abs(voice) if voice.ndim == 1 else np.abs(voice).max(axis=1)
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


def fade_out(pcm: np.ndarray, seconds: float = 0.08, *, sr: int = SR) -> np.ndarray:
    n = min(len(pcm), int(seconds * sr))
    if n > 0:
        w = 0.5 * (1.0 + np.cos(np.linspace(0, np.pi, n, dtype=np.float32)))
        pcm[-n:] *= w if pcm.ndim == 1 else w[:, None]
    return pcm


def shape_voice_clip(pcm: np.ndarray, fade_in_s: float = 0.012, fade_out_s: float = 0.042, *, sr: int = SR) -> np.ndarray:
    """Vuốt mượt đầu và cuối mỗi câu thoại thuyết minh bằng đường cong cosine để không bị gắt hoặc khựng."""
    if len(pcm) == 0:
        return pcm
    out = pcm.copy()
    n_in = min(len(out) // 3, int(fade_in_s * sr))
    if n_in > 0:
        w_in = 0.5 * (1.0 - np.cos(np.linspace(0, np.pi, n_in, dtype=np.float32)))
        out[:n_in] *= w_in if out.ndim == 1 else w_in[:, None]
    n_out = min(len(out) // 2, int(fade_out_s * sr))
    if n_out > 0:
        w_out = 0.5 * (1.0 + np.cos(np.linspace(0, np.pi, n_out, dtype=np.float32)))
        out[-n_out:] *= w_out if out.ndim == 1 else w_out[:, None]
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


def align_lip_sync_span(
    audio: np.ndarray,
    start: float,
    end: float,
    dur: float,
    *,
    min_start: float = 0.0,
) -> tuple[float, float]:
    """Căn chỉnh mốc mở/đóng khẩu hình [start, end] theo năng lượng khởi phát giọng nói thực tế trong PCM.
    Hỗ trợ kéo lùi tối đa -0.45s khi mốc AI bị trễ so với câu thoại gốc (đồng thời không đè sang câu trước)
    và cắt bỏ khoảng lặng thừa ở hai đầu để cả chữ sub lẫn giọng dịch khớp chặt khẩu hình.
    """
    floor_st = max(0.0, min(float(min_start or 0.0), max(0.0, dur - 0.28)))
    st = max(floor_st, min(float(start), dur))
    en = max(st + 0.28, min(float(end), dur))
    if audio is None or len(audio) < int(0.1 * SR):
        return round(st, 3), round(en, 3)

    n = len(audio)
    pad_back = 0.45
    pad_fwd = 0.18
    w0 = max(int(floor_st * SR), int((st - pad_back) * SR))
    w1 = min(n, int((en + pad_fwd) * SR))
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

    t_base = w0 / SR
    st_idx = int(np.clip(round((st - t_base) / (hop / SR)), 0, n_frames - 1))
    en_idx = int(np.clip(round((en - t_base) / (hop / SR)), st_idx, n_frames - 1))

    # Ngưỡng thích ứng theo nền tiếng ồn cục bộ quanh câu thoại
    noise_floor = float(np.percentile(rms, 15))
    thresh = max(0.010, noise_floor * 2.1, pk * 0.18)

    # Nếu tại mốc AI trả về người nói ĐANG nói giữa chừng (do AI báo trễ) → lùi ngược tìm đúng điểm mở khẩu hình!
    if rms[st_idx] >= thresh:
        k = st_idx
        while k > 0 and rms[k - 1] >= thresh * 0.72:
            k -= 1
        det_st = t_base + k * (hop / SR)
        new_st = det_st if (st - det_st) <= 0.45 else st
    else:
        # Nếu trước mốc AI là khoảng lặng → nhích lên đúng thời điểm phát âm (tối đa +0.20s)
        sub = np.where(rms[st_idx : min(n_frames, en_idx + 1)] >= thresh)[0]
        if len(sub) > 0:
            det_st = t_base + (st_idx + int(sub[0])) * (hop / SR)
            new_st = det_st if (det_st - st) <= 0.20 else st
        else:
            new_st = st

    # Tinh chỉnh điểm kết thúc câu gần en (±0.22s)
    active_all = np.where(rms[: min(n_frames, en_idx + 12)] >= thresh)[0]
    if len(active_all) > 0:
        det_en = t_base + (int(active_all[-1]) + 1) * (hop / SR)
        new_en = det_en if abs(det_en - en) <= 0.22 else en
    else:
        new_en = en

    new_st = max(floor_st, min(new_st, dur - 0.28))
    new_en = max(new_st + 0.28, min(new_en, dur))
    return round(new_st, 3), round(new_en, 3)
