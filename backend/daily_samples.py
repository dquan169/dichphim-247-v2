"""Tự động làm mới danh sách 6 video mẫu mỗi ngày (2 Bilibili · 2 YouTube · 2 Douyin) theo 00:00 giờ Việt Nam (UTC+7).

- Bilibili: Lấy trực tiếp từ bảng thịnh hành công khai (api.bilibili.com/x/web-interface/popular), lọc 16:9 rõ thoại,
  tránh lặp lại ngày hôm qua và tự động dịch tiêu đề sang tiếng Việt phong cách phim ảnh.
- YouTube: Thử lấy video mới từ RSS chính thức của các kênh phim ngắn/khoa học, kết hợp kho 16 video đã xác minh
  (Blender Studio, DUST Sci-Fi, Kurzgesagt) xoay vòng theo ngày không trùng lặp.
- Douyin: Xoay vòng theo ngày từ kho video review phim / hoạt hình / sci-fi công khai đã xác minh, đồng thời kiểm tra
  trạng thái sống và lấy ảnh bìa mới qua iesdouyin.com mỗi ngày.
- Ảnh bìa Bilibili & Douyin được tải đệm 1 lần/ngày trên máy chủ và phát qua /api/samples/thumb/{day_key}/{slot}
  để trình duyệt không bao giờ bị lỗi 403 Referer hay hết hạn chữ ký CDN Trung Quốc.
"""
from __future__ import annotations

import asyncio
import hashlib
import json
import logging
import re
import time
import xml.etree.ElementTree as ET
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

import httpx

from . import config, translator

log = logging.getLogger("dichphim.daily_samples")

_VN_TZ = timezone(timedelta(hours=7))
_CACHE_FILE = config.DATA_DIR / "daily_samples.json"
_THUMB_DIR = config.DATA_DIR / "daily_sample_thumbs"
_DESKTOP_UA = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
    "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36"
)
_IPHONE_UA = (
    "Mozilla/5.0 (iPhone; CPU iPhone OS 17_5 like Mac OS X) "
    "AppleWebKit/605.1.15 (KHTML, like Gecko) Version/17.5 Mobile/15E148 Safari/604.1"
)

# Kho dự phòng Bilibili (khi API thịnh hành tạm lỗi mạng) — đều đã xác minh phát ẩn danh code=0, 16:9
_BILIBILI_FALLBACK_POOL: list[dict[str, Any]] = [
    {
        "bvid": "BV1XDUJzSEvg",
        "title": "Ngõ Vạn Gia · Tập 1: Một Sợi Mì, Ba Trăm Dặm",
        "sub": "Hoạt hình Trung · 《万家一巷》",
        "duration": 306,
        "remote_thumb": "https://i2.hdslb.com/bfs/archive/492a8f672634d859f7f9091ecb5eebd678c74f95.jpg",
        "fallback_thumb": "./assets/samples/bili-vangia.webp",
    },
    {
        "bvid": "BV1hFUszFEfo",
        "title": "Kiểu Tóc Phim Thần Tượng 2000 Biến Đâu Mất Rồi?",
        "sub": "Bình luận phim · 影视杂谈",
        "duration": 326,
        "remote_thumb": "https://i2.hdslb.com/bfs/archive/c77837e67d3d381da7f2fa381c8b1e3553fd3610.jpg",
        "fallback_thumb": "./assets/samples/bili-phim2000.webp",
    },
    {
        "bvid": "BV1F4Ufz6ENZ",
        "title": "Điểm Mặt Phim Dở 2026 · Giải Cúc Vàng Lần Thứ 10",
        "sub": "Review phim hài · 影视杂谈",
        "duration": 904,
        "remote_thumb": "https://i2.hdslb.com/bfs/archive/84ee71150f8659f1939c8ca2df2f1c338f9ee9b6.jpg",
        "fallback_thumb": "./assets/samples/bili-vangia.webp",
    },
    {
        "bvid": "BV1KRUfznEiz",
        "title": "Khi AI Chịu Áp Lực Đến Mức Sụp Đổ · Góc Nhìn Điện Ảnh",
        "sub": "Kể chuyện công nghệ · 人文历史",
        "duration": 1100,
        "remote_thumb": "https://i2.hdslb.com/bfs/archive/5eae9e0f38c79d9c40dec699ecf980e1a18b40a3.jpg",
        "fallback_thumb": "./assets/samples/bili-phim2000.webp",
    },
    {
        "bvid": "BV1NiUZzyEVQ",
        "title": "Doctor Doom Đối Đầu Biệt Đội Avengers · Cắt Cảnh Điện Ảnh",
        "sub": "Phim siêu anh hùng · 影视剪辑",
        "duration": 142,
        "remote_thumb": "https://i0.hdslb.com/bfs/archive/2cf3f9aed1083857ccf81e6ae9a4332f3390cb08.jpg",
        "fallback_thumb": "./assets/samples/bili-vangia.webp",
    },
    {
        "bvid": "BV1gpUWzxEb4",
        "title": "Đại Chiến Thần Thú Pokémon: Groudon & Kyogre VS Rayquaza",
        "sub": "Phim ngắn 3D · 动画短片",
        "duration": 331,
        "remote_thumb": "https://i1.hdslb.com/bfs/archive/fe21c0479db6bf9f6368e5e28e533a984724931b.jpg",
        "fallback_thumb": "./assets/samples/bili-phim2000.webp",
    },
]

# Kênh RSS YouTube thử lấy mới tự động (khi máy chủ không bị YouTube 503)
_YOUTUBE_RSS_CHANNELS: list[tuple[str, str, str]] = [
    ("Blender Studio", "UCSMOQeBJ2RAnuFungnQOxLg", "Phim hoạt hình 3D"),
    ("DUST", "UC7sDT8jZ76VLV1u__krUutA", "Phim ngắn Sci-Fi"),
    ("Kurzgesagt", "UCsXVk37bltHxD1rDPwtNM8Q", "Khoa học vũ trụ"),
    ("TED-Ed", "UCsooa4yRKGN_zEE8iknghZA", "Hoạt hình tri thức"),
]

# Kho 16 video YouTube đã xác minh oEmbed + mqdefault 16:9 HTTP 200 (chia 2 nhóm để mỗi ngày ghép đôi khác thể loại)
_YOUTUBE_CINEMA_POOL: list[dict[str, Any]] = [
    {
        "vid": "mN0zPOpADL4",
        "title": "Điệp Viên 327: Nhiệm Vụ Tiệm Cắt Tóc",
        "sub": "Hành động hài · Agent 327",
        "duration": 231,
        "fallback_thumb": "./assets/samples/yt-agent327.webp",
    },
    {
        "vid": "_cMxraX_5RE",
        "title": "Sprite Fright · Hoạt Hình Kinh Dị Hài 80s",
        "sub": "Blender Open Movie · Tiếng Anh",
        "duration": 630,
        "fallback_thumb": "./assets/samples/yt-sprite.webp",
    },
    {
        "vid": "8ZhGz_R7AkE",
        "title": "Thứ Vô Danh Mùa Xuân · Phim Ngắn Khoa Học Viễn Tưởng",
        "sub": "DUST Sci-Fi · It Came Nameless In Spring",
        "duration": 1070,
        "fallback_thumb": "./assets/samples/yt-agent327.webp",
    },
    {
        "vid": "a-z42jDXBKY",
        "title": "Điệu Waltz Đơn Độc · Phim Ngắn Viễn Tưởng",
        "sub": "DUST Sci-Fi · Waltz for One",
        "duration": 771,
        "fallback_thumb": "./assets/samples/yt-sprite.webp",
    },
    {
        "vid": "g8Zz7VpSB80",
        "title": "Mongrel · Bản Năng Hoang Dã (Phim Ngắn Sci-Fi)",
        "sub": "DUST Sci-Fi · Online Premiere",
        "duration": 720,
        "fallback_thumb": "./assets/samples/yt-agent327.webp",
    },
    {
        "vid": "yVX4_Yy13nk",
        "title": "Cradle · Chiếc Nôi Thời Gian (Phim Ngắn Sci-Fi)",
        "sub": "DUST Sci-Fi · Du hành thời gian",
        "duration": 660,
        "fallback_thumb": "./assets/samples/yt-sprite.webp",
    },
]

_YOUTUBE_DISCOVERY_POOL: list[dict[str, Any]] = [
    {
        "vid": "0FH9cgRhQ-k",
        "title": "Hố Đen Lớn Nhất Vũ Trụ To Cỡ Nào?",
        "sub": "Kurzgesagt · Khoa học vũ trụ",
        "duration": 728,
        "fallback_thumb": "./assets/samples/yt-sprite.webp",
    },
    {
        "vid": "71eUes30gwc",
        "title": "Hố Đen Này Có Thể Lớn Hơn Cả Vũ Trụ",
        "sub": "Kurzgesagt · Khám phá không gian",
        "duration": 690,
        "fallback_thumb": "./assets/samples/yt-agent327.webp",
    },
    {
        "vid": "ulCdoCfw-bY",
        "title": "Quả Bom Hố Đen & Nền Văn Minh Cuối Cùng",
        "sub": "Kurzgesagt · Khoa học viễn tưởng",
        "duration": 635,
        "fallback_thumb": "./assets/samples/yt-sprite.webp",
    },
    {
        "vid": "QqsLTNkzvaY",
        "title": "Điều Gì Xảy Ra Nếu Bạn Rơi Vào Hố Đen?",
        "sub": "Kurzgesagt · Hoạt hình khoa học",
        "duration": 674,
        "fallback_thumb": "./assets/samples/yt-agent327.webp",
    },
    {
        "vid": "FgnjdW-x7mQ",
        "title": "Điều Cuối Cùng Từng Xảy Ra Trong Vũ Trụ",
        "sub": "Kurzgesagt · Kịch bản tận thế",
        "duration": 680,
        "fallback_thumb": "./assets/samples/yt-sprite.webp",
    },
    {
        "vid": "BmUZ2wp1lM8",
        "title": "Bản Sao Tà Ác Của Hố Đen · Sao Gravastar",
        "sub": "Kurzgesagt · Bí ẩn vũ trụ",
        "duration": 620,
        "fallback_thumb": "./assets/samples/yt-agent327.webp",
    },
    {
        "vid": "aeWyp2vXxqA",
        "title": "Ngôi Sao Hố Đen · Thiên Thể Không Nên Tồn Tại",
        "sub": "Kurzgesagt · Thiên văn học",
        "duration": 665,
        "fallback_thumb": "./assets/samples/yt-sprite.webp",
    },
    {
        "vid": "V4Z8EdiJxgk",
        "title": "Quasar · Hố Đen Huỷ Diệt Cả Thiên Hà",
        "sub": "Kurzgesagt · Vũ trụ kỳ bí",
        "duration": 650,
        "fallback_thumb": "./assets/samples/yt-agent327.webp",
    },
    {
        "vid": "cFslUSyfZPc",
        "title": "Chuyện Gì Xảy Ra Nếu Ta Phá Huỷ Một Hố Đen?",
        "sub": "Kurzgesagt · Khoa học giải trí",
        "duration": 640,
        "fallback_thumb": "./assets/samples/yt-sprite.webp",
    },
    {
        "vid": "e-P5IFTqB98",
        "title": "Giải Mã Hố Đen · Từ Lúc Sinh Ra Đến Khi Biến Mất",
        "sub": "Kurzgesagt · Khoa học vũ trụ",
        "duration": 356,
        "fallback_thumb": "./assets/samples/yt-agent327.webp",
    },
]

# Kho 10 video Douyin công khai đã xác minh iesdouyin.com có stream 720p/1080p/2K rõ thoại (xoay vòng mỗi ngày)
_DOUYIN_VERIFIED_POOL: list[dict[str, Any]] = [
    {
        "vid": "7457561378014989577",
        "title": "Review Phim: Ngày Kinh Hoàng (The Day After Tomorrow)",
        "sub": "Khoa học viễn tưởng · 《后天》",
        "duration": 772,
        "fallback_thumb": "./assets/samples/dy-dayafter.webp",
    },
    {
        "vid": "7531345827143470378",
        "title": "Review Phim Sci-Fi: Con Đường Tử Thần Vũ Trụ",
        "sub": "Hành động viễn tưởng · 《太空杀路》",
        "duration": 1154,
        "fallback_thumb": "./assets/samples/dy-space.webp",
    },
    {
        "vid": "7368434223474117951",
        "title": "Review Phim Cực Cuốn: Hoạ Khởi Tiêu Tường",
        "sub": "Phim truyện kịch tính · 《祸起萧墙》",
        "duration": 621,
        "fallback_thumb": "./assets/samples/dy-dayafter.webp",
    },
    {
        "vid": "7446961720188276025",
        "title": "Lò Đào Tạo Quái Vật (Monsters University 4K)",
        "sub": "Hoạt hình hài · 《怪兽大学》",
        "duration": 234,
        "fallback_thumb": "./assets/samples/dy-space.webp",
    },
    {
        "vid": "7257547139654372666",
        "title": "Bí Ẩn Hành Lang Backrooms · Thế Giới Song Song",
        "sub": "Khoa học viễn tưởng · 《后室》",
        "duration": 91,
        "fallback_thumb": "./assets/samples/dy-dayafter.webp",
    },
    {
        "vid": "7428314458977520947",
        "title": "Tóm Tắt Trọn Bộ Phim Viễn Tưởng Kinh Dị Gây Ám Ảnh",
        "sub": "Review phim trọn bộ · 科幻惊悚片",
        "duration": 836,
        "fallback_thumb": "./assets/samples/dy-space.webp",
    },
    {
        "vid": "7721236469658029355",
        "title": "Hoạt Hình Sci-Fi Kịch Tính · Cú Ngoặt Nghẹt Thở",
        "sub": "Hoạt hình 3D · 科幻动漫",
        "duration": 191,
        "fallback_thumb": "./assets/samples/dy-dayafter.webp",
    },
    {
        "vid": "7455594566817697065",
        "title": "Đề Cử Phim Hay Trong Ngày · Review Nhanh Hấp Dẫn",
        "sub": "Review phim chọn lọc · 每日推荐",
        "duration": 127,
        "fallback_thumb": "./assets/samples/dy-space.webp",
    },
    {
        "vid": "7720946537609596203",
        "title": "Siêu Phẩm Hoạt Hình Cuốn Từ Giây Đầu Tiên",
        "sub": "Hoạt hình kịch tính · 神作动漫",
        "duration": 173,
        "fallback_thumb": "./assets/samples/dy-dayafter.webp",
    },
    {
        "vid": "7721299622043454774",
        "title": "Khoảnh Khắc Bùng Nổ Trong Bộ Hoạt Hình Viễn Tưởng Hot",
        "sub": "Hoạt hình ngắn · 科幻动漫",
        "duration": 97,
        "fallback_thumb": "./assets/samples/dy-space.webp",
    },
]

_MEM_CACHE: dict[str, Any] | None = None
_THUMB_CACHE: dict[tuple[str, int], tuple[bytes, str]] = {}
_LOCK: asyncio.Lock | None = None


def _get_lock() -> asyncio.Lock:
    global _LOCK
    if _LOCK is None:
        _LOCK = asyncio.Lock()
    return _LOCK


def vietnam_now(now_ts: float | None = None) -> datetime:
    if now_ts is None:
        return datetime.now(_VN_TZ)
    return datetime.fromtimestamp(now_ts, _VN_TZ)


def vietnam_day_info(now_ts: float | None = None) -> dict[str, Any]:
    dt = vietnam_now(now_ts)
    day_key = dt.strftime("%Y-%m-%d")
    day_label = dt.strftime("%d/%m/%Y")
    short_label = dt.strftime("%d/%m")
    next_midnight = (dt + timedelta(days=1)).replace(hour=0, minute=0, second=0, microsecond=0)
    next_refresh_in = max(1, int((next_midnight - dt).total_seconds()))
    # Số ngày tính từ mốc 2026-12-22 để xoay vòng đều mỗi ngày
    epoch = datetime(2026, 12, 22, tzinfo=_VN_TZ)
    day_ordinal = (dt.replace(hour=0, minute=0, second=0, microsecond=0) - epoch).days
    return {
        "day_key": day_key,
        "day_label": day_label,
        "short_label": short_label,
        "next_refresh_in": next_refresh_in,
        "day_ordinal": day_ordinal,
    }


def fmt_duration(sec: float | int | None) -> str:
    if not sec or sec <= 0:
        return "HD"
    s = int(round(float(sec)))
    h, rem = divmod(s, 3600)
    m, sec_rem = divmod(rem, 60)
    if h > 0:
        return f"{h}:{m:02d}:{sec_rem:02d}"
    return f"{m:02d}:{sec_rem:02d}"


def _day_seed_score(day_key: str, salt: str, key: str) -> int:
    h = hashlib.sha256(f"{day_key}|{salt}|{key}".encode("utf-8")).digest()
    return int.from_bytes(h[:8], "big")


def _clean_cn_title(raw: str) -> str:
    s = re.sub(r"\s*#\S+", "", str(raw or "")).strip()
    s = re.sub(r"\s+", " ", s).strip(" -|·•")
    return s or str(raw or "").strip()


def _detect_media_type(data: bytes, content_type: str | None = None) -> str:
    if data[:4] == b"RIFF" and data[8:12] == b"WEBP":
        return "image/webp"
    if data[:8] == b"\x89PNG\r\n\x1a\n":
        return "image/png"
    if data[:3] == b"\xff\xd8\xff":
        return "image/jpeg"
    ct = (content_type or "").split(";")[0].strip().lower()
    if ct.startswith("image/"):
        return ct
    return "image/jpeg"


def _optimize_thumb_bytes(raw: bytes, content_type: str | None = None) -> tuple[bytes, str]:
    """Chuẩn hoá ảnh bìa về 16:9 (480x270) WebP gọn nhẹ (~12–25KB) qua Pillow hoặc ffmpeg."""
    try:
        from io import BytesIO
        from PIL import Image

        im = Image.open(BytesIO(raw)).convert("RGB")
        w, h = im.size
        if w < 80 or h < 60:
            return raw, _detect_media_type(raw, content_type)
        tw, th = 480, 270
        target_ratio = tw / th
        cur_ratio = w / h
        if cur_ratio > target_ratio * 1.03:
            nw = int(round(h * target_ratio))
            x0 = (w - nw) // 2
            im = im.crop((x0, 0, x0 + nw, h))
        elif cur_ratio < target_ratio * 0.97:
            nh = int(round(w / target_ratio))
            y0 = int(round((h - nh) * 0.42))
            y0 = max(0, min(h - nh, y0))
            im = im.crop((0, y0, w, y0 + nh))
        im = im.resize((tw, th), Image.Resampling.LANCZOS)
        buf = BytesIO()
        im.save(buf, "WEBP", quality=76, method=4)
        out = buf.getvalue()
        if out and len(out) < len(raw):
            return out, "image/webp"
    except Exception:
        pass

    # Fallback bằng ffmpeg (luôn có sẵn trên Render/Docker kể cả khi không cài Pillow)
    cur_mime = _detect_media_type(raw, content_type)
    if len(raw) > 28_000 or cur_mime != "image/webp":
        try:
            import subprocess
            vf = "scale=480:270:force_original_aspect_ratio=increase,crop=480:270"
            for codec_args, out_mime in (
                (["-c:v", "libwebp", "-quality", "74", "-f", "webp"], "image/webp"),
                (["-c:v", "mjpeg", "-q:v", "6", "-f", "image2pipe"], "image/jpeg"),
            ):
                p = subprocess.run(
                    ["ffmpeg", "-hide_banner", "-loglevel", "error", "-i", "pipe:0", "-frames:v", "1", "-vf", vf, *codec_args, "pipe:1"],
                    input=raw,
                    capture_output=True,
                    timeout=6,
                    check=False,
                )
                if p.returncode == 0 and len(p.stdout) > 1000 and (len(p.stdout) < len(raw) or out_mime == "image/webp"):
                    return p.stdout, out_mime
        except Exception:
            pass
    return raw, cur_mime


async def _download_thumb_bytes(urls: list[str], client: httpx.AsyncClient) -> tuple[bytes, str] | None:
    expanded: list[str] = []
    for u in urls:
        clean = str(u or "").strip()
        if not clean:
            continue
        if clean.startswith("http://"):
            clean = "https://" + clean[7:]
        # Bilibili CDN (hdslb.com) hỗ trợ trả thẳng 480x270 WebP nhẹ 15KB ngay từ cạnh CDN
        if "hdslb.com/" in clean and "@" not in clean.split("/")[-1]:
            expanded.append(f"{clean}@480w_270h_1c.webp")
        expanded.append(clean)
    for clean in expanded:
        try:
            r = await client.get(clean, headers={"User-Agent": _DESKTOP_UA}, timeout=7.5)
            if r.status_code == 200 and len(r.content) > 1500:
                return await asyncio.to_thread(_optimize_thumb_bytes, r.content, r.headers.get("content-type"))
        except Exception:
            continue
    return None


async def _fetch_bilibili_daily(
    day_key: str,
    day_ordinal: int,
    exclude_urls: set[str],
    client: httpx.AsyncClient,
) -> tuple[list[dict[str, Any]], bool]:
    """Lấy 2 video Bilibili thịnh hành 16:9 mới trong ngày, dịch tiêu đề sang tiếng Việt."""
    preferred_cats = ("影视", "电影", "动画", "动漫", "短片", "小剧场", "杂谈", "科普", "人文", "纪录")
    secondary_cats = ("科学", "知识", "生活", "娱乐", "剧", "MAD", "科技")
    candidates: list[dict[str, Any]] = []
    seen_bv: set[str] = set()

    for page in (1, 2):
        try:
            r = await client.get(
                "https://api.bilibili.com/x/web-interface/popular",
                params={"ps": 40, "pn": page},
                headers={"User-Agent": _DESKTOP_UA},
                timeout=8.0,
            )
            if r.status_code != 200:
                continue
            data = r.json()
            items = ((data.get("data") or {}).get("list")) or []
            for it in items:
                bvid = str(it.get("bvid") or "").strip()
                if not bvid or bvid in seen_bv:
                    continue
                rights = it.get("rights") or {}
                if rights.get("pay") or rights.get("ugc_pay"):
                    continue
                dim = it.get("dimension") or {}
                w, h = int(dim.get("width") or 0), int(dim.get("height") or 0)
                if w <= 0 or h <= 0 or w < h * 1.15:
                    continue
                dur = int(it.get("duration") or 0)
                if dur < 95 or dur > 1500:
                    continue
                tname = str(it.get("tname") or "")
                raw_title = str(it.get("title") or "").strip()
                pic = str(it.get("pic") or "").strip()
                if not raw_title or not pic:
                    continue
                if pic.startswith("http://"):
                    pic = "https://" + pic[7:]
                tier = 0
                if any(k in tname for k in preferred_cats):
                    tier = 2
                elif any(k in tname for k in secondary_cats):
                    tier = 1
                else:
                    continue
                url = f"https://www.bilibili.com/video/{bvid}"
                seen_bv.add(bvid)
                candidates.append({
                    "bvid": bvid,
                    "url": url,
                    "raw_title": raw_title,
                    "tname": tname,
                    "duration": dur,
                    "remote_thumb": pic,
                    "tier": tier,
                    "was_yesterday": url in exclude_urls,
                })
        except Exception as e:
            log.debug("Bilibili popular page %s failed: %s", page, e)

    chosen: list[dict[str, Any]] = []
    live_ok = False
    if candidates:
        candidates.sort(
            key=lambda x: (
                1 if x["was_yesterday"] else 0,
                -x["tier"],
                _day_seed_score(day_key, "bili", x["bvid"]),
            )
        )
        # Ưu tiên chọn 2 video khác chuyên mục tname để phong phú
        used_tname: set[str] = set()
        for c in candidates:
            if len(chosen) >= 2:
                break
            if len(chosen) == 1 and c["tname"] in used_tname and len(candidates) > 3:
                continue
            chosen.append(c)
            used_tname.add(c["tname"])
        if len(chosen) < 2:
            for c in candidates:
                if c not in chosen:
                    chosen.append(c)
                if len(chosen) >= 2:
                    break
        live_ok = bool(chosen)

    results: list[dict[str, Any]] = []
    if chosen:
        fallbacks = ["./assets/samples/bili-vangia.webp", "./assets/samples/bili-phim2000.webp"]
        tr_tasks = [
            translator.translate_title(c["raw_title"], "vi", trans_style="cinema")
            for c in chosen
        ]
        translated = await asyncio.gather(*tr_tasks, return_exceptions=True)
        for idx, c in enumerate(chosen):
            tr_val = translated[idx] if isinstance(translated[idx], str) else None
            vi_title = (tr_val or c["raw_title"]).strip()
            short_orig = c["raw_title"][:28] + ("…" if len(c["raw_title"]) > 28 else "")
            results.append({
                "platform": "Bilibili",
                "badge_cls": "sb-bili",
                "dot_cls": "pd-bili",
                "url": c["url"],
                "title": vi_title,
                "sub": f"{c['tname'] or 'Bilibili'} · {short_orig}",
                "duration": c["duration"],
                "dur_text": fmt_duration(c["duration"]),
                "remote_thumbs": [c["remote_thumb"]],
                "fallback_thumb": fallbacks[idx % len(fallbacks)],
                "voice": "auto" if idx == 0 else "female",
                "ai_voice": "ai_review" if idx == 0 else "capcut_sweet",
                "note": "Thịnh hành Bilibili hôm nay — dịch & thuyết minh tiếng Việt cực mượt!",
            })

    # Dự phòng nếu mạng tạm gián đoạn hoặc chưa đủ 2 video
    if len(results) < 2:
        n = len(_BILIBILI_FALLBACK_POOL)
        start = (day_ordinal * 2) % n
        existing_urls = {r["url"] for r in results}
        for offset in range(n):
            if len(results) >= 2:
                break
            item = _BILIBILI_FALLBACK_POOL[(start + offset) % n]
            u = f"https://www.bilibili.com/video/{item['bvid']}"
            if u in existing_urls:
                continue
            existing_urls.add(u)
            results.append({
                "platform": "Bilibili",
                "badge_cls": "sb-bili",
                "dot_cls": "pd-bili",
                "url": u,
                "title": item["title"],
                "sub": item["sub"],
                "duration": item["duration"],
                "dur_text": fmt_duration(item["duration"]),
                "remote_thumbs": [item["remote_thumb"]],
                "fallback_thumb": item["fallback_thumb"],
                "voice": "auto",
                "ai_voice": "ai_review",
                "note": "Phim mẫu Bilibili chọn lọc hôm nay — thuyết minh khớp khẩu hình!",
            })

    return results[:2], live_ok


async def _fetch_youtube_rss_candidates(client: httpx.AsyncClient) -> list[dict[str, Any]]:
    """Thử lấy video mới từ YouTube RSS chính thức (không tốn API key; tự bỏ qua nếu bị 503)."""
    ns = {
        "atom": "http://www.w3.org/2005/Atom",
        "yt": "http://www.youtube.com/xml/schemas/2015",
    }
    out: list[dict[str, Any]] = []

    async def _one(name: str, cid: str, genre: str) -> None:
        try:
            r = await client.get(
                f"https://www.youtube.com/feeds/videos.xml?channel_id={cid}",
                headers={"User-Agent": _DESKTOP_UA},
                timeout=3.5,
            )
            if r.status_code != 200 or "<entry>" not in r.text:
                return
            root = ET.fromstring(r.content)
            for entry in root.findall("atom:entry", ns)[:10]:
                vid = (entry.findtext("yt:videoId", default="", namespaces=ns) or "").strip()
                title = (entry.findtext("atom:title", default="", namespaces=ns) or "").strip()
                link_el = entry.find("atom:link", ns)
                href = (link_el.attrib.get("href", "") if link_el is not None else "").lower()
                if not vid or not title or "/shorts/" in href or "#shorts" in title.lower():
                    continue
                if len(title) < 8:
                    continue
                out.append({
                    "vid": vid,
                    "raw_title": title,
                    "channel": name,
                    "genre": genre,
                })
        except Exception:
            return

    await asyncio.gather(*(_one(n, c, g) for n, c, g in _YOUTUBE_RSS_CHANNELS))
    return out


async def _fetch_youtube_daily(
    day_key: str,
    day_ordinal: int,
    exclude_urls: set[str],
    client: httpx.AsyncClient,
) -> tuple[list[dict[str, Any]], bool]:
    """Chọn 2 video YouTube khác nhau mỗi ngày (kết hợp RSS mới nếu khả dụng + kho 16 video xác minh)."""
    rss_items = await _fetch_youtube_rss_candidates(client)
    results: list[dict[str, Any]] = []
    live_rss = False

    if rss_items:
        rss_items.sort(
            key=lambda x: (
                1 if f"https://www.youtube.com/watch?v={x['vid']}" in exclude_urls else 0,
                _day_seed_score(day_key, "yt-rss", x["vid"]),
            )
        )
        pick_rss = rss_items[0]
        tr = await translator.translate_title(pick_rss["raw_title"], "vi", trans_style="cinema")
        results.append({
            "platform": "YouTube",
            "badge_cls": "sb-yt",
            "dot_cls": "pd-yt",
            "url": f"https://www.youtube.com/watch?v={pick_rss['vid']}",
            "title": (tr or pick_rss["raw_title"]).strip(),
            "sub": f"{pick_rss['genre']} · {pick_rss['channel']}",
            "duration": None,
            "dur_text": "HD",
            "remote_thumbs": [f"https://i.ytimg.com/vi/{pick_rss['vid']}/mqdefault.jpg"],
            "direct_thumb": f"https://i.ytimg.com/vi/{pick_rss['vid']}/mqdefault.jpg",
            "fallback_thumb": "./assets/samples/yt-agent327.webp",
            "voice": "auto",
            "ai_voice": "ai_review",
            "note": "Video YouTube mới cập nhật hôm nay — dịch phim ảnh tự nhiên!",
        })
        live_rss = True

    # Luôn bổ sung từ kho 16 video YouTube chuẩn rạp đã xác minh (1 phim ngắn/hoạt hình + 1 khám phá khoa học)
    used_urls = {r["url"] for r in results}
    pools = (_YOUTUBE_CINEMA_POOL, _YOUTUBE_DISCOVERY_POOL)
    for p_idx, pool in enumerate(pools):
        if len(results) >= 2:
            break
        n = len(pool)
        start = day_ordinal % n
        chosen = None
        for offset in range(n):
            cand = pool[(start + offset) % n]
            u = f"https://www.youtube.com/watch?v={cand['vid']}"
            if u in used_urls:
                continue
            if u in exclude_urls and offset < n - 1:
                continue
            chosen = cand
            break
        if chosen is None:
            chosen = pool[start]
        u = f"https://www.youtube.com/watch?v={chosen['vid']}"
        used_urls.add(u)
        direct_thumb = f"https://i.ytimg.com/vi/{chosen['vid']}/mqdefault.jpg"
        results.append({
            "platform": "YouTube",
            "badge_cls": "sb-yt",
            "dot_cls": "pd-yt",
            "url": u,
            "title": chosen["title"],
            "sub": chosen["sub"],
            "duration": chosen["duration"],
            "dur_text": fmt_duration(chosen["duration"]),
            "remote_thumbs": [direct_thumb],
            "direct_thumb": direct_thumb,
            "fallback_thumb": chosen["fallback_thumb"],
            "voice": "auto",
            "ai_voice": "ai_review",
            "note": "Tuyển chọn YouTube hôm nay — phụ đề & thuyết minh khớp thoại!",
        })

    return results[:2], live_rss


async def _probe_douyin_item(vid: str, client: httpx.AsyncClient) -> dict[str, Any] | None:
    """Kiểm tra sống video Douyin qua trang chia sẻ di động công khai iesdouyin.com và lấy ảnh bìa mới nhất."""
    try:
        r = await client.get(
            f"https://www.iesdouyin.com/share/video/{vid}/",
            headers={"User-Agent": _IPHONE_UA},
            timeout=9.0,
        )
        if r.status_code != 200 or "_ROUTER_DATA" not in r.text:
            return None
        m = re.search(r"window\._ROUTER_DATA\s*=\s*(\{.+?\})</script>", r.text, re.S)
        if not m:
            return None
        data = json.loads(m.group(1))
        item = None
        for v in (data.get("loaderData") or {}).values():
            if isinstance(v, dict) and isinstance(v.get("videoInfoRes"), dict):
                ls = v["videoInfoRes"].get("item_list") or []
                if ls:
                    item = ls[0]
                    break
        if not item:
            return None
        vinfo = item.get("video") or {}
        play_addr = vinfo.get("play_addr") or {}
        if not play_addr.get("uri") and not play_addr.get("url_list"):
            return None
        dur_ms = vinfo.get("duration") or item.get("duration") or 0
        dur = round(float(dur_ms) / 1000.0) if dur_ms and float(dur_ms) > 500 else int(dur_ms or 0)
        covers = list(((vinfo.get("origin_cover") or {}).get("url_list")) or [])
        covers += list(((vinfo.get("cover") or {}).get("url_list")) or [])
        return {
            "duration": dur or None,
            "desc": _clean_cn_title(item.get("desc") or ""),
            "covers": [c for c in covers if isinstance(c, str) and c.startswith("http")],
        }
    except Exception:
        return None


async def _fetch_douyin_daily(
    day_key: str,
    day_ordinal: int,
    exclude_urls: set[str],
    client: httpx.AsyncClient,
) -> tuple[list[dict[str, Any]], bool]:
    """Xoay vòng 2 video Douyin khác nhau mỗi ngày và xác minh sống + lấy ảnh bìa mới qua iesdouyin."""
    n = len(_DOUYIN_VERIFIED_POOL)
    start = (day_ordinal * 2) % n
    ordered = [_DOUYIN_VERIFIED_POOL[(start + i) % n] for i in range(n)]
    # Đẩy những video đã hiển thị hôm qua xuống cuối danh sách ưu tiên
    ordered.sort(key=lambda x: 1 if f"https://www.douyin.com/video/{x['vid']}" in exclude_urls else 0)

    results: list[dict[str, Any]] = []
    live_verified = False

    # Kiểm tra song song tối đa 4 ứng viên đầu tiên để nhanh (< 2.5s)
    probe_batch = ordered[:4]
    probed = await asyncio.gather(
        *(_probe_douyin_item(c["vid"], client) for c in probe_batch),
        return_exceptions=True,
    )
    for cand, info in zip(probe_batch, probed):
        if len(results) >= 2:
            break
        if isinstance(info, dict):
            live_verified = True
            dur = info.get("duration") or cand["duration"]
            results.append({
                "platform": "Douyin",
                "badge_cls": "sb-dy",
                "dot_cls": "pd-dy",
                "url": f"https://www.douyin.com/video/{cand['vid']}",
                "title": cand["title"],
                "sub": cand["sub"],
                "duration": dur,
                "dur_text": fmt_duration(dur),
                "remote_thumbs": info.get("covers") or [],
                "fallback_thumb": cand["fallback_thumb"],
                "voice": "ai",
                "ai_voice": "ai_review",
                "note": "Review phim Douyin làm mới hôm nay — nghe giọng CapCut cực đã tai!",
            })

    # Nếu iesdouyin tạm nghẽn, vẫn trả đúng 2 video xoay vòng theo ngày kèm ảnh tĩnh dự phòng
    if len(results) < 2:
        used = {r["url"] for r in results}
        for cand in ordered:
            if len(results) >= 2:
                break
            u = f"https://www.douyin.com/video/{cand['vid']}"
            if u in used:
                continue
            used.add(u)
            results.append({
                "platform": "Douyin",
                "badge_cls": "sb-dy",
                "dot_cls": "pd-dy",
                "url": u,
                "title": cand["title"],
                "sub": cand["sub"],
                "duration": cand["duration"],
                "dur_text": fmt_duration(cand["duration"]),
                "remote_thumbs": [],
                "fallback_thumb": cand["fallback_thumb"],
                "voice": "ai",
                "ai_voice": "ai_review",
                "note": "Review phim Douyin chọn lọc hôm nay — dịch phim ảnh tự nhiên!",
            })

    return results[:2], live_verified


def _read_disk_cache() -> dict[str, Any] | None:
    try:
        if _CACHE_FILE.is_file():
            data = json.loads(_CACHE_FILE.read_text(encoding="utf-8"))
            if isinstance(data, dict) and data.get("day_key") and isinstance(data.get("items"), list):
                return data
    except Exception:
        pass
    return None


def _write_disk_cache(payload: dict[str, Any]) -> None:
    try:
        _CACHE_FILE.parent.mkdir(parents=True, exist_ok=True)
        tmp = _CACHE_FILE.with_suffix(".tmp")
        tmp.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
        tmp.replace(_CACHE_FILE)
    except Exception as e:
        log.debug("Could not persist daily_samples.json: %s", e)


def _thumb_disk_path(day_key: str, slot: int, ext: str = "webp") -> Path:
    safe_day = re.sub(r"[^0-9-]", "", day_key)[:10]
    return _THUMB_DIR / f"{safe_day}_{slot}.{ext}"


def _cleanup_old_thumbs(keep_day: str) -> None:
    try:
        if not _THUMB_DIR.is_dir():
            return
        for p in _THUMB_DIR.iterdir():
            if not p.name.startswith(keep_day + "_"):
                p.unlink(missing_ok=True)
    except Exception:
        pass


def get_cached_thumb(day_key: str, slot: int) -> tuple[bytes, str] | None:
    key = (day_key, slot)
    hit = _THUMB_CACHE.get(key)
    if hit:
        return hit
    for ext, mime in (("webp", "image/webp"), ("jpg", "image/jpeg"), ("png", "image/png")):
        p = _thumb_disk_path(day_key, slot, ext)
        if p.is_file():
            try:
                data = p.read_bytes()
                _THUMB_CACHE[key] = (data, mime)
                return data, mime
            except Exception:
                pass
    return None


async def get_daily_samples(now_ts: float | None = None) -> dict[str, Any]:
    """Trả về 6 video mẫu của ngày hôm nay (UTC+7); tự động làm mới ngay khi bước sang 00:00 ngày mới."""
    global _MEM_CACHE
    info = vietnam_day_info(now_ts)
    day_key = info["day_key"]

    if _MEM_CACHE and _MEM_CACHE.get("day_key") == day_key:
        return {**_MEM_CACHE, "next_refresh_in": info["next_refresh_in"]}

    async with _get_lock():
        if _MEM_CACHE and _MEM_CACHE.get("day_key") == day_key:
            return {**_MEM_CACHE, "next_refresh_in": info["next_refresh_in"]}

        prev_disk = _read_disk_cache()
        if prev_disk and prev_disk.get("day_key") == day_key and len(prev_disk.get("items") or []) == 6:
            _MEM_CACHE = prev_disk
            return {**_MEM_CACHE, "next_refresh_in": info["next_refresh_in"]}

        exclude_urls: set[str] = set()
        if prev_disk and prev_disk.get("day_key") != day_key:
            for it in prev_disk.get("items") or []:
                if isinstance(it, dict) and it.get("url"):
                    exclude_urls.add(str(it["url"]))

        async with httpx.AsyncClient(follow_redirects=True, timeout=10.0) as client:
            (bili, bili_live), (yt, yt_live), (dy, dy_live) = await asyncio.gather(
                _fetch_bilibili_daily(day_key, info["day_ordinal"], exclude_urls, client),
                _fetch_youtube_daily(day_key, info["day_ordinal"], exclude_urls, client),
                _fetch_douyin_daily(day_key, info["day_ordinal"], exclude_urls, client),
            )

            # Xếp xen kẽ: Hàng 1 [Bilibili, YouTube, Douyin], Hàng 2 [Bilibili, YouTube, Douyin]
            interleaved: list[dict[str, Any]] = []
            for i in range(2):
                if i < len(bili):
                    interleaved.append(bili[i])
                if i < len(yt):
                    interleaved.append(yt[i])
                if i < len(dy):
                    interleaved.append(dy[i])

            # Tải đệm ảnh bìa Bilibili & Douyin 1 lần/ngày vào RAM + đĩa để phát qua /api/samples/thumb/{day}/{slot}
            _THUMB_CACHE.clear()
            _THUMB_DIR.mkdir(parents=True, exist_ok=True)
            _cleanup_old_thumbs(day_key)

            async def _cache_slot_thumb(slot: int, item: dict[str, Any]) -> None:
                if item.get("direct_thumb"):
                    item["thumb_path"] = None
                    item["thumbnail"] = item["direct_thumb"]
                    return
                urls = item.get("remote_thumbs") or []
                got = await _download_thumb_bytes(urls, client) if urls else None
                if got:
                    raw_bytes, mime = got
                    _THUMB_CACHE[(day_key, slot)] = (raw_bytes, mime)
                    ext = "webp" if "webp" in mime else ("png" if "png" in mime else "jpg")
                    try:
                        _thumb_disk_path(day_key, slot, ext).write_bytes(raw_bytes)
                    except Exception:
                        pass
                    item["thumb_path"] = f"/api/samples/thumb/{day_key}/{slot}"
                    item["thumbnail"] = item["thumb_path"]
                else:
                    item["thumb_path"] = None
                    item["thumbnail"] = item["fallback_thumb"]

            await asyncio.gather(*(_cache_slot_thumb(slot, it) for slot, it in enumerate(interleaved)))

        public_items = []
        for slot, it in enumerate(interleaved):
            public_items.append({
                "slot": slot,
                "platform": it["platform"],
                "badge_cls": it["badge_cls"],
                "dot_cls": it["dot_cls"],
                "url": it["url"],
                "title": it["title"],
                "sub": it["sub"],
                "duration": it["duration"],
                "dur_text": it["dur_text"],
                "thumbnail": it["thumbnail"],
                "thumb_path": it.get("thumb_path"),
                "fallback_thumb": it["fallback_thumb"],
                "voice": it.get("voice", "auto"),
                "ai_voice": it.get("ai_voice", "ai_review"),
                "note": it.get("note", ""),
            })

        payload = {
            "day_key": day_key,
            "day_label": info["day_label"],
            "short_label": info["short_label"],
            "timezone": "Asia/Ho_Chi_Minh",
            "refreshed_at": int(now_ts or time.time()),
            "next_refresh_in": info["next_refresh_in"],
            "live_sources": {
                "bilibili": bili_live,
                "youtube": yt_live,
                "douyin": dy_live,
            },
            "items": public_items,
        }
        _MEM_CACHE = payload
        _write_disk_cache(payload)
        log.info(
            "Daily samples refreshed for %s (bili_live=%s, yt_rss=%s, dy_live=%s): %d items",
            day_key, bili_live, yt_live, dy_live, len(public_items),
        )
        return payload
