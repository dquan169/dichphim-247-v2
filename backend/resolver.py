"""Lấy link luồng video trực tiếp từ YouTube, Facebook, Bilibili, TikTok, Douyin, Twitch, Vimeo, Dailymotion
và liên kết media trực tiếp (.mp4/.m3u8/.mp3...) bằng yt-dlp + ffprobe,
kèm bộ giải mã Douyin công khai (iesdouyin) và nhận diện YouTube gốc (oEmbed + Gemini Native).
"""
import copy
from concurrent.futures import ThreadPoolExecutor
import ipaddress
import json
import os
from pathlib import Path
import re
import socket
import time
import urllib.parse
import urllib.request

import httpx

from . import config, media

_RESOLVE_CACHE: dict[tuple[str, bool, str], tuple[float, dict]] = {}
_RESOLVE_CACHE_TTL = 90.0
_RESOLVE_CACHE_MAX = 16 if config._IS_RENDER else 64

# Các CDN không cho phép gắn Referer giả của trang web khác (gắn vào dễ trả 403 Forbidden)
_NO_FORCE_REFERER_HOSTS = ("googlevideo.com", "fbcdn.net", "cdninstagram.com", "snssdk.com", "douyinvod.com")
_IPHONE_UA = (
    "Mozilla/5.0 (iPhone; CPU iPhone OS 17_4 like Mac OS X) "
    "AppleWebKit/605.1.15 (KHTML, like Gecko) Version/17.4 Mobile/15E148 Safari/604.1"
)
_YT_ID_RE = re.compile(
    r"(?:youtube(?:-nocookie)?\.com/(?:watch\?(?:[^#]*&)?v=|shorts/|embed/|live/|v/)|youtu\.be/)([A-Za-z0-9_-]{11})",
    re.IGNORECASE,
)

_DIRECT_VIDEO_EXTS = (".mp4", ".m4v", ".webm", ".mkv", ".mov", ".avi", ".ts", ".flv", ".mpeg", ".mpg", ".ogv", ".3gp")
_DIRECT_AUDIO_EXTS = (".mp3", ".m4a", ".wav", ".ogg", ".flac", ".aac", ".opus")
_DIRECT_PLAYLIST_EXTS = (".m3u8", ".mpd")
_DIRECT_MEDIA_EXTS = _DIRECT_VIDEO_EXTS + _DIRECT_AUDIO_EXTS + _DIRECT_PLAYLIST_EXTS

CLOUDFLARE_ANTIBOT_MESSAGE = (
    "Trang nguồn đang bật tường lửa chống bot Cloudflare (HTTP 403) nên máy chủ không thể tự động lấy video từ liên kết này. "
    "Hãy dùng nút «Tải tệp video từ máy» để chọn tệp video/âm thanh từ thiết bị của bạn, "
    "hoặc dán đường dẫn media trực tiếp (.mp4/.m3u8) hay link từ các nền tảng hỗ trợ (YouTube, Bilibili, Facebook, TikTok, Douyin, Vimeo, TED…)."
)


class ResolveError(Exception):
    def __init__(self, message: str, code: str | None = None):
        super().__init__(message)
        self.code = code


def is_cloudflare_antibot_error(msg: str | None) -> bool:
    """Nhận diện chính xác lỗi HTTP 403 / thử thách chống bot từ Cloudflare."""
    low = (msg or "").lower()
    if not low:
        return False
    if "cf-mitigated" in low or "anti-bot challenge" in low:
        return True
    if "cloudflare" in low and any(
        k in low
        for k in (
            "anti-bot",
            "antibot",
            "challenge",
            "turnstile",
            "just a moment",
            "attention required",
            "403",
            "blocked",
        )
    ):
        return True
    return False


def extract_first_url(raw: str) -> str:
    """Tách URL đầu tiên nếu người dùng dán cả đoạn văn bản chia sẻ từ ứng dụng Bilibili/TikTok/Douyin/FB."""
    m = re.search(r"https?://[^\s<>\"'】\]）)]+", (raw or "").strip(), re.IGNORECASE)
    return m.group(0).rstrip(".,;!?") if m else (raw or "").strip()


def extract_youtube_id(url: str) -> str | None:
    m = _YT_ID_RE.search(url or "")
    return m.group(1) if m else None


def is_direct_media_url(url: str) -> bool:
    """Kiểm tra URL trỏ trực tiếp tới tệp media (.mp4, .m3u8, .mp3...) thay vì trang HTML."""
    try:
        parsed = urllib.parse.urlparse(url)
    except Exception:
        return False
    if parsed.scheme.lower() not in ("http", "https") or not parsed.netloc:
        return False
    path_low = urllib.parse.unquote(parsed.path or "").lower()
    return path_low.endswith(_DIRECT_MEDIA_EXTS)


def _is_public_http_url(url: str) -> bool:
    """Ngăn SSRF tới địa chỉ nội bộ / loopback khi thăm dò URL trực tiếp bằng ffprobe."""
    try:
        parsed = urllib.parse.urlparse(url)
    except Exception:
        return False
    if parsed.scheme.lower() not in ("http", "https"):
        return False
    host = (parsed.hostname or "").strip().lower()
    if not host:
        return False
    if os.getenv("ALLOW_PRIVATE_URLS") == "1":
        return True
    if host in ("localhost", "localhost.localdomain") or host.endswith(".local"):
        return False
    try:
        infos = socket.getaddrinfo(host, None, type=socket.SOCK_STREAM)
    except OSError:
        return False
    for info in infos:
        try:
            ip = ipaddress.ip_address(info[4][0])
        except ValueError:
            return False
        if (
            ip.is_private
            or ip.is_loopback
            or ip.is_link_local
            or ip.is_multicast
            or ip.is_reserved
            or ip.is_unspecified
        ):
            return False
    return bool(infos)


def normalize_url(url: str) -> str:
    """Chuẩn hoá các link di động, iframe/player nhúng về đường dẫn video gốc."""
    url = extract_first_url(url)
    if url.startswith("//"):
        url = "https:" + url
    try:
        parsed = urllib.parse.urlparse(url)
    except Exception:
        return url

    host = (parsed.netloc or "").lower()
    path = parsed.path or ""
    qs = urllib.parse.parse_qs(parsed.query)

    # YouTube nocookie embed -> watch URL chuẩn
    if "youtube-nocookie.com" in host:
        yt_id = extract_youtube_id(url)
        if yt_id:
            return f"https://www.youtube.com/watch?v={yt_id}"

    # Bilibili embed player & mobile URL -> desktop URL chuẩn
    if "player.bilibili.com" in host or ("bilibili.com" in host and "player.html" in path):
        bvid = (qs.get("bvid") or [None])[0]
        aid = (qs.get("aid") or [None])[0]
        page = (qs.get("page") or qs.get("p") or [None])[0]
        suffix = f"?p={page}" if page and str(page).isdigit() and int(page) > 1 else ""
        if bvid:
            if not bvid.upper().startswith("BV"):
                bvid = "BV" + bvid
            return f"https://www.bilibili.com/video/{bvid}{suffix}"
        if aid and str(aid).isdigit():
            return f"https://www.bilibili.com/video/av{aid}{suffix}"
    if host == "m.bilibili.com" and path.startswith("/video/"):
        return parsed._replace(netloc="www.bilibili.com").geturl()

    # Facebook embed player: https://www.facebook.com/plugins/video.php?href=...
    if "facebook.com" in host and "/plugins/video.php" in path:
        href = (qs.get("href") or [None])[0]
        if href:
            return urllib.parse.unquote(href)

    # Mobile / Music YouTube -> desktop URL chuẩn
    if host in ("m.youtube.com", "music.youtube.com"):
        return parsed._replace(netloc="www.youtube.com").geturl()

    # Mobile / Web Facebook -> desktop URL chuẩn (yt-dlp đọc ổn định hơn)
    if host in ("m.facebook.com", "mbasic.facebook.com", "web.facebook.com"):
        return parsed._replace(netloc="www.facebook.com").geturl()

    # Vimeo embed player -> vimeo.com/<id>[/<hash>]
    if host == "player.vimeo.com":
        m_vm = re.match(r"^/video/(\d+)", path)
        if m_vm:
            h_tok = (qs.get("h") or [None])[0]
            return f"https://vimeo.com/{m_vm.group(1)}/{h_tok}" if h_tok else f"https://vimeo.com/{m_vm.group(1)}"

    # Dailymotion embed / short link -> dailymotion.com/video/<id>
    if host == "dai.ly":
        m_dm = re.match(r"^/([A-Za-z0-9]+)", path)
        if m_dm:
            return f"https://www.dailymotion.com/video/{m_dm.group(1)}"
    if "dailymotion.com" in host:
        if "player.html" in path:
            vid = (qs.get("video") or [None])[0]
            if vid:
                return f"https://www.dailymotion.com/video/{vid}"
        m_dm = re.match(r"^/embed/video/([A-Za-z0-9]+)", path)
        if m_dm:
            return f"https://www.dailymotion.com/video/{m_dm.group(1)}"

    # Twitch embed player / mobile -> twitch.tv
    if host == "player.twitch.tv":
        vid = (qs.get("video") or [None])[0]
        ch = (qs.get("channel") or [None])[0]
        if vid:
            return f"https://www.twitch.tv/videos/{vid.lstrip('vV')}"
        if ch:
            return f"https://www.twitch.tv/{ch}"
    if host == "m.twitch.tv":
        return parsed._replace(netloc="www.twitch.tv").geturl()

    # TikTok mobile embed: m.tiktok.com/v/<id>.html -> tiktok.com/video/<id>
    if host == "m.tiktok.com":
        m_tt = re.match(r"^/v/(\d+)(?:\.html)?$", path)
        if m_tt:
            return f"https://www.tiktok.com/video/{m_tt.group(1)}"

    # Google Drive preview / edit -> view chuẩn
    if host == "drive.google.com":
        m_gd = re.match(r"^/file/d/([A-Za-z0-9_-]+)/(?:preview|edit)$", path)
        if m_gd:
            return f"https://drive.google.com/file/d/{m_gd.group(1)}/view"

    return url


def _resolve_direct_media(url: str) -> dict | None:
    """Đọc trực tiếp URL media (.mp4, .m3u8, .webm, .mp3, .m4a...) được phép truy cập công khai bằng ffprobe."""
    if not is_direct_media_url(url) or not _is_public_http_url(url):
        return None
    try:
        probed = media.probe_media_sync(url, timeout=12.0)
    except RuntimeError as e:
        err = str(e)
        if is_cloudflare_antibot_error(err):
            raise ResolveError(CLOUDFLARE_ANTIBOT_MESSAGE, code="cloudflare_antibot") from e
        return None

    if not probed.get("has_video") and not probed.get("has_audio"):
        return None

    parsed = urllib.parse.urlparse(url)
    path_low = urllib.parse.unquote(parsed.path or "").lower()
    stem = Path(urllib.parse.unquote(parsed.path or "")).stem
    title = re.sub(r"[_\-]+", " ", stem).strip()[:120] or (parsed.hostname or "Media trực tiếp")
    is_hls = path_low.endswith(".m3u8")
    protocol = "m3u8_native" if is_hls else parsed.scheme.lower()
    return {
        "title": title,
        "thumbnail": None,
        "duration": probed.get("duration"),
        "is_live": bool(probed.get("is_live")),
        "extractor": "HLS Stream" if is_hls else "Direct Media",
        "uploader": parsed.hostname,
        "webpage_url": url,
        "resolved_url": url,
        "youtube_id": None,
        "streams": [{
            "url": url,
            "headers": {},
            "has_video": bool(probed.get("has_video")),
            "has_audio": bool(probed.get("has_audio")),
            "vcodec": probed.get("vcodec") or "",
            "acodec": probed.get("acodec") or "",
            "height": int(probed.get("height") or 0),
            "protocol": protocol,
        }],
    }


def _is_youtube(url: str) -> bool:
    return bool(extract_youtube_id(url))


def _is_douyin(url: str) -> bool:
    u = (url or "").lower()
    return "douyin.com/" in u or "iesdouyin.com/" in u


def _resolve_douyin_public(url: str) -> dict | None:
    """Đọc trang chia sẻ di động công khai của Douyin (iesdouyin.com/share/video/...) — không cần cookies."""
    try:
        with httpx.Client(follow_redirects=True, timeout=16.0, headers={"User-Agent": _IPHONE_UA}) as hc:
            r = hc.get(url)
            final_url = str(r.url)
            html = r.text
            # Nếu link gốc là www.douyin.com/video/<id> -> chuyển sang trang chia sẻ di động công khai
            if "_ROUTER_DATA" not in html:
                m_id = re.search(r"/video/(\d{10,25})", final_url) or re.search(r"/video/(\d{10,25})", url)
                if m_id:
                    r2 = hc.get(f"https://www.iesdouyin.com/share/video/{m_id.group(1)}/")
                    final_url = str(r2.url)
                    html = r2.text

        m = re.search(r"window\._ROUTER_DATA\s*=\s*(\{.+?\})</script>", html, re.S)
        if not m:
            return None
        data = json.loads(m.group(1))
        loader = data.get("loaderData") or {}
        item = None
        for v in loader.values():
            if isinstance(v, dict) and isinstance(v.get("videoInfoRes"), dict):
                items = v["videoInfoRes"].get("item_list") or []
                if items:
                    item = items[0]
                    break
        if not item:
            return None

        vid = item.get("video") or {}
        play_addr = vid.get("play_addr") or {}
        uri = play_addr.get("uri")
        url_list = play_addr.get("url_list") or []
        if uri:
            stream_url = f"https://aweme.snssdk.com/aweme/v1/play/?video_id={uri}&ratio=720p&line=0"
        elif url_list:
            stream_url = str(url_list[0]).replace("/playwm/", "/play/")
        else:
            return None

        cover_urls = (vid.get("cover") or {}).get("url_list") or (vid.get("origin_cover") or {}).get("url_list") or []
        dur_ms = vid.get("duration") or item.get("duration") or 0
        duration = round(float(dur_ms) / 1000.0, 2) if dur_ms and float(dur_ms) > 500 else (float(dur_ms) if dur_ms else None)
        author = (item.get("author") or {}).get("nickname") or "Douyin"
        title = (item.get("desc") or "").strip() or f"Video Douyin · {author}"

        return {
            "title": title,
            "thumbnail": cover_urls[0] if cover_urls else None,
            "duration": duration,
            "is_live": False,
            "extractor": "Douyin",
            "uploader": author,
            "webpage_url": final_url,
            "resolved_url": final_url,
            "youtube_id": None,
            "streams": [{
                "url": stream_url,
                "headers": {"User-Agent": _IPHONE_UA},
                "has_video": True,
                "has_audio": True,
                "vcodec": "h264",
                "acodec": "aac",
                "height": vid.get("height") or 720,
                "protocol": "https",
            }],
        }
    except Exception:
        return None


def _youtube_oembed_info(vid: str) -> dict:
    """Lấy nhanh tiêu đề, ảnh đại diện và thời lượng thực của video YouTube song song (~0.25s, luôn hoạt động trên mọi IP đám mây)."""
    watch_url = f"https://www.youtube.com/watch?v={vid}"
    title = f"YouTube Video ({vid})"
    uploader = "YouTube"
    thumb = f"https://i.ytimg.com/vi/{vid}/hqdefault.jpg"
    duration: float | None = None
    is_live = False
    headers = {"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64)"}

    def _fetch_oembed() -> dict:
        with httpx.Client(timeout=4.5, follow_redirects=True, headers=headers) as hc:
            r = hc.get("https://www.youtube.com/oembed", params={"url": watch_url, "format": "json"})
            return r.json() if r.status_code == 200 else {}

    def _fetch_watch() -> str:
        with httpx.Client(timeout=4.5, follow_redirects=True, headers=headers) as hc:
            r = hc.get(watch_url)
            return r.text if r.status_code == 200 else ""

    try:
        with ThreadPoolExecutor(max_workers=2) as pool:
            f_oe = pool.submit(_fetch_oembed)
            f_w = pool.submit(_fetch_watch)
            try:
                d = f_oe.result(timeout=5.0) or {}
                title = d.get("title") or title
                uploader = d.get("author_name") or uploader
                thumb = d.get("thumbnail_url") or thumb
            except Exception:
                pass
            try:
                html = f_w.result(timeout=5.0) or ""
                if html:
                    m_len = re.search(r'"lengthSeconds"\s*:\s*"(\d+)"', html)
                    if m_len and int(m_len.group(1)) > 0:
                        duration = float(int(m_len.group(1)))
                    if '"isLiveContent":true' in html and '"isLiveNow":true' in html:
                        is_live = True
            except Exception:
                pass
    except Exception:
        pass
    return {
        "title": title,
        "thumbnail": thumb,
        "duration": duration,
        "is_live": is_live,
        "extractor": "YouTube",
        "uploader": uploader,
        "webpage_url": watch_url,
        "resolved_url": watch_url,
        "youtube_id": vid,
        "streams": [],
    }


def _format_selector(prefer_muxed: bool = False) -> str:
    """Luôn ưu tiên H.264 (avc1/h264) với mọi luồng âm thanh trước khi rơi xuống VP9/AV1/HEVC
    để ffmpeg luôn dùng -c:v copy (nhanh gấp 20x, giữ nguyên 100% chất lượng hình ảnh gốc).
    """
    h = config.MAX_HEIGHT
    if prefer_muxed:
        return (
            f"b[height<={h}][vcodec^=avc][url!*=akamaized]/"
            f"b[height<={h}][vcodec*=h264][url!*=akamaized]/"
            f"b[height<={h}][vcodec^=avc]/"
            f"b[height<={h}][vcodec*=h264]/"
            f"b[height<={h}][url!*=akamaized]/"
            f"b[height<={h}]/b/"
            f"bv*[height<={h}][vcodec^=avc]+ba/bv*[height<={h}]+ba/bv*+ba"
        )
    return (
        f"bv*[height<={h}][vcodec^=avc][url!*=akamaized]+ba[ext=m4a][url!*=akamaized]/"
        f"bv*[height<={h}][vcodec^=avc][url!*=akamaized]+ba[url!*=akamaized]/"
        f"bv*[height<={h}][vcodec*=h264][url!*=akamaized]+ba[url!*=akamaized]/"
        f"b[height<={h}][vcodec^=avc][url!*=akamaized]/"
        f"b[height<={h}][vcodec*=h264][url!*=akamaized]/"
        f"bv*[height<={h}][vcodec^=avc]+ba[ext=m4a]/"
        f"bv*[height<={h}][vcodec^=avc]+ba/"
        f"bv*[height<={h}][vcodec*=h264]+ba/"
        f"b[height<={h}][vcodec^=avc]/"
        f"b[height<={h}][vcodec*=h264]/"
        f"bv*[height<={h}][url!*=akamaized]+ba[url!*=akamaized]/"
        f"bv*[height<={h}]+ba/"
        f"b[height<={h}]/"
        "bv*+ba/b"
    )


def _extract_cookie_header(cookiejar, target_url: str) -> str | None:
    if not cookiejar or not target_url.startswith(("http://", "https://")):
        return None
    try:
        req = urllib.request.Request(target_url)
        cookiejar.add_cookie_header(req)
        return req.get_header("Cookie") or req.unredirected_hdrs.get("Cookie")
    except Exception:
        return None


def _extract_with_opts(url: str, opts: dict) -> tuple[dict, object]:
    from yt_dlp import YoutubeDL
    ydl = YoutubeDL(opts)
    with ydl:
        info = ydl.extract_info(url, download=False)
        if info.get("_type") in ("playlist", "multi_video"):
            entries = [e for e in (info.get("entries") or []) if e]
            if not entries:
                raise ResolveError("Danh sách phát trống.")
            info = entries[0]
            if "url" not in info and not info.get("requested_formats"):
                info = ydl.extract_info(info.get("webpage_url") or info["url"], download=False)
        return info, ydl


def _cache_put(key: tuple[str, bool, str], result: dict) -> dict:
    if result and not result.get("is_live"):
        now = time.time()
        if len(_RESOLVE_CACHE) >= _RESOLVE_CACHE_MAX:
            for k, (ts, _) in list(_RESOLVE_CACHE.items()):
                if now - ts > _RESOLVE_CACHE_TTL:
                    _RESOLVE_CACHE.pop(k, None)
            if len(_RESOLVE_CACHE) >= _RESOLVE_CACHE_MAX:
                _RESOLVE_CACHE.clear()
        _RESOLVE_CACHE[key] = (now, copy.deepcopy(result))
    return result


def resolve(url: str, _depth: int = 0, prefer_muxed: bool = False) -> dict:
    url = normalize_url(url)
    cookies_path = config.get_cookies_path()
    cache_key = (url, bool(prefer_muxed), cookies_path or "")
    if _depth == 0:
        cached = _RESOLVE_CACHE.get(cache_key)
        if cached and (time.time() - cached[0]) < _RESOLVE_CACHE_TTL:
            return copy.deepcopy(cached[1])

    # Liên kết media trực tiếp (.mp4/.m3u8/.webm/.mp3...) công khai: thăm dò nhanh bằng ffprobe
    if is_direct_media_url(url):
        direct = _resolve_direct_media(url)
        if direct:
            return _cache_put(cache_key, direct)

    # Douyin: ưu tiên giải mã trang chia sẻ di động công khai (không cần đăng nhập / cookies)
    if _is_douyin(url):
        dy = _resolve_douyin_public(url)
        if dy:
            return _cache_put(cache_key, dy)

    yt_id = extract_youtube_id(url)

    # Trên máy chủ đám mây (Render/Koyeb) không có cookies YouTube: bỏ qua 15-20s chờ yt-dlp bị chặn IP,
    # vào thẳng YouTube Native HD + Gemini AI chỉ trong ~0.3 giây!
    if yt_id and not cookies_path and config.get_gemini_key() and (os.getenv("RENDER") or os.getenv("KOYEB_APP_NAME") or os.getenv("SPACE_ID")):
        fast_yt = _youtube_oembed_info(yt_id)
        if not fast_yt.get("is_live"):
            return _cache_put(cache_key, fast_yt)

    base_opts = {
        "quiet": True,
        "no_warnings": True,
        "noplaylist": True,
        "skip_download": True,
        "writesubtitles": False,
        "writeautomaticsub": False,
        "format": _format_selector(prefer_muxed=prefer_muxed),
        "socket_timeout": 12 if yt_id else 18,
        "js_runtimes": {"deno": {}, "node": {}},
    }
    if cookies_path:
        base_opts["cookiefile"] = cookies_path

    attempts: list[dict] = [dict(base_opts)]
    if yt_id and not cookies_path and not config.get_gemini_key():
        alt1 = dict(base_opts)
        alt1["extractor_args"] = {"youtube": {"player_client": ["tv_embedded", "mweb", "web"]}}
        attempts.append(alt1)

    from yt_dlp.utils import DownloadError
    info = None
    ydl = None
    last_err: Exception | None = None
    for idx, opts in enumerate(attempts):
        try:
            info, ydl = _extract_with_opts(url, opts)
            last_err = None
            break
        except DownloadError as e:
            last_err = e
            if idx + 1 < len(attempts):
                continue

    if last_err is not None or info is None:
        # Với YouTube công khai: nếu yt-dlp bị chặn trên IP đám mây mà máy chủ có Gemini AI -> dùng oEmbed + Gemini Native YouTube!
        if yt_id and config.get_gemini_key():
            return _youtube_oembed_info(yt_id)

        msg = str(last_err or "Không đọc được link video").replace("ERROR: ", "").strip()
        low = msg.lower()
        code: str | None = None
        if is_cloudflare_antibot_error(msg):
            code = "cloudflare_antibot"
            msg = CLOUDFLARE_ANTIBOT_MESSAGE
        elif "sign in" in low or "not a bot" in low or "logged-in" in low or "cookies" in low:
            code = "auth_required"
            msg = (
                "Nền tảng yêu cầu xác thực đăng nhập hoặc xác minh tài khoản trên IP máy chủ. "
                "Bạn có thể tải tệp video từ thiết bị lên để dịch trực tiếp, hoặc cấu hình cookies.txt cho các nền tảng hỗ trợ. "
                f"(Chi tiết: {msg.splitlines()[0][:200]})"
            )
        elif "geo-restricted" in low or "not available in your country" in low:
            code = "geo_restricted"
            msg = f"Video bị giới hạn vùng địa lý đối với vị trí máy chủ. ({msg.splitlines()[0][:180]})"
        elif "private video" in low or "unavailable" in low:
            code = "unavailable"
            msg = f"Video đang để chế độ riêng tư hoặc đã bị gỡ trên nền tảng gốc. ({msg.splitlines()[0][:180]})"
        elif "http error 403" in low or "403: forbidden" in low or "forbidden" in low:
            code = "http_403"
            msg = (
                "Trang nguồn từ chối truy cập từ máy chủ (HTTP 403 Forbidden). "
                "Hãy dùng nút «Tải tệp video từ máy» để dịch tệp có sẵn trên thiết bị, hoặc thử liên kết media trực tiếp (.mp4/.m3u8) công khai. "
                f"(Chi tiết: {msg.splitlines()[0][:180]})"
            )
        raise ResolveError(msg, code=code) from last_err

    webpage_url = info.get("webpage_url") or url
    yt_id = yt_id or extract_youtube_id(webpage_url)
    formats = info.get("requested_formats") or [info]

    if _depth < 2 and len(formats) == 1:
        only_url = formats[0].get("url") or ""
        norm_inner = normalize_url(only_url)
        if norm_inner and norm_inner != only_url:
            return resolve(norm_inner, _depth=_depth + 1, prefer_muxed=prefer_muxed)

    streams = []
    for f in formats:
        stream_url = f.get("url")
        if not stream_url:
            continue
        if stream_url.startswith("//"):
            stream_url = "https:" + stream_url
        low_u = stream_url.lower().split("?", 1)[0]
        if low_u.endswith((".html", ".htm", ".php")) and "m3u8" not in (f.get("protocol") or ""):
            norm_u = normalize_url(stream_url)
            if _depth < 2 and norm_u != stream_url:
                return resolve(norm_u, _depth=_depth + 1, prefer_muxed=prefer_muxed)
            raise ResolveError(
                "Trang này nhúng trình phát không đọc trực tiếp được. Hãy mở video gốc trên Bilibili/YouTube/Facebook rồi sao chép link."
            )

        raw_headers = dict(info.get("http_headers") or {})
        raw_headers.update(f.get("http_headers") or {})
        cookie_hdr = _extract_cookie_header(getattr(ydl, "cookiejar", None), stream_url)
        if cookie_hdr and "Cookie" not in raw_headers and "cookie" not in raw_headers:
            raw_headers["Cookie"] = cookie_hdr

        host_u = (urllib.parse.urlparse(stream_url).netloc or "").lower()
        skip_ref = any(h in host_u for h in _NO_FORCE_REFERER_HOSTS)
        if not skip_ref and "Referer" not in raw_headers and "referer" not in raw_headers:
            raw_headers["Referer"] = webpage_url

        vcodec = f.get("vcodec")
        acodec = f.get("acodec")
        has_video = (vcodec or "unknown") != "none"
        has_audio = (acodec or "unknown") != "none"
        if has_video and not has_audio and len(formats) == 1 and "m3u8" in (f.get("protocol") or ""):
            has_audio = True

        streams.append({
            "url": stream_url,
            "headers": raw_headers,
            "has_video": has_video,
            "has_audio": has_audio,
            "vcodec": vcodec or "",
            "acodec": acodec or "",
            "height": f.get("height") or info.get("height") or 0,
            "protocol": f.get("protocol") or "",
        })

    if not streams:
        if yt_id and config.get_gemini_key():
            return _cache_put(cache_key, _youtube_oembed_info(yt_id))
        raise ResolveError("Không tìm thấy luồng video phát được từ đường dẫn này.")

    return _cache_put(cache_key, {
        "title": info.get("title") or "Video",
        "thumbnail": info.get("thumbnail"),
        "duration": info.get("duration"),
        "is_live": bool(info.get("is_live")),
        "extractor": info.get("extractor_key") or info.get("extractor") or "Web",
        "uploader": info.get("uploader") or info.get("channel"),
        "webpage_url": webpage_url,
        "resolved_url": url,
        "youtube_id": yt_id,
        "streams": streams,
    })


def invalidate_cache(url: str) -> None:
    """Xoá cache resolve khi CDN trả 403 hoặc URL luồng hết hạn."""
    norm = normalize_url(url)
    for k in list(_RESOLVE_CACHE.keys()):
        if k[0] == norm:
            _RESOLVE_CACHE.pop(k, None)
