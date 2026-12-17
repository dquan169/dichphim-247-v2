"""Lấy link luồng video trực tiếp từ YouTube, Facebook, Bilibili, TikTok, Douyin, Twitch... bằng yt-dlp
kèm bộ giải mã Douyin công khai (iesdouyin) và nhận diện YouTube gốc (oEmbed + Gemini Native).
"""
import json
import re
import urllib.parse
import urllib.request

import httpx
from yt_dlp import YoutubeDL
from yt_dlp.utils import DownloadError

from . import config

# Các CDN không cho phép gắn Referer giả của trang web khác (gắn vào dễ trả 403 Forbidden)
_NO_FORCE_REFERER_HOSTS = ("googlevideo.com", "fbcdn.net", "cdninstagram.com", "snssdk.com", "douyinvod.com")
_IPHONE_UA = (
    "Mozilla/5.0 (iPhone; CPU iPhone OS 17_4 like Mac OS X) "
    "AppleWebKit/605.1.15 (KHTML, like Gecko) Version/17.4 Mobile/15E148 Safari/604.1"
)
_YT_ID_RE = re.compile(
    r"(?:youtube\.com/(?:watch\?(?:[^#]*&)?v=|shorts/|embed/|live/|v/)|youtu\.be/)([A-Za-z0-9_-]{11})",
    re.IGNORECASE,
)


class ResolveError(Exception):
    pass


def extract_first_url(raw: str) -> str:
    """Tách URL đầu tiên nếu người dùng dán cả đoạn văn bản chia sẻ từ ứng dụng Bilibili/TikTok/Douyin/FB."""
    m = re.search(r"https?://[^\s<>\"'】\]）)]+", (raw or "").strip(), re.IGNORECASE)
    return m.group(0).rstrip(".,;!?") if m else (raw or "").strip()


def extract_youtube_id(url: str) -> str | None:
    m = _YT_ID_RE.search(url or "")
    return m.group(1) if m else None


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
    qs = urllib.parse.parse_qs(parsed.query)

    # Bilibili embed player: https://player.bilibili.com/player.html?bvid=BV1DpCizLEVv&page=1
    if "player.bilibili.com" in host or ("bilibili.com" in host and "player.html" in parsed.path):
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

    # Facebook embed player: https://www.facebook.com/plugins/video.php?href=...
    if "facebook.com" in host and "/plugins/video.php" in parsed.path:
        href = (qs.get("href") or [None])[0]
        if href:
            return urllib.parse.unquote(href)

    # Mobile / Music YouTube -> desktop URL chuẩn
    if host in ("m.youtube.com", "music.youtube.com"):
        return parsed._replace(netloc="www.youtube.com").geturl()

    # Mobile Facebook -> desktop URL chuẩn (yt-dlp đọc ổn định hơn m.facebook.com)
    if host in ("m.facebook.com", "mbasic.facebook.com"):
        return parsed._replace(netloc="www.facebook.com").geturl()

    return url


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
    """Lấy tiêu đề & ảnh đại diện công khai qua YouTube oEmbed API chính thức (luôn hoạt động trên mọi IP)."""
    watch_url = f"https://www.youtube.com/watch?v={vid}"
    title = f"YouTube Video ({vid})"
    uploader = "YouTube"
    thumb = f"https://i.ytimg.com/vi/{vid}/hqdefault.jpg"
    try:
        r = httpx.get(
            "https://www.youtube.com/oembed",
            params={"url": watch_url, "format": "json"},
            timeout=10.0,
        )
        if r.status_code == 200:
            d = r.json()
            title = d.get("title") or title
            uploader = d.get("author_name") or uploader
            thumb = d.get("thumbnail_url") or thumb
    except Exception:
        pass
    return {
        "title": title,
        "thumbnail": thumb,
        "duration": None,
        "is_live": False,
        "extractor": "YouTube",
        "uploader": uploader,
        "webpage_url": watch_url,
        "resolved_url": watch_url,
        "youtube_id": vid,
        "streams": [],
    }


def _format_selector(prefer_muxed: bool = False) -> str:
    h = config.MAX_HEIGHT
    if prefer_muxed:
        return (
            f"b[height<={h}][vcodec^=avc1][url!*=akamaized]/"
            f"b[height<={h}][url!*=akamaized]/"
            f"b[height<={h}]/b/"
            f"bv*[height<={h}]+ba/bv*+ba"
        )
    return (
        f"bv*[height<={h}][vcodec^=avc1][url!*=akamaized]+ba[ext=m4a][url!*=akamaized]/"
        f"b[height<={h}][vcodec^=avc1][url!*=akamaized]/"
        f"bv*[height<={h}][url!*=akamaized]+ba[url!*=akamaized]/"
        f"bv*[height<={h}][vcodec^=avc1]+ba[ext=m4a]/"
        f"b[height<={h}][vcodec^=avc1]/"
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


def _extract_with_opts(url: str, opts: dict) -> tuple[dict, YoutubeDL]:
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


def resolve(url: str, _depth: int = 0, prefer_muxed: bool = False) -> dict:
    url = normalize_url(url)

    # Douyin: ưu tiên giải mã trang chia sẻ di động công khai (không cần đăng nhập / cookies)
    if _is_douyin(url):
        dy = _resolve_douyin_public(url)
        if dy:
            return dy

    yt_id = extract_youtube_id(url)
    base_opts = {
        "quiet": True,
        "no_warnings": True,
        "noplaylist": True,
        "skip_download": True,
        "format": _format_selector(prefer_muxed=prefer_muxed),
        "socket_timeout": 22,
        "js_runtimes": {"deno": {}, "node": {}},
    }
    cookies_path = config.get_cookies_path()
    if cookies_path:
        base_opts["cookiefile"] = cookies_path

    attempts: list[dict] = [dict(base_opts)]
    if yt_id and not cookies_path:
        alt1 = dict(base_opts)
        alt1["extractor_args"] = {"youtube": {"player_client": ["tv_embedded", "mweb", "web"]}}
        attempts.append(alt1)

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
        if "sign in" in low or "not a bot" in low or "logged-in" in low or "cookies" in low:
            msg = (
                "Nền tảng yêu cầu xác thực đăng nhập hoặc chống bot trên IP máy chủ. "
                "Hãy mở mục «Cấu hình & API» để dán cookies.txt của trình duyệt (1 lần lưu vĩnh viễn). "
                f"(Chi tiết: {msg.splitlines()[0][:200]})"
            )
        elif "geo-restricted" in low or "not available in your country" in low:
            msg = f"Video bị giới hạn vùng địa lý đối với vị trí máy chủ. ({msg.splitlines()[0][:180]})"
        elif "private video" in low or "unavailable" in low:
            msg = f"Video đang để chế độ riêng tư hoặc đã bị gỡ trên nền tảng gốc. ({msg.splitlines()[0][:180]})"
        raise ResolveError(msg) from last_err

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
            return _youtube_oembed_info(yt_id)
        raise ResolveError("Không tìm thấy luồng video phát được từ đường dẫn này.")

    return {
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
    }
