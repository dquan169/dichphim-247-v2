"""Lấy link luồng video trực tiếp từ mọi trang web (YouTube, Facebook, Bilibili, TikTok, Douyin,
Twitch, Vimeo, Dailymotion, trang phim/báo chí/blog nhúng <video>/<iframe>/HLS/MP4)
và liên kết media trực tiếp (.mp4/.m3u8/.mp3...) bằng yt-dlp + trình quét HTML/iframe + ffprobe,
kèm bộ giải mã Douyin công khai (iesdouyin) và nhận diện YouTube gốc (oEmbed + Gemini Native).
"""
import base64
import copy
from concurrent.futures import ThreadPoolExecutor
import html as html_lib
from html.parser import HTMLParser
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

_RESOLVE_CACHE: dict[tuple[str, bool, str, str], tuple[float, dict]] = {}
_RESOLVE_CACHE_TTL = 90.0
_RESOLVE_CACHE_MAX = 16 if config._IS_RENDER else 64

# Các CDN không cho phép gắn Referer giả của trang web khác (gắn vào dễ trả 403 Forbidden)
_NO_FORCE_REFERER_HOSTS = ("googlevideo.com", "fbcdn.net", "cdninstagram.com", "snssdk.com", "douyinvod.com")
_IPHONE_UA = (
    "Mozilla/5.0 (iPhone; CPU iPhone OS 17_4 like Mac OS X) "
    "AppleWebKit/605.1.15 (KHTML, like Gecko) Version/17.4 Mobile/15E148 Safari/604.1"
)
_DESKTOP_UA = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
    "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36"
)
_YT_ID_RE = re.compile(
    r"(?:youtube(?:-nocookie)?\.com/(?:watch\?(?:[^#]*&)?v=|shorts/|embed/|live/|v/)|youtu\.be/)([A-Za-z0-9_-]{11})",
    re.IGNORECASE,
)

_DIRECT_VIDEO_EXTS = (".mp4", ".m4v", ".webm", ".mkv", ".mov", ".avi", ".ts", ".flv", ".mpeg", ".mpg", ".ogv", ".3gp")
_DIRECT_AUDIO_EXTS = (".mp3", ".m4a", ".wav", ".ogg", ".flac", ".aac", ".opus")
_DIRECT_PLAYLIST_EXTS = (".m3u8", ".mpd")
_DIRECT_MEDIA_EXTS = _DIRECT_VIDEO_EXTS + _DIRECT_AUDIO_EXTS + _DIRECT_PLAYLIST_EXTS

_MEDIA_CONTENT_TYPE_PREFIXES = (
    "video/",
    "audio/",
    "application/vnd.apple.mpegurl",
    "application/x-mpegurl",
    "application/mpegurl",
    "application/dash+xml",
)

_KNOWN_PLATFORM_HOSTS = (
    "youtube.com",
    "youtu.be",
    "youtube-nocookie.com",
    "bilibili.com",
    "b23.tv",
    "facebook.com",
    "fb.watch",
    "tiktok.com",
    "douyin.com",
    "iesdouyin.com",
    "vimeo.com",
    "dailymotion.com",
    "dai.ly",
    "twitch.tv",
    "ok.ru",
    "vk.com",
    "rumble.com",
    "streamable.com",
    "ted.com",
    "archive.org",
    "x.com",
    "twitter.com",
    "instagram.com",
    "reddit.com",
    "drive.google.com",
)

_IGNORE_IFRAME_HOST_HINTS = (
    "doubleclick.net",
    "googlesyndication.com",
    "googleadservices.com",
    "googletagmanager.com",
    "adnxs.com",
    "taboola.com",
    "outbrain.com",
    "popads.net",
    "exoclick.com",
    "juicyads.com",
    "recaptcha.net",
    "hcaptcha.com",
    "challenges.cloudflare.com",
    "disqus.com",
    "accounts.google.com",
    "staticxx.facebook.com",
    "connect.facebook.net",
    "platform.twitter.com",
    "widgets.pinterest.com",
    "criteo.com",
    "mgid.com",
    "amazon-adsystem.com",
    "sentry.io",
    "intercom.io",
    "tawk.to",
    "crisp.chat",
    "livechatinc.com",
)

_IGNORE_IFRAME_PATH_HINTS = (
    "/plugins/like.php",
    "/plugins/comments.php",
    "/plugins/page.php",
    "/plugins/share_button.php",
    "/recaptcha/",
    "/cdn-cgi/challenge-platform",
)

_IGNORE_MEDIA_URL_HINTS = (
    "doubleclick.net",
    "googlesyndication.com",
    "googleadservices.com",
    "adnxs.com",
    "amazon-adsystem.com",
    "exoclick.com",
    "/vast.",
    "/vpaid",
    "preroll",
    "midroll",
    "postroll",
)

_MEDIA_URL_ABS_RE = re.compile(
    r"""https?://[^\s"'<>\\`)\]}]+?\.(?:m3u8|mpd|mp4|m4v|webm|mkv|mov|mp3|m4a)(?:[?#][^\s"'<>\\`)\]}]*)?""",
    re.IGNORECASE,
)
_MEDIA_URL_KV_RE = re.compile(
    r"""(?:["']?(?:file|src|source|url|stream|hls|m3u8|mp4|video_url|videoUrl|playUrl|streamUrl|contentUrl|link_m3u8|link_embed)["']?\s*[:=]\s*["'])([^"'\s<>]{5,1800}\.(?:m3u8|mpd|mp4|m4v|webm|mkv|mov|mp3|m4a)(?:\?[^"'\s<>]*)?)["']""",
    re.IGNORECASE,
)
_ATOB_RE = re.compile(r"""atob\(\s*["']([A-Za-z0-9+/=_-]{16,1200})["']\s*\)""")
_QUALITY_RE = re.compile(r"(?:^|[^0-9])(2160|1440|1080|720|540|480|360|240)p?(?:[^0-9]|$)", re.IGNORECASE)
_META_REFRESH_RE = re.compile(
    r"""<meta[^>]+http-equiv=["']?refresh["']?[^>]+content=["'][^"']*url=([^"'\s>]+)["']""",
    re.IGNORECASE,
)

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


def _is_cloudflare_challenge_response(status_code: int, headers: dict, body_text: str = "") -> bool:
    """Phát hiện trang chặn Cloudflare (Turnstile / JS challenge) mà không vượt qua cơ chế bảo vệ."""
    h_low = {str(k).lower(): str(v).lower() for k, v in (headers or {}).items()}
    if "challenge" in h_low.get("cf-mitigated", ""):
        return True
    if status_code in (403, 503):
        server = h_low.get("server", "")
        b_low = (body_text or "")[:12000].lower()
        if "cloudflare" in server or "cf-ray" in h_low:
            markers = (
                "just a moment...",
                "cf-browser-verification",
                "challenges.cloudflare.com/turnstile",
                "/cdn-cgi/challenge-platform",
                "attention required! | cloudflare",
                "enable javascript and cookies to continue",
                "checking your browser before accessing",
            )
            if any(m in b_low for m in markers):
                return True
    return False


def extract_first_url(raw: str) -> str:
    """Tách URL đầu tiên nếu người dùng dán cả đoạn văn bản chia sẻ hoặc mã nhúng từ các trang web/ứng dụng."""
    text = html_lib.unescape((raw or "").strip())
    m = re.search(r"https?://[^\s<>\"'】\]）)]+", text, re.IGNORECASE)
    return m.group(0).rstrip(".,;!?") if m else text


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


def _host_matches(host: str, domains: tuple[str, ...]) -> bool:
    h = (host or "").strip().lower().split(":", 1)[0]
    if not h:
        return False
    return any(h == d or h.endswith("." + d) for d in domains)


def _is_known_platform_url(url: str) -> bool:
    try:
        host = (urllib.parse.urlparse(url).hostname or "").lower()
    except Exception:
        return False
    return _host_matches(host, _KNOWN_PLATFORM_HOSTS)


def _is_public_http_url(url: str) -> bool:
    """Ngăn SSRF tới địa chỉ nội bộ / loopback khi thăm dò URL trực tiếp bằng ffprobe hoặc quét trang web."""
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
            if getattr(ip, "ipv4_mapped", None) is not None:
                ip = ip.ipv4_mapped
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


def _sanitize_referer(referer: str | None) -> str | None:
    if not referer:
        return None
    ref = extract_first_url(referer)
    if not ref.startswith(("http://", "https://")):
        return None
    if not _is_public_http_url(ref):
        return None
    return ref


def _same_site_domain(url_a: str, url_b: str) -> bool:
    """Kiểm tra 2 URL có cùng domain hoặc subdomain để chỉ truyền Cookie trong cùng trang nguồn."""
    try:
        ha = (urllib.parse.urlparse(url_a).hostname or "").lower()
        hb = (urllib.parse.urlparse(url_b).hostname or "").lower()
    except Exception:
        return False
    if not ha or not hb:
        return False
    if ha == hb:
        return True
    pa = ha.split(".")
    pb = hb.split(".")
    if len(pa) >= 2 and len(pb) >= 2 and pa[-2:] == pb[-2:]:
        return True
    return False


def _build_stream_headers(
    stream_url: str,
    referer: str | None = None,
    extra_headers: dict | None = None,
    cookie_source_url: str | None = None,
) -> dict[str, str]:
    """Tạo bộ HTTP headers chuẩn trình duyệt (User-Agent, Referer, Origin, Cookie cùng miền) cho luồng media."""
    out: dict[str, str] = {}
    if extra_headers:
        for k, v in extra_headers.items():
            if not v:
                continue
            kl = str(k).lower()
            if kl == "cookie":
                if cookie_source_url and not _same_site_domain(stream_url, cookie_source_url):
                    continue
                out["Cookie"] = str(v)
            elif kl in ("user-agent", "referer", "origin", "authorization"):
                key_map = {
                    "user-agent": "User-Agent",
                    "referer": "Referer",
                    "origin": "Origin",
                    "authorization": "Authorization",
                }
                out[key_map[kl]] = str(v)

    out.setdefault("User-Agent", _DESKTOP_UA)
    host_u = (urllib.parse.urlparse(stream_url).netloc or "").lower()
    skip_ref = any(h in host_u for h in _NO_FORCE_REFERER_HOSTS)
    if not skip_ref and referer and referer.startswith(("http://", "https://")):
        if "Referer" not in out:
            out["Referer"] = referer
        if "Origin" not in out:
            try:
                pr = urllib.parse.urlparse(referer)
                if pr.scheme and pr.netloc:
                    out["Origin"] = f"{pr.scheme}://{pr.netloc}"
            except Exception:
                pass
    return out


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

    # YouTube embed / nocookie embed -> watch URL chuẩn
    if "youtube-nocookie.com" in host or ("youtube.com" in host and path.startswith("/embed/")):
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

    # Vimeo embed / mobile player -> vimeo.com/<id>[/<hash>]
    if host == "player.vimeo.com":
        m_vm = re.match(r"^/video/(\d+)", path)
        if m_vm:
            h_tok = (qs.get("h") or [None])[0]
            return f"https://vimeo.com/{m_vm.group(1)}/{h_tok}" if h_tok else f"https://vimeo.com/{m_vm.group(1)}"
    if host == "m.vimeo.com":
        return parsed._replace(netloc="vimeo.com").geturl()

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

    # OK.ru embed -> ok.ru/video/<id>
    if host in ("ok.ru", "www.ok.ru", "m.ok.ru") and path.startswith("/videoembed/"):
        m_ok = re.match(r"^/videoembed/(\d+)", path)
        if m_ok:
            return f"https://ok.ru/video/{m_ok.group(1)}"

    # VK embed -> vk.com/video<oid>_<id>
    if host in ("vk.com", "www.vk.com", "vkvideo.ru") and "video_ext.php" in path:
        oid = (qs.get("oid") or [None])[0]
        vid = (qs.get("id") or [None])[0]
        if oid and vid:
            return f"https://vk.com/video{oid}_{vid}"

    # Streamable embed -> streamable.com/<id>
    if host in ("streamable.com", "www.streamable.com"):
        m_st = re.match(r"^/(?:e|o)/([A-Za-z0-9]+)", path)
        if m_st:
            return f"https://streamable.com/{m_st.group(1)}"

    # Mobile X / Twitter -> x.com
    if host in ("mobile.twitter.com", "mobile.x.com"):
        return parsed._replace(netloc="x.com").geturl()

    # Google Drive preview / edit -> view chuẩn
    if host == "drive.google.com":
        m_gd = re.match(r"^/file/d/([A-Za-z0-9_-]+)/(?:preview|edit)$", path)
        if m_gd:
            return f"https://drive.google.com/file/d/{m_gd.group(1)}/view"

    return url


def _sniff_media_content_type(content_type: str | None, body_prefix: bytes = b"") -> str | None:
    """Nhận diện luồng media không có đuôi mở rộng qua Content-Type hoặc phần đầu nội dung playlist."""
    ct = (content_type or "").split(";", 1)[0].strip().lower()
    if any(ct.startswith(p) for p in _MEDIA_CONTENT_TYPE_PREFIXES):
        return ct
    head = body_prefix[:512].lstrip()
    if head.startswith(b"#EXTM3U"):
        return "application/vnd.apple.mpegurl"
    if b"<MPD" in head or b"<mpd" in head:
        return "application/dash+xml"
    return None


def _resolve_direct_media(
    url: str,
    *,
    referer: str | None = None,
    extra_headers: dict | None = None,
    cookie_source_url: str | None = None,
    title_hint: str | None = None,
    thumbnail: str | None = None,
    webpage_url: str | None = None,
    content_type_hint: str | None = None,
    extractor_label: str | None = None,
) -> dict | None:
    """Đọc trực tiếp URL media (.mp4, .m3u8, .mpd, .webm, .mp3... hoặc luồng CDN không đuôi)
    được phép truy cập công khai bằng ffprobe, kèm đầy đủ header Referer/Origin/User-Agent.
    """
    if not _is_public_http_url(url):
        return None
    if not content_type_hint and not is_direct_media_url(url):
        return None

    stream_headers = _build_stream_headers(
        url,
        referer=referer,
        extra_headers=extra_headers,
        cookie_source_url=cookie_source_url,
    )
    probed = None
    last_err = ""
    try:
        probed = media.probe_media_sync(url, timeout=12.0, headers=stream_headers)
    except RuntimeError as e:
        last_err = str(e)
        if is_cloudflare_antibot_error(last_err):
            raise ResolveError(CLOUDFLARE_ANTIBOT_MESSAGE, code="cloudflare_antibot") from e
        # Một số CDN từ chối khi gắn Referer/Origin → thử lại không kèm Referer
        if "Referer" in stream_headers or "Origin" in stream_headers:
            fallback_headers = {k: v for k, v in stream_headers.items() if k not in ("Referer", "Origin")}
            try:
                probed = media.probe_media_sync(url, timeout=10.0, headers=fallback_headers)
                stream_headers = fallback_headers
            except RuntimeError as e2:
                if is_cloudflare_antibot_error(str(e2)):
                    raise ResolveError(CLOUDFLARE_ANTIBOT_MESSAGE, code="cloudflare_antibot") from e2
                return None
        else:
            return None

    if not probed or (not probed.get("has_video") and not probed.get("has_audio")):
        return None

    parsed = urllib.parse.urlparse(url)
    path_low = urllib.parse.unquote(parsed.path or "").lower()
    ct_low = (content_type_hint or "").lower()
    stem = Path(urllib.parse.unquote(parsed.path or "")).stem
    clean_hint = re.sub(r"\s+", " ", (title_hint or "")).strip()[:140]
    title = clean_hint or re.sub(r"[_\-]+", " ", stem).strip()[:120] or (parsed.hostname or "Media trực tiếp")
    is_hls = path_low.endswith(".m3u8") or "mpegurl" in ct_low
    is_dash = path_low.endswith(".mpd") or "dash+xml" in ct_low
    protocol = "m3u8_native" if is_hls else ("http_dash_segments" if is_dash else parsed.scheme.lower())
    ext_name = extractor_label or ("HLS Stream" if is_hls else ("DASH Stream" if is_dash else "Direct Media"))
    return {
        "title": title,
        "thumbnail": thumbnail,
        "duration": probed.get("duration"),
        "is_live": bool(probed.get("is_live")),
        "extractor": ext_name,
        "uploader": (urllib.parse.urlparse(webpage_url).hostname if webpage_url else None) or parsed.hostname,
        "webpage_url": webpage_url or referer or url,
        "resolved_url": url,
        "youtube_id": None,
        "streams": [{
            "url": url,
            "headers": stream_headers,
            "has_video": bool(probed.get("has_video")),
            "has_audio": bool(probed.get("has_audio")),
            "vcodec": probed.get("vcodec") or "",
            "acodec": probed.get("acodec") or "",
            "height": int(probed.get("height") or 0),
            "protocol": protocol,
        }],
    }


# ---------- Bộ quét & trích xuất video tổng quát từ trang web bất kỳ ----------
def _safe_fetch(
    url: str,
    *,
    referer: str | None = None,
    timeout: float = 11.0,
    max_bytes: int = 2_000_000,
    max_redirects: int = 5,
) -> dict:
    """Tải nội dung HTTP công khai có kiểm tra SSRF ở TỪNG bước chuyển hướng và giới hạn dung lượng RAM.
    Tự nhận diện trang media không đuôi (video/*, m3u8, mpd) và cảnh báo sạch nếu gặp Cloudflare anti-bot.
    """
    current = url
    req_headers = {
        "User-Agent": _DESKTOP_UA,
        "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
        "Accept-Language": "vi-VN,vi;q=0.9,en-US;q=0.8,en;q=0.7",
    }
    if referer and referer.startswith(("http://", "https://")) and _is_public_http_url(referer):
        req_headers["Referer"] = referer

    with httpx.Client(follow_redirects=False, timeout=timeout, headers=req_headers) as hc:
        for _ in range(max_redirects + 1):
            if not _is_public_http_url(current):
                raise ResolveError(
                    "Đường dẫn trỏ tới địa chỉ nội bộ hoặc không được phép truy cập công khai.",
                    code="invalid_url",
                )
            with hc.stream("GET", current) as r:
                status = r.status_code
                hdrs = dict(r.headers)
                if status in (301, 302, 303, 307, 308):
                    loc = r.headers.get("location")
                    if not loc:
                        break
                    current = urllib.parse.urljoin(current, loc.strip())
                    continue

                ct = r.headers.get("content-type") or ""
                sniff_ct = _sniff_media_content_type(ct)
                if sniff_ct:
                    # Đọc nhanh tối đa 2KB để xác thực mà không tải cả tệp video vào RAM
                    prefix = b""
                    for chunk in r.iter_bytes(chunk_size=2048):
                        prefix += chunk
                        if len(prefix) >= 2048:
                            break
                    cookie_hdr = "; ".join(f"{k}={v}" for k, v in hc.cookies.items())
                    return {
                        "url": current,
                        "status": status,
                        "content_type": sniff_ct,
                        "is_direct_media": True,
                        "text": "",
                        "headers": hdrs,
                        "cookie": cookie_hdr or None,
                    }

                chunks: list[bytes] = []
                total = 0
                for chunk in r.iter_bytes(chunk_size=16384):
                    if not chunk:
                        continue
                    rem = max_bytes - total
                    if rem <= 0:
                        break
                    chunks.append(chunk[:rem])
                    total += min(len(chunk), rem)
                    if total >= max_bytes:
                        break
                raw_bytes = b"".join(chunks)

                # Kiểm tra lại nội dung nếu CDN trả text/plain hoặc application/octet-stream nhưng thực tế là #EXTM3U / <MPD
                sniff_body = _sniff_media_content_type(ct, raw_bytes[:512])
                if sniff_body:
                    cookie_hdr = "; ".join(f"{k}={v}" for k, v in hc.cookies.items())
                    return {
                        "url": current,
                        "status": status,
                        "content_type": sniff_body,
                        "is_direct_media": True,
                        "text": "",
                        "headers": hdrs,
                        "cookie": cookie_hdr or None,
                    }

                enc = r.encoding or "utf-8"
                try:
                    text = raw_bytes.decode(enc, errors="replace")
                except LookupError:
                    text = raw_bytes.decode("utf-8", errors="replace")

                if _is_cloudflare_challenge_response(status, hdrs, text):
                    raise ResolveError(CLOUDFLARE_ANTIBOT_MESSAGE, code="cloudflare_antibot")

                cookie_hdr = "; ".join(f"{k}={v}" for k, v in hc.cookies.items())
                return {
                    "url": current,
                    "status": status,
                    "content_type": ct,
                    "is_direct_media": False,
                    "text": text,
                    "headers": hdrs,
                    "cookie": cookie_hdr or None,
                }

    raise ResolveError("Trang nguồn chuyển hướng quá nhiều lần.", code="too_many_redirects")


def _clean_candidate_url(raw: str | None, base_url: str) -> str | None:
    if not raw:
        return None
    s = html_lib.unescape(str(raw).strip())
    s = s.replace("\\/", "/").replace("\\u002F", "/").replace("\\u002f", "/").replace("\\u0026", "&")
    s = s.strip(" \"'`()[]{};,")
    if not s or len(s) < 4 or len(s) > 2000:
        return None
    low = s.lower()
    if low.startswith(("javascript:", "blob:", "data:", "mailto:", "tel:", "about:", "#")):
        return None
    if s.startswith("//"):
        s = "https:" + s
    elif not low.startswith(("http://", "https://")):
        s = urllib.parse.urljoin(base_url, s)
    try:
        p = urllib.parse.urlparse(s)
    except Exception:
        return None
    if p.scheme.lower() not in ("http", "https") or not p.netloc:
        return None
    return s


def _maybe_decode_base64_url(raw: str | None) -> str | None:
    if not raw:
        return None
    s = str(raw).strip()
    if len(s) < 16 or len(s) > 1600:
        return None
    if not re.fullmatch(r"[A-Za-z0-9+/=_-]+", s):
        return None
    padded = s + ("=" * (-len(s) % 4))
    for decoder in (base64.b64decode, base64.urlsafe_b64decode):
        try:
            dec = decoder(padded).decode("utf-8", errors="strict").strip()
            if dec.startswith(("http://", "https://")) and not any(ord(c) < 32 for c in dec):
                return dec
        except Exception:
            continue
    return None


def _is_ignored_media_url(url: str) -> bool:
    low = (url or "").lower()
    return any(h in low for h in _IGNORE_MEDIA_URL_HINTS)


def _is_ignored_iframe_url(url: str) -> bool:
    try:
        p = urllib.parse.urlparse(url)
    except Exception:
        return True
    host = (p.hostname or "").lower()
    path = (p.path or "").lower()
    if not host:
        return True
    if _host_matches(host, _IGNORE_IFRAME_HOST_HINTS):
        return True
    if any(h in path for h in _IGNORE_IFRAME_PATH_HINTS):
        return True
    return False


def _classify_media_url(url: str, *, content_type: str = "", label: str = "") -> tuple[str, str]:
    """Trả về (kind, quality_hint) cho một ứng viên video/luồng."""
    low = (url or "").lower()
    path_low = urllib.parse.unquote(urllib.parse.urlparse(url).path or "").lower()
    ct_low = (content_type or "").lower()
    if path_low.endswith(".m3u8") or "mpegurl" in ct_low:
        kind = "hls"
    elif path_low.endswith(".mpd") or "dash+xml" in ct_low:
        kind = "dash"
    elif path_low.endswith(_DIRECT_AUDIO_EXTS) or ct_low.startswith("audio/"):
        kind = "audio"
    elif path_low.endswith(_DIRECT_VIDEO_EXTS) or ct_low.startswith("video/"):
        kind = "mp4"
    elif _is_known_platform_url(url):
        kind = "embed"
    else:
        kind = "web"

    q = ""
    for src in (label, url):
        m = _QUALITY_RE.search(src or "")
        if m:
            q = f"{m.group(1)}p"
            break
    if not q:
        q = {
            "hls": "HLS",
            "dash": "DASH",
            "mp4": "MP4",
            "audio": "Audio",
            "embed": "Nhúng",
            "web": "Web",
        }.get(kind, "")
    return kind, q


def _platform_display_name(url: str, kind: str) -> str:
    host = (urllib.parse.urlparse(url).hostname or "").lower()
    if extract_youtube_id(url):
        return "YouTube"
    if "bilibili.com" in host or "b23.tv" in host:
        return "Bilibili"
    if "facebook.com" in host or "fb.watch" in host:
        return "Facebook"
    if "tiktok.com" in host:
        return "TikTok"
    if "douyin.com" in host or "iesdouyin.com" in host:
        return "Douyin"
    if "vimeo.com" in host:
        return "Vimeo"
    if "dailymotion.com" in host or "dai.ly" in host:
        return "Dailymotion"
    if "twitch.tv" in host:
        return "Twitch"
    if "ok.ru" in host:
        return "OK.ru"
    if "vk.com" in host or "vkvideo.ru" in host:
        return "VK Video"
    if "rumble.com" in host:
        return "Rumble"
    if "streamable.com" in host:
        return "Streamable"
    if "drive.google.com" in host:
        return "Google Drive"
    if kind == "hls":
        return "HLS (.m3u8)"
    if kind == "dash":
        return "DASH (.mpd)"
    if kind == "audio":
        return "Âm thanh"
    if kind == "mp4":
        return host or "Video trực tiếp"
    return host or "Web"


def _extract_embedded_param_urls(url: str) -> list[str]:
    """Tách URL media/video nằm trong tham số truy vấn của trình phát iframe tổng quát (?url=, ?file=, ?src=, ?v=...)."""
    if _is_known_platform_url(url):
        return []
    try:
        parsed = urllib.parse.urlparse(url)
        qs = urllib.parse.parse_qs(parsed.query)
    except Exception:
        return []
    found: list[str] = []
    param_names = ("url", "src", "file", "video", "stream", "m3u8", "mp4", "link", "source", "play", "media", "embed", "v")
    for name in param_names:
        for val in qs.get(name) or []:
            raw_v = urllib.parse.unquote(val or "").strip()
            for candidate in (raw_v, _maybe_decode_base64_url(raw_v)):
                if not candidate or not candidate.startswith(("http://", "https://")):
                    continue
                norm = normalize_url(candidate)
                if is_direct_media_url(norm) or _is_known_platform_url(norm):
                    found.append(norm)
    return found


class _PageMediaParser(HTMLParser):
    """Trình phân tích HTML nhẹ bằng thư viện chuẩn Python để tìm video, nguồn nhúng, meta OG và JSON-LD."""

    _VIDEO_ATTRS = (
        "src", "data-src", "data-url", "data-hls", "data-m3u8", "data-mp4",
        "data-video", "data-video-url", "data-file", "data-stream",
    )
    _DATA_HINT_ATTRS = (
        "data-video", "data-video-url", "data-stream", "data-hls", "data-m3u8", "data-mp4",
        "data-embed", "data-iframe", "data-player", "data-link", "data-source", "data-file",
    )
    _IFRAME_ATTRS = ("src", "data-src", "data-lazy-src", "data-litespeed-src", "data-original", "data-url")

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.title = ""
        self.og_title = ""
        self.og_image = ""
        self.canonical = ""
        self.meta_videos: list[tuple[str, str]] = []
        self.videos: list[dict] = []
        self.iframes: list[dict] = []
        self.direct_links: list[tuple[str, str]] = []
        self.data_hints: list[tuple[str, str]] = []
        self.json_ld_blocks: list[str] = []
        self.script_blocks: list[str] = []

        self._in_title = False
        self._title_parts: list[str] = []
        self._in_script = False
        self._script_is_ld = False
        self._script_parts: list[str] = []
        self._script_total_chars = 0
        self._in_video_depth = 0
        self._in_audio_depth = 0
        self._current_poster = ""
        self._in_a_href: str | None = None
        self._a_text_parts: list[str] = []

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        t = tag.lower()
        ad = {k.lower(): (v or "").strip() for k, v in attrs if k}

        if t == "title":
            self._in_title = True
            return
        if t == "meta":
            prop = (ad.get("property") or ad.get("name") or "").lower()
            content = ad.get("content") or ""
            if not content:
                return
            if prop in ("og:title", "twitter:title") and not self.og_title:
                self.og_title = content
            elif prop in ("og:image", "twitter:image", "og:image:secure_url") and not self.og_image:
                self.og_image = content
            elif prop in ("og:video", "og:video:url", "og:video:secure_url", "twitter:player:stream", "twitter:player"):
                self.meta_videos.append((content, f"Meta {prop}"))
            return
        if t == "link":
            rel = ad.get("rel", "").lower()
            if "canonical" in rel and ad.get("href") and not self.canonical:
                self.canonical = ad["href"]
            return
        if t == "video":
            self._in_video_depth += 1
            poster = ad.get("poster") or ""
            self._current_poster = poster
            if poster and not self.og_image:
                self.og_image = poster
            for ak in self._VIDEO_ATTRS:
                val = ad.get(ak)
                if val:
                    self.videos.append({
                        "url": val,
                        "type": ad.get("type") or "",
                        "label": ad.get("title") or ad.get("data-quality") or "",
                        "poster": poster,
                        "source": "Thẻ <video>",
                        "is_audio": False,
                    })
            return
        if t == "audio":
            self._in_audio_depth += 1
            for ak in ("src", "data-src", "data-url"):
                val = ad.get(ak)
                if val:
                    self.videos.append({
                        "url": val,
                        "type": ad.get("type") or "audio/mpeg",
                        "label": ad.get("title") or "",
                        "poster": "",
                        "source": "Thẻ <audio>",
                        "is_audio": True,
                    })
            return
        if t == "source" and (self._in_video_depth > 0 or self._in_audio_depth > 0):
            for ak in ("src", "data-src", "data-url"):
                val = ad.get(ak)
                if val:
                    lbl = ad.get("label") or ad.get("res") or ad.get("size") or ad.get("data-quality") or ""
                    self.videos.append({
                        "url": val,
                        "type": ad.get("type") or "",
                        "label": lbl,
                        "poster": self._current_poster,
                        "source": "Thẻ <audio>" if self._in_audio_depth > 0 and self._in_video_depth == 0 else "Thẻ <video>",
                        "is_audio": self._in_audio_depth > 0 and self._in_video_depth == 0,
                    })
            return
        if t == "iframe":
            for ak in self._IFRAME_ATTRS:
                val = ad.get(ak)
                if val:
                    self.iframes.append({"url": val, "title": ad.get("title") or ""})
                    break
            return
        if t in ("embed", "object"):
            val = ad.get("src") or ad.get("data") or ""
            if val:
                self.iframes.append({"url": val, "title": ad.get("title") or ""})
            return
        if t == "script":
            stype = (ad.get("type") or "").lower()
            if not ad.get("src") and self._script_total_chars < 650_000:
                self._in_script = True
                self._script_is_ld = "ld+json" in stype
                self._script_parts = []
            return
        if t == "a":
            href = ad.get("href") or ""
            if href:
                self._in_a_href = href
                self._a_text_parts = []

        # Thu thập các thuộc tính data-* hay dùng ở trang xem phim / bài viết để gắn link nguồn phát hoặc iframe
        for ak in self._DATA_HINT_ATTRS:
            val = ad.get(ak)
            if val and ("://" in val or val.startswith("//") or any(ext in val.lower() for ext in (".m3u8", ".mp4", ".mpd", ".webm"))):
                lbl = ad.get("title") or ad.get("data-title") or ad.get("data-name") or ad.get("data-quality") or ""
                self.data_hints.append((val, lbl))

    def handle_endtag(self, tag: str) -> None:
        t = tag.lower()
        if t == "title":
            self._in_title = False
            if not self.title:
                self.title = re.sub(r"\s+", " ", "".join(self._title_parts)).strip()
            self._title_parts = []
        elif t == "video":
            self._in_video_depth = max(0, self._in_video_depth - 1)
            if self._in_video_depth == 0:
                self._current_poster = ""
        elif t == "audio":
            self._in_audio_depth = max(0, self._in_audio_depth - 1)
        elif t == "script" and self._in_script:
            text = "".join(self._script_parts)
            self._in_script = False
            self._script_parts = []
            if text:
                self._script_total_chars += len(text)
                if self._script_is_ld:
                    self.json_ld_blocks.append(text[:200_000])
                else:
                    self.script_blocks.append(text[:250_000])
        elif t == "a" and self._in_a_href is not None:
            a_text = re.sub(r"\s+", " ", "".join(self._a_text_parts)).strip()[:120]
            self.direct_links.append((self._in_a_href, a_text))
            self._in_a_href = None
            self._a_text_parts = []

    def handle_data(self, data: str) -> None:
        if self._in_title:
            self._title_parts.append(data)
        elif self._in_script:
            if len(self._script_parts) < 2000:
                self._script_parts.append(data)
        elif self._in_a_href is not None:
            if len(self._a_text_parts) < 20:
                self._a_text_parts.append(data)


def _walk_json_ld_videos(node, out: list[dict]) -> None:
    if isinstance(node, list):
        for item in node:
            _walk_json_ld_videos(item, out)
        return
    if not isinstance(node, dict):
        return
    raw_type = node.get("@type")
    types = [raw_type] if isinstance(raw_type, str) else (raw_type if isinstance(raw_type, list) else [])
    is_video_obj = any("video" in str(t).lower() for t in types)
    if is_video_obj or node.get("contentUrl") or node.get("embedUrl"):
        name = str(node.get("name") or "").strip()
        thumb = node.get("thumbnailUrl")
        if isinstance(thumb, list):
            thumb = thumb[0] if thumb else None
        elif isinstance(thumb, dict):
            thumb = thumb.get("url")
        for key, src_label in (("contentUrl", "JSON-LD contentUrl"), ("embedUrl", "JSON-LD embedUrl")):
            val = node.get(key)
            if isinstance(val, str) and val.strip():
                out.append({
                    "url": val.strip(),
                    "title": name,
                    "thumbnail": thumb if isinstance(thumb, str) else None,
                    "source": src_label,
                })
    for v in node.values():
        if isinstance(v, (dict, list)):
            _walk_json_ld_videos(v, out)


def _extract_media_from_scripts(scripts: list[str], base_url: str) -> list[tuple[str, str]]:
    """Tìm URL luồng .m3u8/.mp4/.mpd/.webm/.mp3 trong các khối JS cấu hình trình phát (JWPlayer, Video.js, DPlayer, Artplayer, HLS.js...)."""
    found: list[tuple[str, str]] = []
    seen: set[str] = set()
    for raw in scripts:
        if not raw:
            continue
        cleaned = raw.replace("\\/", "/").replace("\\u002F", "/").replace("\\u002f", "/").replace("\\u0026", "&")
        for m in _MEDIA_URL_ABS_RE.finditer(cleaned):
            u = _clean_candidate_url(m.group(0), base_url)
            if u and u not in seen and not _is_ignored_media_url(u):
                seen.add(u)
                found.append((u, "Trình phát JS"))
        for m in _MEDIA_URL_KV_RE.finditer(cleaned):
            u = _clean_candidate_url(m.group(1), base_url)
            if u and u not in seen and not _is_ignored_media_url(u):
                seen.add(u)
                found.append((u, "Trình phát JS"))
        for m in _ATOB_RE.finditer(cleaned):
            dec = _maybe_decode_base64_url(m.group(1))
            if dec:
                u = _clean_candidate_url(dec, base_url)
                if u and u not in seen and (is_direct_media_url(u) or _is_known_platform_url(u)) and not _is_ignored_media_url(u):
                    seen.add(u)
                    found.append((u, "Trình phát JS (Base64)"))
        if len(found) >= 24:
            break
    return found


def _score_candidate(cand: dict) -> tuple[int, int]:
    """Xếp hạng ứng viên video: ưu tiên HLS/MP4 từ thẻ video/JS/JSON-LD, tránh đoạn .ts đơn lẻ."""
    kind = cand.get("kind") or "web"
    url = (cand.get("url") or "").lower()
    src = cand.get("source") or ""
    score = 0
    if kind == "hls":
        score += 100
        if any(k in url for k in ("master.m3u8", "index.m3u8", "playlist.m3u8")):
            score += 12
    elif kind == "mp4":
        score += 92
        if url.split("?", 1)[0].endswith(".ts"):
            score -= 55
    elif kind == "dash":
        score += 88
    elif kind == "embed":
        score += 84
    elif kind == "audio":
        score += 55
    else:
        score += 40

    if "Thẻ <video>" in src or "contentUrl" in src or "Luồng trực tiếp" in src:
        score += 15
    elif "Trình phát JS" in src or "Iframe" in src or "yt-dlp" in src:
        score += 10
    elif "Meta" in src:
        score += 8
    elif "Liên kết tệp" in src:
        score -= 15

    q = cand.get("quality") or ""
    m_q = re.match(r"(\d+)p", q)
    q_num = int(m_q.group(1)) if m_q else 0
    if q_num >= 1080:
        score += 8
    elif q_num >= 720:
        score += 5
    return (score, q_num)


def _scan_html_tree(
    start_url: str,
    *,
    referer: str | None = None,
    max_depth: int = 2,
    max_iframe_fetches: int = 5,
    deadline_sec: float = 16.0,
) -> dict:
    """Quét đệ quy trang HTML và các iframe nhúng (tối đa max_depth tầng) để thu thập mọi video/luồng media."""
    t_start = time.monotonic()
    visited_pages: set[str] = set()
    candidates: dict[str, dict] = {}
    scanned_iframes = 0
    root_title = ""
    root_thumb: str | None = None
    root_final_url = start_url
    cf_blocked_iframes = 0

    def _add_candidate(
        raw_url: str,
        *,
        cand_referer: str | None,
        source: str,
        title: str = "",
        thumbnail: str | None = None,
        content_type: str = "",
        label: str = "",
        cookie: str | None = None,
        cookie_source_url: str | None = None,
        depth: int = 0,
    ) -> None:
        norm = normalize_url(raw_url)
        if not norm.startswith(("http://", "https://")) or _is_ignored_media_url(norm):
            return
        kind, quality = _classify_media_url(norm, content_type=content_type, label=label)
        if kind == "web" and not content_type:
            return
        entry = {
            "url": norm,
            "referer": cand_referer,
            "kind": kind,
            "quality": quality,
            "source": f"{source} (iframe)" if depth > 0 and "iframe" not in source.lower() else source,
            "platform": _platform_display_name(norm, kind),
            "title": re.sub(r"\s+", " ", (title or "")).strip()[:140],
            "thumbnail": thumbnail,
            "duration": None,
            "content_type": content_type,
            "_cookie": cookie,
            "_cookie_source": cookie_source_url,
        }
        prev = candidates.get(norm)
        if prev is None or _score_candidate(entry) > _score_candidate(prev):
            if prev and not entry["title"] and prev.get("title"):
                entry["title"] = prev["title"]
            if prev and not entry["thumbnail"] and prev.get("thumbnail"):
                entry["thumbnail"] = prev["thumbnail"]
            candidates[norm] = entry

    def _visit(page_url: str, page_ref: str | None, depth: int) -> None:
        nonlocal scanned_iframes, root_title, root_thumb, root_final_url, cf_blocked_iframes
        if time.monotonic() - t_start > deadline_sec:
            return
        norm_page = page_url.split("#", 1)[0]
        if norm_page in visited_pages:
            return
        visited_pages.add(norm_page)

        try:
            fetched = _safe_fetch(page_url, referer=page_ref, timeout=10.0 if depth == 0 else 7.5)
        except ResolveError as e:
            if e.code == "cloudflare_antibot":
                if depth == 0:
                    raise
                cf_blocked_iframes += 1
                return
            if depth == 0:
                raise
            return
        except Exception:
            if depth == 0:
                return
            return

        final_url = fetched["url"]
        visited_pages.add(final_url.split("#", 1)[0])
        if depth == 0:
            root_final_url = final_url

        # URL thực tế trả về thẳng luồng media (video/*, audio/*, m3u8, mpd) không có đuôi mở rộng!
        if fetched["is_direct_media"]:
            _add_candidate(
                final_url,
                cand_referer=page_ref,
                source="Luồng trực tiếp",
                title=root_title or (urllib.parse.urlparse(final_url).hostname or "Video trực tiếp"),
                thumbnail=root_thumb,
                content_type=fetched["content_type"],
                cookie=fetched.get("cookie"),
                cookie_source_url=final_url,
                depth=depth,
            )
            return

        html_text = fetched["text"] or ""
        if not html_text:
            return

        # Xử lý trang chuyển tiếp nhỏ bằng <meta http-equiv="refresh" content="0;url=...">
        if len(html_text) < 8192 and depth < max_depth:
            m_ref = _META_REFRESH_RE.search(html_text)
            if m_ref:
                next_u = _clean_candidate_url(m_ref.group(1), final_url)
                if next_u and next_u.split("#", 1)[0] not in visited_pages:
                    _visit(next_u, final_url, depth + 1)

        parser = _PageMediaParser()
        try:
            parser.feed(html_text)
            parser.close()
        except Exception:
            pass

        page_title = (parser.og_title or parser.title or "").strip()[:140]
        page_thumb = _clean_candidate_url(parser.og_image, final_url) if parser.og_image else None
        if depth == 0:
            root_title = page_title or (urllib.parse.urlparse(final_url).hostname or "Trang web")
            root_thumb = page_thumb
        effective_title = page_title or root_title
        effective_thumb = page_thumb or root_thumb
        cookie = fetched.get("cookie")

        # 1. Thẻ <video> / <source> / <audio>
        for v in parser.videos:
            u = _clean_candidate_url(v.get("url"), final_url)
            if not u:
                continue
            ct = v.get("type") or ("audio/mpeg" if v.get("is_audio") else "video/mp4")
            _add_candidate(
                u,
                cand_referer=final_url,
                source=v.get("source") or "Thẻ <video>",
                title=effective_title,
                thumbnail=_clean_candidate_url(v.get("poster"), final_url) or effective_thumb,
                content_type=ct,
                label=v.get("label") or "",
                cookie=cookie,
                cookie_source_url=final_url,
                depth=depth,
            )

        # 2. JSON-LD VideoObject
        ld_items: list[dict] = []
        for raw_ld in parser.json_ld_blocks:
            try:
                parsed_ld = json.loads(raw_ld)
                _walk_json_ld_videos(parsed_ld, ld_items)
            except Exception:
                continue
        iframe_queue: list[tuple[str, str]] = []
        for item in ld_items:
            u = _clean_candidate_url(item.get("url"), final_url)
            if not u:
                continue
            norm_u = normalize_url(u)
            if is_direct_media_url(norm_u) or _is_known_platform_url(norm_u):
                _add_candidate(
                    norm_u,
                    cand_referer=final_url,
                    source=item.get("source") or "JSON-LD",
                    title=item.get("title") or effective_title,
                    thumbnail=_clean_candidate_url(item.get("thumbnail"), final_url) or effective_thumb,
                    cookie=cookie,
                    cookie_source_url=final_url,
                    depth=depth,
                )
            elif not _is_ignored_iframe_url(norm_u):
                iframe_queue.append((norm_u, item.get("title") or effective_title))

        # 3. Meta OpenGraph / Twitter video
        for raw_mv, mv_src in parser.meta_videos:
            u = _clean_candidate_url(raw_mv, final_url)
            if not u:
                continue
            norm_u = normalize_url(u)
            if is_direct_media_url(norm_u) or _is_known_platform_url(norm_u):
                _add_candidate(
                    norm_u,
                    cand_referer=final_url,
                    source=mv_src,
                    title=effective_title,
                    thumbnail=effective_thumb,
                    cookie=cookie,
                    cookie_source_url=final_url,
                    depth=depth,
                )
            elif "player" in mv_src.lower() and not _is_ignored_iframe_url(norm_u):
                iframe_queue.append((norm_u, effective_title))

        # 4. Inline JS player configs (JWPlayer, Video.js, DPlayer, Artplayer, HLS.js, Next.js...)
        for js_u, js_src in _extract_media_from_scripts(parser.script_blocks, final_url):
            _add_candidate(
                js_u,
                cand_referer=final_url,
                source=js_src,
                title=effective_title,
                thumbnail=effective_thumb,
                cookie=cookie,
                cookie_source_url=final_url,
                depth=depth,
            )

        # 5. Thuộc tính data-* (nút chọn server / tập phim / trình phát nhúng)
        for raw_du, du_lbl in parser.data_hints:
            u = _clean_candidate_url(raw_du, final_url)
            if not u:
                continue
            norm_u = normalize_url(u)
            if is_direct_media_url(norm_u) or _is_known_platform_url(norm_u):
                _add_candidate(
                    norm_u,
                    cand_referer=final_url,
                    source="Dữ liệu trình phát",
                    title=du_lbl or effective_title,
                    thumbnail=effective_thumb,
                    label=du_lbl,
                    cookie=cookie,
                    cookie_source_url=final_url,
                    depth=depth,
                )
            elif not _is_ignored_iframe_url(norm_u) and any(
                k in norm_u.lower() for k in ("embed", "player", "video", "stream", "play", "watch")
            ):
                iframe_queue.append((norm_u, du_lbl or effective_title))

        # 6. Liên kết <a href="...mp4/.m3u8"> trực tiếp
        for raw_href, a_text in parser.direct_links:
            u = _clean_candidate_url(raw_href, final_url)
            if u and is_direct_media_url(u):
                _add_candidate(
                    u,
                    cand_referer=final_url,
                    source="Liên kết tệp",
                    title=a_text or effective_title,
                    thumbnail=effective_thumb,
                    cookie=cookie,
                    cookie_source_url=final_url,
                    depth=depth,
                )

        # 7. Iframe / Embed / Object players
        for ifr in parser.iframes:
            u = _clean_candidate_url(ifr.get("url"), final_url)
            if not u or _is_ignored_iframe_url(u):
                continue
            norm_u = normalize_url(u)
            ifr_title = ifr.get("title") or effective_title
            if is_direct_media_url(norm_u) or _is_known_platform_url(norm_u):
                _add_candidate(
                    norm_u,
                    cand_referer=final_url,
                    source="Iframe nhúng",
                    title=ifr_title,
                    thumbnail=effective_thumb,
                    cookie=cookie,
                    cookie_source_url=final_url,
                    depth=depth,
                )
                continue
            # Kiểm tra tham số ?url=... / ?file=... / ?src=... nằm ngay trên URL của iframe
            param_hits = _extract_embedded_param_urls(u)
            for pu in param_hits:
                _add_candidate(
                    pu,
                    cand_referer=u,
                    source="Iframe nhúng",
                    title=ifr_title,
                    thumbnail=effective_thumb,
                    cookie=cookie,
                    cookie_source_url=final_url,
                    depth=depth + 1,
                )
            if not param_hits:
                iframe_queue.append((u, ifr_title))

        # Đệ quy vào các iframe trình phát chưa rõ nguồn (giới hạn max_depth & max_iframe_fetches để luôn nhanh)
        if depth < max_depth and iframe_queue:
            seen_ifr: set[str] = set()
            for ifr_u, _ in iframe_queue:
                if scanned_iframes >= max_iframe_fetches or (time.monotonic() - t_start) > deadline_sec:
                    break
                key = ifr_u.split("#", 1)[0]
                if key in seen_ifr or key in visited_pages:
                    continue
                seen_ifr.add(key)
                scanned_iframes += 1
                _visit(ifr_u, final_url, depth + 1)

    _visit(start_url, referer, 0)
    ranked = sorted(candidates.values(), key=_score_candidate, reverse=True)
    return {
        "page_url": root_final_url,
        "page_title": root_title or (urllib.parse.urlparse(root_final_url).hostname or "Trang web"),
        "thumbnail": root_thumb,
        "candidates": ranked,
        "scanned_iframes": scanned_iframes,
        "cf_blocked_iframes": cf_blocked_iframes,
    }


def _scan_with_ytdlp_quick(url: str, referer: str | None = None) -> list[dict]:
    """Dùng yt-dlp ở chế độ nhẹ (không tải) để phát hiện video/playlist trên 1.000+ trang web được hỗ trợ."""
    from yt_dlp import YoutubeDL
    from yt_dlp.utils import DownloadError

    opts: dict = {
        "quiet": True,
        "no_warnings": True,
        "skip_download": True,
        "extract_flat": "in_playlist",
        "playlistend": 12,
        "socket_timeout": 10,
        "js_runtimes": {"deno": {}, "node": {}},
    }
    if referer:
        opts["http_headers"] = {"Referer": referer}
    cookies_path = config.get_cookies_path()
    if cookies_path:
        opts["cookiefile"] = cookies_path

    try:
        with YoutubeDL(opts) as ydl:
            info = ydl.extract_info(url, download=False)
    except DownloadError as e:
        if is_cloudflare_antibot_error(str(e)):
            raise ResolveError(CLOUDFLARE_ANTIBOT_MESSAGE, code="cloudflare_antibot") from e
        return []
    except Exception:
        return []

    if not isinstance(info, dict):
        return []

    items: list[dict] = []
    if info.get("_type") in ("playlist", "multi_video"):
        for entry in (info.get("entries") or [])[:12]:
            if not isinstance(entry, dict):
                continue
            eu = entry.get("webpage_url") or entry.get("url")
            if not eu or not str(eu).startswith(("http://", "https://")):
                continue
            norm_eu = normalize_url(str(eu))
            kind, quality = _classify_media_url(norm_eu)
            if kind == "web":
                kind = "embed"
            items.append({
                "url": norm_eu,
                "referer": info.get("webpage_url") or referer,
                "kind": kind,
                "quality": quality or (f"{entry['height']}p" if entry.get("height") else "Video"),
                "source": f"yt-dlp ({info.get('extractor_key') or 'Web'})",
                "platform": entry.get("ie_key") or info.get("extractor_key") or _platform_display_name(norm_eu, kind),
                "title": (entry.get("title") or info.get("title") or "Video").strip()[:140],
                "thumbnail": entry.get("thumbnail") or info.get("thumbnail"),
                "duration": entry.get("duration"),
            })
        return items

    target_u = info.get("webpage_url") or url
    direct_u = info.get("url")
    use_u = target_u
    if direct_u and str(direct_u).startswith(("http://", "https://")) and is_direct_media_url(str(direct_u)):
        use_u = str(direct_u) if not _is_known_platform_url(target_u) else target_u
    norm_u = normalize_url(use_u)
    kind, quality = _classify_media_url(norm_u)
    if kind == "web":
        kind = "embed"
    if info.get("height"):
        quality = f"{int(info['height'])}p"
    items.append({
        "url": norm_u,
        "referer": info.get("webpage_url") or referer,
        "kind": kind,
        "quality": quality or "Video",
        "source": f"yt-dlp ({info.get('extractor_key') or 'Web'})",
        "platform": info.get("extractor_key") or _platform_display_name(norm_u, kind),
        "title": (info.get("title") or "Video").strip()[:140],
        "thumbnail": info.get("thumbnail"),
        "duration": info.get("duration"),
    })
    return items


def scan_webpage_videos(
    url: str,
    *,
    referer: str | None = None,
    max_depth: int = 2,
    include_ytdlp: bool = True,
) -> dict:
    """Quét bất kỳ đường dẫn trang web nào để liệt kê toàn bộ video, luồng HLS/MP4 và trình phát nhúng có thể dịch."""
    clean_url = normalize_url(url)
    if not clean_url.startswith(("http://", "https://")):
        raise ResolveError("Đường dẫn không hợp lệ (phải bắt đầu bằng http:// hoặc https://).", code="invalid_url")
    if not _is_public_http_url(clean_url):
        raise ResolveError("Đường dẫn trỏ tới địa chỉ nội bộ hoặc không hợp lệ.", code="invalid_url")
    clean_ref = _sanitize_referer(referer)

    # Nhanh 1: URL là tệp/luồng media trực tiếp (.mp4, .m3u8, .mpd, .mp3...)
    if is_direct_media_url(clean_url):
        kind, quality = _classify_media_url(clean_url)
        stem = Path(urllib.parse.unquote(urllib.parse.urlparse(clean_url).path or "")).stem
        title = re.sub(r"[_\-]+", " ", stem).strip()[:120] or (urllib.parse.urlparse(clean_url).hostname or "Media trực tiếp")
        return {
            "page_url": clean_url,
            "page_title": title,
            "thumbnail": None,
            "scanned_iframes": 0,
            "warning": None,
            "candidates": [{
                "id": "cand_1",
                "title": title,
                "url": clean_url,
                "referer": clean_ref,
                "kind": kind,
                "quality": quality,
                "source": "Luồng trực tiếp",
                "platform": _platform_display_name(clean_url, kind),
                "thumbnail": None,
                "duration": None,
            }],
        }

    # Nhanh 2: YouTube
    yt_id = extract_youtube_id(clean_url)
    if yt_id:
        yt_info = _youtube_oembed_info(yt_id)
        return {
            "page_url": yt_info["webpage_url"],
            "page_title": yt_info["title"],
            "thumbnail": yt_info["thumbnail"],
            "scanned_iframes": 0,
            "warning": None,
            "candidates": [{
                "id": "cand_1",
                "title": yt_info["title"],
                "url": yt_info["webpage_url"],
                "referer": None,
                "kind": "embed",
                "quality": "YouTube HD",
                "source": "YouTube Native",
                "platform": "YouTube",
                "thumbnail": yt_info["thumbnail"],
                "duration": yt_info.get("duration"),
            }],
        }

    # Nhanh 3: Douyin công khai
    if _is_douyin(clean_url):
        dy = _resolve_douyin_public(clean_url)
        if dy:
            return {
                "page_url": dy["webpage_url"],
                "page_title": dy["title"],
                "thumbnail": dy.get("thumbnail"),
                "scanned_iframes": 0,
                "warning": None,
                "candidates": [{
                    "id": "cand_1",
                    "title": dy["title"],
                    "url": dy["webpage_url"],
                    "referer": None,
                    "kind": "embed",
                    "quality": "720p",
                    "source": "Douyin công khai",
                    "platform": "Douyin",
                    "thumbnail": dy.get("thumbnail"),
                    "duration": dy.get("duration"),
                }],
            }

    # Bước 4: Quét HTML + JSON-LD + inline JS + iframe đệ quy (siêu nhẹ, giữ nguyên Referer của từng tầng)
    scan_err: ResolveError | None = None
    html_res = {
        "page_url": clean_url,
        "page_title": urllib.parse.urlparse(clean_url).hostname or "Trang web",
        "thumbnail": None,
        "candidates": [],
        "scanned_iframes": 0,
        "cf_blocked_iframes": 0,
    }
    try:
        html_res = _scan_html_tree(clean_url, referer=clean_ref, max_depth=max_depth)
    except ResolveError as e:
        scan_err = e
        if e.code == "cloudflare_antibot":
            raise

    merged: dict[str, dict] = {}
    for c in html_res["candidates"]:
        merged[c["url"]] = c

    # Bước 5: Chạy thêm yt-dlp nếu là nền tảng lớn hoặc trang HTML chưa tìm thấy luồng trực tiếp (ví dụ trang SPA/TED/Archive/Vimeo)
    if include_ytdlp and (_is_known_platform_url(clean_url) or not merged):
        try:
            ytdlp_items = _scan_with_ytdlp_quick(clean_url, referer=clean_ref)
        except ResolveError as e:
            if not merged:
                raise
            ytdlp_items = []
        for item in ytdlp_items:
            if item["url"] not in merged:
                merged[item["url"]] = item
                if not html_res["thumbnail"] and item.get("thumbnail"):
                    html_res["thumbnail"] = item["thumbnail"]
                if item.get("title") and html_res["page_title"] == (urllib.parse.urlparse(clean_url).hostname or "Trang web"):
                    html_res["page_title"] = item["title"]

    if not merged and scan_err is not None:
        raise scan_err

    ranked = sorted(merged.values(), key=_score_candidate, reverse=True)[:25]
    public_candidates = []
    for idx, c in enumerate(ranked, 1):
        public_candidates.append({
            "id": f"cand_{idx}",
            "title": c.get("title") or html_res["page_title"] or f"Video #{idx}",
            "url": c["url"],
            "referer": c.get("referer"),
            "kind": c.get("kind") or "web",
            "quality": c.get("quality") or "",
            "source": c.get("source") or "Trang web",
            "platform": c.get("platform") or "Web",
            "thumbnail": c.get("thumbnail") or html_res["thumbnail"],
            "duration": c.get("duration"),
        })

    warning = None
    if not public_candidates and html_res.get("cf_blocked_iframes"):
        warning = "Một số khung phát (iframe) trên trang này bật chống bot Cloudflare nên không thể quét tự động."
    elif not public_candidates:
        warning = (
            "Không tìm thấy luồng video công khai trong mã HTML tĩnh của trang này. "
            "Nếu trang tải video bằng JavaScript sau khi bấm Phát, hãy dùng «Nút Bookmarklet 1 chạm» ngay trên trình duyệt của bạn "
            "hoặc dán link .m3u8/.mp4 trực tiếp kèm Referer."
        )

    return {
        "page_url": html_res["page_url"],
        "page_title": html_res["page_title"],
        "thumbnail": html_res["thumbnail"],
        "scanned_iframes": html_res["scanned_iframes"],
        "warning": warning,
        "candidates": public_candidates,
    }


def _resolve_webpage_generic(
    url: str,
    *,
    referer: str | None = None,
    _depth: int = 0,
    prefer_muxed: bool = False,
) -> dict | None:
    """Tự động trích xuất video từ trang web bất kỳ (HTML5 <video>, JSON-LD, JS HLS/MP4, iframe nhúng) khi yt-dlp không đọc được."""
    if _depth > 2 or not _is_public_http_url(url):
        return None
    scan = _scan_html_tree(url, referer=referer, max_depth=max(1, 2 - _depth))
    cands = scan.get("candidates") or []
    if not cands:
        if scan.get("cf_blocked_iframes"):
            raise ResolveError(CLOUDFLARE_ANTIBOT_MESSAGE, code="cloudflare_antibot")
        return None

    page_title = scan.get("page_title") or ""
    page_thumb = scan.get("thumbnail")
    page_url = scan.get("page_url") or url
    page_host = urllib.parse.urlparse(page_url).hostname or "Web"

    for cand in cands[:5]:
        c_url = cand.get("url") or ""
        c_kind = cand.get("kind") or "web"
        c_ref = cand.get("referer") or page_url
        c_cookie = cand.get("_cookie")
        c_cookie_src = cand.get("_cookie_source")
        c_extra = {"Cookie": c_cookie} if c_cookie else None
        c_title = cand.get("title") or page_title
        c_thumb = cand.get("thumbnail") or page_thumb
        c_ct = cand.get("content_type") or ""

        if not c_url or not _is_public_http_url(c_url):
            continue

        # Ưu tiên thử các luồng media trực tiếp (.m3u8, .mp4, .mpd, audio, extensionless media)
        if c_kind in ("hls", "mp4", "dash", "audio"):
            ext_lbl = f"HLS ({page_host})" if c_kind == "hls" else f"Web ({page_host})"
            direct = _resolve_direct_media(
                c_url,
                referer=c_ref,
                extra_headers=c_extra,
                cookie_source_url=c_cookie_src,
                title_hint=c_title,
                thumbnail=c_thumb,
                webpage_url=page_url,
                content_type_hint=c_ct or ("application/vnd.apple.mpegurl" if c_kind == "hls" else ("video/mp4" if c_kind == "mp4" else None)),
                extractor_label=ext_lbl,
            )
            if direct:
                return direct

        # Nếu là trình phát nhúng từ nền tảng hỗ trợ (YouTube, Vimeo, Bilibili, Dailymotion, OK.ru, VK, Facebook...) → giải đệ quy
        if c_kind == "embed" and _depth < 2 and c_url != url:
            try:
                res = resolve(c_url, _depth=_depth + 1, prefer_muxed=prefer_muxed, referer=c_ref)
                if res:
                    if page_title and (not res.get("title") or res.get("title") == "Video"):
                        res["title"] = page_title
                    return res
            except ResolveError as e:
                if e.code == "cloudflare_antibot":
                    raise
                continue
            except Exception:
                continue

    return None


def _is_youtube(url: str) -> bool:
    return bool(extract_youtube_id(url))


def _is_douyin(url: str) -> bool:
    try:
        host = (urllib.parse.urlparse(url or "").hostname or "").lower()
    except Exception:
        return False
    return _host_matches(host, ("douyin.com", "iesdouyin.com"))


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


def _cache_put(key: tuple[str, bool, str, str], result: dict) -> dict:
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


def resolve(url: str, _depth: int = 0, prefer_muxed: bool = False, referer: str | None = None) -> dict:
    url = normalize_url(url)
    clean_ref = _sanitize_referer(referer)
    cookies_path = config.get_cookies_path()
    cache_key = (url, bool(prefer_muxed), cookies_path or "", clean_ref or "")
    if _depth == 0:
        cached = _RESOLVE_CACHE.get(cache_key)
        if cached and (time.time() - cached[0]) < _RESOLVE_CACHE_TTL:
            return copy.deepcopy(cached[1])

    if not url.startswith(("http://", "https://")) or not _is_public_http_url(url):
        raise ResolveError("Đường dẫn không hợp lệ hoặc trỏ tới địa chỉ nội bộ không được phép truy cập.", code="invalid_url")

    # Liên kết media trực tiếp (.mp4/.m3u8/.mpd/.webm/.mp3...) công khai: thăm dò nhanh bằng ffprobe kèm Referer/Origin
    if is_direct_media_url(url):
        direct = _resolve_direct_media(url, referer=clean_ref)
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

    base_opts: dict = {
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
    if clean_ref:
        base_opts["http_headers"] = {"Referer": clean_ref}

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
        if is_cloudflare_antibot_error(msg):
            raise ResolveError(CLOUDFLARE_ANTIBOT_MESSAGE, code="cloudflare_antibot") from last_err

        # Dự phòng tự động cho mọi trang web khác: quét HTML5 <video>, JSON-LD, JS HLS/MP4, luồng không đuôi & iframe nhúng
        if not yt_id and _depth < 2:
            try:
                web_res = _resolve_webpage_generic(url, referer=clean_ref, _depth=_depth, prefer_muxed=prefer_muxed)
                if web_res:
                    return _cache_put(cache_key, web_res)
            except ResolveError as web_err:
                if web_err.code == "cloudflare_antibot":
                    raise
            except Exception:
                pass

        low = msg.lower()
        code: str | None = None
        if "sign in" in low or "not a bot" in low or "logged-in" in low or "cookies" in low:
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
                "Hãy thử bấm «Quét web» hoặc dùng Bookmarklet 1 chạm ngay trên trình duyệt để lấy link luồng kèm Referer, "
                "hoặc chọn «Tải tệp video từ máy». "
                f"(Chi tiết: {msg.splitlines()[0][:180]})"
            )
        elif "unsupported url" in low or "no video formats" in low or "unable to extract" in low:
            code = "web_scan_suggested"
            msg = (
                "Không tìm thấy luồng video công khai trực tiếp trên trang web này. "
                "Hãy bấm nút «Quét web» để xem danh sách video/iframe trên trang, hoặc dùng nút Bookmarklet 1 chạm ngay khi video đang phát trên trình duyệt."
            )
        raise ResolveError(msg, code=code) from last_err

    webpage_url = info.get("webpage_url") or url
    yt_id = yt_id or extract_youtube_id(webpage_url)
    formats = info.get("requested_formats") or [info]

    if _depth < 2 and len(formats) == 1:
        only_url = formats[0].get("url") or ""
        norm_inner = normalize_url(only_url)
        if norm_inner and norm_inner != only_url:
            return resolve(norm_inner, _depth=_depth + 1, prefer_muxed=prefer_muxed, referer=webpage_url)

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
                return resolve(norm_u, _depth=_depth + 1, prefer_muxed=prefer_muxed, referer=webpage_url)
            if _depth < 2:
                web_ifr = _resolve_webpage_generic(
                    stream_url,
                    referer=webpage_url,
                    _depth=_depth + 1,
                    prefer_muxed=prefer_muxed,
                )
                if web_ifr:
                    return _cache_put(cache_key, web_ifr)
            raise ResolveError(
                "Trang này nhúng trình phát không đọc trực tiếp được. Hãy bấm nút «Quét web» để kiểm tra các khung phát, hoặc dùng Bookmarklet 1 chạm khi đang mở video trên trình duyệt.",
                code="web_scan_suggested",
            )

        raw_headers = dict(info.get("http_headers") or {})
        raw_headers.update(f.get("http_headers") or {})
        cookie_hdr = _extract_cookie_header(getattr(ydl, "cookiejar", None), stream_url)
        if cookie_hdr and "Cookie" not in raw_headers and "cookie" not in raw_headers:
            raw_headers["Cookie"] = cookie_hdr

        host_u = (urllib.parse.urlparse(stream_url).netloc or "").lower()
        skip_ref = any(h in host_u for h in _NO_FORCE_REFERER_HOSTS)
        if not skip_ref and "Referer" not in raw_headers and "referer" not in raw_headers:
            raw_headers["Referer"] = clean_ref or webpage_url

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
