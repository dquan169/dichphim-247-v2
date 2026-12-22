"""Nhận dạng giọng nói + dịch phim:
- Chế độ chính (Gemini AI đa khoá): tự động xoay vòng nhiều GEMINI_API_KEY (round-robin + cooldown theo cặp key/model)
  để nhân gấp N lần hạn mức RPM/RPD, nhận diện ngôn ngữ, giới tính, cảm xúc và dịch thuyết minh khớp khẩu hình.
- Chế độ dự phòng đám mây (Groq AI): khi toàn bộ khoá Gemini chạm giới hạn 429 hoặc lỗi, tự động chuyển mượt sang
  Groq Whisper (whisper-large-v3-turbo / whisper-large-v3) + Groq LLM (llama-3.3-70b-versatile) — 0 MB RAM cục bộ, không OOM Render!
- Chế độ dự phòng ngoại tuyến (Whisper + Translate): dùng faster-whisper nội bộ khi không chạy Render Free hoặc chưa có key đám mây.
"""
import asyncio
import hashlib
import importlib.util
import io
import json
import logging
import math
import os
import re
import threading
import time

import httpx
import numpy as np
from google import genai
from google.genai import errors, types

from . import config, media

log = logging.getLogger("dichphim.translator")

LANG_NAMES = {
    "vi": "Vietnamese", "en": "English", "zh": "Simplified Chinese", "ja": "Japanese",
    "ko": "Korean", "th": "Thai", "id": "Indonesian", "fr": "French", "es": "Spanish",
}

VI_LANG_LABELS = {
    "en": "Tiếng Anh", "zh": "Tiếng Trung", "ja": "Tiếng Nhật", "ko": "Tiếng Hàn",
    "vi": "Tiếng Việt", "th": "Tiếng Thái", "id": "Tiếng Indonesia", "fr": "Tiếng Pháp",
    "es": "Tiếng Tây Ban Nha", "de": "Tiếng Đức", "ru": "Tiếng Nga", "pt": "Tiếng Bồ Đào Nha",
    "hi": "Tiếng Hindi", "ar": "Tiếng Ả Rập", "it": "Tiếng Ý",
}

_WHISPER_LANG_NAME_TO_CODE = {
    "english": "en", "chinese": "zh", "mandarin": "zh", "cantonese": "zh",
    "japanese": "ja", "korean": "ko", "vietnamese": "vi", "thai": "th",
    "indonesian": "id", "french": "fr", "spanish": "es", "german": "de",
    "russian": "ru", "portuguese": "pt", "hindi": "hi", "arabic": "ar", "italian": "it",
}

TranslateTargetCode = {
    "vi": "vi", "en": "en", "zh": "zh-CN", "ja": "ja",
    "ko": "ko", "th": "th", "id": "id", "fr": "fr", "es": "es",
}

SCHEMA = {
    "type": "OBJECT",
    "properties": {
        "language": {"type": "STRING", "description": "Spoken language name in Vietnamese, e.g. 'Tiếng Trung'"},
        "segments": {
            "type": "ARRAY",
            "items": {
                "type": "OBJECT",
                "properties": {
                    "start": {"type": "NUMBER"},
                    "end": {"type": "NUMBER"},
                    "gender": {"type": "STRING", "enum": ["male", "female", "unknown"]},
                    "tone": {"type": "STRING", "enum": ["normal", "calm", "excited", "angry", "sad", "whisper", "narrator"]},
                    "is_singing": {"type": "BOOLEAN", "description": "True if singing, song lyrics, humming, chorus, or background vocal music; False for spoken dialogue/narration."},
                    "text": {"type": "STRING"},
                    "translation": {"type": "STRING"},
                },
                "required": ["start", "end", "gender", "tone", "is_singing", "text", "translation"],
                "propertyOrdering": ["start", "end", "gender", "tone", "is_singing", "text", "translation"],
            },
        },
    },
    "required": ["language", "segments"],
    "propertyOrdering": ["language", "segments"],
}

_pool_lock = threading.Lock()
_gemini_clients: dict[tuple[str, str], genai.Client] = {}
_gemini_key_surface: dict[str, str] = {}
_aq_default_surface: str = "vertex"
_gemini_key_cooldown: dict[str, float] = {}
_gemini_model_dead: dict[tuple[str, str], float] = {}
_gemini_model_cooldown: dict[tuple[str, str], float] = {}
_gemini_pair_cooldown: dict[tuple[str, str], float] = {}
_gemini_key_health: dict[str, dict] = {}
_gemini_model_last_err: dict[str, str] = {}
_gemini_rr_cursor: int = 0

_GROQ_API_BASE = "https://api.groq.com/openai/v1"
_GROQ_CLIENT: httpx.AsyncClient | None = None
_groq_key_cooldown: dict[str, float] = {}
_groq_model_dead: dict[str, float] = {}
_groq_pair_cooldown: dict[tuple[str, str], float] = {}
_groq_key_health: dict[str, dict] = {}
_groq_model_last_err: dict[str, str] = {}
_groq_whisper_rr_cursor: int = 0
_groq_llm_rr_cursor: int = 0

_ai_stats: dict = {
    "last_engine": None,
    "last_model": None,
    "last_key_tag": None,
    "gemini_ok": 0,
    "groq_ok": 0,
    "whisper_ok": 0,
    "empty_rescues": 0,
    "gemini_rotations": 0,
    "groq_rotations": 0,
    "groq_fallbacks": 0,
    "gemini_recoveries": 0,
    "last_failover_reason": None,
    "last_failover_at": 0.0,
}

_whisper_model = None
_whisper_last_used: float = 0.0
_whisper_lock = threading.Lock()
_whisper_spec_cached: bool | None = None
_MT_CLIENT: httpx.AsyncClient | None = None

GEMINI_MODEL_CHAIN = [
    "gemini-helium",
    "gemini-3.5-flash-lite",
    "gemini-3.5-flash",
    "gemini-3.8-flash",
    "gemini-3.1-flash-lite",
    "gemini-3.7-flash",
    "gemini-4-hydrogen",
    "gemini-3.6-flash",
    "gemini-4-neon",
]

# Danh sách mô hình hoạt động chính thức trên Vertex AI Express Mode (khoá đầu AQ.)
VERTEX_EXPRESS_MODEL_CHAIN = [
    "gemini-helium",
    "gemini-3.5-flash-lite",
    "gemini-3.5-flash",
    "gemini-3.8-flash",
    "gemini-3.1-flash-lite",
    "gemini-3.7-flash",
    "gemini-4-hydrogen",
    "gemini-3.6-flash",
    "gemini-4-neon",
]

GROQ_WHISPER_MODEL_CHAIN = [
    "whisper-large-v3-turbo",
    "whisper-large-v3",
]

# Các mô hình Groq LLM đang hoạt động trên bậc Free/Developer (tháng 12/2026 — thay thế llama-3.3-70b / llama-3.1-8b / qwen3-32b đã bị Groq đóng)
GROQ_LLM_MODEL_CHAIN = [
    "qwen/qwen3.8-27b",
    "openai/gpt-oss-120b",
    "openai/gpt-oss-20b",
]


def _key_fp(key: str) -> str:
    return hashlib.sha1(key.encode("utf-8")).hexdigest()[:12]


def _key_tag(idx: int, key: str) -> str:
    return f"#{idx + 1} ({config._mask_key(key) or '••••'})"


def _parse_duration_token_sec(raw: str | None) -> float | None:
    """Giải mã thời lượng dạng số giây hoặc Go duration (vd: '1h2m3.5s', '1m24.5s', '23.4s', '450ms')."""
    s = str(raw or "").strip()
    if not s:
        return None
    try:
        val = float(s)
        if val > 0:
            return val
    except ValueError:
        pass
    total = 0.0
    matched = False
    for num_s, unit in re.findall(
        r"(\d+(?:\.\d+)?)\s*(ms|seconds|secs|sec|s|minutes|mins|min|m|hours|hrs|hr|h)(?![a-zA-Z])",
        s,
        re.IGNORECASE,
    ):
        v = float(num_s)
        u = unit.lower()
        if u == "ms":
            total += v / 1000.0
        elif u.startswith("h"):
            total += v * 3600.0
        elif u.startswith("m"):
            total += v * 60.0
        else:
            total += v
        matched = True
    return total if matched and total > 0 else None


def _parse_retry_after_sec(
    text: str,
    default_sec: float = 25.0,
    header_val: str | None = None,
    reset_hdr: str | None = None,
) -> float:
    for hdr in (header_val, reset_hdr):
        parsed = _parse_duration_token_sec(hdr)
        if parsed is not None:
            return min(300.0, max(2.0, parsed))
    s = str(text or "")
    # Hỗ trợ cả thông báo của Gemini ("Please retry in 34.2s") lẫn Groq ("Please try again in 1m24.5s")
    m = re.search(
        r"(?:retry|try\s+again)\s+(?:in|after)\s+((?:\d+(?:\.\d+)?\s*(?:ms|seconds|secs|sec|s|minutes|mins|min|m|hours|hrs|hr|h)?\s*){1,3})",
        s,
        re.IGNORECASE,
    )
    if m:
        parsed = _parse_duration_token_sec(m.group(1))
        if parsed is not None:
            return min(300.0, max(2.0, parsed))
    m2 = re.search(r'retryDelay["\']?\s*[:=]\s*["\']?(\d+(?:\.\d+)?)s', s, re.IGNORECASE)
    if m2:
        return min(300.0, max(2.0, float(m2.group(1))))
    return default_sec


def _is_daily_quota_error(err_txt: str) -> bool:
    """Chỉ xác nhận hạn mức NGÀY (RPD/ASD) khi thông báo lỗi nói rõ 'per day / daily / rpd'
    (tuyệt đối KHÔNG nhầm lỗi RPM theo phút chứa 'FreeTier' hoặc 'exceeded your current quota' thành phạt 30 phút!).
    """
    low = (err_txt or "").lower()
    if any(k in low for k in (
        "perminute", "per minute", "requests per minute", "tokens per minute",
        "rpm", "tpm", "per second", "qpm",
    )):
        return False
    return any(k in low for k in (
        "perday", "per day", "daily limit", "rpd",
        "tokens per day", "requests per day", "audio seconds per day",
    ))


def _record_key_ok(health_map: dict[str, dict], fp: str, model_name: str) -> None:
    now = time.time()
    with _pool_lock:
        h = health_map.setdefault(fp, {
            "ok": 0, "errors": 0, "last_error": None, "last_status": None,
            "last_model": None, "last_used": 0.0, "invalid": False,
        })
        h["ok"] += 1
        h["last_model"] = model_name
        h["last_used"] = now
        h["last_status"] = 200
        h["last_error"] = None
        h["invalid"] = False


def _record_key_err(
    health_map: dict[str, dict],
    fp: str,
    status: int | None,
    reason: str,
    *,
    invalid: bool = False,
) -> None:
    now = time.time()
    with _pool_lock:
        h = health_map.setdefault(fp, {
            "ok": 0, "errors": 0, "last_error": None, "last_status": None,
            "last_model": None, "last_used": 0.0, "invalid": False,
        })
        h["errors"] += 1
        h["last_status"] = status
        h["last_error"] = reason[:120]
        h["last_used"] = now
        if invalid:
            h["invalid"] = True


def _get_mt_client() -> httpx.AsyncClient:
    global _MT_CLIENT
    if _MT_CLIENT is None or _MT_CLIENT.is_closed:
        _MT_CLIENT = httpx.AsyncClient(
            timeout=httpx.Timeout(14.0, connect=6.0),
            limits=httpx.Limits(max_connections=16, max_keepalive_connections=10, keepalive_expiry=55.0),
            headers={"User-Agent": "Mozilla/5.0"},
        )
    return _MT_CLIENT


def _get_groq_client() -> httpx.AsyncClient:
    global _GROQ_CLIENT
    if _GROQ_CLIENT is None or _GROQ_CLIENT.is_closed:
        _GROQ_CLIENT = httpx.AsyncClient(
            timeout=httpx.Timeout(42.0, connect=8.0),
            limits=httpx.Limits(max_connections=16, max_keepalive_connections=10, keepalive_expiry=55.0),
        )
    return _GROQ_CLIENT


def _gemini_safety_settings() -> list | None:
    """Tắt bộ lọc an toàn mặc định quá gắt trên phim hành động/kịch tính để Gemini không trả rỗng trên cảnh đánh nhau/tranh cãi."""
    ss_cls = getattr(types, "SafetySetting", None)
    hc_enum = getattr(types, "HarmCategory", None)
    hb_enum = getattr(types, "HarmBlockThreshold", None)
    if ss_cls is None or hc_enum is None or hb_enum is None:
        return None
    thresh = getattr(hb_enum, "OFF", None) or getattr(hb_enum, "BLOCK_NONE", None)
    if thresh is None:
        return None
    out = []
    for cat_name in (
        "HARM_CATEGORY_HARASSMENT",
        "HARM_CATEGORY_HATE_SPEECH",
        "HARM_CATEGORY_SEXUALLY_EXPLICIT",
        "HARM_CATEGORY_DANGEROUS_CONTENT",
    ):
        cat = getattr(hc_enum, cat_name, None)
        if cat is not None:
            try:
                out.append(ss_cls(category=cat, threshold=thresh))
            except Exception:
                pass
    return out or None


def _gemini_gen_config(
    model_name: str,
    temperature: float = 0.25,
    *,
    minimal: bool = False,
) -> types.GenerateContentConfig:
    """Cấu hình sinh JSON tối ưu độ trễ & tương thích cả AI Studio lẫn Vertex Express Mode."""
    if minimal:
        return types.GenerateContentConfig(response_mime_type="application/json")

    cfg: dict = dict(
        response_mime_type="application/json",
        response_schema=SCHEMA,
    )
    safety = _gemini_safety_settings()
    if safety:
        cfg["safety_settings"] = safety
    m = (model_name or "").lower()
    # Chỉ gửi temperature cho thế hệ 2.0 / 2.5 (Gemini 3.x / 4.x đã bỏ tham số sampling này và có thể trả 400 trên Vertex)
    if "2.0" in m or "2.5" in m:
        cfg["temperature"] = temperature

    budget = config.GEMINI_THINKING_BUDGET
    if budget is not None:
        cfg["thinking_config"] = types.ThinkingConfig(thinking_budget=budget)
    elif "2.5-flash" in m and "lite" not in m:
        cfg["thinking_config"] = types.ThinkingConfig(thinking_budget=0)
    elif any(k in m for k in ("helium", "gemini-4", "3.8-flash", "3.7-flash", "3.6-flash", "3.5-flash", "3-flash")):
        # Mọi mô hình Gemini 3.x / 4.x / Helium đều đặt thinking_level="LOW":
        # - Tránh mặc định HIGH gây chậm/timeout >8s trên 3.5/3.6/3.8/4.x Flash
        # - Nâng 3.5-flash-lite từ MINIMAL lên LOW để nghe đúng tiếng Hoa & dịch tiếng Việt chuẩn nghĩa, hết từ vô nghĩa!
        cfg["thinking_config"] = types.ThinkingConfig(thinking_level="LOW")
    return types.GenerateContentConfig(**cfg)

_HALLUCINATION_RE_STRS = (
    "amara.org", "subtitles by", "captioned by", "translated by", "transcribed by",
    "优优独播剧场", "字幕由", "字幕提供", "字幕组", "字幕制作", "索兰娅",
    "明镜与点点", "明镜", "点点栏目", "请不吝点赞", "订阅我的频道", "订阅转发",
    "转发打赏", "打赏支持", "感谢观看", "感谢收看", "谢谢观看", "谢谢收看", "谢谢大家收看",
    "thank you for watching", "thanks for watching", "please subscribe", "like and subscribe",
    "mbc 뉴스", "시청해주셔서 감사합니다", "구독과 좋아요",
    "ご視聴ありがとうございました", "チャンネル登録",
)

_HIST_MARKERS = (
    "唐朝", "宋朝", "明朝", "大唐", "大明", "穿越", "重生", "修仙", "宗门", "夫子",
    "银两", "银子", "银锭", "铜钱", "主事", "掌柜", "公子", "小姐", "大人", "陛下",
    "皇上", "王爷", "将军", "师父", "师尊", "弟子", "客栈", "江湖", "武功", "老子",
    "老夫", "本宫", "本王", "妾身", "杀身之祸", "朝廷", "县令", "书院",
    "武林", "仙界", "仙尊", "魔尊", "少侠", "大侠", "女侠", "殿下", "皇后", "太后",
    "太监", "奴才", "贫道", "晚辈", "前辈", "少爷", "姑娘", "圣旨", "剑气", "灵气",
    "筑基", "金丹", "元婴", "渡劫", "秘境", "长老", "掌门", "侯爷", "世子", "太傅",
    "cổ trang", "kiếm hiệp", "tiên hiệp", "tu tiên", "cung đấu", "xuyên không",
    "trọng sinh", "hoàng thượng", "vương gia", "wuxia", "xianxia", "dynasty", "emperor",
)
_ANIME_MARKERS = (
    "anime", "donghua", "hoạt hình", "ova", "amv", "动漫", "动画", "番剧", "国漫",
    "アニメ", "漫画", "俺", "貴様", "先輩", "せんぱい", "必殺", "魔法", "魔王",
    "勇者", "異世界", "転生", "chakra", "jutsu", "sensei", "senpai", "shonen",
)
_DRAMA_ACTION_MARKERS = (
    "trailer", "action", "thriller", "crime", "detective", "mafia", "swat", "assassin",
    "hành động", "trinh thám", "hình sự", "xã hội đen", "tvb", "特工", "警官",
    "警察", "黑帮", "杀手", "卧底", "枪战", "狙击", "特警", "犯罪", "悬疑",
)
_REVIEW_MARKERS = (
    "review", "tóm tắt phim", "recap", "explained", "breakdown", "movie recap",
    "story recap", "解说", "一口气看完", "电影解说", "剧情解析", "分钟看完", "深度解析",
)
_MALE_SELF = ("老子", "老夫", "小爷", "爷爷我", "小生", "在下", "本王", "本座", "本少")
_FEMALE_SELF = ("老娘", "本宫", "妾身", "本小姐", "本姑娘", "奴家")

DEFAULT_TRANS_STYLE = "cinema"

TRANS_STYLES: dict[str, dict[str, str]] = {
    "cinema": {
        "label": "Điện ảnh chuẩn rạp (Tự động theo thể loại)",
        "short": "Điện ảnh chuẩn rạp",
        "desc": "Tự nhận diện thể loại phim, lời thoại giàu cảm xúc, khẩu ngữ tự nhiên và xưng hô mượt như phim chiếu rạp.",
    },
    "historical": {
        "label": "Cổ trang · Kiếm hiệp · Tiên hiệp",
        "short": "Cổ trang · Kiếm hiệp",
        "desc": "Văn phong Hán-Việt hào sảng, tao nhã (ta–ngươi, huynh–đệ, tại hạ, bệ hạ, công tử, cô nương), chuẩn chiêu thức & danh hiệu.",
    },
    "modern": {
        "label": "Hiện đại · Đời thường (Hàn / Âu Mỹ / Đô thị)",
        "short": "Hiện đại · Đời thường",
        "desc": "Đối thoại tự nhiên như người Việt nói ngoài đời (anh–em, cậu–tớ, mày–tao đúng sắc thái), không dịch cứng từng từ.",
    },
    "drama": {
        "label": "Kịch tính · Hành động · Trinh thám",
        "short": "Kịch tính · Hành động",
        "desc": "Câu thoại ngắn, sắc, dứt khoát, cao trào mạnh và giàu ẩn ý, chuẩn nhịp phim hành động / hình sự / TVB.",
    },
    "anime": {
        "label": "Anime · Hoạt hình · Phiêu lưu",
        "short": "Anime · Hoạt hình",
        "desc": "Trẻ trung, giàu năng lượng, biểu cảm mạnh, giữ trọn cá tính nhân vật và khí chất chiêu thức.",
    },
    "review": {
        "label": "Thuyết minh · Kể chuyện · Review phim",
        "short": "Thuyết minh · Review",
        "desc": "Văn phong dẫn chuyện điện ảnh cuốn hút, sắc sảo, súc tích, ngắt nghỉ giàu nhịp điệu.",
    },
}


def normalize_trans_style(style: str | None) -> str:
    s = str(style or "").strip().lower()
    return s if s in TRANS_STYLES else DEFAULT_TRANS_STYLE


def public_trans_styles() -> list[dict[str, str]]:
    return [
        {"id": sid, "label": meta["label"], "short": meta["short"], "desc": meta["desc"]}
        for sid, meta in TRANS_STYLES.items()
    ]


def _detect_cinematic_genre(
    title: str | None = None,
    context: list[dict] | None = None,
    sample_text: str = "",
) -> str:
    """Tự động nhận diện thể loại phim từ tiêu đề & ngữ cảnh thoại để tinh chỉnh văn phong điện ảnh."""
    pieces = [title or "", sample_text or ""]
    for c in (context or [])[-8:]:
        pieces.append(str(c.get("text") or ""))
        pieces.append(str(c.get("tr") or ""))
    raw = " ".join(pieces)
    low = raw.lower()
    if any(m in raw or m in low for m in _REVIEW_MARKERS):
        return "review"
    if any(m in raw or m in low for m in _HIST_MARKERS):
        return "historical"
    if any(m in raw or m in low for m in _ANIME_MARKERS):
        return "anime"
    if any(m in raw or m in low for m in _DRAMA_ACTION_MARKERS):
        return "drama"
    return "modern"


def _build_cinema_rules(
    target: str,
    trans_style: str = DEFAULT_TRANS_STYLE,
    title: str | None = None,
    context: list[dict] | None = None,
    sample_text: str = "",
) -> str:
    """Xây dựng bộ quy tắc dịch thuật điện ảnh chuẩn phim rạp cho Gemini Audio, Gemini YouTube & Groq LLM."""
    style = normalize_trans_style(trans_style)
    effective = _detect_cinematic_genre(title, context, sample_text) if style == "cinema" else style

    if target != "vi":
        non_vi_style = {
            "historical": "Use elevated, period-drama / martial-arts theatrical phrasing, authentic titles, and poetic cadence.",
            "modern": "Use natural, idiomatic everyday screenplay dialogue—contractions, subtext, zero robotic word-for-word phrasing.",
            "drama": "Use tight, punchy, high-stakes cinema dialogue—sharp commands, crisp tension, subtext over exposition.",
            "anime": "Use energetic, expressive anime-dubbing phrasing that preserves character personality and dramatic flair.",
            "review": "Use engaging, crisp film-narrator / movie-recap storytelling cadence with clear dramatic hooks.",
        }.get(effective, "Use authentic, expressive theatrical film-dubbing dialogue—natural spoken cadence, vivid emotion, zero literal machine-translation stiffness.")
        return (
            f"\nCinematic film-dubbing craft ({LANG_NAMES.get(target, target)}): "
            "FAITHFUL MEANING FIRST (100% accuracy): preserve exact facts, subjects, names, numbers, and intent—never invent, exaggerate, or omit meaning. "
            f"{non_vi_style} "
            "Preserve speaker consistency with Context, adapt idioms naturally, keep each line concise enough to fit its spoken duration, "
            "and NEVER output punctuation-only or ellipsis-only lines ('...', '…', '.')."
        )

    style_directives = {
        "historical": (
            "Thể loại CỔ TRANG · KIẾM HIỆP · TIÊN HIỆP: dùng văn phong Hán-Việt hào sảng, tao nhã chuẩn phim bộ/TVB; "
            "xưng hô cổ phong nhất quán (ta–ngươi, tại hạ–các hạ, huynh–đệ, tỷ–muội, sư phụ–đồ nhi, công tử–cô nương, bệ hạ–thần, bổn cung, nô tài, lão phu, tiền bối–vãn bối); "
            "dịch tên người, môn phái, chức quan, địa danh, cảnh giới & chiêu thức sang Hán-Việt mượt (tuyệt đối không để pinyin hay dịch thô)."
        ),
        "modern": (
            "Thể loại HIỆN ĐẠI · ĐỜI THƯỜNG (phim Hàn/Âu Mỹ/đô thị): thoại tự nhiên 100% như người Việt nói ngoài đời; "
            "xưng hô tinh tế theo tuổi tác, thân mật hay xung đột (anh–em, cậu–tớ, mày–tao khi gắt/thân, bố/ba–con, sếp–tôi, cô/chú); "
            "dùng thành ngữ và tiểu từ khẩu ngữ tự nhiên (à, ừ, nhé, nha, đi, thôi, chứ, hả, cơ à, trời ơi, khoan đã)."
        ),
        "drama": (
            "Thể loại KỊCH TÍNH · HÀNH ĐỘNG · TRINH THÁM: câu thoại ngắn, gắt, dứt khoát, giàu sức nặng và ẩn ý (subtext); "
            "mệnh lệnh sắc bén (Nằm xuống!, Bỏ súng xuống!, Chạy mau!, Đừng hòng!, Coi chừng!); không giải thích dài dòng làm loãng cao trào."
        ),
        "anime": (
            "Thể loại ANIME · HOẠT HÌNH: thoại trẻ trung, giàu năng lượng và biểu cảm mạnh, giữ đúng cá tính từng nhân vật; "
            "xưng hô hợp vai (tớ–cậu, anh/chị–em, ta–ngươi, đại ca, tiền bối), tên chiêu thức/kỹ năng dịch vang & giàu hình ảnh."
        ),
        "review": (
            "Thể loại THUYẾT MINH · KỂ CHUYỆN · REVIEW PHIM: giọng dẫn chuyện điện ảnh cuốn hút, sắc sảo, súc tích; "
            "ngắt nhịp rõ ràng bằng dấu phẩy và dấu chấm để giọng đọc lên xuống có lực, bỏ từ thừa lặp ý."
        ),
    }
    auto_note = (
        f" (tự nhận diện sắc thái: {TRANS_STYLES.get(effective, TRANS_STYLES['cinema'])['short']})"
        if style == "cinema" else ""
    )
    style_rule = style_directives.get(effective, style_directives["modern"])
    return (
        f"\nPhong cách dịch PHIM ẢNH Tiếng Việt ('vi'){auto_note}:\n"
        "- BÁM SÁT NGHĨA GỐC 100% LÀ ƯU TIÊN SỐ 1: truyền đạt CHÍNH XÁC chủ ngữ, đối tượng, hành động, con số, tên riêng và ý đồ từng câu thoại; TUYỆT ĐỐI KHÔNG tự bịa thêm ý, KHÔNG phóng tác lệch nghĩa gốc và KHÔNG bỏ sót thông tin.\n"
        "- Diễn đạt tự nhiên như biên dịch phim chiếu rạp (mượt mà, đúng khẩu ngữ nhưng vẫn trung thành 100% với nghĩa gốc); tránh văn dịch máy cứng nhắc ('một cách nhanh chóng/cẩn thận', 'nghĩ rằng/nói rằng', 'bạn ổn chứ?' → 'cậu/em không sao chứ?').\n"
        "- Xưng hô NHẤT QUÁN với Context trước đó; tránh lạm dụng 'tôi – bạn' gượng gạo; giữ Hán-Việt chuẩn cho tên/danh hiệu Trung Quốc và giữ tự nhiên cho tên Âu Mỹ/Nhật/Hàn.\n"
        "- Khớp khẩu hình: ~4.0–4.6 âm tiết Việt/giây đúng độ dài [start, end]; dùng dấu câu tự nhiên (',' ngắt hơi, '!' cao trào, '?' hỏi). TUYỆT ĐỐI KHÔNG xuất câu chỉ có dấu câu/dấu ba chấm ('...', '…', '.') và KHÔNG lạm dụng dấu '…' nếu nhân vật không thực sự ngập ngừng.\n"
        f"- {style_rule}"
    )


class GeminiError(Exception):
    pass


def _scrub_secret_text(text: str | None) -> str | None:
    if not text:
        return None
    s = re.sub(r"(?:AQ\.[A-Za-z0-9._-]{10,}|AIza[A-Za-z0-9_-]{12,}|gsk_[A-Za-z0-9_-]{12,}|hf_[A-Za-z0-9_-]{12,})", "[REDACTED]", str(text))
    return s[:180]


def reset_cooldown() -> None:
    """Xoá sạch bộ đếm nghỉ (cooldown) của cả Gemini lẫn Groq sau khi Quản trị viên cập nhật key mới hoặc làm mới thủ công."""
    global _aq_default_surface
    with _pool_lock:
        _gemini_key_cooldown.clear()
        _gemini_model_dead.clear()
        _gemini_model_cooldown.clear()
        _gemini_model_last_err.clear()
        _gemini_pair_cooldown.clear()
        _gemini_key_surface.clear()
        _aq_default_surface = "vertex"
        _groq_key_cooldown.clear()
        _groq_model_dead.clear()
        _groq_model_last_err.clear()
        _groq_pair_cooldown.clear()
        for h in _gemini_key_health.values():
            h["invalid"] = False
            h["last_error"] = None
        for h in _groq_key_health.values():
            h["invalid"] = False
            h["last_error"] = None
        # Dọn các client & bản ghi sức khoẻ cũ không còn trong danh sách key
        valid_g_fps = {_key_fp(k) for k in config.get_gemini_keys()}
        for ck in list(_gemini_clients.keys()):
            fp_k = ck[0] if isinstance(ck, tuple) else ck
            if fp_k not in valid_g_fps:
                _gemini_clients.pop(ck, None)
        for fp in list(_gemini_key_health.keys()):
            if fp not in valid_g_fps:
                _gemini_key_health.pop(fp, None)
        valid_q_fps = {_key_fp(k) for k in config.get_groq_keys()}
        for fp in list(_groq_key_health.keys()):
            if fp not in valid_q_fps:
                _groq_key_health.pop(fp, None)


def _gemini_backend_for_key(key: str) -> str:
    if not config.is_vertex_express_key(key):
        return "aistudio"
    fp = _key_fp(key)
    return _gemini_key_surface.get(fp, _aq_default_surface)


def _ordered_gemini_models(now: float | None = None, *, backend: str = "aistudio") -> list[str]:
    t = time.time() if now is None else now
    preferred = config.get_gemini_model()
    if backend == "vertex":
        if preferred in VERTEX_EXPRESS_MODEL_CHAIN:
            ordered = [preferred] + [m for m in VERTEX_EXPRESS_MODEL_CHAIN if m != preferred]
        else:
            ordered = list(VERTEX_EXPRESS_MODEL_CHAIN)
    else:
        ordered = [preferred] + [m for m in GEMINI_MODEL_CHAIN if m != preferred]
    live = [m for m in ordered if t >= _gemini_model_dead.get((backend, m), 0.0)]
    ready = [m for m in live if t >= _gemini_model_cooldown.get((backend, m), 0.0)]
    if ready:
        return ready
    return sorted(live, key=lambda m: _gemini_model_cooldown.get((backend, m), 0.0))


def _candidate_gemini_models() -> list[str]:
    return _ordered_gemini_models()


def _iter_gemini_candidates(*, advance_rr: bool = True) -> list[tuple[int, str, str, str]]:
    """Sinh danh sách xoay vòng (key_idx, key, key_fp, model) theo tầng (tier):
    - Tầng 0: rải đều qua TẤT CẢ các key khoẻ bằng model nhanh nhất của riêng từng backend
      (khoá AIza… giữ nguyên chuỗi AI Studio; khoá AQ.… chạy thẳng chuẩn Vertex AI Express Mode).
    - Tầng tiếp theo: hạ sang model dự phòng kế tiếp nếu tầng trước chạm 429.
    """
    global _gemini_rr_cursor
    keys = config.get_gemini_keys()
    if not keys:
        return []
    now = time.time()
    models_by_backend = {
        "aistudio": _ordered_gemini_models(now, backend="aistudio"),
        "vertex": _ordered_gemini_models(now, backend="vertex"),
    }
    max_tiers = max((len(v) for v in models_by_backend.values()), default=0)
    if max_tiers == 0:
        return []
    with _pool_lock:
        start = _gemini_rr_cursor % len(keys)
        if advance_rr:
            _gemini_rr_cursor = (start + 1) % len(keys)
        key_order = [(start + offset) % len(keys) for offset in range(len(keys))]
        candidates: list[tuple[int, str, str, str]] = []
        for tier in range(max_tiers):
            for idx in key_order:
                k = keys[idx]
                backend = _gemini_backend_for_key(k)
                mlist = models_by_backend[backend]
                if tier >= len(mlist):
                    continue
                m = mlist[tier]
                if now < _gemini_model_dead.get((backend, m), 0.0):
                    continue
                fp = _key_fp(k)
                if now < _gemini_key_cooldown.get(fp, 0.0):
                    continue
                if now < _gemini_pair_cooldown.get((fp, m), 0.0):
                    continue
                candidates.append((idx, k, fp, m))
        return candidates


def gemini_in_cooldown() -> bool:
    keys = config.get_gemini_keys()
    if not keys:
        return True
    return len(_iter_gemini_candidates(advance_rr=False)) == 0


def _ordered_groq_models(chain: list[str], preferred: str, now: float | None = None) -> list[str]:
    t = time.time() if now is None else now
    ordered = [preferred] + [m for m in chain if m != preferred]
    return [m for m in ordered if t >= _groq_model_dead.get(m, 0.0)]


def _iter_groq_candidates(
    chain: list[str],
    preferred: str,
    *,
    advance_rr: bool = True,
    stage: str = "whisper",
) -> list[tuple[int, str, str, str]]:
    global _groq_whisper_rr_cursor, _groq_llm_rr_cursor
    keys = config.get_groq_keys()
    if not keys:
        return []
    now = time.time()
    models = _ordered_groq_models(chain, preferred, now)
    if not models:
        return []
    with _pool_lock:
        if stage == "llm":
            start = _groq_llm_rr_cursor % len(keys)
            if advance_rr:
                _groq_llm_rr_cursor = (start + 1) % len(keys)
        else:
            start = _groq_whisper_rr_cursor % len(keys)
            if advance_rr:
                _groq_whisper_rr_cursor = (start + 1) % len(keys)
        key_order = [(start + offset) % len(keys) for offset in range(len(keys))]
        candidates: list[tuple[int, str, str, str]] = []
        for m in models:
            for idx in key_order:
                k = keys[idx]
                fp = _key_fp(k)
                if now < _groq_key_cooldown.get(fp, 0.0):
                    continue
                if now < _groq_pair_cooldown.get((fp, m), 0.0):
                    continue
                candidates.append((idx, k, fp, m))
        return candidates


def groq_in_cooldown() -> bool:
    keys = config.get_groq_keys()
    if not keys:
        return True
    return len(_iter_groq_candidates(GROQ_WHISPER_MODEL_CHAIN, config.get_groq_whisper_model(), advance_rr=False, stage="whisper")) == 0


def _min_provider_wait_locked(
    keys: list[str],
    models_for_key,
    key_cd: dict[str, float],
    pair_cd: dict[tuple[str, str], float],
    health_map: dict[str, dict],
    now: float,
) -> float | None:
    if not keys:
        return None
    best: float | None = None
    for k in keys:
        fp = _key_fp(k)
        if health_map.get(fp, {}).get("invalid"):
            continue
        models = models_for_key(k) if callable(models_for_key) else models_for_key
        if not models:
            continue
        k_until = key_cd.get(fp, 0.0)
        for m in models:
            until = max(k_until, pair_cd.get((fp, m), 0.0))
            rem = max(0.0, until - now)
            if best is None or rem < best:
                best = rem
    return best


def earliest_recovery_wait(*, include_gemini: bool = True, include_groq: bool = True) -> tuple[float | None, str | None]:
    """Tính số giây ngắn nhất cho tới khi khoá Gemini hoặc Groq kế tiếp thoát cooldown (bỏ qua khoá hỏng vĩnh viễn)."""
    now = time.time()
    g_keys = config.get_gemini_keys() if include_gemini else []
    q_keys = config.get_groq_keys() if include_groq else []
    g_models_by_backend = {
        "aistudio": _ordered_gemini_models(now, backend="aistudio"),
        "vertex": _ordered_gemini_models(now, backend="vertex"),
    }
    q_models = _ordered_groq_models(GROQ_WHISPER_MODEL_CHAIN, config.get_groq_whisper_model(), now) if q_keys else []
    with _pool_lock:
        g_wait = _min_provider_wait_locked(
            g_keys, lambda k: g_models_by_backend[_gemini_backend_for_key(k)],
            _gemini_key_cooldown, _gemini_pair_cooldown, _gemini_key_health, now,
        )
        q_wait = _min_provider_wait_locked(q_keys, q_models, _groq_key_cooldown, _groq_pair_cooldown, _groq_key_health, now)
    choices = [(w, p) for w, p in ((g_wait, "gemini"), (q_wait, "groq")) if w is not None]
    if not choices:
        return None, None
    choices.sort(key=lambda x: x[0])
    return choices[0]


def _key_status_row_locked(
    entry: dict,
    models: list[str],
    key_cd: dict[str, float],
    pair_cd: dict[tuple[str, str], float],
    health_map: dict[str, dict],
    now: float,
) -> dict:
    fp = entry["fp"]
    h = health_map.get(fp) or {}
    k_until = key_cd.get(fp, 0.0)
    is_invalid = bool(h.get("invalid")) and now < k_until
    if is_invalid:
        status = "invalid"
        cd_left = max(0, int(round(k_until - now)))
    elif not models:
        status = "cooldown"
        cd_left = 60
    elif now < k_until:
        status = "cooldown"
        cd_left = max(1, int(round(k_until - now)))
    else:
        waits = [max(0.0, pair_cd.get((fp, m), 0.0) - now) for m in models]
        min_w = min(waits) if waits else 0.0
        if min_w <= 0.0:
            status = "ready"
            cd_left = 0
        else:
            status = "cooldown"
            cd_left = max(1, int(round(min_w)))
    return {
        "index": entry["index"] + 1,
        "fp": fp,
        "masked": entry["masked"],
        "source": entry["source"],
        "kind": entry.get("kind"),
        "removable": bool(entry["removable"]),
        "status": status,
        "cooldown_left_s": cd_left,
        "ok": int(h.get("ok") or 0),
        "errors": int(h.get("errors") or 0),
        "last_error": h.get("last_error"),
        "last_model": h.get("last_model"),
    }


def get_ai_pool_status() -> dict:
    """Trạng thái trực tiếp của cụm key Gemini xoay vòng & cụm Groq dự phòng (tuyệt đối không lộ key thật)."""
    now = time.time()
    g_entries = config.get_gemini_key_entries()
    q_entries = config.get_groq_key_entries()
    g_keys = [e["key"] for e in g_entries]
    q_keys = [e["key"] for e in q_entries]
    g_models_by_backend = {
        "aistudio": _ordered_gemini_models(now, backend="aistudio"),
        "vertex": _ordered_gemini_models(now, backend="vertex"),
    }
    q_wmodels = _ordered_groq_models(GROQ_WHISPER_MODEL_CHAIN, config.get_groq_whisper_model(), now)
    q_lmodels = _ordered_groq_models(GROQ_LLM_MODEL_CHAIN, config.get_groq_llm_model(), now)
    with _pool_lock:
        g_rows = [
            _key_status_row_locked(
                {**e, "kind": _gemini_backend_for_key(e["key"])},
                g_models_by_backend[_gemini_backend_for_key(e["key"])],
                _gemini_key_cooldown, _gemini_pair_cooldown, _gemini_key_health, now,
            )
            for e in g_entries
        ]
        q_rows = [
            _key_status_row_locked(e, q_wmodels, _groq_key_cooldown, _groq_pair_cooldown, _groq_key_health, now)
            for e in q_entries
        ]
        g_ready = sum(1 for r in g_rows if r["status"] == "ready")
        q_ready = sum(1 for r in q_rows if r["status"] == "ready")
        q_llm_ready = 0
        for e in q_entries:
            fp = e["fp"]
            if now >= _groq_key_cooldown.get(fp, 0.0) and any(
                now >= _groq_pair_cooldown.get((fp, m), 0.0) for m in q_lmodels
            ):
                q_llm_ready += 1
        g_next = _min_provider_wait_locked(
            g_keys, lambda k: g_models_by_backend[_gemini_backend_for_key(k)],
            _gemini_key_cooldown, _gemini_pair_cooldown, _gemini_key_health, now,
        )
        q_next = _min_provider_wait_locked(q_keys, q_wmodels, _groq_key_cooldown, _groq_pair_cooldown, _groq_key_health, now)

        if g_ready > 0:
            active_hint = "gemini"
        elif q_ready > 0:
            active_hint = "groq"
        elif g_keys or q_keys:
            active_hint = "cooldown"
        elif whisper_available():
            active_hint = "whisper"
        else:
            active_hint = "none"

        surf_counts: dict[str, int] = {}
        for r in g_rows:
            knd = str(r.get("kind") or "aistudio")
            surf_counts[knd] = surf_counts.get(knd, 0) + 1
        dead_models = [f"{b}:{m}" for (b, m), exp in _gemini_model_dead.items() if now < exp][:12]
        cooling_models = [f"{b}:{m}({int(round(exp - now))}s)" for (b, m), exp in _gemini_model_cooldown.items() if now < exp][:12]
        groq_dead = [m for m, exp in _groq_model_dead.items() if now < exp][:12]
        sample_g_err = next((_scrub_secret_text(r.get("last_error")) for r in g_rows if r.get("last_error")), None)
        sample_q_err = next((_scrub_secret_text(r.get("last_error")) for r in q_rows if r.get("last_error")), None)

        return {
            "gemini_total_keys": len(g_keys),
            "gemini_ready_keys": g_ready,
            "gemini_in_cooldown": bool(g_keys) and g_ready == 0,
            "gemini_next_ready_in": round(g_next, 1) if (g_next is not None and g_next > 0) else 0.0,
            "gemini_keys": g_rows,
            "gemini_surfaces": surf_counts,
            "gemini_dead_models": dead_models,
            "gemini_cooling_models": cooling_models,
            "gemini_model_errors": dict(list(_gemini_model_last_err.items())[-12:]),
            "groq_dead_models": groq_dead,
            "groq_model_errors": dict(list(_groq_model_last_err.items())[-12:]),
            "groq_total_keys": len(q_keys),
            "groq_ready_keys": q_ready,
            "groq_llm_ready_keys": q_llm_ready,
            "groq_in_cooldown": bool(q_keys) and q_ready == 0,
            "groq_next_ready_in": round(q_next, 1) if (q_next is not None and q_next > 0) else 0.0,
            "groq_keys": q_rows,
            "active_engine_hint": active_hint,
            "last_engine": _ai_stats["last_engine"],
            "last_model": _ai_stats["last_model"],
            "last_key_tag": _ai_stats["last_key_tag"],
            "gemini_ok": _ai_stats["gemini_ok"],
            "groq_ok": _ai_stats["groq_ok"],
            "whisper_ok": _ai_stats["whisper_ok"],
            "empty_rescues": _ai_stats.get("empty_rescues", 0),
            "whisper_loaded": _whisper_model is not None,
            "gemini_rotations": _ai_stats["gemini_rotations"],
            "groq_rotations": _ai_stats["groq_rotations"],
            "groq_fallbacks": _ai_stats["groq_fallbacks"],
            "gemini_recoveries": _ai_stats["gemini_recoveries"],
            "last_failover_reason": _scrub_secret_text(_ai_stats["last_failover_reason"]),
            "last_failover_at": _ai_stats["last_failover_at"],
            "sample_gemini_error": sample_g_err,
            "sample_groq_error": sample_q_err,
        }


async def verify_ai_keys() -> dict:
    """Kiểm tra trực tiếp tình trạng toàn bộ khoá Gemini (AI Studio & Vertex Express AQ.) & Groq (0 token suy luận) và cập nhật pool tức thì."""
    g_entries = config.get_gemini_key_entries()
    q_entries = config.get_groq_key_entries()
    hc = _get_groq_client()

    async def _check_gemini(entry: dict) -> dict:
        global _aq_default_surface
        t0 = time.time()
        fp = entry["fp"]
        is_aq = config.is_vertex_express_key(entry["key"])
        detected_surface = _gemini_backend_for_key(entry["key"]) if is_aq else "aistudio"
        try:
            r = None
            if is_aq and detected_surface == "vertex":
                # Thử Vertex Express Mode (countTokens) trước; nếu dự án chưa bật Agent Platform (403 không phải revoked/invalid)
                # thì tự động kiểm tra luôn Google AI Studio (vì Google AI Studio 2026 cũng cấp khoá đầu AQ.)!
                for probe_model in (
                    "gemini-helium", "gemini-4-neon", "gemini-3.5-flash-lite", "gemini-3.1-flash-lite",
                    "gemini-3.5-flash", "gemini-3-flash-preview", "gemini-3.8-flash", "gemini-2.5-flash-lite",
                ):
                    r = await hc.post(
                        f"https://aiplatform.googleapis.com/v1/publishers/google/models/{probe_model}:countTokens",
                        headers={"x-goog-api-key": entry["key"], "Content-Type": "application/json"},
                        json={"contents": [{"role": "user", "parts": [{"text": "ping"}]}]},
                        timeout=10.0,
                    )
                    if r.status_code != 404:
                        break
                if r is not None and r.status_code in (401, 403):
                    low_b = (r.text or "").lower()
                    if not any(h in low_b for h in ("revoked", "api_key_invalid", "api key not valid", "expired", "leaked", "suspended")):
                        r_alt = await hc.get(
                            "https://generativelanguage.googleapis.com/v1beta/models",
                            headers={"x-goog-api-key": entry["key"]},
                            params={"pageSize": "1"},
                            timeout=10.0,
                        )
                        if r_alt.status_code == 200:
                            r = r_alt
                            detected_surface = "aistudio"
            else:
                r = await hc.get(
                    "https://generativelanguage.googleapis.com/v1beta/models",
                    headers={"x-goog-api-key": entry["key"]} if is_aq else None,
                    params={"pageSize": "1"} if is_aq else {"pageSize": "1", "key": entry["key"]},
                    timeout=10.0,
                )
                if is_aq and r.status_code in (400, 401, 403):
                    low_b = (r.text or "").lower()
                    if not any(h in low_b for h in ("revoked", "expired", "leaked", "suspended")):
                        for probe_model in ("gemini-helium", "gemini-4-neon", "gemini-3.5-flash-lite", "gemini-3-flash-preview", "gemini-3.8-flash", "gemini-2.5-flash-lite"):
                            r_v = await hc.post(
                                f"https://aiplatform.googleapis.com/v1/publishers/google/models/{probe_model}:countTokens",
                                headers={"x-goog-api-key": entry["key"], "Content-Type": "application/json"},
                                json={"contents": [{"role": "user", "parts": [{"text": "ping"}]}]},
                                timeout=10.0,
                            )
                            if r_v.status_code == 200:
                                r = r_v
                                detected_surface = "vertex"
                                break
                            if r_v.status_code != 404:
                                break
            ms = int(round((time.time() - t0) * 1000))
            if r is not None and r.status_code == 200:
                with _pool_lock:
                    if is_aq:
                        _gemini_key_surface[fp] = detected_surface
                        _aq_default_surface = detected_surface
                    _gemini_key_cooldown.pop(fp, None)
                    h = _gemini_key_health.setdefault(fp, {
                        "ok": 0, "errors": 0, "last_error": None, "last_status": None,
                        "last_model": None, "last_used": 0.0, "invalid": False,
                    })
                    h["invalid"] = False
                    h["last_status"] = 200
                    h["last_error"] = None
                return {
                    "provider": "gemini", "kind": detected_surface,
                    "index": entry["index"] + 1, "fp": fp,
                    "masked": entry["masked"], "source": entry["source"],
                    "ok": True, "status": 200, "latency_ms": ms,
                    "detail": "Hợp lệ (Vertex Express)" if detected_surface == "vertex" else "Hợp lệ (AI Studio)",
                }
            status_code = r.status_code if r is not None else 500
            body = ((r.text if r is not None else "") or "")[:180]
            if status_code in (400, 401, 403):
                with _pool_lock:
                    _gemini_key_cooldown[fp] = time.time() + 86400.0
                _record_key_err(_gemini_key_health, fp, status_code, f"HTTP {status_code}: khoá không hợp lệ", invalid=True)
                detail = f"Khoá không hợp lệ / bị từ chối ({status_code})"
            elif status_code == 429:
                cool = _parse_retry_after_sec(body, default_sec=45.0, header_val=r.headers.get("retry-after") if r else None)
                with _pool_lock:
                    _gemini_key_cooldown[fp] = time.time() + cool
                _record_key_err(_gemini_key_health, fp, 429, f"429 hạn mức ({int(cool)}s)")
                detail = f"Đang chạm hạn mức 429 (~{int(cool)}s)"
            else:
                _record_key_err(_gemini_key_health, fp, status_code, f"HTTP {status_code}")
                detail = f"Lỗi HTTP {status_code}"
            return {
                "provider": "gemini", "kind": detected_surface,
                "index": entry["index"] + 1, "fp": fp,
                "masked": entry["masked"], "source": entry["source"],
                "ok": False, "status": status_code, "latency_ms": ms, "detail": detail,
            }
        except Exception as e:
            ms = int(round((time.time() - t0) * 1000))
            _record_key_err(_gemini_key_health, fp, None, f"Lỗi mạng: {e}")
            return {
                "provider": "gemini", "kind": detected_surface,
                "index": entry["index"] + 1, "fp": fp,
                "masked": entry["masked"], "source": entry["source"],
                "ok": False, "status": None, "latency_ms": ms, "detail": f"Lỗi kết nối ({str(e)[:60]})",
            }

    async def _check_groq(entry: dict) -> dict:
        t0 = time.time()
        fp = entry["fp"]
        try:
            r = await hc.get(
                f"{_GROQ_API_BASE}/models",
                headers={"Authorization": f"Bearer {entry['key']}"},
                timeout=10.0,
            )
            ms = int(round((time.time() - t0) * 1000))
            if r.status_code == 200:
                with _pool_lock:
                    _groq_key_cooldown.pop(fp, None)
                    h = _groq_key_health.setdefault(fp, {
                        "ok": 0, "errors": 0, "last_error": None, "last_status": None,
                        "last_model": None, "last_used": 0.0, "invalid": False,
                    })
                    h["invalid"] = False
                    h["last_status"] = 200
                    h["last_error"] = None
                return {
                    "provider": "groq", "index": entry["index"] + 1, "fp": fp,
                    "masked": entry["masked"], "source": entry["source"],
                    "ok": True, "status": 200, "latency_ms": ms, "detail": "Hợp lệ",
                }
            body = (r.text or "")[:180]
            if r.status_code in (401, 403):
                with _pool_lock:
                    _groq_key_cooldown[fp] = time.time() + 86400.0
                _record_key_err(_groq_key_health, fp, r.status_code, f"HTTP {r.status_code}: khoá không hợp lệ", invalid=True)
                detail = f"Khoá không hợp lệ / bị từ chối ({r.status_code})"
            elif r.status_code == 429:
                cool = _parse_retry_after_sec(
                    body, default_sec=35.0,
                    header_val=r.headers.get("retry-after"),
                    reset_hdr=r.headers.get("x-ratelimit-reset-requests"),
                )
                with _pool_lock:
                    _groq_key_cooldown[fp] = time.time() + cool
                _record_key_err(_groq_key_health, fp, 429, f"429 hạn mức ({int(cool)}s)")
                detail = f"Đang chạm hạn mức 429 (~{int(cool)}s)"
            else:
                _record_key_err(_groq_key_health, fp, r.status_code, f"HTTP {r.status_code}")
                detail = f"Lỗi HTTP {r.status_code}"
            return {
                "provider": "groq", "index": entry["index"] + 1, "fp": fp,
                "masked": entry["masked"], "source": entry["source"],
                "ok": False, "status": r.status_code, "latency_ms": ms, "detail": detail,
            }
        except Exception as e:
            ms = int(round((time.time() - t0) * 1000))
            _record_key_err(_groq_key_health, fp, None, f"Lỗi mạng: {e}")
            return {
                "provider": "groq", "index": entry["index"] + 1, "fp": fp,
                "masked": entry["masked"], "source": entry["source"],
                "ok": False, "status": None, "latency_ms": ms, "detail": f"Lỗi kết nối ({str(e)[:60]})",
            }

    g_res, q_res = await asyncio.gather(
        asyncio.gather(*(_check_gemini(e) for e in g_entries)) if g_entries else asyncio.sleep(0, result=[]),
        asyncio.gather(*(_check_groq(e) for e in q_entries)) if q_entries else asyncio.sleep(0, result=[]),
    )
    return {
        "gemini": list(g_res),
        "groq": list(q_res),
        "gemini_ok": sum(1 for x in g_res if x["ok"]),
        "gemini_total": len(g_res),
        "groq_ok": sum(1 for x in q_res if x["ok"]),
        "groq_total": len(q_res),
        "ai_pool": get_ai_pool_status(),
    }


def whisper_available() -> bool:
    """Kiểm tra cài đặt faster-whisper bằng importlib.util.find_spec (0 MB RAM — KHÔNG import ctranslate2/onnxruntime lúc khởi động!)."""
    global _whisper_spec_cached
    if _whisper_spec_cached is None:
        try:
            _whisper_spec_cached = importlib.util.find_spec("faster_whisper") is not None
        except Exception:
            _whisper_spec_cached = False
    return _whisper_spec_cached


def unload_whisper_if_idle(idle_seconds: float = 90.0) -> bool:
    """Giải phóng mô hình Whisper (~240MB RAM) khỏi bộ nhớ khi không còn dùng tới."""
    global _whisper_model
    if _whisper_model is None:
        return False
    if idle_seconds > 0 and (time.time() - _whisper_last_used) < idle_seconds:
        return False
    if not _whisper_lock.acquire(blocking=False):
        return False
    try:
        if _whisper_model is None:
            return False
        _whisper_model = None
        media.trim_memory(collect_gc=True)
        log.info("Đã giải phóng mô hình Whisper nhàn rỗi khỏi RAM")
        return True
    finally:
        _whisper_lock.release()


def _client_for_key(key: str, *, surface: str | None = None) -> genai.Client:
    fp = _key_fp(key)
    surf = surface or _gemini_backend_for_key(key)
    ck = (fp, surf)
    with _pool_lock:
        c = _gemini_clients.get(ck)
        if c is None:
            if len(_gemini_clients) >= 64:
                _gemini_clients.clear()
            c = genai.Client(
                vertexai=(surf == "vertex"),
                api_key=key,
                http_options=types.HttpOptions(retry_options=types.HttpRetryOptions(attempts=1)),
            )
            _gemini_clients[ck] = c
        return c


def client() -> genai.Client:
    key = config.get_gemini_key()
    if not key:
        raise GeminiError("Chưa cấu hình GEMINI_API_KEY.")
    return _client_for_key(key)


def _parse_timestamp_sec(val, duration: float | None = None) -> float:
    """Giải mã an toàn mốc thời gian từ AI (hỗ trợ float, '2.5s', '00:02.5', '01:02:03.4' và tự sửa nếu AI trả mili-giây)."""
    if val is None:
        return 0.0
    if isinstance(val, (int, float)):
        num = float(val)
    else:
        s = str(val).strip()
        if not s:
            return 0.0
        s = re.sub(r"\s*s(?:ec(?:ond)?s?)?$", "", s, flags=re.IGNORECASE).strip()
        if ":" in s:
            parts = s.split(":")
            try:
                num = 0.0
                for p in parts:
                    num = num * 60.0 + float(p.strip().replace(",", "."))
            except ValueError:
                return 0.0
        else:
            try:
                num = float(s.replace(",", "."))
            except ValueError:
                m = re.search(r"-?\d+(?:\.\d+)?", s)
                num = float(m.group(0)) if m else 0.0
    if not math.isfinite(num) or num < 0:
        return 0.0
    if duration is not None and duration > 0.5 and num > max(duration * 5.0, 60.0) and (num / 1000.0) <= duration + 5.0:
        num = num / 1000.0
    return num


def _extract_gemini_text_or_raise(resp, model_name: str) -> str:
    """Lấy text JSON từ phản hồi Gemini; phát hiện rõ phản hồi rỗng / bị bộ lọc an toàn chặn để xoay vòng hoặc dự phòng Groq thay vì trả 0 thoại giả!"""
    pf = getattr(resp, "prompt_feedback", None)
    block_reason = getattr(pf, "block_reason", None) if pf is not None else None
    cands = getattr(resp, "candidates", None) or []
    finish_reason = getattr(cands[0], "finish_reason", None) if cands else None
    try:
        raw_text = (getattr(resp, "text", None) or "").strip()
    except Exception:
        raw_text = ""
    if not raw_text and cands:
        parts = getattr(getattr(cands[0], "content", None), "parts", None) or []
        raw_text = "".join(str(getattr(p, "text", "") or "") for p in parts).strip()
    if not raw_text:
        reason = str(block_reason or finish_reason or "EMPTY_RESPONSE")
        raise GeminiError(f"Gemini ({model_name}) trả phản hồi rỗng / bị lọc ({reason})")
    return raw_text


def _prompt(
    duration: float,
    target: str,
    context: list[dict],
    title: str | None,
    trans_style: str = DEFAULT_TRANS_STYLE,
) -> str:
    tgt = LANG_NAMES.get(target, target)
    ctx = "\n".join(f"- {c['text']} => {c['tr']}" for c in context[-8:]) or "(none)"
    cinema_rules = _build_cinema_rules(target, trans_style, title=title, context=context)
    return f"""You are a precise audio transcriber and theatrical cinema subtitle/dubbing translator.
Audio clip length: {duration:.2f}s{f' (reference title only: "{title}" — NEVER invent dialogue from the title!)' if title else ''} (clip may start/end mid-sentence).
CRITICAL ANTI-HALLUCINATION & ACCURACY RULES:
1. LISTEN ONLY TO ACTUAL SPOKEN HUMAN WORDS IN THE AUDIO. NEVER guess, fabricate, or hallucinate dialogue from background music, horror/action sound effects, footsteps, breathing, ambient noise, silence, context, or the video title! If there are no clearly audible spoken words in the clip, return {{"language": "", "segments": []}}.
2. Detect the ACTUAL spoken language from the voice in the audio (Vietnamese name in "language", e.g. Tiếng Trung, Tiếng Anh, Tiếng Nhật, Tiếng Hàn).
3. Transcribe EVERY clearly spoken dialogue/narration line with "is_singing": false — EVEN WHEN there is background music (BGM/OST) playing underneath the speaker! Set "is_singing": true ONLY when a vocalist is genuinely singing song lyrics with melody (no spoken dialogue). NEVER output punctuation-only lines ("...", "…", ".").
4. Timestamps [start, end] as numbers in seconds within [0, {duration:.2f}], accurate to 0.05s, non-overlapping, chronological. Split pauses >0.35s into 1.0–3.8s clauses.
5. STEP A: Write the EXACT verbatim spoken words in the original language into "text" (pay close attention to phonetics and context — do not mishear common idioms). STEP B: Translate ONLY the exact meaning of "text" faithfully into natural, grammatically valid {tgt} using ONLY real standard words (never invent nonsensical syllables or gibberish; keep 100% faithful to every fact, subject, verb, name, and intent).{cinema_rules}
6. Set speaker gender (male/female/unknown) and tone (normal/calm/excited/angry/sad/whisper/narrator).
7. Return valid JSON: {{"language": "...", "segments": [{{"start": 0.0, "end": 1.5, "gender": "unknown", "tone": "normal", "is_singing": false, "text": "...", "translation": "..."}}]}}.
Recent dialogue context (for pronoun/character consistency ONLY—never copy or invent lines from it):
{ctx}"""


_GEMINI_KEY_ERR_HINTS = (
    "api_key_invalid", "api key not valid", "api_key_expired", "api key expired",
    "api_key_service_blocked", "api_key", "leaked", "suspended",
    "billing", "unregistered", "user location is not supported",
)
# Khi gọi mô hình chỉ dành cho bậc trả phí (vd: gemini-4-neon, gemini-4-carbon) bằng khoá Free Tier:
# TUYỆT ĐỐI không khoá nhầm cả khoá (khoá đó vẫn chạy mượt gemini-helium / gemini-4-hydrogen / 3.5-flash-lite!)
_GEMINI_PAID_TIER_MODEL_HINTS = (
    "free tier", "paid tier", "not available on the free", "only available on the paid",
    "requires billing", "enable billing", "billing account", "billing is not enabled",
    "limit: 0", "limit:0", "free_tier", "upgrade to paid", "not available in the free",
)
_GEMINI_PAID_ONLY_MODELS = ("gemini-4-neon", "gemini-4-carbon")
_GEMINI_MODEL_ERR_HINTS = (
    "not found", "deprecated", "retired", "unknown model", "invalid model",
    "does not exist", "no longer available",
)
_GEMINI_CFG_RETRY_HINTS = (
    "thinking", "temperature", "propertyordering", "response_schema", "schema",
    "invalid_argument", "unsupported", "is not supported", "safety", "harm",
)
_GEMINI_MODEL_403_HINTS = (
    "publisher model", "not enabled for express", "not supported in express",
    "not available in express", "does not have access to",
)
_GEMINI_PERM_REVOKED_HINTS = (
    "leaked", "suspended", "api_key_expired", "api key expired",
    "user location is not supported",
)


async def _gemini_generate_once(
    key: str,
    model_name: str,
    surface: str,
    contents: list,
    req_timeout: float,
    deadline: float,
    per_req_cap: float,
):
    gen_cfg = _gemini_gen_config(model_name, temperature=0.28)
    try:
        return await asyncio.wait_for(
            _client_for_key(key, surface=surface).aio.models.generate_content(
                model=model_name, contents=contents, config=gen_cfg,
            ),
            timeout=req_timeout,
        )
    except errors.ClientError as e400:
        low400 = str(e400).lower()
        if (
            e400.code == 400
            and not any(h in low400 for h in _GEMINI_KEY_ERR_HINTS)
            and not any(h in low400 for h in _GEMINI_MODEL_ERR_HINTS)
            and any(h in low400 for h in _GEMINI_CFG_RETRY_HINTS)
        ):
            # Mô hình từ chối schema/thinking/temperature/safety → thử lại ngay với cấu hình JSON tối giản!
            return await asyncio.wait_for(
                _client_for_key(key, surface=surface).aio.models.generate_content(
                    model=model_name, contents=contents,
                    config=_gemini_gen_config(model_name, minimal=True),
                ),
                timeout=min(per_req_cap, max(6.0, deadline - time.time())),
            )
        raise


async def _gemini_generate_with_surface_retry(
    key_idx: int,
    key: str,
    fp: str,
    model_name: str,
    surface: str,
    contents: list,
    req_timeout: float,
    deadline: float,
    per_req_cap: float,
) -> tuple[object, str, str]:
    """Gọi Gemini với khả năng tự động chuyển đầu nối Vertex Express ↔ AI Studio cho khoá AQ. khi gặp 403/401 lệch surface.
    (Từ cuối 2026 Google AI Studio cũng cấp khoá đầu AQ. chỉ chạy trên generativelanguage.googleapis.com và trả 403 trên aiplatform!)
    """
    global _aq_default_surface
    try:
        resp = await _gemini_generate_once(key, model_name, surface, contents, req_timeout, deadline, per_req_cap)
        if config.is_vertex_express_key(key):
            with _pool_lock:
                _gemini_key_surface[fp] = surface
        return resp, model_name, surface
    except errors.ClientError as e:
        low = str(e).lower()
        is_aq = config.is_vertex_express_key(key)
        is_model_403 = e.code == 403 and any(h in low for h in _GEMINI_MODEL_403_HINTS)
        is_hard_revoked = any(h in low for h in _GEMINI_PERM_REVOKED_HINTS)
        is_paid_tier_err = e.code in (400, 403, 429) and (
            any(h in low for h in _GEMINI_PAID_TIER_MODEL_HINTS)
            or (
                e.code == 403
                and any(pm in (model_name or "").lower() for pm in _GEMINI_PAID_ONLY_MODELS)
                and "billing" in low
            )
        )
        can_flip_surface = (
            is_aq
            and not is_model_403
            and not is_hard_revoked
            and not is_paid_tier_err
            and (
                (surface == "vertex" and e.code in (401, 403))
                or (surface == "aistudio" and e.code in (400, 401, 403))
            )
        )
        if can_flip_surface and (deadline - time.time()) > 3.0:
            alt_surface = "aistudio" if surface == "vertex" else "vertex"
            alt_models = _ordered_gemini_models(time.time(), backend=alt_surface)
            alt_model = model_name if model_name in alt_models else (alt_models[0] if alt_models else model_name)
            alt_timeout = min(per_req_cap, max(4.5, deadline - time.time()))
            try:
                resp2 = await _gemini_generate_once(
                    key, alt_model, alt_surface, contents, alt_timeout, deadline, per_req_cap,
                )
                with _pool_lock:
                    _gemini_key_surface[fp] = alt_surface
                    _aq_default_surface = alt_surface
                log.info(
                    "Khoá Gemini %s (AQ.) tự nhận diện chuẩn %s (chuyển từ %s) · %s → thành công!",
                    _key_tag(key_idx, key), alt_surface, surface, alt_model,
                )
                return resp2, alt_model, alt_surface
            except errors.ClientError as e2:
                low2 = str(e2).lower()
                is_e2_paid_or_model_or_quota = (
                    e2.code in (404, 429)
                    or any(h in low2 for h in _GEMINI_PAID_TIER_MODEL_HINTS)
                    or any(h in low2 for h in _GEMINI_MODEL_403_HINTS)
                    or any(h in low2 for h in _GEMINI_MODEL_ERR_HINTS)
                    or (
                        e2.code == 403
                        and any(pm in (alt_model or "").lower() for pm in _GEMINI_PAID_ONLY_MODELS)
                        and "billing" in low2
                    )
                )
                if is_e2_paid_or_model_or_quota:
                    with _pool_lock:
                        _gemini_key_surface[fp] = alt_surface
                        _aq_default_surface = alt_surface
                    log.info(
                        "Khoá Gemini %s (AQ.) xác nhận thuộc chuẩn %s (mô hình %s báo %s) → lưu đầu nối & chuyển mô hình kế tiếp",
                        _key_tag(key_idx, key), alt_surface, alt_model, e2.code,
                    )
                    raise e2
                if e2.code in (401, 403):
                    try:
                        setattr(e, "_both_surfaces_failed", True)
                    except Exception:
                        pass
                raise e
        raise


def _handle_gemini_client_error(e: errors.ClientError, key_idx: int, key: str, fp: str, model_name: str) -> str:
    """Cập nhật cooldown thông minh theo từng khoá hoặc cặp (key, model) mà KHÔNG làm hỏng model hay khoá khoẻ khác."""
    now = time.time()
    err_txt = str(e)
    tag = _key_tag(key_idx, key)
    backend = _gemini_backend_for_key(key)
    low = err_txt.lower()
    short_err = _scrub_secret_text(err_txt) or f"HTTP {e.code}"

    # Ưu tiên kiểm tra lỗi giới hạn bậc Free/Paid trên mô hình trả phí (vd: gemini-4-neon trên khoá Free Tier)
    # để chuyển mượt sang gemini-helium mà KHÔNG khoá nhầm khoá đang khoẻ!
    is_paid_only_model = any(pm in (model_name or "").lower() for pm in _GEMINI_PAID_ONLY_MODELS)
    is_paid_tier_reject = e.code in (400, 403, 429) and (
        any(h in low for h in _GEMINI_PAID_TIER_MODEL_HINTS)
        or (is_paid_only_model and e.code == 403 and "billing" in low)
    )
    if is_paid_tier_reject:
        with _pool_lock:
            _gemini_pair_cooldown[(fp, model_name)] = now + 3600.0
            _ai_stats["gemini_rotations"] += 1
        _record_key_err(_gemini_key_health, fp, e.code, f"{model_name} cần bậc trả phí → chuyển mô hình kế tiếp")
        log.info(
            "Khoá Gemini %s [%s] là bậc miễn phí nên không mở %s (%s) → chuyển mượt sang mô hình kế tiếp",
            tag, backend, model_name, e.code,
        )
        return "tier_skip"

    is_explicit_key_err = any(h in low for h in _GEMINI_KEY_ERR_HINTS)
    is_model_access_403 = (
        e.code == 403
        and not is_explicit_key_err
        and any(h in low for h in _GEMINI_MODEL_403_HINTS)
    )
    if is_model_access_403 or e.code == 404 or (e.code == 400 and not is_explicit_key_err and any(h in low for h in _GEMINI_MODEL_ERR_HINTS)):
        with _pool_lock:
            _gemini_model_dead[(backend, model_name)] = now + 86400.0
            _ai_stats["gemini_rotations"] += 1
        _record_key_err(_gemini_key_health, fp, e.code, f"Model {model_name} [{backend}] {e.code}")
        log.warning("Mô hình %s không khả dụng trên %s (%s) → chuyển mô hình kế tiếp", model_name, backend, e.code)
        return "model_dead"

    if e.code == 401 or (e.code == 403 and is_explicit_key_err) or (e.code == 400 and is_explicit_key_err):
        is_perm = e.code == 401 or any(h in low for h in ("invalid", "expired", "leaked", "suspended", "billing", "location", "unregistered"))
        cool = 86400.0 if is_perm else 300.0
        with _pool_lock:
            _gemini_key_cooldown[fp] = now + cool
            _ai_stats["gemini_rotations"] += 1
        _record_key_err(_gemini_key_health, fp, e.code, f"HTTP {e.code} [{backend}]: {short_err[:95]}", invalid=is_perm)
        log.warning("Khoá Gemini %s [%s] không hợp lệ / bị từ chối (%s) → cô lập khoá này & xoay sang khoá kế tiếp", tag, backend, e.code)
        return "key_err"

    if e.code == 403:
        # Nếu đã thử cả Vertex lẫn AI Studio đều 403, hoặc lỗi API chưa bật / project bị chặn → nghỉ ở cấp khoá (300s) để không lặp vô ích qua 9 model!
        key_level_403 = bool(getattr(e, "_both_surfaces_failed", False)) or any(
            h in low for h in ("has not been used in project", "it is disabled", "are blocked", "service_disabled")
        )
        with _pool_lock:
            if key_level_403:
                _gemini_key_cooldown[fp] = now + 300.0
            else:
                _gemini_pair_cooldown[(fp, model_name)] = now + 300.0
            _ai_stats["gemini_rotations"] += 1
        _record_key_err(_gemini_key_health, fp, 403, f"HTTP 403 [{backend}·{model_name}]: {short_err[:85]}")
        log.warning(
            "Gemini %s · %s [%s] trả 403 (%s) → tạm nghỉ 300s & thử khoá/động cơ kế tiếp",
            tag, model_name, backend, "key" if key_level_403 else "pair",
        )
        return "key_err" if key_level_403 else "pair_err"

    if e.code == 429:
        is_daily = _is_daily_quota_error(err_txt)
        cool = 600.0 if is_daily else min(60.0, _parse_retry_after_sec(err_txt, default_sec=25.0))
        with _pool_lock:
            _gemini_pair_cooldown[(fp, model_name)] = now + cool
            _ai_stats["gemini_rotations"] += 1
        _record_key_err(_gemini_key_health, fp, 429, f"429 {'RPD ngày' if is_daily else f'RPM ({int(cool)}s)'}")
        log.warning("Gemini %s · %s chạm giới hạn 429 (nghỉ %.0fs) → tự xoay vòng key/model kế tiếp", tag, model_name, cool)
        return "rate_limit"

    with _pool_lock:
        _gemini_pair_cooldown[(fp, model_name)] = now + 30.0
        _ai_stats["gemini_rotations"] += 1
    _record_key_err(_gemini_key_health, fp, e.code, f"HTTP {e.code} [{backend}]: {short_err[:85]}")
    log.warning("Gemini %s · %s lỗi %s → thử key/model kế tiếp", tag, model_name, e.code)
    return "pair_err"


async def _gemini_transcribe_translate(
    audio_mp3: bytes,
    duration: float,
    target: str,
    context: list[dict],
    title: str | None,
    *,
    pcm_stereo: np.ndarray | None = None,
    trans_style: str = DEFAULT_TRANS_STYLE,
) -> dict:
    keys = config.get_gemini_keys()
    if not keys:
        raise GeminiError("Chưa cấu hình GEMINI_API_KEY.")
    candidates = _iter_gemini_candidates(advance_rr=True)
    if not candidates:
        raise GeminiError("Tất cả khoá & mô hình Gemini hiện đang nghỉ hạn mức tạm thời.")

    if not audio_mp3 and pcm_stereo is not None and len(pcm_stereo) > 0:
        audio_mp3 = await media.encode_for_ai(pcm_stereo)
    if not audio_mp3:
        return {"language": None, "segments": [], "engine": "gemini"}

    style = normalize_trans_style(trans_style)
    contents = [types.Part.from_bytes(data=audio_mp3, mime_type="audio/mpeg"),
                _prompt(duration, target, context, title, trans_style=style)]
    has_groq = config.has_groq_key() and not groq_in_cooldown()
    # Xoay vòng luân phiên (round-robin) + failover nhanh kèm ghi nhớ cooldown cấp mô hình (_gemini_model_cooldown):
    # - 5.0s đủ cho Gemini (thinking_level=LOW) phản hồi sắc nét khi Google khoẻ
    # - Khi Google AI Studio quá tải 503 / trả phí 429 → bỏ qua toàn cục và chuyển sang Groq Cloud trong <=12s (các đoạn sau 0ms!)
    fast_timeout = max(3.5, min(14.0, float(os.getenv("GEMINI_KEY_TIMEOUT_S", "5.0") or "5.0")))
    max_attempts = min(len(candidates), max(8, len(keys)) if has_groq else max(12, len(keys) * 2))
    deadline = time.time() + (12.0 if has_groq else 40.0)
    per_req_cap = fast_timeout if has_groq else max(fast_timeout, 9.5)
    t_init = time.time()
    skip_cooled = has_groq or any(
        t_init >= _gemini_model_cooldown.get((_gemini_backend_for_key(k), m), 0.0)
        for _, k, _, m in candidates
    )

    last = None
    tried = 0
    tier_skipped_models: dict[str, int] = {}
    model_transient_fails: dict[str, int] = {}
    for key_idx, key, fp, model_name in candidates:
        now = time.time()
        if tried >= max_attempts or (tried > 0 and now >= deadline):
            break
        if tier_skipped_models.get(model_name, 0) >= 2:
            continue
        if model_transient_fails.get(model_name, 0) >= 2:
            continue
        backend = _gemini_backend_for_key(key)
        # Bỏ qua ngay nếu một luồng song song khác vừa đưa khoá/mô hình này vào cooldown
        if (
            now < _gemini_key_cooldown.get(fp, 0.0)
            or now < _gemini_model_dead.get((backend, model_name), 0.0)
            or (skip_cooled and now < _gemini_model_cooldown.get((backend, model_name), 0.0))
            or now < _gemini_pair_cooldown.get((fp, model_name), 0.0)
        ):
            continue
        tried += 1
        # 2 lượt đầu dùng fast_timeout (mặc định 5.0s); từ lượt 3 nới nhẹ lên 6.5s (khi có Groq) hoặc 14s
        attempt_cap = fast_timeout if tried <= 2 else min(6.5 if has_groq else 14.0, max(fast_timeout + 1.5, per_req_cap))
        req_timeout = min(attempt_cap, max(3.5, deadline - now))
        try:
            resp, used_model, used_surface = await _gemini_generate_with_surface_retry(
                key_idx, key, fp, model_name, backend, contents, req_timeout, deadline, attempt_cap,
            )
            raw_text = _extract_gemini_text_or_raise(resp, used_model)
            data = _extract_json_object(raw_text)
            if not data:
                parsed_any = json.loads(raw_text)
                data = parsed_any[0] if isinstance(parsed_any, list) and parsed_any and isinstance(parsed_any[0], dict) else (parsed_any if isinstance(parsed_any, dict) else {})
            if not isinstance(data, dict) or "segments" not in data:
                raise json.JSONDecodeError("Gemini JSON thiếu trường segments", raw_text, 0)

            raw_segs = data.get("segments") or []
            if not isinstance(raw_segs, list):
                raw_segs = []

            cleaned: list[dict] = []
            missing_tr_indices: list[int] = []
            dropped_singing = 0
            for s in raw_segs:
                if not isinstance(s, dict):
                    continue
                raw_txt = str(s.get("text") or "")
                raw_tr = str(s.get("translation") or "")
                if _is_singing_or_non_speech(raw_txt, raw_tr, bool(s.get("is_singing"))):
                    if bool(s.get("is_singing")) or _has_speakable_text(raw_txt):
                        dropped_singing += 1
                    continue
                txt = _strip_music_symbols(raw_txt)
                tr = _strip_music_symbols(raw_tr)
                if target == "vi" and tr:
                    tr = _clean_cinema_vi(tr, trans_style=style)
                if not _has_speakable_text(txt):
                    txt = ""
                if not _has_speakable_text(tr):
                    tr = ""
                if not tr and not txt:
                    continue
                if _is_pure_non_speech_label(txt, tr):
                    continue
                st_val = _parse_timestamp_sec(s.get("start", 0.0), duration)
                en_val = _parse_timestamp_sec(s.get("end", st_val + 1.5), duration)
                if en_val <= st_val:
                    en_val = min(duration, st_val + 1.2)
                row = dict(s)
                row["start"] = round(min(max(0.0, st_val), max(0.0, duration - 0.32)), 3)
                row["end"] = round(min(max(row["start"] + 0.28, en_val), duration), 3)
                row["text"] = txt
                row["translation"] = tr
                if not tr and txt:
                    missing_tr_indices.append(len(cleaned))
                cleaned.append(row)

            # Nếu Gemini chép được lời gốc nhưng bỏ trống trường "translation" → tự dịch bù ngay thay vì vứt bỏ câu thoại!
            if missing_tr_indices:
                try:
                    sample_m = " ".join(cleaned[k]["text"] for k in missing_tr_indices)
                    is_hist_m = style == "historical" or (style == "cinema" and _detect_cinematic_genre(title, context, sample_m) == "historical")
                    mt_trs = await _free_translate_lines(
                        [cleaned[k]["text"] for k in missing_tr_indices],
                        target,
                        is_historical=is_hist_m,
                        trans_style=style,
                    )
                    for k, mtr in zip(missing_tr_indices, mt_trs):
                        cleaned[k]["translation"] = (mtr or cleaned[k]["text"]).strip()
                except Exception:
                    for k in missing_tr_indices:
                        cleaned[k]["translation"] = cleaned[k]["text"]
            cleaned = [x for x in cleaned if _has_speakable_text(x.get("translation"))]

            data["segments"] = cleaned
            data["_dropped_singing"] = dropped_singing
            data["engine"] = "gemini"
            data["engine_detail"] = f"Gemini key #{key_idx + 1} · {used_model}"
            _record_key_ok(_gemini_key_health, fp, used_model)
            with _pool_lock:
                _gemini_model_last_err[used_model] = "OK"
                _gemini_model_cooldown.pop((used_surface, used_model), None)
                if _ai_stats["last_engine"] == "groq":
                    _ai_stats["gemini_recoveries"] += 1
                _ai_stats["last_engine"] = "gemini"
                _ai_stats["last_model"] = used_model
                _ai_stats["last_key_tag"] = _key_tag(key_idx, key)
                _ai_stats["gemini_ok"] += 1
            if _whisper_model is not None:
                unload_whisper_if_idle(0.0)
            return data
        except errors.ClientError as e:
            last = e
            reason = _handle_gemini_client_error(e, key_idx, key, fp, model_name)
            with _pool_lock:
                _gemini_model_last_err[model_name] = f"HTTP {e.code} ({reason})"
            if reason == "tier_skip":
                tier_skipped_models[model_name] = tier_skipped_models.get(model_name, 0) + 1
                if tier_skipped_models[model_name] >= 2:
                    with _pool_lock:
                        _gemini_model_cooldown[(backend, model_name)] = max(
                            _gemini_model_cooldown.get((backend, model_name), 0.0),
                            time.time() + 600.0,
                        )
            continue
        except (errors.ServerError, asyncio.TimeoutError, json.JSONDecodeError, GeminiError, Exception) as e:
            last = e
            model_cool_s = 0.0
            if isinstance(e, errors.ServerError):
                # 503 quá tải xảy ra trên toàn endpoint của model đó → bỏ qua toàn cục 120s để các đoạn sau không mất thời gian thử lại!
                model_transient_fails[model_name] = 2
                model_cool_s = 120.0
            elif isinstance(e, asyncio.TimeoutError):
                model_transient_fails[model_name] = model_transient_fails.get(model_name, 0) + 1
                if model_transient_fails[model_name] >= 2:
                    model_cool_s = 90.0
            # Chỉ tạm nghỉ ngắn ở cấp cặp (key, model) để key tự hồi phục nhanh (giữ đủ 10/10 ready) và xoay ngay sang key/model kế tiếp!
            cool_s = 12.0 if isinstance(e, asyncio.TimeoutError) else (15.0 if isinstance(e, (GeminiError, errors.ServerError)) else 20.0)
            with _pool_lock:
                _gemini_model_last_err[model_name] = f"{type(e).__name__} ({getattr(e, 'code', '') or f'>{req_timeout:.1f}s'})"
                _gemini_pair_cooldown[(fp, model_name)] = time.time() + cool_s
                if model_cool_s > 0.0:
                    _gemini_model_cooldown[(backend, model_name)] = max(
                        _gemini_model_cooldown.get((backend, model_name), 0.0),
                        time.time() + model_cool_s,
                    )
                _ai_stats["gemini_rotations"] += 1
            _record_key_err(_gemini_key_health, fp, getattr(e, "code", None), f"Tạm bận: {type(e).__name__}")
            log.warning("Gemini %s · %s quá %.1fs / tạm bận (%s) → chuyển ngay sang key/model kế tiếp", _key_tag(key_idx, key), model_name, req_timeout, type(e).__name__)
            continue
    last_desc = (f"{type(last).__name__}: {str(last).strip()}" if str(last).strip() else type(last).__name__) if last is not None else "hết thời gian chờ"
    raise GeminiError(f"Gemini hết hạn mức hoặc tạm bận trên tất cả khoá ({len(keys)} key): {last_desc}")


_NON_SPEECH_EXACT = {
    "nhạc không lời", "nhạc nền", "nhạc dạo", "instrumental", "music", "background music",
    "không có lời", "no speech", "silence", "im lặng", "tiếng nhạc", "âm nhạc",
    "singing", "song", "lyrics", "chorus", "bgm", "ost", "background singing", "music playing",
    "hát", "nhạc hát", "ca hát", "đang hát", "lời bài hát", "nhạc phim", "nhạc hát nền",
}

_MUSIC_NOTE_CHARS = ("♪", "♫", "🎵", "🎶", "🎤")
_SINGING_TAG_MARKERS = (
    "[singing]", "(singing)", "[music]", "(music)", "[song]", "(song)", "[lyrics]", "(lyrics)",
    "[chorus]", "(chorus)", "[hát]", "(hát)", "[đang hát]", "(đang hát)", "[nhạc]", "(nhạc)",
    "[nhạc hát]", "(nhạc hát)", "[nhạc nền]", "(nhạc nền)", "[ca hát]", "(ca hát)",
)


def _strip_music_symbols(text: str) -> str:
    t = re.sub(r"[♪♫🎵🎶🎤🎧]+", " ", str(text or ""))
    t = re.sub(r"\s+", " ", t).strip()
    return t


def _has_speakable_text(text: str | None) -> bool:
    """Kiểm tra câu thoại có ít nhất 1 ký tự chữ/số thật sự (loại triệt để câu chỉ có '...', '.', '…', '-', '?!')."""
    s = _strip_music_symbols(str(text or ""))
    if not s:
        return False
    s = re.sub(r"[\[\(\{<][^\]\)\}>]{0,32}[\]\)\}>]", " ", s)
    return bool(re.search(r"[^\W_]", s, re.UNICODE))


_CINEMA_VI_LIGHT_RULES: tuple[tuple[str, str], ...] = (
    (r"\bthậm chí còn không thể\b", "còn chẳng"),
    (r"\bthậm chí không thể\b", "còn chẳng"),
    (r"\bthậm chí còn không\b", "còn chẳng"),
    (r"\bmột cách nhanh chóng\b", "thật nhanh"),
    (r"\bmột cách cẩn thận\b", "cẩn thận"),
    (r"\bmột cách dễ dàng\b", "dễ dàng"),
    (r"\bmột cách tự nhiên\b", "tự nhiên"),
    (r"\bmột cách nhẹ nhàng\b", "nhẹ nhàng"),
    (r"\bmột cách im lặng\b", "lặng lẽ"),
    (r"\bmột cách lặng lẽ\b", "lặng lẽ"),
    (r"\bmột cách nghiêm túc\b", "nghiêm túc"),
    (r"\b(nghĩ|nói|biết|thấy|tưởng|nghe|sợ|tin)\s+rằng(?=\s+\S)", r"\1"),
)


def _clean_cinema_vi(text: str, *, trans_style: str = DEFAULT_TRANS_STYLE) -> str:
    """Chuẩn hoá nhẹ câu thoại Tiếng Việt từ AI sang nhịp phụ đề & lồng tiếng phim ảnh tự nhiên."""
    s = str(text or "").strip()
    if not s:
        return ""
    # Gỡ dấu ngoặc kép thừa bọc nguyên cả câu thoại đơn
    if len(s) >= 2 and ((s[0] == '"' and s[-1] == '"' and s.count('"') == 2) or (s[0] == "“" and s[-1] == "”" and s.count("“") == 1)):
        s = s[1:-1].strip()
    # Chuẩn hoá dấu ba chấm & dấu câu điện ảnh để giọng đọc TTS ngắt hơi mượt
    s = re.sub(r"\.{3,}", "…", s)
    s = re.sub(r"(?:…\s*){2,}", "…", s)
    s = re.sub(r"(?:…\s*\.+|\.+\s*…)", "…", s)
    s = re.sub(r"\s+([,.;:!?…])", r"\1", s)
    s = re.sub(r"!{2,}", "!", s)
    s = re.sub(r"\?{2,}", "?", s)
    s = re.sub(r"([,;:])(?=[^\s\d])", r"\1 ", s)
    # Khử nhẹ vài cụm dịch máy cứng nếu mô hình nhỏ lỡ dùng
    if normalize_trans_style(trans_style) != "review":
        for pat, rep in _CINEMA_VI_LIGHT_RULES:
            s = re.sub(pat, rep, s, flags=re.IGNORECASE)
    s = re.sub(r"\s+", " ", s).strip()
    if not _has_speakable_text(s):
        return ""
    return s


def _is_pure_non_speech_label(txt: str, tr: str) -> bool:
    if not _has_speakable_text(txt) and not _has_speakable_text(tr):
        return True
    for raw in (tr, txt):
        cleaned = re.sub(r"^[\[\(\{<«\"'*\-\s]+|[\]\)\}>»\"'*\-\s.!?,;:…]+$", "", (raw or "").strip()).lower()
        if cleaned and cleaned in _NON_SPEECH_EXACT:
            return True
    return False


def _is_singing_or_non_speech(raw_txt: str, raw_tr: str = "", is_singing: bool = False) -> bool:
    """Lọc bỏ đoạn hát / lời bài hát thật sự để giữ nguyên âm nhạc gốc,
    nhưng KHÔNG xoá nhầm câu thoại thường chỉ vì có 1 ký tự nốt nhạc lạc bên cạnh lời thoại trên nền BGM.
    """
    if is_singing:
        return True
    for raw in (raw_txt, raw_tr):
        s = str(raw or "").strip()
        if not s:
            continue
        note_count = sum(s.count(ch) for ch in _MUSIC_NOTE_CHARS)
        if note_count > 0:
            stripped = _strip_music_symbols(s)
            if not stripped:
                return True
            wrapped = (s[0] in _MUSIC_NOTE_CHARS and s[-1] in _MUSIC_NOTE_CHARS)
            if wrapped or note_count >= 2:
                return True
        low = s.lower()
        if any(tag in low for tag in _SINGING_TAG_MARKERS):
            return True
    return _is_pure_non_speech_label(raw_txt, raw_tr)


async def transcribe_translate_youtube_chunk(
    youtube_url: str,
    start_s: float,
    end_s: float,
    target: str,
    context: list[dict],
    title: str | None,
    *,
    trans_style: str = DEFAULT_TRANS_STYLE,
) -> dict:
    """Dịch trực tiếp một đoạn video YouTube [start_s, end_s] bằng Google Gemini Native YouTube API
    (tự động xoay vòng nhiều khoá Gemini, tự chờ ngắn khi cooldown sắp hết).
    """
    dur = max(1.0, float(end_s) - float(start_s))
    keys = config.get_gemini_keys()
    if not keys:
        raise GeminiError("Chưa cấu hình GEMINI_API_KEY.")
    candidates = _iter_gemini_candidates(advance_rr=True)
    if not candidates:
        wait_s, _ = earliest_recovery_wait(include_gemini=True, include_groq=False)
        if wait_s is not None and 0.0 < wait_s <= 18.0:
            log.info("Toàn bộ khoá Gemini YouTube đang nghỉ ngắn (%.1fs) → chờ tự hồi phục để không rớt đoạn", wait_s)
            await asyncio.sleep(wait_s + 0.25)
            candidates = _iter_gemini_candidates(advance_rr=True)
    if not candidates:
        raise GeminiError("Tất cả khoá & mô hình Gemini hiện đang nghỉ hạn mức tạm thời.")

    style = normalize_trans_style(trans_style)
    tgt = LANG_NAMES.get(target, target)
    ctx = "\n".join(f"- {c['text']} => {c['tr']}" for c in context[-8:]) or "(none)"
    cinema_rules = _build_cinema_rules(target, style, title=title, context=context)
    prompt = f"""You are a precise audio transcriber and theatrical cinema subtitle/dubbing translator for this {dur:.1f}s YouTube clip ({start_s:.1f}s–{end_s:.1f}s{f', reference title only: "{title}" — NEVER invent dialogue from the title!' if title else ''}).
CRITICAL ANTI-HALLUCINATION & ACCURACY RULES:
1. LISTEN ONLY TO ACTUAL SPOKEN HUMAN WORDS IN THE AUDIO. NEVER guess, fabricate, or hallucinate dialogue from background music, sound effects, ambient noise, silence, context, or the video title! If there are no clearly audible spoken words, return {{"language": "", "segments": []}}.
2. Detect the ACTUAL spoken language from the voice in the audio (Vietnamese name in "language", e.g. Tiếng Trung, Tiếng Anh, Tiếng Nhật, Tiếng Hàn).
3. Transcribe every clearly spoken dialogue/narration ("is_singing": false). Mark "is_singing": true ONLY for genuine melodic singing/song lyrics/chorus. NEVER output punctuation-only lines ("...", "…", ".").
4. Timestamps [start, end] as numbers in seconds RELATIVE to clip start (0.0 to {dur:.1f}), accurate to 0.05s, non-overlapping, chronological. Split pauses >0.35s into 1.0–4.0s clauses.
5. STEP A: Write the EXACT verbatim spoken words in the original language into "text". STEP B: Translate ONLY the exact meaning of "text" faithfully and naturally into {tgt} in "translation" (100% faithful to every fact, subject, verb, name, and intent—never invent unrelated meaning).{cinema_rules}
6. Set speaker gender (male/female/unknown) and tone (normal/calm/excited/angry/sad/whisper/narrator).
7. Return valid JSON: {{"language": "...", "segments": [{{"start": 0.0, "end": 1.5, "gender": "unknown", "tone": "normal", "is_singing": false, "text": "...", "translation": "..."}}]}}.
Recent dialogue context (for pronoun/character consistency ONLY—never copy or invent lines from it):
{ctx}"""

    part = types.Part(
        file_data=types.FileData(file_uri=youtube_url, mime_type="video/mp4"),
        video_metadata=types.VideoMetadata(
            start_offset=f"{int(round(start_s))}s",
            end_offset=f"{int(round(end_s))}s",
            fps=0.1,
        ),
    )
    contents = [part, prompt]
    max_attempts = min(len(candidates), max(8, len(keys) * 3))
    deadline = time.time() + 58.0
    last = None
    tried = 0
    tier_skipped_models: dict[str, int] = {}
    for key_idx, key, fp, model_name in candidates:
        now = time.time()
        if tried >= max_attempts or (tried > 0 and now >= deadline):
            break
        if tier_skipped_models.get(model_name, 0) >= 2:
            continue
        backend = _gemini_backend_for_key(key)
        if (
            now < _gemini_key_cooldown.get(fp, 0.0)
            or now < _gemini_model_dead.get((backend, model_name), 0.0)
            or now < _gemini_model_cooldown.get((backend, model_name), 0.0)
            or now < _gemini_pair_cooldown.get((fp, model_name), 0.0)
        ):
            continue
        tried += 1
        req_timeout = min(40.0, max(10.0, deadline - now))

        try:
            resp, used_model, used_surface = await _gemini_generate_with_surface_retry(
                key_idx, key, fp, model_name, backend, contents, req_timeout, deadline, 40.0,
            )
            raw_text = _extract_gemini_text_or_raise(resp, used_model)
            data = _extract_json_object(raw_text)
            if not data:
                parsed_any = json.loads(raw_text)
                data = parsed_any[0] if isinstance(parsed_any, list) and parsed_any and isinstance(parsed_any[0], dict) else (parsed_any if isinstance(parsed_any, dict) else {})
            if not isinstance(data, dict) or "segments" not in data:
                raise json.JSONDecodeError("Gemini YouTube JSON thiếu trường segments", raw_text, 0)
            raw_segs = data.get("segments") or []
            if not isinstance(raw_segs, list):
                raw_segs = []

            # Chuẩn hoá mốc thời gian: xử lý mượt cả khi Gemini trả mốc tương đối (0..dur) lẫn mốc tuyệt đối (start_s..end_s)
            parsed_spans = [
                (
                    _parse_timestamp_sec(s.get("start", 0.0)),
                    _parse_timestamp_sec(s.get("end", 0.0)),
                )
                for s in raw_segs
                if isinstance(s, dict)
            ]
            abs_votes = sum(1 for st_v, _ in parsed_spans if st_v >= start_s - 0.8)
            use_abs = start_s >= 5.0 and len(parsed_spans) > 0 and abs_votes >= max(1, len(parsed_spans) // 2) and any(
                en_v > dur + 1.5 for _, en_v in parsed_spans
            )

            cleaned = []
            missing_tr_indices: list[int] = []
            for s in raw_segs:
                if not isinstance(s, dict):
                    continue
                raw_txt = str(s.get("text") or "")
                raw_tr = str(s.get("translation") or "")
                if _is_singing_or_non_speech(raw_txt, raw_tr, bool(s.get("is_singing"))):
                    continue
                txt = _strip_music_symbols(raw_txt)
                tr = _strip_music_symbols(raw_tr)
                if target == "vi" and tr:
                    tr = _clean_cinema_vi(tr, trans_style=style)
                if tr and (tr.lower() == target.lower() or tr.lower() == LANG_NAMES.get(target, "").lower()):
                    tr = ""
                if not _has_speakable_text(txt):
                    txt = ""
                if not _has_speakable_text(tr):
                    tr = ""
                if not tr and not txt:
                    continue
                if _is_pure_non_speech_label(txt, tr):
                    continue
                st_raw = _parse_timestamp_sec(s.get("start", 0.0), None if use_abs else dur)
                en_raw = _parse_timestamp_sec(s.get("end", st_raw + 2.0), None if use_abs else dur)
                st = st_raw - (start_s if use_abs else 0.0)
                en = en_raw - (start_s if use_abs else 0.0)
                if en <= 0.05 or st >= dur - 0.05:
                    continue
                st = max(0.0, min(dur - 0.3, st))
                en = max(st + 0.35, min(dur, en))
                if not tr and txt:
                    missing_tr_indices.append(len(cleaned))
                cleaned.append({
                    "start": round(st, 2),
                    "end": round(en, 2),
                    "text": txt,
                    "translation": tr,
                    "gender": s.get("gender") if s.get("gender") in ("male", "female") else "unknown",
                    "tone": s.get("tone") or "normal",
                })

            if missing_tr_indices:
                try:
                    sample_m = " ".join(cleaned[k]["text"] for k in missing_tr_indices)
                    is_hist_m = style == "historical" or (style == "cinema" and _detect_cinematic_genre(title, context, sample_m) == "historical")
                    mt_trs = await _free_translate_lines(
                        [cleaned[k]["text"] for k in missing_tr_indices],
                        target,
                        is_historical=is_hist_m,
                        trans_style=style,
                    )
                    for k, mtr in zip(missing_tr_indices, mt_trs):
                        cleaned[k]["translation"] = (mtr or cleaned[k]["text"]).strip()
                except Exception:
                    for k in missing_tr_indices:
                        cleaned[k]["translation"] = cleaned[k]["text"]
            cleaned = [x for x in cleaned if _has_speakable_text(x.get("translation"))]

            lang_val = data.get("language") or ""
            lang_label = VI_LANG_LABELS.get(lang_val.lower(), lang_val) if lang_val else ""
            _record_key_ok(_gemini_key_health, fp, used_model)
            with _pool_lock:
                _gemini_model_last_err[used_model] = "OK"
                _gemini_model_cooldown.pop((used_surface, used_model), None)
                _ai_stats["last_engine"] = "gemini"
                _ai_stats["last_model"] = used_model
                _ai_stats["last_key_tag"] = _key_tag(key_idx, key)
                _ai_stats["gemini_ok"] += 1
            return {
                "language": lang_label,
                "segments": cleaned,
                "engine": "gemini",
                "engine_detail": f"Gemini key #{key_idx + 1} · {used_model}",
            }
        except errors.ClientError as e:
            last = e
            reason = _handle_gemini_client_error(e, key_idx, key, fp, model_name)
            with _pool_lock:
                _gemini_model_last_err[model_name] = f"HTTP {e.code} ({reason})"
            if reason == "tier_skip":
                tier_skipped_models[model_name] = tier_skipped_models.get(model_name, 0) + 1
                if tier_skipped_models[model_name] >= 2:
                    with _pool_lock:
                        _gemini_model_cooldown[(backend, model_name)] = max(
                            _gemini_model_cooldown.get((backend, model_name), 0.0),
                            time.time() + 600.0,
                        )
            continue
        except (errors.ServerError, asyncio.TimeoutError, json.JSONDecodeError, GeminiError, Exception) as e:
            last = e
            cool_s = 15.0 if isinstance(e, GeminiError) else (35.0 if isinstance(e, asyncio.TimeoutError) else 60.0)
            with _pool_lock:
                _gemini_model_last_err[model_name] = f"{type(e).__name__} ({getattr(e, 'code', '') or f'>{req_timeout:.1f}s'})"
                _gemini_pair_cooldown[(fp, model_name)] = time.time() + cool_s
                if isinstance(e, errors.ServerError):
                    _gemini_model_cooldown[(backend, model_name)] = max(
                        _gemini_model_cooldown.get((backend, model_name), 0.0),
                        time.time() + 120.0,
                    )
                _ai_stats["gemini_rotations"] += 1
            _record_key_err(_gemini_key_health, fp, getattr(e, "code", None), f"Tạm bận: {type(e).__name__}")
            log.warning("Gemini YouTube %s · %s tạm bận (%s) → xoay key/model kế tiếp", _key_tag(key_idx, key), model_name, e)
            continue
    raise GeminiError(f"Gemini không xử lý được video YouTube này trên tất cả khoá ({len(keys)} key): {last}")


def _get_whisper():
    global _whisper_model, _whisper_last_used
    _whisper_last_used = time.time()
    if _whisper_model is None:
        from faster_whisper import WhisperModel
        threads = 1 if config._IS_RENDER else max(1, min(4, os.cpu_count() or 2))
        model_name = "tiny" if config._IS_RENDER else config.WHISPER_MODEL
        _whisper_model = WhisperModel(model_name, device="cpu", compute_type="int8", cpu_threads=threads)
        log.info("Đã nạp mô hình Whisper dự phòng (%s, int8, %d luồng)", model_name, threads)
    return _whisper_model


def _numpy_speech_spans(mono_16k: np.ndarray) -> list[tuple[float, float]]:
    """Phát hiện đoạn có giọng nói bằng năng lượng khung thuần NumPy (0 MB RAM — tránh nạp onnxruntime Silero VAD trên Render Free)."""
    sr = 16000
    hop = 480  # 30ms
    n_frames = len(mono_16k) // hop
    if n_frames <= 0:
        return []
    frames = mono_16k[: n_frames * hop].reshape(n_frames, hop)
    rms = np.sqrt(np.mean(frames * frames, axis=1))
    pk = float(rms.max())
    if pk < 0.008:
        return []
    noise = float(np.percentile(rms, 20))
    thresh = max(0.010, noise * 2.0, pk * 0.14)
    active = rms >= thresh
    dur = len(mono_16k) / float(sr)
    spans: list[list[float]] = []
    in_seg = False
    st = 0.0
    for idx, val in enumerate(active):
        if val and not in_seg:
            in_seg = True
            st = idx * 0.03
        elif not val and in_seg:
            in_seg = False
            en = idx * 0.03
            if spans and st - spans[-1][1] <= 0.36:
                spans[-1][1] = en
            else:
                spans.append([st, en])
    if in_seg:
        en = dur
        if spans and st - spans[-1][1] <= 0.36:
            spans[-1][1] = en
        else:
            spans.append([st, en])
    return [(max(0.0, a - 0.12), min(dur, b + 0.12)) for a, b in spans if (b - a) >= 0.12]


def _to_mono_16k(pcm_stereo: np.ndarray | None) -> np.ndarray:
    if pcm_stereo is None or len(pcm_stereo) == 0:
        return np.zeros(0, dtype=np.float32)
    if pcm_stereo.ndim == 2 and pcm_stereo.shape[1] >= 2:
        left = pcm_stereo[:, 0]
        right = pcm_stereo[:, 1]
        mono = (0.5 * (left + right)).astype(np.float32)
        rms_l = float(np.sqrt(np.mean(left * left)))
        rms_r = float(np.sqrt(np.mean(right * right)))
        rms_m = float(np.sqrt(np.mean(mono * mono)))
        max_ch = max(rms_l, rms_r)
        if max_ch > 0.008 and rms_m < 0.15 * max_ch:
            mono = (left if rms_l >= rms_r else right).astype(np.float32, copy=True)
    else:
        mono = np.asarray(pcm_stereo, dtype=np.float32).reshape(-1)
    target_len = int(round(len(mono) * 16000 / config.SAMPLE_RATE))
    if target_len <= 0:
        return np.zeros(0, dtype=np.float32)
    x_old = np.linspace(0.0, 1.0, len(mono), endpoint=False)
    x_new = np.linspace(0.0, 1.0, target_len, endpoint=False)
    return np.interp(x_new, x_old, mono).astype(np.float32)


def _pcm_likely_has_speech(pcm_stereo: np.ndarray | None, duration: float = 10.0) -> bool:
    """Kiểm tra siêu tốc (<2ms, 0 MB RAM) xem đoạn âm thanh có dải tần giọng nói 300–3400Hz rõ rệt hay không
    để tự động đối chiếu bằng Groq Whisper khi Gemini vô tình trả 0 câu thoại.
    """
    if pcm_stereo is None or len(pcm_stereo) < 1600:
        return False
    mono_16k = _to_mono_16k(pcm_stereo)
    if len(mono_16k) < 1600:
        return False
    peak = float(np.abs(mono_16k).max())
    if peak < 0.018:
        return False
    nfft = 512
    hop = 512  # 32ms @ 16kHz
    n_frames = len(mono_16k) // hop
    if n_frames < 8:
        return False
    frames = mono_16k[: n_frames * hop].reshape(n_frames, hop)
    spec_pow = np.abs(np.fft.rfft(frames, n=nfft, axis=1)) ** 2
    freqs = np.fft.rfftfreq(nfft, d=1.0 / 16000.0)
    speech_mask = (freqs >= 300.0) & (freqs <= 3400.0)
    total_e = np.sum(spec_pow, axis=1) + 1e-12
    speech_e = np.sum(spec_pow[:, speech_mask], axis=1)
    speech_ratio = speech_e / total_e
    frame_rms = np.sqrt(np.mean(frames * frames, axis=1))
    noise_floor = float(np.percentile(frame_rms, 15))
    rms_thresh = max(0.018, min(0.07, noise_floor * 2.1))
    active = (frame_rms >= rms_thresh) & (speech_ratio >= 0.30)
    active_sec = float(np.sum(active)) * (hop / 16000.0)
    return active_sec >= min(0.65, max(0.32, duration * 0.10))


_PROSODY_WIN = 640
_PROSODY_HANN = np.hanning(_PROSODY_WIN).astype(np.float32)


def analyze_voice_prosody(pcm_stereo_slice: np.ndarray | None, text: str = "", *, need_f0: bool = True) -> dict:
    """Đo đặc trưng giọng gốc bằng FFT autocorrelation vector hoá theo lô (<0.5ms/câu) có khử hài bậc 2
    để giọng thuyết minh bám sát thần thái, độ trầm bổng và âm lượng lời gốc mà không chiếm CPU.
    """
    if pcm_stereo_slice is None or len(pcm_stereo_slice) == 0:
        return {"gender": "unknown", "f0": 0.0, "rms": 0.0}

    max_in = int(2.2 * config.SAMPLE_RATE)
    sub_pcm = pcm_stereo_slice[:max_in] if len(pcm_stereo_slice) > max_in else pcm_stereo_slice
    if not need_f0:
        mono_raw = 0.5 * (sub_pcm[:, 0] + sub_pcm[:, 1])
        rms = float(np.sqrt(np.mean(mono_raw * mono_raw))) if len(mono_raw) else 0.0
        return {"gender": "unknown", "f0": 0.0, "rms": round(rms, 4)}

    mono_16k = _to_mono_16k(sub_pcm)
    rms = float(np.sqrt(np.mean(mono_16k * mono_16k))) if len(mono_16k) else 0.0

    sr = 16000
    win = _PROSODY_WIN  # 640 (40ms)
    nfft = 1024
    f0s: np.ndarray = np.empty(0, dtype=np.float32)
    n_frames = len(mono_16k) // win
    if n_frames > 0:
        min_lag, max_lag = int(sr / 325), int(sr / 75)
        frames = mono_16k[: n_frames * win].reshape(n_frames, win)
        frame_rms = np.sqrt(np.mean(frames * frames, axis=1))
        active = frames[frame_rms >= 0.014]
        if len(active) > 0:
            active = (active - active.mean(axis=1, keepdims=True)) * _PROSODY_HANN[None, :]
            spec = np.fft.rfft(active, n=nfft, axis=1)
            corr = np.fft.irfft(spec * np.conj(spec), n=nfft, axis=1)[:, : max_lag + 1]
            c0 = corr[:, 0]
            valid = c0 > 1e-6
            if np.any(valid):
                norm = corr[valid] / c0[valid, None]
                sub = norm[:, min_lag:max_lag]
                if sub.shape[1] > 0:
                    pks = np.argmax(sub, axis=1) + min_lag
                    rows = np.arange(len(pks))
                    # Khử lỗi bắt nhầm hài bậc 2 (2*F0) khiến giọng nam trầm bị nhận nhầm thành giọng nữ
                    dbl = pks * 2
                    can_dbl = dbl < max_lag
                    safe_dbl = np.where(can_dbl, dbl, 0)
                    use_dbl = can_dbl & (norm[rows, safe_dbl] >= norm[rows, pks] * 0.76)
                    pks = np.where(use_dbl, safe_dbl, pks)
                    keep = norm[rows, pks] > 0.30
                    if np.any(keep):
                        f0s = (sr / pks[keep]).astype(np.float32)

    med_f0 = float(np.median(f0s)) if len(f0s) >= 2 else 0.0
    p25_f0 = float(np.percentile(f0s, 25)) if len(f0s) >= 2 else 0.0

    txt = text or ""
    if any(w in txt for w in _MALE_SELF):
        gender = "male"
    elif any(w in txt for w in _FEMALE_SELF):
        gender = "female"
    elif len(f0s) < 2:
        gender = "unknown"
    else:
        gender = "female" if (med_f0 >= 215.0 and p25_f0 >= 182.0) else "male"

    return {"gender": gender, "f0": round(med_f0, 1), "rms": round(rms, 4)}


_WHISPER_SHORT_PHANTOMS = {
    "thank you", "thanks", "you", "bye", "bye-bye", "goodbye",
    "uh", "um", "hmm", "hm", "oh", "ah", "mm", "okay", "ok", "so", "yeah", "yes", "no",
    "mbc", "sbs", "kbs", "subtitle", "subtitles", "continued", "to be continued",
    "谢谢", "謝謝", "谢谢观看", "谢谢大家", "感谢观看", "感谢收看", "字幕", "未完待续",
    "ご視聴ありがとうございました", "お疲れ様でした",
    "시청해주셔서 감사합니다", "구독", "좋아요",
}


def _is_hallucination(text: str, rms: float, no_speech_prob: float) -> bool:
    t = _strip_music_symbols(text).strip().lower()
    if not t or not _has_speakable_text(t):
        return True
    if _is_pure_non_speech_label(t, t):
        return True
    # Các câu ảo giác kinh điển của Whisper ("请不吝点赞", "字幕由...", "明镜与点点", "thank you for watching"...)
    # thường xuất hiện ngay cả trên nền nhạc lớn (rms cao) → lọc bỏ ở MỌI mức âm lượng!
    if any(h in t for h in _HALLUCINATION_RE_STRS):
        return True
    t_norm = re.sub(r"^[\s.,!?;:…\"'—\-]+|[\s.,!?;:…\"'—\-]+$", "", t)
    if t_norm in _WHISPER_SHORT_PHANTOMS and (no_speech_prob >= 0.35 or rms < 0.028):
        return True
    if rms < 0.008 and no_speech_prob > 0.85:
        return True
    return False


def _find_uncovered_speech(
    speech_spans: list[tuple[float, float]],
    covered: list[tuple[float, float]],
    duration: float,
) -> list[tuple[float, float]]:
    """Tìm các khoảng có tiếng người nói hoặc tiếng hát (theo Silero VAD + năng lượng giọng)
    nhưng bị Whisper bỏ sót (thường gặp ở đoạn hát, lời dẫn nền nhạc hoặc sau tiếng chuông).
    """
    step = 0.10
    n_bins = max(1, int(round(duration / step)))
    active = np.zeros(n_bins, dtype=bool)
    for a, b in speech_spans:
        i0 = max(0, int(a / step))
        i1 = min(n_bins, int(np.ceil(b / step)))
        active[i0:i1] = True
    for a, b in covered:
        i0 = max(0, int((a - 0.18) / step))
        i1 = min(n_bins, int(np.ceil((b + 0.18) / step)))
        active[i0:i1] = False

    gaps: list[list[float]] = []
    in_gap = False
    g_start = 0.0
    for idx, val in enumerate(active):
        if val and not in_gap:
            in_gap = True
            g_start = idx * step
        elif not val and in_gap:
            in_gap = False
            g_end = idx * step
            if gaps and g_start - gaps[-1][1] <= 0.75:
                gaps[-1][1] = g_end
            else:
                gaps.append([g_start, g_end])
    if in_gap:
        g_end = min(duration, n_bins * step)
        if gaps and g_start - gaps[-1][1] <= 0.75:
            gaps[-1][1] = g_end
        else:
            gaps.append([g_start, g_end])

    return [
        (max(0.0, a - 0.12), min(duration, b + 0.15))
        for a, b in gaps
        if (b - a) >= 0.65
    ]


def _split_into_clauses(seg_dict: dict, duration: float) -> list[dict]:
    """Tách các đoạn thoại quá dài (>5.2s hoặc nhiều mệnh đề) thành từng câu thở tự nhiên 1.6–5.0s
    dựa trên word_timestamps để khớp từng người nói và không bị đọc dồn chữ.
    """
    import re
    st = max(0.0, min(float(seg_dict["start"]), duration))
    en = max(st + 0.3, min(float(seg_dict["end"]), duration))
    txt = _strip_music_symbols(seg_dict.get("text") or "")
    words = seg_dict.get("words") or []
    if not txt:
        return []

    punct_end = set(",，.。!！?？;；…")
    if words and (en - st > 5.0 or len(txt) > 26):
        clauses: list[dict] = []
        buf_w: list[dict] = []
        for idx, w in enumerate(words):
            wt = w.get("word") or ""
            if not wt:
                continue
            buf_w.append(w)
            c_st = float(buf_w[0]["start"])
            c_en = float(w["end"])
            c_dur = c_en - c_st
            nxt_gap = (float(words[idx + 1]["start"]) - c_en) if idx + 1 < len(words) else 9.0
            has_punct = any(ch in punct_end for ch in wt[-2:])
            remain = float(words[-1]["end"]) - c_en
            if remain >= 1.1 and (
                (c_dur >= 1.55 and (has_punct or nxt_gap >= 0.24))
                or (c_dur >= 4.6 and (nxt_gap >= 0.08 or has_punct))
                or c_dur >= 6.0
            ):
                c_txt = _strip_music_symbols("".join(x["word"] for x in buf_w).strip(" ,，;；"))
                if c_txt:
                    clauses.append({
                        "start": max(0.0, min(c_st, duration)),
                        "end": max(c_st + 0.3, min(c_en, duration)),
                        "text": c_txt,
                    })
                buf_w = []
        if buf_w:
            c_st = float(buf_w[0]["start"])
            c_en = float(buf_w[-1]["end"])
            c_txt = _strip_music_symbols("".join(x["word"] for x in buf_w).strip(" ,，;；"))
            if c_txt:
                clauses.append({
                    "start": max(0.0, min(c_st, duration)),
                    "end": max(c_st + 0.3, min(c_en, duration)),
                    "text": c_txt,
                })
        if clauses:
            return clauses

    # Dự phòng nếu không có word_timestamps nhưng câu quá dài và có dấu phẩy/chấm
    if en - st > 5.8:
        parts = [p.strip() for p in re.split(r"[，,。.！!？?；;]+", txt) if p.strip()]
        if len(parts) >= 2:
            grouped: list[str] = []
            cur = ""
            for p in parts:
                if cur and len(cur) + len(p) > 18:
                    grouped.append(cur)
                    cur = p
                else:
                    cur = f"{cur}, {p}" if cur else p
            if cur:
                grouped.append(cur)
            if len(grouped) >= 2:
                tot_chars = max(1, sum(len(g) for g in grouped))
                out: list[dict] = []
                t_cur = st
                for g in grouped:
                    share = (en - st) * (len(g) / tot_chars)
                    out.append({"start": t_cur, "end": min(en, t_cur + max(0.4, share)), "text": g})
                    t_cur += share
                return out

    return [{"start": st, "end": en, "text": txt}]


def _whisper_run(
    pcm_stereo: np.ndarray | None,
    duration: float,
    prev_prompt: str = "",
) -> tuple[str | None, list[dict]]:
    global _whisper_last_used
    mono_16k = _to_mono_16k(pcm_stereo)
    if len(mono_16k) < 1600:
        return None, []

    if config._IS_RENDER:
        speech_spans = _numpy_speech_spans(mono_16k)
    else:
        from faster_whisper.vad import VadOptions, get_speech_timestamps
        # Chỉ phát hiện giọng nói thoại thật (bỏ qua nhạc nền / đoạn hát nền), padding ngắn để khớp khẩu hình
        vad_opts = VadOptions(
            threshold=0.34,
            min_speech_duration_ms=110,
            min_silence_duration_ms=180,
            speech_pad_ms=120,
        )
        vads = get_speech_timestamps(mono_16k, vad_opts)
        speech_spans = [(v["start"] / 16000.0, v["end"] / 16000.0) for v in vads]
    if not speech_spans:
        return None, []

    def _seg_to_dict(s, offset: float = 0.0) -> dict:
        ws = [
            {"start": float(w.start) + offset, "end": float(w.end) + offset, "word": w.word}
            for w in (getattr(s, "words", None) or [])
        ]
        raw_t = str(s.text or "")
        return {
            "start": float(s.start) + offset,
            "end": float(s.end) + offset,
            "raw_text": raw_t,
            "text": _strip_music_symbols(raw_t),
            "nsp": float(getattr(s, "no_speech_prob", 0.0) or 0.0),
            "words": ws,
        }

    init_p = (prev_prompt or "").strip()[-160:] or None

    with _whisper_lock:
        model = _get_whisper()
        _whisper_last_used = time.time()
        clip_ts: list[float] = []
        for a, b in speech_spans:
            clip_ts.extend([a, b])
        try:
            # Tái sử dụng trực tiếp speech_spans từ Silero VAD đã tính ở trên → bỏ hẳn lượt chạy Silero VAD trùng thứ 2!
            segs_iter, info = model.transcribe(
                mono_16k,
                beam_size=1,
                word_timestamps=True,
                initial_prompt=init_p,
                vad_filter=False,
                clip_timestamps=clip_ts,
                no_speech_threshold=0.80,
                compression_ratio_threshold=2.3,
                repetition_penalty=1.15,
                no_repeat_ngram_size=3,
                condition_on_previous_text=False,
            )
        except TypeError:
            segs_iter, info = model.transcribe(
                mono_16k,
                beam_size=1,
                word_timestamps=True,
                initial_prompt=init_p,
                vad_filter=True,
                vad_parameters=dict(
                    threshold=0.34,
                    min_speech_duration_ms=110,
                    min_silence_duration_ms=180,
                    speech_pad_ms=120,
                ),
                no_speech_threshold=0.80,
                compression_ratio_threshold=2.3,
                repetition_penalty=1.15,
                no_repeat_ngram_size=3,
                condition_on_previous_text=False,
            )
        collected = [_seg_to_dict(s) for s in segs_iter if (s.text or "").strip()]
        lang_code = getattr(info, "language", None) or ""

        # Quét bù các khoảng giọng nói thoại (từ Silero VAD) bị bỏ sót
        covered = [(c["start"], c["end"]) for c in collected]
        gaps = _find_uncovered_speech(speech_spans, covered, duration)
        for g_st, g_en in gaps:
            sl_16k = mono_16k[int(g_st * 16000): int(g_en * 16000)]
            if len(sl_16k) < 2400:
                continue
            gap_iter, info_g = model.transcribe(
                sl_16k,
                beam_size=1,
                word_timestamps=True,
                initial_prompt=init_p,
                vad_filter=False,
                language=lang_code or None,
                no_speech_threshold=0.80,
                compression_ratio_threshold=2.3,
                repetition_penalty=1.15,
                no_repeat_ngram_size=3,
                condition_on_previous_text=False,
            )
            if not lang_code:
                lang_code = getattr(info_g, "language", None) or ""
            for gs in gap_iter:
                if (gs.text or "").strip():
                    collected.append(_seg_to_dict(gs, offset=g_st))

    lang_label = VI_LANG_LABELS.get(lang_code, lang_code.upper() or None)
    collected.sort(key=lambda x: x["start"])

    sr_full = config.SAMPLE_RATE
    items: list[dict] = []
    for raw_s in collected:
        if _is_singing_or_non_speech(raw_s.get("raw_text", ""), raw_s.get("text", "")):
            continue
        st0 = max(0.0, min(raw_s["start"], duration))
        en0 = max(st0 + 0.25, min(raw_s["end"], duration))
        sl_check = mono_16k[int(st0 * 16000): int(en0 * 16000)]
        rms_check = float(np.sqrt(np.mean(sl_check * sl_check))) if len(sl_check) else 0.0
        if raw_s["nsp"] > 0.88 or (raw_s["nsp"] > 0.75 and rms_check < 0.014 and len(raw_s["text"]) <= 4):
            continue
        if _is_hallucination(raw_s["text"], rms_check, raw_s["nsp"]):
            continue
        for cl in _split_into_clauses(raw_s, duration):
            st, en = round(cl["start"], 2), round(cl["end"], 2)
            txt_c = cl["text"].strip()
            if not txt_c or _is_singing_or_non_speech(txt_c):
                continue
            # Lọc ảo giác lặp y hệt nhau liên tiếp của Whisper (ví dụ "嗯嗯" / "我都想到" lặp 3 lần liền)
            if items and txt_c == items[-1]["text"] and (st - items[-1]["end"]) <= 1.2:
                continue
            if items and st < items[-1]["end"] - 0.05:
                # Khử trùng lặp nếu vùng quét bù chạm nhẹ vào câu trước
                if st >= items[-1]["start"] and en <= items[-1]["end"] + 0.25:
                    continue
                st = round(min(en - 0.25, items[-1]["end"]), 2)
            if en - st < 0.22:
                en = round(min(duration, st + 0.28), 2)
            if en - st < 0.10:
                continue
            sl_44k = pcm_stereo[int(st * sr_full): int(en * sr_full)] if pcm_stereo is not None else None
            pros = analyze_voice_prosody(sl_44k, txt_c)
            if pros["rms"] < 0.028:
                tone = "whisper"
            elif "!" in txt_c or "！" in txt_c:
                tone = "excited"
            elif "…" in txt_c or "..." in txt_c:
                tone = "calm"
            else:
                tone = "normal"
            items.append({
                "start": st,
                "end": en,
                "gender": pros["gender"],
                "tone": tone,
                "f0": pros["f0"],
                "rms": pros["rms"],
                "text": txt_c,
            })
    return lang_label, items


def _preprocess_source_for_mt(text: str) -> str:
    """Chuẩn hoá một số khẩu ngữ tiếng Trung dễ bị dịch máy dịch sai nghĩa đen."""
    t = text.replace("\n", " ").strip()
    t = t.replace("你大爷的", "真该死").replace("他大爷的", "真该死")
    return t


def _polish_vi_dub(
    tr: str,
    src_text: str,
    is_historical: bool = False,
    *,
    trans_style: str = DEFAULT_TRANS_STYLE,
) -> str:
    """Biên tập câu dịch máy sang văn phong thoại phim ảnh & thuyết minh tiếng Việt uyển chuyển, có nhịp thở tự nhiên."""
    s = (tr or "").strip()
    if not s:
        return s

    style = normalize_trans_style(trans_style)
    hist_mode = bool(is_historical) or style == "historical"

    replacements = [
        (r"\bthậm chí còn không thể\b", "còn chẳng"),
        (r"\bthậm chí không thể\b", "còn chẳng"),
        (r"\bthậm chí còn không\b", "còn chẳng"),
        (r"\bkhông thể chữa khỏi\b", "không chữa nổi"),
        (r"\bdu hành xuyên thời gian\b", "xuyên không"),
        (r"\btrước khi du hành thời gian\b", "trước lúc xuyên không"),
        (r"\bTôi không thể tin được\b", "Thật không thể tin nổi"),
        (r"\btôi không thể tin được\b", "thật không thể tin nổi"),
        (r"\bBạn có ổn không\?", "Cậu không sao chứ?"),
        (r"\bbạn có ổn không\?", "cậu không sao chứ?"),
        (r"\bBạn ổn chứ\?", "Cậu không sao chứ?"),
        (r"\bbạn ổn chứ\?", "cậu không sao chứ?"),
        (r"\bChúng ta cần phải đi ngay bây giờ\b", "Đi mau thôi"),
        (r"\bchúng ta cần phải đi ngay bây giờ\b", "đi mau thôi"),
        (r"\bChúng ta phải đi ngay bây giờ\b", "Đi mau thôi"),
        (r"\bChúng ta cần phải đi\b", "Ta đi thôi" if hist_mode else "Đi thôi nào"),
        (r"\bChuyện gì đang xảy ra vậy\?", "Chuyện gì thế này?"),
        (r"\bchuyện gì đang xảy ra vậy\?", "chuyện gì thế này?"),
        (r"\bBạn đang làm cái gì vậy\?", "Cậu đang làm gì thế?"),
        (r"\bĐợi một chút\b", "Khoan đã"),
        (r"\bđợi một chút\b", "khoan đã"),
        (r"\bChờ một chút\b", "Khoan đã"),
        (r"\bchờ một chút\b", "khoan đã"),
        (r"\bMay mắn thay,\s*", "May mà "),
        (r"\bThật không may,\s*", "Tiếc là "),
        (r"\bTrên thực tế,\s*", "Thật ra thì "),
        (r"\bThực tế là,\s*", "Thật ra "),
        (r"\bTuy nhiên,\s*", "Thế nhưng, "),
        (r"\bVì vậy,\s*", "Nên là "),
        (r"\bDo đó,\s*", "Bởi thế, "),
        (r"\bNói cách khác,\s*", "Nói thẳng ra, "),
        (r"\bkhông còn nghi ngờ gì nữa\b", "chắc chắn rồi"),
        (r"\bDù sao thì tất cả chúng ta đều\b", "Đằng nào chúng ta cũng"),
        (r"\bsố tiền của ngày cuối cùng\b", "tiền công ngày cuối"),
        (r"\bbạn có nghĩ rằng\b", "cậu tưởng"),
        (r"\bBạn có nghĩ rằng\b", "Cậu tưởng"),
        (r"\bcó nghĩ rằng\b", "tưởng là"),
        (r"\bkhông có lý do gì để\b", "chẳng có cớ gì phải"),
        (r"\btrở nên rất\b", "đâm ra rất"),
        (r"\bmột cách nhanh chóng\b", "thật nhanh"),
        (r"\bmột cách cẩn thận\b", "cẩn thận"),
        (r"\bmột cách dễ dàng\b", "dễ dàng"),
        (r"\bmột cách tự nhiên\b", "tự nhiên"),
        (r"\bmột cách nhẹ nhàng\b", "nhẹ nhàng"),
        (r"\bmột cách im lặng\b", "lặng lẽ"),
        (r"\b(nghĩ|nói|biết|thấy|tưởng|nghe|sợ|tin)\s+rằng(?=\s+\S)", r"\1"),
    ]
    for pat, rep in replacements:
        s = re.sub(pat, rep, s, flags=re.IGNORECASE if pat[2:3].islower() else 0)

    if "老子" in src_text:
        s = re.sub(r"\btôi\b", "lão tử", s)
        s = re.sub(r"\bTôi\b", "Lão tử", s)

    if hist_mode and style != "review":
        s = re.sub(r"(?<!người )(?<!kết )(?<!tình )\bbạn\b(?! bè)(?! hữu)(?! đồng hành)", "ngươi", s)
        s = re.sub(r"^Bạn\b(?! bè)(?! hữu)", "Ngươi", s)
        s = re.sub(r"([.?!…]\s+)Bạn\b(?! bè)(?! hữu)", r"\1Ngươi", s)
        s = re.sub(r"^Cậu\b", "Ngươi", s)
        s = re.sub(r"\bcậu\b", "ngươi", s)
        s = re.sub(r"^Cảm ơn\b", "Đa tạ", s)
        s = re.sub(r"\bcảm ơn\b", "đa tạ", s)

    # Nếu câu dịch dài >= 14 từ mà chưa có dấu phẩy ngắt hơi, thêm dấu phẩy mềm trước liên từ nói để TTS đọc đỡ cứng
    words = s.split()
    if len(words) >= 14 and "," not in s and ";" not in s and "…" not in s:
        s = re.sub(r"\s+(nhưng|nên|mà|rồi|vì|khi|nếu|tuy)\s+", r", \1 ", s, count=1)

    return _clean_cinema_vi(s, trans_style=style)


async def _free_translate_lines(
    texts: list[str],
    target: str,
    *,
    is_historical: bool = False,
    trans_style: str = DEFAULT_TRANS_STYLE,
) -> list[str]:
    if not texts:
        return []
    tl = TranslateTargetCode.get(target, target)
    prepped = [_preprocess_source_for_mt(t) for t in texts]
    joined = "\n".join(prepped)
    raw_out: list[str] = []
    hc = _get_mt_client()

    async def _gtx_translate(q_text: str) -> str:
        rg = await hc.get(
            "https://translate.googleapis.com/translate_a/single",
            params={"client": "gtx", "sl": "auto", "tl": tl, "dt": "t", "q": q_text},
        )
        rg.raise_for_status()
        dg = rg.json()
        return "".join(seg[0] for seg in (dg[0] or []) if seg and seg[0]).strip()

    try:
        r = await hc.get(
            "https://clients5.google.com/translate_a/t",
            params={"client": "dict-chrome-ex", "sl": "auto", "tl": tl, "q": joined},
        )
        r.raise_for_status()
        payload = r.json()
        first = payload[0]
        translated_block = first[0] if isinstance(first, list) else str(first)
        parts = [p.strip() for p in translated_block.split("\n")]
        if len(parts) == len(texts):
            raw_out = parts
        else:
            for p in prepped:
                ri = await hc.get(
                    "https://clients5.google.com/translate_a/t",
                    params={"client": "dict-chrome-ex", "sl": "auto", "tl": tl, "q": p},
                )
                ri.raise_for_status()
                pi = ri.json()[0]
                raw_out.append((pi[0] if isinstance(pi, list) else str(pi)).strip())
    except Exception:
        # Dự phòng tức thì sang translate.googleapis.com (gtx) nếu clients5 tạm lỗi
        raw_out = []
        block = await _gtx_translate(joined)
        parts = [p.strip() for p in block.split("\n")]
        if len(parts) == len(texts):
            raw_out = parts
        else:
            for p in prepped:
                raw_out.append(await _gtx_translate(p))

    if target == "vi":
        return [_polish_vi_dub(tr, src, is_historical, trans_style=trans_style) for tr, src in zip(raw_out, texts)]
    return raw_out


async def _whisper_transcribe_translate(
    audio_mp3: bytes,
    pcm_stereo: np.ndarray | None,
    duration: float,
    target: str,
    context: list[dict] | None = None,
    title: str | None = None,
    *,
    trans_style: str = DEFAULT_TRANS_STYLE,
) -> dict:
    if pcm_stereo is None and audio_mp3:
        from . import media
        pcm_stereo = await media.decode_audio(audio_mp3)
    prev_prompt = " ".join(c.get("text", "") for c in (context or [])[-2:])
    lang_label, items = await asyncio.to_thread(_whisper_run, pcm_stereo, duration, prev_prompt)
    if not items:
        return {"language": lang_label, "segments": [], "engine": "whisper"}

    style = normalize_trans_style(trans_style)
    sample = " ".join(it["text"] for it in items)
    is_hist = style == "historical" or (style == "cinema" and _detect_cinematic_genre(title, context, sample) == "historical")
    trs = await _free_translate_lines([it["text"] for it in items], target, is_historical=is_hist, trans_style=style)
    for it, tr in zip(items, trs):
        it["translation"] = tr or it["text"]
    with _pool_lock:
        _ai_stats["last_engine"] = "whisper"
        _ai_stats["whisper_ok"] += 1
    return {"language": lang_label, "segments": items, "engine": "whisper"}


def _normalize_lang_label(raw_lang: str | None) -> str | None:
    s = str(raw_lang or "").strip()
    if not s:
        return None
    low = s.lower()
    if low in VI_LANG_LABELS:
        return VI_LANG_LABELS[low]
    code = _WHISPER_LANG_NAME_TO_CODE.get(low)
    if code and code in VI_LANG_LABELS:
        return VI_LANG_LABELS[code]
    return s


def _note_groq_ratelimit_headers(headers, fp: str, model_name: str, stage: str) -> None:
    """Chủ động xoay sớm sang khoá Groq kế tiếp nếu phản hồi 200 báo lượt gọi còn lại = 0 (tránh đụng 429 ở đoạn kế tiếp)."""
    if not headers:
        return
    try:
        rem_req = headers.get("x-ratelimit-remaining-requests")
        rem_tok = headers.get("x-ratelimit-remaining-tokens")
        reset_req = headers.get("x-ratelimit-reset-requests")
        reset_tok = headers.get("x-ratelimit-reset-tokens")
        cool = 0.0
        if rem_req is not None and str(rem_req).strip().isdigit() and int(str(rem_req).strip()) <= 0:
            cool = max(cool, _parse_duration_token_sec(reset_req) or 10.0)
        if stage == "llm" and rem_tok is not None and str(rem_tok).strip().isdigit() and int(str(rem_tok).strip()) < 220:
            cool = max(cool, _parse_duration_token_sec(reset_tok) or 10.0)
        if cool > 0.0:
            cool = min(120.0, max(2.0, cool))
            with _pool_lock:
                _groq_pair_cooldown[(fp, model_name)] = max(_groq_pair_cooldown.get((fp, model_name), 0.0), time.time() + cool)
    except Exception:
        pass


def _handle_groq_http_error(
    status: int,
    body_text: str,
    headers,
    key_idx: int,
    key: str,
    fp: str,
    model_name: str,
    stage: str,
) -> None:
    now = time.time()
    tag = _key_tag(key_idx, key)
    low = (body_text or "").lower()
    retry_after_hdr = headers.get("retry-after") if headers else None
    reset_hdr = (
        headers.get("x-ratelimit-reset-requests") or headers.get("x-ratelimit-reset-tokens")
        if headers else None
    )
    short_b = _scrub_secret_text(body_text) or f"HTTP {status}"
    if status == 401:
        with _pool_lock:
            _groq_key_cooldown[fp] = now + 86400.0
            _groq_model_last_err[model_name] = f"HTTP 401 ({stage})"
            _ai_stats["groq_rotations"] += 1
        _record_key_err(_groq_key_health, fp, status, "HTTP 401: khoá không hợp lệ", invalid=True)
        log.warning("Khoá Groq %s không hợp lệ (401, %s) → cô lập & chuyển khoá Groq kế tiếp", tag, stage)
        return
    if status == 403:
        is_key_banned = any(k in low for k in ("invalid_api_key", "deactivated", "revoked", "suspended", "organization_restricted", "account"))
        cool = 1800.0 if is_key_banned else 90.0
        with _pool_lock:
            if is_key_banned:
                _groq_key_cooldown[fp] = now + cool
            else:
                _groq_pair_cooldown[(fp, model_name)] = now + cool
            _groq_model_last_err[model_name] = f"HTTP 403 ({stage})"
            _ai_stats["groq_rotations"] += 1
        _record_key_err(_groq_key_health, fp, 403, f"HTTP 403 ({stage}, nghỉ {int(cool)}s)", invalid=is_key_banned)
        log.warning("Groq %s trả 403 (%s, nghỉ %.0fs) → chuyển khoá Groq kế tiếp", tag, stage, cool)
        return
    if status == 404 or (status == 400 and any(k in low for k in ("model_not_found", "decommissioned", "does not exist", "not supported"))):
        with _pool_lock:
            _groq_model_dead[model_name] = now + 86400.0
            _groq_model_last_err[model_name] = f"HTTP {status} (model_dead: {short_b[:90]})"
            _ai_stats["groq_rotations"] += 1
        log.warning("Mô hình Groq %s không khả dụng (%s, %s) → chuyển mô hình Groq kế tiếp", model_name, status, stage)
        return
    if status == 429:
        is_daily = _is_daily_quota_error(body_text)
        cool = 600.0 if is_daily else min(300.0, _parse_retry_after_sec(
            body_text, default_sec=25.0, header_val=retry_after_hdr, reset_hdr=reset_hdr
        ))
        with _pool_lock:
            _groq_pair_cooldown[(fp, model_name)] = now + cool
            _groq_model_last_err[model_name] = f"HTTP 429 ({'RPD' if is_daily else f'{int(cool)}s'})"
            _ai_stats["groq_rotations"] += 1
        _record_key_err(_groq_key_health, fp, 429, f"429 {stage} ({'RPD' if is_daily else f'{int(cool)}s'})")
        log.warning("Groq %s · %s chạm giới hạn 429 (%s, nghỉ %.0fs) → xoay khoá/mô hình Groq kế tiếp", tag, model_name, stage, cool)
        return
    with _pool_lock:
        _groq_pair_cooldown[(fp, model_name)] = now + 30.0
        _groq_model_last_err[model_name] = f"HTTP {status} ({short_b[:90]})"
        _ai_stats["groq_rotations"] += 1
    _record_key_err(_groq_key_health, fp, status, f"HTTP {status} ({stage})")
    log.warning("Groq %s · %s lỗi %s (%s) → thử khoá/mô hình Groq kế tiếp", tag, model_name, status, stage)


def _extract_json_object(raw_text: str) -> dict:
    s = str(raw_text or "").strip()
    if not s:
        return {}
    s = re.sub(r"<think>.*?</think>", "", s, flags=re.S | re.IGNORECASE).strip()
    if s.startswith("```"):
        s = re.sub(r"^```(?:json)?\s*|\s*```$", "", s, flags=re.S | re.IGNORECASE).strip()
    try:
        parsed = json.loads(s)
        if isinstance(parsed, dict):
            return parsed
        if isinstance(parsed, list) and all(isinstance(x, dict) for x in parsed):
            return {"items": parsed}
        return {}
    except Exception:
        m = re.search(r"\{.*\}", s, flags=re.S)
        if m:
            try:
                parsed = json.loads(m.group(0))
                return parsed if isinstance(parsed, dict) else {}
            except Exception:
                pass
        m_arr = re.search(r"\[.*\]", s, flags=re.S)
        if m_arr:
            try:
                parsed = json.loads(m_arr.group(0))
                if isinstance(parsed, list) and all(isinstance(x, dict) for x in parsed):
                    return {"items": parsed}
            except Exception:
                pass
    # Cứu dữ liệu khi JSON bị cắt ngang cuối chuỗi (MAX_TOKENS / ngắt luồng): trích xuất toàn bộ object hoàn chỉnh trong "segments" hoặc "items"
    for arr_key in ("segments", "items", "translations", "lines"):
        km = re.search(rf'"{arr_key}"\s*:\s*\[', s)
        if not km:
            continue
        dec = json.JSONDecoder()
        pos = km.end()
        recovered: list[dict] = []
        n = len(s)
        while pos < n:
            while pos < n and s[pos] in " \t\r\n,":
                pos += 1
            if pos >= n or s[pos] == "]":
                break
            if s[pos] != "{":
                nxt = s.find("{", pos)
                if nxt < 0:
                    break
                pos = nxt
            try:
                obj, end_pos = dec.raw_decode(s, pos)
                if isinstance(obj, dict):
                    recovered.append(obj)
                pos = end_pos
            except Exception:
                break
        if recovered:
            lang_m = re.search(r'"language"\s*:\s*"([^"]*)"', s[:km.start()])
            out: dict = {arr_key: recovered}
            if lang_m:
                out["language"] = lang_m.group(1)
            return out
    return {}


def _infer_whisper_language_hint(title: str | None, context: list[dict] | None) -> str | None:
    """Chỉ suy luận ngôn ngữ (zh/ja/ko/th/ru) từ lời thoại THỰC TẾ đã xác nhận ở các đoạn trước (`context`).
    TUYỆT ĐỐI KHÔNG suy luận từ tiêu đề video (`title`) — vì rất nhiều phim Âu Mỹ / Hàn / Nhật trên Bilibili
    có tiêu đề tiếng Trung nhưng diễn viên nói tiếng Anh/Hàn/Nhật; ép language='zh' từ tiêu đề sẽ khiến Whisper
    ép âm tiếng nước ngoài thành chữ Hán vô nghĩa hoặc bịa thoại Trung trên cảnh im lặng!
    """
    valid_lines = [
        str(c.get("text") or "").strip()
        for c in (context or [])[-6:]
        if _has_speakable_text(c.get("text"))
    ]
    if len(valid_lines) < 2:
        return None
    sample = " ".join(valid_lines)
    kana = len(re.findall(r"[\u3040-\u30ff]", sample))
    if kana >= 4:
        return "ja"
    hangul = len(re.findall(r"[\uac00-\ud7af]", sample))
    if hangul >= 4:
        return "ko"
    cjk = len(re.findall(r"[\u4e00-\u9fff]", sample))
    if cjk >= 10:
        return "zh"
    thai = len(re.findall(r"[\u0e00-\u0e7f]", sample))
    if thai >= 8:
        return "th"
    cyr = len(re.findall(r"[\u0400-\u04ff]", sample))
    if cyr >= 10:
        return "ru"
    return None


def _rescue_segments_meaningful(segs: list[dict]) -> bool:
    """Chỉ chấp nhận kết quả đối chiếu Groq Whisper thay cho Gemini 0-thoại khi có lời thoại thật sự
    (tuyệt đối KHÔNG thay thế khoảng lặng sạch của Gemini bằng '...', '.' hay tiếng thở/nhiễu 1 âm tiết).
    """
    if not segs:
        return False
    tr_word_chars = 0
    src_cjk_chars = 0
    valid_count = 0
    for s in segs:
        if not isinstance(s, dict):
            continue
        tr = str(s.get("translation") or "")
        txt = str(s.get("text") or "")
        if not _has_speakable_text(tr):
            continue
        valid_count += 1
        tr_word_chars += len(re.findall(r"[^\W_]", tr, re.UNICODE))
        src_cjk_chars += len(re.findall(r"[\u3040-\u30ff\u4e00-\u9fff\uac00-\ud7af]", txt))
    return valid_count >= 1 and (tr_word_chars >= 4 or src_cjk_chars >= 2)


async def _groq_whisper_transcribe(
    audio_mp3: bytes,
    pcm_stereo: np.ndarray | None,
    duration: float,
    prev_prompt: str = "",
    *,
    language_hint: str | None = None,
    strict_rescue: bool = False,
) -> tuple[str | None, list[dict], str, str]:
    """Bước 1 của Groq dự phòng: nhận dạng giọng nói tốc độ ~200x bằng Groq Whisper API (xoay vòng nhiều key, 0 MB RAM)."""
    if not audio_mp3 and pcm_stereo is not None and len(pcm_stereo) > 0:
        audio_mp3 = await media.encode_for_ai(pcm_stereo)
    if not audio_mp3:
        return None, [], "", ""

    keys = config.get_groq_keys()
    if not keys:
        raise GeminiError("Chưa cấu hình GROQ_API_KEY.")
    candidates = _iter_groq_candidates(
        GROQ_WHISPER_MODEL_CHAIN, config.get_groq_whisper_model(), advance_rr=True, stage="whisper"
    )
    if not candidates:
        raise GeminiError("Tất cả khoá & mô hình Groq Whisper hiện đang nghỉ hạn mức tạm thời.")

    init_p = "" if strict_rescue else re.sub(r"[…\.]{2,}", " ", (prev_prompt or "")).strip()[-140:]
    if not _has_speakable_text(init_p):
        init_p = ""
    hc = _get_groq_client()
    last_err: Exception | str | None = None
    data_resp: dict | None = None
    used_model = ""
    used_tag = ""

    max_attempts = max(6, len(keys) * 2)
    deadline = time.time() + 40.0
    tried = 0

    for key_idx, key, fp, model_name in candidates:
        now = time.time()
        if tried >= max_attempts or (tried > 0 and now >= deadline):
            break
        if now < _groq_key_cooldown.get(fp, 0.0) or now < _groq_model_dead.get(model_name, 0.0) or now < _groq_pair_cooldown.get((fp, model_name), 0.0):
            continue
        tried += 1
        # QUAN TRỌNG: httpx.AsyncClient bắt buộc `data` phải là dict (Mapping) khi đi kèm `files=`;
        # truyền list[tuple] sẽ khiến httpx hiểu nhầm thành SyncByteStream và báo lỗi
        # "Attempted to send a sync request with an AsyncClient instance"!
        form_data: dict[str, str | list[str]] = {
            "model": model_name,
            "response_format": "verbose_json",
            "temperature": "0",
            "timestamp_granularities[]": ["segment", "word"],
        }
        if language_hint and not strict_rescue:
            form_data["language"] = language_hint
        if init_p:
            form_data["prompt"] = init_p
        req_timeout = min(24.0, max(8.0, deadline - now))
        try:
            r = await hc.post(
                f"{_GROQ_API_BASE}/audio/transcriptions",
                headers={"Authorization": f"Bearer {key}"},
                files={"file": ("chunk.mp3", audio_mp3, "audio/mpeg")},
                data=form_data,
                timeout=req_timeout,
            )
            if r.status_code == 200:
                data_resp = r.json()
                used_model = model_name
                used_tag = _key_tag(key_idx, key)
                _record_key_ok(_groq_key_health, fp, model_name)
                _note_groq_ratelimit_headers(r.headers, fp, model_name, "whisper")
                break
            last_err = f"HTTP {r.status_code}: {r.text[:220]}"
            _handle_groq_http_error(r.status_code, r.text, r.headers, key_idx, key, fp, model_name, "whisper")
        except Exception as e:
            last_err = e
            with _pool_lock:
                _groq_pair_cooldown[(fp, model_name)] = time.time() + 45.0
                _ai_stats["groq_rotations"] += 1
            _record_key_err(_groq_key_health, fp, None, f"Whisper lỗi mạng: {type(e).__name__}")
            log.warning("Groq Whisper %s · %s lỗi mạng/timeout (%s) → thử khoá kế tiếp", _key_tag(key_idx, key), model_name, e)
            continue

    if data_resp is None:
        raise GeminiError(f"Groq Whisper thất bại trên tất cả khoá ({len(keys)} key): {last_err}")

    lang_label = _normalize_lang_label(data_resp.get("language") or (None if strict_rescue else language_hint))
    raw_segments = data_resp.get("segments") or []
    raw_words = [
        {"start": float(w.get("start", 0.0)), "end": float(w.get("end", 0.0)), "word": str(w.get("word") or "")}
        for w in (data_resp.get("words") or [])
        if isinstance(w, dict) and str(w.get("word") or "").strip()
    ]
    if not raw_segments and str(data_resp.get("text") or "").strip():
        raw_segments = [{
            "start": 0.0,
            "end": max(0.4, duration),
            "text": str(data_resp.get("text") or "").strip(),
            "no_speech_prob": 0.0,
        }]

    sr_full = config.SAMPLE_RATE
    items: list[dict] = []
    for seg in raw_segments:
        if not isinstance(seg, dict):
            continue
        raw_t = str(seg.get("text") or "")
        txt = _strip_music_symbols(raw_t)
        if not txt or not _has_speakable_text(txt) or _is_singing_or_non_speech(raw_t, txt):
            continue
        nsp = float(seg.get("no_speech_prob") or 0.0)
        avg_lp = seg.get("avg_logprob")
        avg_lp_val = float(avg_lp) if isinstance(avg_lp, (int, float)) else None
        comp_r = seg.get("compression_ratio")
        comp_r_val = float(comp_r) if isinstance(comp_r, (int, float)) else None
        st0 = max(0.0, min(float(seg.get("start", 0.0)), duration))
        en0 = max(st0 + 0.25, min(float(seg.get("end", st0 + 1.5)), duration))
        if pcm_stereo is not None and len(pcm_stereo) > 0:
            sl_check = pcm_stereo[int(st0 * sr_full): int(en0 * sr_full)]
            if len(sl_check) > 0:
                mono_c = 0.5 * (sl_check[:, 0] + sl_check[:, 1])
                rms_check = float(np.sqrt(np.mean(mono_c * mono_c)))
            else:
                rms_check = 0.0
        else:
            rms_check = 0.05
        # Lọc sạch ảo giác Whisper dựa trên đầy đủ 3 chỉ số độ tin cậy (no_speech_prob, avg_logprob, compression_ratio)
        word_len = len(re.findall(r"[^\W_]", txt, re.UNICODE))
        if strict_rescue:
            # Chế độ đối chiếu sau khi Gemini đã trả 0 thoại: CHỈ nhận khi Whisper cực kỳ chắc chắn có tiếng người nói thật!
            if nsp > 0.45 or rms_check < 0.025:
                continue
            if avg_lp_val is not None and avg_lp_val < -0.75:
                continue
            if comp_r_val is not None and comp_r_val > 2.0:
                continue
        else:
            # Chế độ dịch bình thường: nới ngưỡng CJK/hoạt hình (chữ Hán UTF-8 có compression_ratio tự nhiên cao hơn tiếng Anh) để không xoá mất thoại thật!
            if nsp > 0.85 or (nsp > 0.70 and rms_check < 0.016 and word_len <= 4) or (nsp > 0.78 and word_len <= 2):
                continue
            if comp_r_val is not None and comp_r_val > 2.8:
                continue
            if avg_lp_val is not None and (avg_lp_val < -1.50 or (avg_lp_val < -1.15 and nsp > 0.55)):
                continue
        if _is_hallucination(txt, rms_check, nsp):
            continue

        seg_words = [w for w in raw_words if w["end"] >= st0 - 0.08 and w["start"] <= en0 + 0.08]
        seg_dict = {"start": st0, "end": en0, "text": txt, "words": seg_words}
        for cl in _split_into_clauses(seg_dict, duration):
            st, en = round(cl["start"], 2), round(cl["end"], 2)
            txt_c = cl["text"].strip()
            if not txt_c or not _has_speakable_text(txt_c) or _is_singing_or_non_speech(txt_c):
                continue
            if items and txt_c == items[-1]["text"] and (st - items[-1]["end"]) <= 1.2:
                continue
            if items and st < items[-1]["end"] - 0.05:
                if st >= items[-1]["start"] and en <= items[-1]["end"] + 0.25:
                    continue
                st = round(min(en - 0.25, items[-1]["end"]), 2)
            if en - st < 0.22:
                en = round(min(duration, st + 0.28), 2)
            if en - st < 0.10:
                continue
            sl_44k = pcm_stereo[int(st * sr_full): int(en * sr_full)] if pcm_stereo is not None else None
            pros = analyze_voice_prosody(sl_44k, txt_c)
            if pros["rms"] < 0.028:
                tone = "whisper"
            elif "!" in txt_c or "！" in txt_c:
                tone = "excited"
            elif "…" in txt_c or "..." in txt_c:
                tone = "calm"
            else:
                tone = "normal"
            items.append({
                "start": st,
                "end": en,
                "gender": pros["gender"],
                "tone": tone,
                "f0": pros["f0"],
                "rms": pros["rms"],
                "text": txt_c,
            })
    return lang_label, items, used_model, used_tag


async def _groq_llm_translate(
    items: list[dict],
    target: str,
    context: list[dict] | None,
    title: str | None,
    *,
    is_historical: bool = False,
    trans_style: str = DEFAULT_TRANS_STYLE,
) -> tuple[list[dict], str]:
    """Bước 2 của Groq dự phòng: dịch lời thoại phim ảnh khớp khẩu hình bằng Groq LLM (tự xoay nhiều khoá/mô hình,
    tự xử lý lỗi json_validate_failed và dự phòng tiếp sang Google Translate + biên tập khẩu ngữ Việt để không rớt đoạn!).
    """
    if not items:
        return [], ""

    style = normalize_trans_style(trans_style)
    sample_text = " ".join(str(it.get("text") or "") for it in items)
    tgt = LANG_NAMES.get(target, target)
    ctx = "\n".join(f"- {c['text']} => {c['tr']}" for c in (context or [])[-8:]) or "(none)"
    cinema_rules = _build_cinema_rules(target, style, title=title, context=context, sample_text=sample_text)
    payload_items = [
        {"id": idx, "dur": round(max(0.3, float(it["end"]) - float(it["start"])), 2), "text": it["text"]}
        for idx, it in enumerate(items)
    ]
    sys_msg = (
        f"You are a theatrical cinema dubbing director & lip-sync film translator into {tgt}.{cinema_rules}\n"
        "ASR homophone repair: source lines come from Whisper speech-to-text, so if a word/phrase has an obvious phonetic homophone typo in context "
        "(e.g. Chinese '叫什么剑' for '较什么劲', or similar spoken homophones in any language), silently infer the true spoken idiom from context and translate its genuine natural meaning faithfully.\n"
        "Return ONLY valid JSON with key 'items': an array of objects {id, translation, tone, gender, is_singing}. "
        "Every spoken line MUST have a 100% faithful, natural translation (NEVER output bare '...' / '.' / '…'). "
        "tone must be one of: normal, calm, excited, angry, sad, whisper, narrator. "
        "gender must be one of: male, female, unknown. "
        "Set is_singing=true ONLY for song lyrics/singing/chorus/OST vocals."
    )
    user_msg = (
        f"Title: {title or '(unknown)'}\n"
        f"Recent dialogue context (keep character pronouns, names, and dramatic tone consistent):\n{ctx}\n\n"
        f"Translate these {len(payload_items)} dialogue lines faithfully and naturally into cinematic, lip-synced {tgt} matching each dur (seconds):\n"
        f"{json.dumps(payload_items, ensure_ascii=False)}"
    )

    candidates = _iter_groq_candidates(
        GROQ_LLM_MODEL_CHAIN, config.get_groq_llm_model(), advance_rr=True, stage="llm"
    )
    hc = _get_groq_client()
    parsed_map: dict[int, dict] = {}
    used_llm = ""

    max_attempts = max(6, len(config.get_groq_keys()) * 2)
    deadline = time.time() + 20.0
    tried = 0

    for key_idx, key, fp, model_name in candidates:
        now = time.time()
        if tried >= max_attempts or (tried > 0 and now >= deadline):
            break
        if now < _groq_key_cooldown.get(fp, 0.0) or now < _groq_model_dead.get(model_name, 0.0) or now < _groq_pair_cooldown.get((fp, model_name), 0.0):
            continue
        tried += 1
        req_timeout = min(12.0, max(5.0, deadline - now))
        base_body = {
            "model": model_name,
            "messages": [
                {"role": "system", "content": sys_msg},
                {"role": "user", "content": user_msg},
            ],
            "temperature": 0.22,
        }
        ml = model_name.lower()
        extra_params: dict = {}
        if ml.startswith("qwen/"):
            extra_params["reasoning_effort"] = "none"
        elif "gpt-oss" in ml:
            extra_params["reasoning_effort"] = "low"
            extra_params["include_reasoning"] = False
        try:
            r = await hc.post(
                f"{_GROQ_API_BASE}/chat/completions",
                headers={"Authorization": f"Bearer {key}", "Content-Type": "application/json"},
                json={**base_body, **extra_params, "response_format": {"type": "json_object"}},
                timeout=req_timeout,
            )
            # Một số model Groq trả 400 khi gặp response_format strict hoặc tham số reasoning → thử lại ngay bằng payload gọn chuẩn OpenAI
            if r.status_code == 400 and any(
                k in (r.text or "").lower()
                for k in ("json_validate_failed", "response_format", "reasoning_effort", "include_reasoning", "reasoning_format")
            ):
                r = await hc.post(
                    f"{_GROQ_API_BASE}/chat/completions",
                    headers={"Authorization": f"Bearer {key}", "Content-Type": "application/json"},
                    json=base_body,
                    timeout=min(12.0, max(5.0, deadline - time.time())),
                )
            if r.status_code == 200:
                j = r.json()
                content = (((j.get("choices") or [{}])[0].get("message") or {}).get("content")) or ""
                obj = _extract_json_object(content)
                arr = None
                for k_arr in ("items", "segments", "translations", "lines", "results", "data"):
                    cand_arr = obj.get(k_arr)
                    if isinstance(cand_arr, list) and cand_arr:
                        arr = cand_arr
                        break
                if not arr and isinstance(obj, dict) and _has_speakable_text(obj.get("translation")):
                    arr = [obj]
                _note_groq_ratelimit_headers(r.headers, fp, model_name, "llm")
                if isinstance(arr, list) and arr:
                    for pos_idx, row in enumerate(arr):
                        if not isinstance(row, dict):
                            continue
                        if "id" in row:
                            try:
                                rid = int(row["id"])
                            except (ValueError, TypeError):
                                rid = pos_idx if len(arr) == len(items) else -1
                        elif len(arr) == len(items):
                            rid = pos_idx
                        else:
                            continue
                        if 0 <= rid < len(items):
                            parsed_map[rid] = row
                    if parsed_map:
                        used_llm = model_name
                        with _pool_lock:
                            _groq_model_last_err[model_name] = "OK"
                        _record_key_ok(_groq_key_health, fp, model_name)
                        break
                # Phản hồi JSON rỗng/lệch định dạng → ghi nhận lỗi chẩn đoán & thử mô hình kế tiếp
                with _pool_lock:
                    _groq_pair_cooldown[(fp, model_name)] = time.time() + 45.0
                    _groq_model_last_err[model_name] = "HTTP 200 (JSON lệch)"
                    _ai_stats["groq_rotations"] += 1
                _record_key_err(_groq_key_health, fp, 200, f"LLM JSON lệch ({model_name})")
                continue
            _handle_groq_http_error(r.status_code, r.text, r.headers, key_idx, key, fp, model_name, "llm")
        except Exception as e:
            with _pool_lock:
                _groq_pair_cooldown[(fp, model_name)] = time.time() + 45.0
                _groq_model_last_err[model_name] = f"{type(e).__name__}"
                _ai_stats["groq_rotations"] += 1
            _record_key_err(_groq_key_health, fp, None, f"LLM lỗi: {type(e).__name__}")
            log.warning("Groq LLM %s · %s lỗi (%s) → thử khoá/mô hình kế tiếp", _key_tag(key_idx, key), model_name, e)
            continue

    # Nếu còn câu chưa được Groq LLM dịch (hoặc LLM lỡ trả toàn '...'/'…') → bù bằng dịch máy + biên tập khẩu ngữ Việt
    missing_indices = [
        idx for idx in range(len(items))
        if idx not in parsed_map or (
            not parsed_map[idx].get("is_singing")
            and not _has_speakable_text(parsed_map[idx].get("translation"))
        )
    ]
    mt_fill: dict[int, str] = {}
    if missing_indices:
        try:
            mt_trs = await _free_translate_lines(
                [items[idx]["text"] for idx in missing_indices],
                target,
                is_historical=is_historical or style == "historical",
                trans_style=style,
            )
            for idx, tr in zip(missing_indices, mt_trs):
                mt_fill[idx] = tr
        except Exception as e:
            log.debug("Dự phòng dịch máy sau Groq LLM lỗi: %s", e)

    valid_tones = {"normal", "calm", "excited", "angry", "sad", "whisper", "narrator"}
    final_items: list[dict] = []
    for idx, it in enumerate(items):
        row = parsed_map.get(idx) or {}
        cand_tr = str(row.get("translation") or "")
        raw_tr = cand_tr if _has_speakable_text(cand_tr) else str(mt_fill.get(idx) or "")
        if _is_singing_or_non_speech(it["text"], raw_tr, bool(row.get("is_singing"))):
            continue
        tr = _strip_music_symbols(raw_tr)
        if target == "vi":
            tr = _clean_cinema_vi(tr, trans_style=style)
        if not tr or not _has_speakable_text(tr) or _is_pure_non_speech_label(it["text"], tr):
            continue
        out_it = dict(it)
        out_it["translation"] = tr
        g = row.get("gender")
        if g in ("male", "female") and out_it.get("gender") not in ("male", "female"):
            out_it["gender"] = g
        t_val = row.get("tone")
        if t_val in valid_tones:
            out_it["tone"] = t_val
        final_items.append(out_it)
    return final_items, used_llm


async def _groq_transcribe_translate(
    audio_mp3: bytes,
    pcm_stereo: np.ndarray | None,
    duration: float,
    target: str,
    context: list[dict] | None = None,
    title: str | None = None,
    *,
    trans_style: str = DEFAULT_TRANS_STYLE,
    strict_rescue: bool = False,
) -> dict:
    """Động cơ dự phòng Groq Cloud (Whisper Large V3 Turbo + Llama 3.3 70B): nhanh, sắc nét, 0 MB RAM cục bộ."""
    prev_prompt = "" if strict_rescue else " ".join(
        str(c.get("text") or "").strip()
        for c in (context or [])[-2:]
        if _has_speakable_text(c.get("text"))
    )
    lang_hint = None if strict_rescue else _infer_whisper_language_hint(title, context)
    lang_label, items, w_model, key_tag = await _groq_whisper_transcribe(
        audio_mp3, pcm_stereo, duration, prev_prompt,
        language_hint=lang_hint, strict_rescue=strict_rescue,
    )
    slot_lbl = key_tag.split()[0] if key_tag else ""
    slot_pfx = f"Groq key {slot_lbl}" if slot_lbl else "Groq"
    if not items:
        with _pool_lock:
            _ai_stats["last_engine"] = "groq"
            _ai_stats["last_model"] = w_model or config.get_groq_whisper_model()
            _ai_stats["last_key_tag"] = key_tag
            _ai_stats["groq_ok"] += 1
        return {
            "language": lang_label,
            "segments": [],
            "engine": "groq",
            "engine_detail": f"{slot_pfx} · {w_model or config.get_groq_whisper_model()}",
        }

    style = normalize_trans_style(trans_style)
    sample = " ".join(it["text"] for it in items)
    is_hist = style == "historical" or (style == "cinema" and _detect_cinematic_genre(title, context, sample) == "historical")
    final_items, llm_model = await _groq_llm_translate(
        items, target, context, title, is_historical=is_hist, trans_style=style
    )
    model_desc = f"{w_model}+{llm_model}" if llm_model else (w_model or "groq")
    with _pool_lock:
        _ai_stats["last_engine"] = "groq"
        _ai_stats["last_model"] = model_desc
        _ai_stats["last_key_tag"] = key_tag
        _ai_stats["groq_ok"] += 1
    if _whisper_model is not None:
        unload_whisper_if_idle(0.0)
    return {
        "language": lang_label,
        "segments": final_items,
        "engine": "groq",
        "engine_detail": f"{slot_pfx} · {model_desc}",
    }


async def transcribe_translate(
    audio_mp3: bytes,
    duration: float,
    target: str,
    context: list[dict],
    title: str | None,
    engine: str = "auto",
    pcm_stereo: np.ndarray | None = None,
    trans_style: str = DEFAULT_TRANS_STYLE,
) -> dict:
    style = normalize_trans_style(trans_style)
    has_gemini = bool(config.get_gemini_keys())
    has_groq = config.has_groq_key()
    # Trên Render Free 512MB: tuyệt đối KHÔNG tự nạp Whisper cục bộ (~220MB RAM) khi còn Gemini/Groq đám mây (0 MB RAM)!
    allow_whisper_fallback = whisper_available() and (not config._IS_RENDER or config.ALLOW_RENDER_WHISPER_FALLBACK)

    if engine == "free":
        if not whisper_available():
            raise GeminiError("Máy chủ chưa cài faster-whisper cho chế độ ngoại tuyến.")
        return await _whisper_transcribe_translate(
            audio_mp3, pcm_stereo, duration, target, context, title, trans_style=style
        )

    if engine == "groq":
        return await _groq_transcribe_translate(
            audio_mp3, pcm_stereo, duration, target, context, title, trans_style=style
        )

    if engine == "gemini":
        return await _gemini_transcribe_translate(
            audio_mp3, duration, target, context, title, pcm_stereo=pcm_stereo, trans_style=style
        )

    # Chế độ tự động (auto):
    # 1) Xoay vòng toàn bộ khoá Gemini -> 2) Tự động dự phòng mượt sang Groq Cloud (Whisper + LLM)
    # -> 3) Nếu cả 2 vừa nghỉ ngắn (<= 65s trên Render / không có Whisper), tự chờ hồi phục để KHÔNG rớt thoại
    # -> 4) Dự phòng khẩn cấp sang Whisper cục bộ (trên Render chỉ nạp mới khi RAM < 270 MB + tự giải phóng ngay khi cloud hồi phục)
    async def _try_cloud_once() -> tuple[dict | None, Exception | None]:
        last_err: Exception | None = None
        if has_gemini and not gemini_in_cooldown():
            try:
                return await _gemini_transcribe_translate(
                    audio_mp3, duration, target, context, title, pcm_stereo=pcm_stereo, trans_style=style
                ), None
            except Exception as e:
                last_err = e
                if has_groq and not groq_in_cooldown():
                    with _pool_lock:
                        _ai_stats["groq_fallbacks"] += 1
                        _ai_stats["last_failover_reason"] = _scrub_secret_text(str(e))
                        _ai_stats["last_failover_at"] = time.time()
                    log.warning("Gemini hết hạn mức/lỗi (%s) → tự động dự phòng sang Groq AI (Whisper + LLM)", e)
                    try:
                        return await _groq_transcribe_translate(
                            audio_mp3, pcm_stereo, duration, target, context, title, trans_style=style
                        ), None
                    except Exception as ge:
                        log.warning("Groq dự phòng cũng gặp lỗi (%s)", ge)
                        last_err = ge
                return None, last_err

        # Gemini chưa cấu hình hoặc toàn bộ key Gemini đang nghỉ cooldown → đi thẳng vào Groq Cloud trong 0ms!
        if has_groq and not groq_in_cooldown():
            if has_gemini:
                with _pool_lock:
                    _ai_stats["groq_fallbacks"] += 1
                    _ai_stats["last_failover_reason"] = "Toàn bộ khoá Gemini đang trong cooldown"
                    _ai_stats["last_failover_at"] = time.time()
            try:
                return await _groq_transcribe_translate(
                    audio_mp3, pcm_stereo, duration, target, context, title, trans_style=style
                ), None
            except Exception as ge:
                log.warning("Groq gặp lỗi (%s)", ge)
                last_err = ge
        return None, last_err

    async def _maybe_rescue_empty_gemini(cand: dict) -> dict:
        dropped_singing = int(cand.pop("_dropped_singing", 0) or 0)
        if (
            cand.get("engine") == "gemini"
            and not cand.get("segments")
            and dropped_singing == 0
            and has_groq
            and not groq_in_cooldown()
            and _pcm_likely_has_speech(pcm_stereo, duration)
        ):
            log.info("Gemini trả 0 thoại trên đoạn có tín hiệu giọng nói rõ → đối chiếu nghiêm ngặt bằng Groq Whisper")
            try:
                groq_res = await _groq_transcribe_translate(
                    audio_mp3, pcm_stereo, duration, target, context, title,
                    trans_style=style, strict_rescue=True,
                )
                if _rescue_segments_meaningful(groq_res.get("segments") or []):
                    with _pool_lock:
                        _ai_stats["empty_rescues"] = _ai_stats.get("empty_rescues", 0) + 1
                    return groq_res
            except Exception as re_err:
                log.debug("Đối chiếu Groq Whisper cho đoạn 0 thoại gặp lỗi (%s) → giữ kết quả Gemini", re_err)
        return cand

    res, last_err = await _try_cloud_once()
    if res is not None:
        return await _maybe_rescue_empty_gemini(res)

    # Nếu toàn bộ đám mây vừa vào cooldown RPM ngắn → ưu tiên chờ hồi phục (tối đa 65s) để giữ chất lượng cao & 0 MB RAM!
    if has_gemini or has_groq:
        all_cloud_cooling = (not has_gemini or gemini_in_cooldown()) and (not has_groq or groq_in_cooldown())
        if all_cloud_cooling:
            wait_s, next_prov = earliest_recovery_wait(include_gemini=has_gemini, include_groq=has_groq)
            max_wait = 65.0 if (config._IS_RENDER or not allow_whisper_fallback) else 25.0
            if wait_s is not None and 0.0 < wait_s <= max_wait:
                sleep_s = min(max_wait + 0.5, max(0.3, wait_s + 0.25))
                log.info("Khoá %s sắp thoát cooldown sau %.1fs → chờ hồi phục để không rớt thoại", next_prov or "AI", sleep_s)
                await asyncio.sleep(sleep_s)
                res2, last_err2 = await _try_cloud_once()
                if res2 is not None:
                    return await _maybe_rescue_empty_gemini(res2)
                if last_err2 is not None:
                    last_err = last_err2

    if allow_whisper_fallback:
        can_run_whisper = True
        if config._IS_RENDER:
            trim_fn = getattr(media, "trim_memory", None)
            if callable(trim_fn):
                try:
                    trim_fn(collect_gc=True)
                except Exception:
                    pass
            get_mem = getattr(media, "get_memory_mb", None)
            if callable(get_mem):
                try:
                    rss_mb, _ = get_mem()
                    ram_cap = 380.0 if _whisper_model is not None else 270.0
                    if rss_mb >= ram_cap:
                        can_run_whisper = False
                        log.warning(
                            "RAM Render hiện %.1f MB (>= %.0f MB) → tạm không nạp Whisper cục bộ để tránh OOM",
                            rss_mb, ram_cap,
                        )
                except Exception:
                    pass
        if can_run_whisper:
            if last_err is not None:
                log.warning("Đám mây Gemini/Groq tạm hết hạn mức (%s) → tự động chuyển sang Whisper dự phòng khẩn cấp", last_err)
            return await _whisper_transcribe_translate(
                audio_mp3, pcm_stereo, duration, target, context, title, trans_style=style
            )

    if last_err is not None:
        raise last_err
    if has_gemini or has_groq:
        wait_s, _ = earliest_recovery_wait(include_gemini=has_gemini, include_groq=has_groq)
        eta = f" (~{int(round(wait_s))}s)" if wait_s and wait_s > 0 else ""
        raise GeminiError(f"Tất cả khoá Gemini & Groq hiện đang nghỉ hạn mức 429{eta}. Vui lòng đợi ít giây hoặc thêm key mới trong Quản trị.")
    raise GeminiError("Chưa cấu hình GEMINI_API_KEY / GROQ_API_KEY và máy chủ chưa cài faster-whisper.")


_TITLE_CACHE: dict[tuple[str, str, str], str | None] = {}


def _polish_cinema_title(tr: str, raw: str = "", trans_style: str = DEFAULT_TRANS_STYLE) -> str:
    """Chỉnh nhẹ tiêu đề phim tiếng Việt sang sắc thái rạp chiếu tự nhiên (xuyên không, trùng sinh, tu tiên…)."""
    s = (tr or "").strip()
    if not s:
        return ""
    title_rules = (
        (r"\bdu hành xuyên thời gian\b", "Xuyên Không"),
        (r"\bdu hành thời gian\b", "Xuyên Không"),
        (r"\btu luyện bất tử\b", "Tu Tiên"),
        (r"\bcon đường bất tử\b", "Tu Tiên"),
        (r"\btái sinh thành\b", "Trùng Sinh Thành"),
        (r"\bđược tái sinh\b", "Trùng Sinh"),
        (r"\bchương trình chính thức\b", "Bản Chính Thức"),
        (r"\bđoạn giới thiệu chính thức\b", "Trailer Chính Thức"),
        (r"\bđoạn giới thiệu\b", "Trailer"),
    )
    for pat, rep in title_rules:
        s = re.sub(pat, rep, s, flags=re.IGNORECASE)
    s = re.sub(r"\s+([,:;!?])", r"\1", s)
    s = re.sub(r"\s+", " ", s).strip()
    return s


async def translate_title(
    title: str | None,
    target: str = "vi",
    trans_style: str = DEFAULT_TRANS_STYLE,
) -> str | None:
    """Dịch nhanh tiêu đề phim/video sang tiếng Việt phong cách phim ảnh (hoặc ngôn ngữ đích)."""
    raw = (title or "").strip()
    if not raw or len(raw) < 2 or raw.lower().startswith(("http://", "https://")) or raw == "Đang lấy thông tin…":
        return None
    style = normalize_trans_style(trans_style)
    tl = "zh-CN" if target == "zh" else (target or "vi")
    key = (raw, tl, style)
    if key in _TITLE_CACHE:
        return _TITLE_CACHE[key]
    try:
        hc = _get_mt_client()
        r = await hc.get(
            "https://translate.googleapis.com/translate_a/single",
            params={"client": "gtx", "sl": "auto", "tl": tl, "dt": "t", "q": raw[:280]},
            timeout=6.0,
        )
        if r.status_code != 200:
            return None
        data = r.json()
        src_lang = str(data[2] or "").lower() if len(data) > 2 else ""
        tr = "".join(seg[0] for seg in (data[0] or []) if seg and seg[0]).strip()
        if target == "vi" and tr:
            tr = _polish_cinema_title(tr, raw, trans_style=style)
        if not tr or src_lang == tl.lower() or tr.lower().strip(" .!?") == raw.lower().strip(" .!?"):
            res = None
        else:
            res = tr[:240]
        if len(_TITLE_CACHE) > 200:
            _TITLE_CACHE.clear()
        _TITLE_CACHE[key] = res
        return res
    except Exception:
        return None
