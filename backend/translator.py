"""Nhận dạng giọng nói + dịch phim:
- Chế độ chính (Gemini AI): gửi trực tiếp âm thanh cho Gemini 2.5 Flash để nhận diện ngôn ngữ,
  chép lời theo mốc thời gian, xác định giới tính người nói và dịch theo văn phong thuyết minh phim.
- Chế độ dự phòng / miễn phí (Whisper + Translate): dùng faster-whisper nội bộ + dịch tự động
  khi chưa cấu hình GEMINI_API_KEY hoặc khi người dùng chọn chế độ miễn phí.
"""
import asyncio
import importlib.util
import io
import json
import logging
import os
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

_client = None
_client_key = None
_model_cooldown: dict[str, float] = {}
_whisper_model = None
_whisper_last_used: float = 0.0
_whisper_lock = threading.Lock()
_whisper_spec_cached: bool | None = None
_MT_CLIENT: httpx.AsyncClient | None = None

GEMINI_MODEL_CHAIN = [
    "gemini-3.5-flash-lite",
    "gemini-3.1-flash-lite",
    "gemini-2.5-flash-lite",
    "gemini-2.5-flash",
    "gemini-2.0-flash",
    "gemini-2.0-flash-lite",
    "gemini-3.6-flash",
    "gemini-3.8-flash",
    "gemini-4-hydrogen",
]


def _get_mt_client() -> httpx.AsyncClient:
    global _MT_CLIENT
    if _MT_CLIENT is None or _MT_CLIENT.is_closed:
        _MT_CLIENT = httpx.AsyncClient(
            timeout=httpx.Timeout(14.0, connect=6.0),
            limits=httpx.Limits(max_connections=16, max_keepalive_connections=10, keepalive_expiry=55.0),
            headers={"User-Agent": "Mozilla/5.0"},
        )
    return _MT_CLIENT


def _gemini_gen_config(model_name: str, temperature: float = 0.22) -> types.GenerateContentConfig:
    """Cấu hình sinh JSON tối ưu độ trễ cho từng thế hệ Gemini (3.5-lite/3.6 dùng MINIMAL, 3.8/4 dùng LOW tránh 400)."""
    cfg: dict = dict(
        response_mime_type="application/json",
        response_schema=SCHEMA,
    )
    m = (model_name or "").lower()
    # Gemini 3.5+ / 3.6+ / 3.8+ / 4.x đã ngừng dùng temperature; chỉ gửi cho bản 2.0 / 2.5 / 3.1
    if "2.0" in m or "2.5" in m or "3.1" in m:
        cfg["temperature"] = temperature

    budget = config.GEMINI_THINKING_BUDGET
    if budget is not None:
        cfg["thinking_config"] = types.ThinkingConfig(thinking_budget=budget)
    elif "2.5-flash" in m and "lite" not in m:
        cfg["thinking_config"] = types.ThinkingConfig(thinking_budget=0)
    elif any(k in m for k in ("3.8-flash", "3.7-flash", "gemini-4")):
        cfg["thinking_config"] = types.ThinkingConfig(thinking_level="LOW")
    elif "3." in m:
        cfg["thinking_config"] = types.ThinkingConfig(thinking_level="MINIMAL")
    return types.GenerateContentConfig(**cfg)

_HALLUCINATION_RE_STRS = (
    "amara.org", "subtitles by", "优优独播剧场", "字幕由", "字幕提供",
    "thank you for watching", "thanks for watching", "请不吝点赞", "订阅我的频道",
)

_HIST_MARKERS = (
    "唐朝", "宋朝", "明朝", "大唐", "大明", "穿越", "重生", "修仙", "宗门", "夫子",
    "银两", "银子", "银锭", "铜钱", "主事", "掌柜", "公子", "小姐", "大人", "陛下",
    "皇上", "王爷", "将军", "师父", "师尊", "弟子", "客栈", "江湖", "武功", "老子",
    "老夫", "本宫", "本王", "妾身", "杀身之祸", "朝廷", "县令", "书院",
)
_MALE_SELF = ("老子", "老夫", "小爷", "爷爷我", "小生", "在下", "本王", "本座", "本少")
_FEMALE_SELF = ("老娘", "本宫", "妾身", "本小姐", "本姑娘", "奴家")


class GeminiError(Exception):
    pass


def reset_cooldown() -> None:
    _model_cooldown.clear()


def _candidate_gemini_models() -> list[str]:
    now = time.time()
    preferred = config.get_gemini_model()
    ordered = [preferred] + [m for m in GEMINI_MODEL_CHAIN if m != preferred]
    return [m for m in ordered if now >= _model_cooldown.get(m, 0.0)]


def gemini_in_cooldown() -> bool:
    return len(_candidate_gemini_models()) == 0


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


def client() -> genai.Client:
    global _client, _client_key
    key = config.get_gemini_key()
    if not key:
        raise GeminiError("Chưa cấu hình GEMINI_API_KEY.")
    if _client is None or _client_key != key:
        _client = genai.Client(
            api_key=key,
            http_options=types.HttpOptions(retry_options=types.HttpRetryOptions(attempts=1)),
        )
        _client_key = key
        _model_cooldown.clear()
    return _client


def _prompt(duration: float, target: str, context: list[dict], title: str | None) -> str:
    tgt = LANG_NAMES.get(target, target)
    ctx = "\n".join(f"- {c['text']} => {c['tr']}" for c in context[-6:]) or "(none)"
    viet = (
        "\nVietnamese ('vi'): natural, expressive film-dubbing speech (NO stiff literal translation). "
        "Lip-sync budget: ~4.0–4.6 syllables/sec to match [start, end] tightly. "
        "Authentic pronouns (ta/ngươi, huynh/đệ, công tử/tiểu thư for historical/anime; anh/em, tôi/cậu for modern); Chinese names in Hán-Việt."
        if target == "vi" else ""
    )
    return f"""Lip-sync film dubbing transcriber & translator. Audio clip: {duration:.2f}s{f' from "{title}"' if title else ''} (may start/end mid-sentence).
Rules:
1. Detect spoken language (Vietnamese name in "language").
2. Transcribe ONLY spoken dialogue/narration/interjections/whispers/shouts ("is_singing": false).
3. SKIP ALL singing, song lyrics, OST/background vocals, chorus, humming (omit or mark "is_singing": true). If speech occurs over a song, transcribe ONLY speech. If no speech, return segments: [].
4. Timestamps [start, end] in [0, {duration:.2f}], accurate to 0.05s (mouth open → close), non-overlapping, chronological. Split pauses >0.35s into 1.0–3.8s clauses (<=12 words).
5. Translate concisely into lip-synced {tgt} matching [start, end].{viet}
6. Set speaker gender (male/female/unknown) and tone (normal/calm/excited/angry/sad/whisper/narrator).
Context:
{ctx}"""


async def _gemini_transcribe_translate(audio_mp3: bytes, duration: float, target: str,
                                       context: list[dict], title: str | None) -> dict:
    import time

    candidates = _candidate_gemini_models()
    if not candidates:
        raise GeminiError("Tất cả mô hình Gemini hiện đã hết hạn mức tạm thời.")

    contents = [types.Part.from_bytes(data=audio_mp3, mime_type="audio/mp3"),
                _prompt(duration, target, context, title)]
    last = None
    for model_name in candidates:
        gen_cfg = _gemini_gen_config(model_name, temperature=0.22)

        try:
            resp = await asyncio.wait_for(
                client().aio.models.generate_content(
                    model=model_name, contents=contents,
                    config=gen_cfg),
                timeout=38)
            data = json.loads(resp.text or "{}")
            cleaned = []
            for s in data.get("segments") or []:
                raw_txt = str(s.get("text") or "")
                raw_tr = str(s.get("translation") or "")
                if _is_singing_or_non_speech(raw_txt, raw_tr, bool(s.get("is_singing"))):
                    continue
                txt = _strip_music_symbols(raw_txt)
                tr = _strip_music_symbols(raw_tr)
                if not tr or _is_pure_non_speech_label(txt, tr):
                    continue
                s = dict(s)
                s["text"] = txt
                s["translation"] = tr
                cleaned.append(s)
            data["segments"] = cleaned
            data["engine"] = "gemini"
            return data
        except errors.ClientError as e:
            last = e
            now = time.time()
            err_txt = str(e)
            if e.code == 400 and ("API_KEY_INVALID" in err_txt or "API key not valid" in err_txt):
                # Nếu khoá UI nhập nhầm bị lỗi trong khi máy chủ có khoá .env hợp lệ → tự khôi phục khoá hợp lệ từ máy chủ
                env_key = os.getenv("GEMINI_API_KEY") or os.getenv("GOOGLE_API_KEY")
                cur_key = config.get_gemini_key()
                if env_key and cur_key != env_key:
                    log.warning("Khoá Gemini trên giao diện không hợp lệ → tự khôi phục khoá hợp lệ từ máy chủ")
                    config.save_runtime(gemini_api_key="")
                    continue
                raise GeminiError("Khoá Gemini API không hợp lệ. Vui lòng kiểm tra lại khoá trong Cấu hình.") from e
            if e.code in (400, 404):
                log.warning("Mô hình %s không khả dụng (%s) → chuyển mô hình kế tiếp", model_name, e.code)
                _model_cooldown[model_name] = now + 86400
                if model_name == config.get_gemini_model() and model_name != "gemini-3.5-flash-lite":
                    config.save_runtime(gemini_model="gemini-3.5-flash-lite")
                continue
            if e.code == 429:
                cool = 1800 if ("PerDay" in err_txt or "FreeTier" in err_txt or "exceeded your current quota" in err_txt) else 45
                _model_cooldown[model_name] = now + cool
                log.warning("Mô hình %s chạm giới hạn 429 (nghỉ %ds) → thử mô hình Gemini kế tiếp", model_name, cool)
                continue
            raise GeminiError(f"Gemini từ chối yêu cầu ({e.code}): {e.message}") from e
        except (errors.ServerError, asyncio.TimeoutError, json.JSONDecodeError) as e:
            last = e
            _model_cooldown[model_name] = time.time() + 90
            log.warning("Mô hình %s tạm bận (%s) → thử mô hình kế tiếp", model_name, e)
            continue
    raise GeminiError(f"Gemini hết hạn mức hoặc tạm bận trên tất cả mô hình: {last}")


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
    import re
    t = re.sub(r"[♪♫🎵🎶🎤🎧]+", " ", str(text or ""))
    t = re.sub(r"\s+", " ", t).strip()
    return t


def _is_pure_non_speech_label(txt: str, tr: str) -> bool:
    import re
    for raw in (tr, txt):
        cleaned = re.sub(r"^[\[\(\{<«\"'*\-\s]+|[\]\)\}>»\"'*\-\s.!?,;:]+$", "", (raw or "").strip()).lower()
        if cleaned and cleaned in _NON_SPEECH_EXACT:
            return True
    return False


def _is_singing_or_non_speech(raw_txt: str, raw_tr: str = "", is_singing: bool = False) -> bool:
    """Lọc bỏ hoàn toàn đoạn hát / nhạc hát nền / lời bài hát để giữ nguyên âm nhạc gốc, không dịch và không thuyết minh."""
    if is_singing:
        return True
    for raw in (raw_txt, raw_tr):
        s = str(raw or "")
        if not s:
            continue
        if any(ch in s for ch in _MUSIC_NOTE_CHARS):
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
) -> dict:
    """Dịch trực tiếp một đoạn video YouTube [start_s, end_s] bằng Google Gemini Native YouTube API
    (không cần tải luồng googlevideo, hoạt động 100% ổn định trên mọi IP máy chủ đám mây).
    """
    import time

    dur = max(1.0, float(end_s) - float(start_s))
    candidates = _candidate_gemini_models()
    if not candidates:
        raise GeminiError("Tất cả mô hình Gemini hiện đã hết hạn mức tạm thời.")

    tgt = LANG_NAMES.get(target, target)
    ctx = "\n".join(f"- {c['text']} => {c['tr']}" for c in context[-6:]) or "(none)"
    viet = (
        "\nVietnamese ('vi'): natural, expressive film-dubbing speech. "
        "Lip-sync budget: ~4.0–4.6 syllables/sec matching [start, end] tightly; Chinese names in Hán-Việt."
        if target == "vi" else ""
    )
    prompt = f"""Lip-sync film dubbing transcriber & translator for this {dur:.1f}s YouTube clip ({start_s:.1f}s–{end_s:.1f}s{f' of "{title}"' if title else ''}).
Rules:
1. Detect spoken language (Vietnamese name in "language").
2. Transcribe ONLY spoken dialogue/narration ("is_singing": false).
3. SKIP ALL singing, song lyrics, OST/background vocals, chorus, humming (omit or mark "is_singing": true). If speech occurs over music, transcribe ONLY speech. If no speech, return segments: [].
4. Timestamps [start, end] RELATIVE to clip start (0.0 to {dur:.1f}), accurate to 0.05s (mouth open → close), non-overlapping, chronological. Split pauses >0.35s into 1.0–4.0s clauses.
5. Translate concisely into lip-synced {tgt} matching [start, end].{viet}
6. Set speaker gender (male/female/unknown) and tone (normal/calm/excited/angry/sad/whisper/narrator).
Context:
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
    last = None
    for model_name in candidates:
        gen_cfg = _gemini_gen_config(model_name, temperature=0.2)

        try:
            resp = await asyncio.wait_for(
                client().aio.models.generate_content(
                    model=model_name, contents=contents,
                    config=gen_cfg),
                timeout=44,
            )
            data = json.loads(resp.text or "{}")
            if isinstance(data, list):
                data = data[0] if data and isinstance(data[0], dict) else {}
            raw_segs = data.get("segments") or []

            # Chuẩn hoá mốc thời gian: xử lý mượt cả khi Gemini trả mốc tương đối (0..dur) lẫn mốc tuyệt đối (start_s..end_s)
            abs_votes = sum(1 for s in raw_segs if float(s.get("start", 0)) >= start_s - 0.8)
            use_abs = start_s >= 5.0 and len(raw_segs) > 0 and abs_votes >= max(1, len(raw_segs) // 2) and any(
                float(s.get("end", 0)) > dur + 1.5 for s in raw_segs
            )

            cleaned = []
            for s in raw_segs:
                raw_txt = str(s.get("text") or "")
                raw_tr = str(s.get("translation") or "")
                if _is_singing_or_non_speech(raw_txt, raw_tr, bool(s.get("is_singing"))):
                    continue
                txt = _strip_music_symbols(raw_txt)
                tr = _strip_music_symbols(raw_tr)
                if not tr or tr.lower() == target.lower() or tr.lower() == LANG_NAMES.get(target, "").lower():
                    continue
                if _is_pure_non_speech_label(txt, tr):
                    continue
                st = float(s.get("start", 0)) - (start_s if use_abs else 0.0)
                en = float(s.get("end", st + 2.0)) - (start_s if use_abs else 0.0)
                if en <= 0.05 or st >= dur - 0.05:
                    continue
                st = max(0.0, min(dur - 0.3, st))
                en = max(st + 0.35, min(dur, en))
                cleaned.append({
                    "start": round(st, 2),
                    "end": round(en, 2),
                    "text": txt,
                    "translation": tr,
                    "gender": s.get("gender") if s.get("gender") in ("male", "female") else "unknown",
                    "tone": s.get("tone") or "normal",
                })

            lang_val = data.get("language") or ""
            lang_label = VI_LANG_LABELS.get(lang_val.lower(), lang_val) if lang_val else ""
            return {"language": lang_label, "segments": cleaned, "engine": "gemini"}
        except errors.ClientError as e:
            last = e
            now = time.time()
            err_txt = str(e)
            if e.code == 400 and ("API_KEY_INVALID" in err_txt or "API key not valid" in err_txt):
                env_key = os.getenv("GEMINI_API_KEY") or os.getenv("GOOGLE_API_KEY")
                cur_key = config.get_gemini_key()
                if env_key and cur_key != env_key:
                    config.save_runtime(gemini_api_key="")
                    continue
                raise GeminiError("Khoá Gemini API không hợp lệ. Vui lòng kiểm tra lại khoá trong Cấu hình.") from e
            if e.code in (400, 404):
                _model_cooldown[model_name] = now + 86400
                continue
            if e.code == 429:
                cool = 1800 if ("PerDay" in err_txt or "FreeTier" in err_txt or "exceeded your current quota" in err_txt) else 45
                _model_cooldown[model_name] = now + cool
                continue
            raise GeminiError(f"Gemini từ chối yêu cầu ({e.code}): {e.message}") from e
        except (errors.ServerError, asyncio.TimeoutError, json.JSONDecodeError) as e:
            last = e
            _model_cooldown[model_name] = time.time() + 90
            continue
    raise GeminiError(f"Gemini không xử lý được video YouTube này trên tất cả mô hình: {last}")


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
    mono = (0.5 * (pcm_stereo[:, 0] + pcm_stereo[:, 1])).astype(np.float32)
    target_len = int(round(len(mono) * 16000 / config.SAMPLE_RATE))
    if target_len <= 0:
        return np.zeros(0, dtype=np.float32)
    x_old = np.linspace(0.0, 1.0, len(mono), endpoint=False)
    x_new = np.linspace(0.0, 1.0, target_len, endpoint=False)
    return np.interp(x_new, x_old, mono).astype(np.float32)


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


def _is_hallucination(text: str, rms: float, no_speech_prob: float) -> bool:
    t = _strip_music_symbols(text).strip().lower()
    if not t:
        return True
    if _is_pure_non_speech_label(t, t):
        return True
    if rms < 0.008 and no_speech_prob > 0.90:
        return True
    if rms < 0.018 and any(h in t for h in _HALLUCINATION_RE_STRS):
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
                no_speech_threshold=0.72,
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
                no_speech_threshold=0.72,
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
                no_speech_threshold=0.72,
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
        if raw_s["nsp"] > 0.72:
            continue
        st0 = max(0.0, min(raw_s["start"], duration))
        en0 = max(st0 + 0.25, min(raw_s["end"], duration))
        sl_check = mono_16k[int(st0 * 16000): int(en0 * 16000)]
        rms_check = float(np.sqrt(np.mean(sl_check * sl_check))) if len(sl_check) else 0.0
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


def _polish_vi_dub(tr: str, src_text: str, is_historical: bool) -> str:
    """Biên tập nhẹ câu dịch máy sang văn phong nói thuyết minh tiếng Việt uyển chuyển, có nhịp thở tự nhiên."""
    import re
    s = (tr or "").strip()
    if not s:
        return s

    replacements = [
        (r"\bthậm chí còn không thể\b", "còn chẳng"),
        (r"\bthậm chí không thể\b", "còn chẳng"),
        (r"\bthậm chí còn không\b", "còn chẳng"),
        (r"\bkhông thể chữa khỏi\b", "không chữa nổi"),
        (r"\bdu hành xuyên thời gian\b", "xuyên không"),
        (r"\btrước khi du hành thời gian\b", "trước lúc xuyên không"),
        (r"\bMay mắn thay,\s*", "May mà "),
        (r"\bTuy nhiên,\s*", "Thế nhưng, "),
        (r"\bVì vậy,\s*", "Nên là "),
        (r"\bDo đó,\s*", "Bởi thế, "),
        (r"\bNói cách khác,\s*", "Nói thẳng ra, "),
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
        (r"\b(nghĩ|nói|biết|thấy|tưởng|nghe|sợ|tin)\s+rằng\b", r"\1"),
    ]
    for pat, rep in replacements:
        s = re.sub(pat, rep, s, flags=re.IGNORECASE if pat[2:3].islower() else 0)

    if "老子" in src_text:
        s = re.sub(r"\btôi\b", "lão tử", s)
        s = re.sub(r"\bTôi\b", "Lão tử", s)

    if is_historical:
        s = re.sub(r"(?<!người )(?<!kết )(?<!tình )\bbạn\b(?! bè)(?! hữu)(?! đồng hành)", "ngươi", s)
        s = re.sub(r"^Bạn\b(?! bè)", "Ngươi", s)
        s = re.sub(r"([.?!…]\s+)Bạn\b(?! bè)", r"\1Ngươi", s)

    # Nếu câu dịch dài > 14 từ mà chưa có dấu phẩy ngắt hơi, thêm dấu phẩy mềm trước liên từ nói để TTS đọc đỡ cứng
    words = s.split()
    if len(words) >= 14 and "," not in s and ";" not in s and "…" not in s:
        s = re.sub(r"\s+(nhưng|nên|mà|rồi|vì|khi|nếu|tuy)\s+", r", \1 ", s, count=1)

    s = re.sub(r"\s+", " ", s).strip()
    return s


async def _free_translate_lines(
    texts: list[str],
    target: str,
    *,
    is_historical: bool = False,
) -> list[str]:
    if not texts:
        return []
    tl = TranslateTargetCode.get(target, target)
    prepped = [_preprocess_source_for_mt(t) for t in texts]
    joined = "\n".join(prepped)
    raw_out: list[str] = []
    hc = _get_mt_client()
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
            pi = ri.json()[0]
            raw_out.append((pi[0] if isinstance(pi, list) else str(pi)).strip())

    if target == "vi":
        return [_polish_vi_dub(tr, src, is_historical) for tr, src in zip(raw_out, texts)]
    return raw_out


async def _whisper_transcribe_translate(
    audio_mp3: bytes,
    pcm_stereo: np.ndarray | None,
    duration: float,
    target: str,
    context: list[dict] | None = None,
    title: str | None = None,
) -> dict:
    if pcm_stereo is None and audio_mp3:
        from . import media
        pcm_stereo = await media.decode_audio(audio_mp3)
    prev_prompt = " ".join(c.get("text", "") for c in (context or [])[-2:])
    lang_label, items = await asyncio.to_thread(_whisper_run, pcm_stereo, duration, prev_prompt)
    if not items:
        return {"language": lang_label, "segments": [], "engine": "whisper"}

    corpus = " ".join([title or ""] + [c.get("text", "") for c in (context or [])] + [it["text"] for it in items])
    is_hist = any(m in corpus for m in _HIST_MARKERS)
    trs = await _free_translate_lines([it["text"] for it in items], target, is_historical=is_hist)
    for it, tr in zip(items, trs):
        it["translation"] = tr or it["text"]
    return {"language": lang_label, "segments": items, "engine": "whisper"}


async def transcribe_translate(audio_mp3: bytes, duration: float, target: str,
                               context: list[dict], title: str | None,
                               engine: str = "auto",
                               pcm_stereo: np.ndarray | None = None) -> dict:
    has_key = bool(config.get_gemini_key())
    # Trên Render Free 512MB: nếu đã có GEMINI_API_KEY thì KHÔNG tự nạp Whisper (~290MB RAM) khi Gemini chỉ quá tải tạm thời
    # vì nạp Whisper sẽ làm tràn giới hạn 512MB RAM khiến máy chủ bị Render khởi động lại, mất toàn bộ phiên đang xem!
    allow_whisper_fallback = whisper_available() and (not config._IS_RENDER or config.ALLOW_RENDER_WHISPER_FALLBACK)
    in_cooldown = gemini_in_cooldown() and engine == "auto" and allow_whisper_fallback
    use_gemini = (engine == "gemini") or (engine == "auto" and has_key and not in_cooldown)
    if use_gemini:
        try:
            return await _gemini_transcribe_translate(audio_mp3, duration, target, context, title)
        except Exception as e:
            if engine == "auto" and allow_whisper_fallback:
                log.warning("Gemini gặp lỗi (%s) → tự động chuyển sang Whisper dự phòng", e)
                return await _whisper_transcribe_translate(audio_mp3, pcm_stereo, duration, target, context, title)
            # Nếu toàn bộ mô hình Gemini vừa chạm giới hạn phút ngắn, chờ ngắn rồi thử lại 1 lượt thay vì làm tràn RAM máy chủ
            if has_key and config._IS_RENDER and "429" in str(e):
                await asyncio.sleep(3.0)
                return await _gemini_transcribe_translate(audio_mp3, duration, target, context, title)
            raise
    if not whisper_available():
        raise GeminiError("Chưa cấu hình GEMINI_API_KEY và máy chủ chưa cài faster-whisper.")
    return await _whisper_transcribe_translate(audio_mp3, pcm_stereo, duration, target, context, title)


_TITLE_CACHE: dict[tuple[str, str], str | None] = {}


async def translate_title(title: str | None, target: str = "vi") -> str | None:
    """Dịch nhanh tiêu đề video gốc sang tiếng Việt (hoặc ngôn ngữ đích) để hiển thị ngay bên cạnh tiêu đề gốc."""
    raw = (title or "").strip()
    if not raw or len(raw) < 2 or raw.lower().startswith(("http://", "https://")) or raw == "Đang lấy thông tin…":
        return None
    tl = "zh-CN" if target == "zh" else (target or "vi")
    key = (raw, tl)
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
