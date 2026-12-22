"""Lồng tiếng bằng BytePlus Speech / Volcengine TTS chính thức (giọng BV gốc CapCut),
Microsoft Edge Neural TTS, Google Translate TTS (Chị Google) & xử lý âm sắc chuẩn phòng thu:
54 giọng thuyết minh gồm bộ 41 giọng dịch CapCut AI (đầy đủ mã BV & BigTTS) cùng 6 giọng Nữ và 7 giọng Nam.
"""
import asyncio
import base64
import json
import logging
import math
import re
import time
import uuid

import edge_tts
import httpx
import numpy as np

from . import config, media

log = logging.getLogger("dichphim.tts")
SR = media.SR
VSR = media.VOICE_SR  # 24kHz mono gốc của Edge TTS / BytePlus & đầu ra voice_*.mp3 (nhẹ hơn 3.7x!)

# Giới hạn kết nối WebSocket tới Bing TTS & HTTP keep-alive tới BytePlus TTS (nhẹ RAM trên Render Free)
_WS_SEM = asyncio.Semaphore(8 if config._IS_RENDER else 16)
_BP_SEM = asyncio.Semaphore(6 if config._IS_RENDER else 10)
_BP_CLIENT: httpx.AsyncClient | None = None
_GTTS_CLIENT: httpx.AsyncClient | None = None
_BP_SPEAKER_COOLDOWN: dict[str, float] = {}
_BP_AUTH_COOLDOWN_UNTIL: float = 0.0
_PREVIEW_CACHE: dict[tuple[str, str, float], bytes] = {}
_PREVIEW_CACHE_MAX = 20 if config._IS_RENDER else 120
GTTS_MARKER = "__gtts__"
_BP_FIXED_APP_KEY = "aGjiRDfUWi"

_BP_LANG_MAP = {
    "vi": "vi", "en": "en", "zh": "zh-cn", "ja": "ja", "ko": "ko",
    "th": "th", "id": "id", "fr": "fr", "es": "es",
}
_BP_EMOTION_MAP = {
    "angry": "angry",
    "sad": "sad",
    "excited": "happy",
    "calm": "calm",
}


def reset_byteplus_state() -> None:
    """Xoá bộ đệm nghe thử & cooldown BytePlus khi chủ web vừa cập nhật cấu hình API."""
    global _BP_AUTH_COOLDOWN_UNTIL
    _BP_AUTH_COOLDOWN_UNTIL = 0.0
    _BP_SPEAKER_COOLDOWN.clear()
    _PREVIEW_CACHE.clear()

VOICES = {
    "vi": {"female": "vi-VN-HoaiMyNeural", "male": "vi-VN-NamMinhNeural"},
    "en": {"female": "en-US-AriaNeural", "male": "en-US-GuyNeural"},
    "zh": {"female": "zh-CN-XiaoxiaoNeural", "male": "zh-CN-YunxiNeural"},
    "ja": {"female": "ja-JP-NanamiNeural", "male": "ja-JP-KeitaNeural"},
    "ko": {"female": "ko-KR-SunHiNeural", "male": "ko-KR-InJoonNeural"},
    "th": {"female": "th-TH-PremwadeeNeural", "male": "th-TH-NiwatNeural"},
    "id": {"female": "id-ID-GadisNeural", "male": "id-ID-ArdiNeural"},
    "fr": {"female": "fr-FR-DeniseNeural", "male": "fr-FR-HenriNeural"},
    "es": {"female": "es-ES-ElviraNeural", "male": "es-ES-AlvaroNeural"},
}

# Bộ 54 giọng thuyết minh tiếng Việt (6 giọng nữ + 7 giọng nam + 41 giọng dịch CapCut AI / TikTok)
VOICE_PRESETS: dict[str, dict] = {
    # --- 6 giọng Nữ ---
    "hoaimy": {
        "id": "hoaimy", "gender": "female", "voice": "vi-VN-HoaiMyNeural",
        "base_pitch": 0, "base_rate": 0, "ai_fx": None,
        "label": "Hoài My · Chuẩn Việt (Mượt mà)",
        "short_label": "Hoài My · Chuẩn Việt",
    },
    "hoaimy_soft": {
        "id": "hoaimy_soft", "gender": "female", "voice": "vi-VN-HoaiMyNeural",
        "base_pitch": -2, "base_rate": -4, "ai_fx": None,
        "label": "Hoài My · Dịu dàng, truyền cảm",
        "short_label": "Hoài My · Dịu dàng",
    },
    "hoaimy_young": {
        "id": "hoaimy_young", "gender": "female", "voice": "vi-VN-HoaiMyNeural",
        "base_pitch": 5, "base_rate": 3, "ai_fx": None,
        "label": "Hoài My · Trẻ trung, trong sáng",
        "short_label": "Hoài My · Trẻ trung",
    },
    "ava_multi": {
        "id": "ava_multi", "gender": "female", "voice": "en-US-AvaMultilingualNeural",
        "base_pitch": 0, "base_rate": -2, "ai_fx": None,
        "label": "Ava · Nữ biểu cảm tự nhiên",
        "short_label": "Ava · Biểu cảm",
    },
    "emma_multi": {
        "id": "emma_multi", "gender": "female", "voice": "en-US-EmmaMultilingualNeural",
        "base_pitch": 0, "base_rate": 0, "ai_fx": None,
        "label": "Emma · Nữ đối thoại tươi vui",
        "short_label": "Emma · Tươi vui",
    },
    "thalita_multi": {
        "id": "thalita_multi", "gender": "female", "voice": "pt-BR-ThalitaMultilingualNeural",
        "base_pitch": -1, "base_rate": -2, "ai_fx": None,
        "label": "Thalita · Nữ trầm ấm, điện ảnh",
        "short_label": "Thalita · Trầm ấm",
    },
    # --- 7 giọng Nam ---
    "namminh": {
        "id": "namminh", "gender": "male", "voice": "vi-VN-NamMinhNeural",
        "base_pitch": 0, "base_rate": 0, "ai_fx": None,
        "label": "Nam Minh · Chuẩn Việt (Thuyết minh)",
        "short_label": "Nam Minh · Chuẩn Việt",
    },
    "namminh_deep": {
        "id": "namminh_deep", "gender": "male", "voice": "vi-VN-NamMinhNeural",
        "base_pitch": -5, "base_rate": -4, "ai_fx": None,
        "label": "Nam Minh · Trầm ấm, cổ trang",
        "short_label": "Nam Minh · Trầm ấm",
    },
    "namminh_young": {
        "id": "namminh_young", "gender": "male", "voice": "vi-VN-NamMinhNeural",
        "base_pitch": 5, "base_rate": 3, "ai_fx": None,
        "label": "Nam Minh · Trẻ trung, linh hoạt",
        "short_label": "Nam Minh · Trẻ trung",
    },
    "andrew_multi": {
        "id": "andrew_multi", "gender": "male", "voice": "en-US-AndrewMultilingualNeural",
        "base_pitch": 0, "base_rate": -2, "ai_fx": None,
        "label": "Andrew · Nam ấm áp, kể chuyện",
        "short_label": "Andrew · Kể chuyện",
    },
    "brian_multi": {
        "id": "brian_multi", "gender": "male", "voice": "en-US-BrianMultilingualNeural",
        "base_pitch": 0, "base_rate": 0, "ai_fx": None,
        "label": "Brian · Nam gần gũi, đời thường",
        "short_label": "Brian · Đời thường",
    },
    "william_multi": {
        "id": "william_multi", "gender": "male", "voice": "en-AU-WilliamMultilingualNeural",
        "base_pitch": -2, "base_rate": -2, "ai_fx": None,
        "label": "William · Nam trầm lịch lãm",
        "short_label": "William · Lịch lãm",
    },
    "hyunsu_multi": {
        "id": "hyunsu_multi", "gender": "male", "voice": "ko-KR-HyunsuMultilingualNeural",
        "base_pitch": 0, "base_rate": 0, "ai_fx": None,
        "label": "Hyunsu · Nam phim Hàn mượt mà",
        "short_label": "Hyunsu · Phim Hàn",
    },
    # ==================== BỘ 41 GIỌNG DỊCH CAPCUT AI (ĐẦY ĐỦ MÃ BV & BIGTTS) ====================
    # --- Nhóm 1: Giọng BV CapCut Gốc & Phổ Biến (10 giọng) ---
    "capcut_energetic": {
        "id": "capcut_energetic", "gender": "ai", "group": "Giọng BV CapCut Gốc",
        "bv_code": "BV074_streaming", "bv_tag": "BV074",
        "voice": "vi-VN-HoaiMyNeural", "base_pitch": 6, "base_rate": 10, "ai_fx": "bright",
        "label": "CapCut · BV074 · Cô Gái Hoạt Ngôn (BV074_streaming)",
        "short_label": "CapCut · BV074 · Cô Gái Hoạt Ngôn",
    },
    "capcut_confident_guy": {
        "id": "capcut_confident_guy", "gender": "ai", "group": "Giọng BV CapCut Gốc",
        "bv_code": "BV075_streaming", "bv_tag": "BV075",
        "voice": "vi-VN-NamMinhNeural", "base_pitch": 3, "base_rate": 7, "ai_fx": "crisp",
        "label": "CapCut · BV075 · Thanh Niên Tự Tin (BV075_streaming)",
        "short_label": "CapCut · BV075 · Thanh Niên Tự Tin",
    },
    "capcut_sweet": {
        "id": "capcut_sweet", "gender": "ai", "group": "Giọng BV CapCut Gốc",
        "bv_code": "BV421_vivn_streaming", "bv_tag": "BV421",
        "voice": "vi-VN-HoaiMyNeural", "base_pitch": 3, "base_rate": -2, "ai_fx": "sweet",
        "label": "CapCut · BV421 · Nhỏ Ngọt Ngào (BV421_vivn_streaming)",
        "short_label": "CapCut · BV421 · Nhỏ Ngọt Ngào",
    },
    "capcut_alex_dai_de": {
        "id": "capcut_alex_dai_de", "gender": "ai", "group": "Giọng BV CapCut Gốc",
        "bv_code": "BV560_streaming", "bv_tag": "BV560",
        "voice": "en-AU-WilliamMultilingualNeural", "base_pitch": -5, "base_rate": -2, "ai_fx": "trailer",
        "label": "CapCut · BV560 · Alex Đại Đế / Anh Dũng (BV560_streaming)",
        "short_label": "CapCut · BV560 · Alex Đại Đế",
    },
    "capcut_chi_mai": {
        "id": "capcut_chi_mai", "gender": "ai", "group": "Giọng BV CapCut Gốc",
        "bv_code": "BV562_streaming", "bv_tag": "BV562",
        "voice": "vi-VN-HoaiMyNeural", "base_pitch": 4, "base_rate": 4, "ai_fx": "bright",
        "label": "CapCut · BV562 · Chí Mai (BV562_streaming)",
        "short_label": "CapCut · BV562 · Chí Mai",
    },
    "capcut_nu_pho_thong": {
        "id": "capcut_nu_pho_thong", "gender": "ai", "group": "Giọng BV CapCut Gốc",
        "bv_code": "vi_female_huong", "bv_tag": "vi_huong",
        "voice": "vi-VN-HoaiMyNeural", "base_pitch": 0, "base_rate": 2, "ai_fx": "crisp",
        "label": "CapCut · vi_female_huong · Giọng Nữ Phổ Thông",
        "short_label": "CapCut · Nữ Phổ Thông (huong)",
    },
    "capcut_chibi": {
        "id": "capcut_chibi", "gender": "ai", "group": "Giọng BV CapCut Gốc",
        "bv_code": "BV074_streaming_dsp", "bv_tag": "BV074-DSP",
        "voice": "vi-VN-HoaiMyNeural", "base_pitch": 8, "base_rate": 4, "ai_fx": "chibi",
        "label": "CapCut · BV074-DSP · Giọng Bé Chibi (BV074_streaming_dsp)",
        "short_label": "CapCut · BV074-DSP · Giọng Bé",
    },
    "capcut_viet_rung": {
        "id": "capcut_viet_rung", "gender": "ai", "group": "Giọng BV CapCut Gốc",
        "bv_code": "BV075_streaming_vibrato_dsp", "bv_tag": "BV075-VIB",
        "voice": "vi-VN-NamMinhNeural", "base_pitch": 4, "base_rate": 6, "ai_fx": "vibrato",
        "label": "CapCut · BV075-VIB · Việt Méo / Rung (BV075_streaming_vibrato_dsp)",
        "short_label": "CapCut · BV075-VIB · Việt Méo",
    },
    "capcut_kenny_quy": {
        "id": "capcut_kenny_quy", "gender": "ai", "group": "Giọng BV CapCut Gốc",
        "bv_code": "BV075_streaming_demon_dsp", "bv_tag": "BV075-DEMON",
        "voice": "vi-VN-NamMinhNeural", "base_pitch": -8, "base_rate": -6, "ai_fx": "demon",
        "label": "CapCut · BV075-DEMON · Kenny Đại Đế / Quỷ Việt (BV075_streaming_demon_dsp)",
        "short_label": "CapCut · BV075-DEMON · Quỷ Việt",
    },
    "ai_digital": {
        "id": "ai_digital", "gender": "ai", "group": "Giọng BV CapCut Gốc",
        "bv_code": "BV075_streaming_robot_dsp", "bv_tag": "BV075-ROBOT",
        "voice": "vi-VN-NamMinhNeural", "base_pitch": -2, "base_rate": 6, "ai_fx": "robot",
        "label": "CapCut · BV075-ROBOT · Robot VN (BV075_streaming_robot_dsp)",
        "short_label": "CapCut · BV075-ROBOT · Robot VN",
    },
    # --- Nhóm 2: Review Phim & BigTTS CapCut (8 giọng) ---
    "ai_review": {
        "id": "ai_review", "gender": "ai", "group": "Review Phim & BigTTS",
        "bv_code": "BV504_streaming", "bv_tag": "BV504",
        "voice": "vi-VN-NamMinhNeural", "base_pitch": 2, "base_rate": 11, "ai_fx": "review",
        "label": "CapCut · BV504 · Review Phim Hot (Nam tốc độ, cuốn)",
        "short_label": "CapCut · BV504 · Review Phim Hot",
    },
    "capcut_review_new": {
        "id": "capcut_review_new", "gender": "ai", "group": "Review Phim & BigTTS",
        "bv_code": "multi_female_richgirl_uranus_bigtts", "bv_tag": "BigTTS",
        "voice": "vi-VN-HoaiMyNeural", "base_pitch": 2, "base_rate": 12, "ai_fx": "review_fast",
        "label": "CapCut · BigTTS · Review Phim New (Nữ cuốn, nhịp nhanh)",
        "short_label": "CapCut · Review Phim New",
    },
    "capcut_review_2": {
        "id": "capcut_review_2", "gender": "ai", "group": "Review Phim & BigTTS",
        "bv_code": "multi_female_xyf04auto_uranus_bigtts", "bv_tag": "BigTTS",
        "voice": "en-US-AvaMultilingualNeural", "base_pitch": 0, "base_rate": 8, "ai_fx": "review",
        "label": "CapCut · BigTTS · Review Phim 2 (Nữ kể chuyện hồi hộp)",
        "short_label": "CapCut · Review Phim 2",
    },
    "capcut_review_3": {
        "id": "capcut_review_3", "gender": "ai", "group": "Review Phim & BigTTS",
        "bv_code": "multi_female_daqi_uranus_bigtts", "bv_tag": "BigTTS",
        "voice": "en-US-EmmaMultilingualNeural", "base_pitch": 3, "base_rate": 10, "ai_fx": "review_fast",
        "label": "CapCut · BigTTS · Review Phim 3 (Nữ sắc sảo, kịch tính)",
        "short_label": "CapCut · Review Phim 3",
    },
    "capcut_tieu_thu": {
        "id": "capcut_tieu_thu", "gender": "ai", "group": "Review Phim & BigTTS",
        "bv_code": "multi_female_stokie_uranus_bigtts", "bv_tag": "BigTTS",
        "voice": "vi-VN-HoaiMyNeural", "base_pitch": 5, "base_rate": 6, "ai_fx": "sarcastic",
        "label": "CapCut · BigTTS · Review Phim 4 / Tiểu Thư Kiêu Kỳ",
        "short_label": "CapCut · Review Phim 4",
    },
    "capcut_google": {
        "id": "capcut_google", "gender": "ai", "group": "Review Phim & BigTTS",
        "bv_code": None, "bv_tag": "gTTS",
        "voice": GTTS_MARKER, "base_pitch": 0, "base_rate": 0, "ai_fx": "gtts",
        "label": "CapCut · Chị Google (Huyền thoại TikTok)",
        "short_label": "CapCut · Chị Google",
    },
    "ai_multilingual": {
        "id": "ai_multilingual", "gender": "ai", "group": "Review Phim & BigTTS",
        "bv_code": "BV075_streaming", "bv_code_female": "BV074_streaming", "bv_tag": "BV074/075",
        "voice": "en-US-AndrewMultilingualNeural", "voice_female": "en-US-AvaMultilingualNeural",
        "base_pitch": 0, "base_rate": 2, "ai_fx": "crisp",
        "label": "CapCut · BV074/BV075 · AI Đa Vai Tự Phân Nam/Nữ",
        "short_label": "CapCut · BV074/075 · Đa Vai",
    },
    "capcut_sunny_idol": {
        "id": "capcut_sunny_idol", "gender": "ai", "group": "Review Phim & BigTTS",
        "bv_code": "multi_female_kiwi_uranus_bigtts", "bv_tag": "BigTTS",
        "voice": "en-US-EmmaMultilingualNeural", "base_pitch": 4, "base_rate": 7, "ai_fx": "bright",
        "label": "CapCut · BigTTS · Sunny Idol (Nữ rạng rỡ, vlog trẻ trung)",
        "short_label": "CapCut · Sunny Idol",
    },
    # --- Nhóm 3: Nữ CapCut · BV & BigTTS (7 giọng) ---
    "capcut_nhung_ngot": {
        "id": "capcut_nhung_ngot", "gender": "ai", "group": "Nữ CapCut · BV & BigTTS",
        "bv_code": "multi_female_yangguangnv_uranus_bigtts", "bv_tag": "BigTTS",
        "voice": "en-US-AvaMultilingualNeural", "base_pitch": 2, "base_rate": -3, "ai_fx": "sweet",
        "label": "CapCut · BigTTS · Ban Mai / Nhung Ngọt Ngào (Êm ái)",
        "short_label": "CapCut · Ban Mai / Nhung Ngọt",
    },
    "capcut_fangirl": {
        "id": "capcut_fangirl", "gender": "ai", "group": "Nữ CapCut · BV & BigTTS",
        "bv_code": "BV503_streaming", "bv_tag": "BV503",
        "voice": "vi-VN-HoaiMyNeural", "base_pitch": 7, "base_rate": 9, "ai_fx": "teen",
        "label": "CapCut · BV503 · Fangirl Hoạt Bát (BV503_streaming)",
        "short_label": "CapCut · BV503 · Fangirl",
    },
    "capcut_gai_moi_lon": {
        "id": "capcut_gai_moi_lon", "gender": "ai", "group": "Nữ CapCut · BV & BigTTS",
        "bv_code": "multi_female_peiqi_uranus_bigtts", "bv_tag": "BigTTS",
        "voice": "en-US-EmmaMultilingualNeural", "base_pitch": 5, "base_rate": 5, "ai_fx": "teen",
        "label": "CapCut · BigTTS · Giọng Gái Mới Lớn (Nữ teen trong sáng)",
        "short_label": "CapCut · Gái Mới Lớn",
    },
    "capcut_asmr": {
        "id": "capcut_asmr", "gender": "ai", "group": "Nữ CapCut · BV & BigTTS",
        "bv_code": "BV511_streaming", "bv_tag": "BV511",
        "voice": "en-US-AvaMultilingualNeural", "base_pitch": -2, "base_rate": -10, "ai_fx": "asmr",
        "label": "CapCut · BV511 · ASMR / Chill Girl (BV511_streaming)",
        "short_label": "CapCut · BV511 · ASMR Chill",
    },
    "capcut_ba_ngoai": {
        "id": "capcut_ba_ngoai", "gender": "ai", "group": "Nữ CapCut · BV & BigTTS",
        "bv_code": "BV138_streaming", "bv_tag": "BV138",
        "voice": "pt-BR-ThalitaMultilingualNeural", "base_pitch": -3, "base_rate": -9, "ai_fx": "elder_f",
        "label": "CapCut · BV138 · Bà Ngoại / Kể Chuyện Cổ Tích (BV138_streaming)",
        "short_label": "CapCut · BV138 · Kể Chuyện",
    },
    "capcut_ban_tin_1": {
        "id": "capcut_ban_tin_1", "gender": "ai", "group": "Nữ CapCut · BV & BigTTS",
        "bv_code": "multi_female_quanweinv_uranus_bigtts", "bv_tag": "BigTTS",
        "voice": "en-US-AvaMultilingualNeural", "base_pitch": 0, "base_rate": 4, "ai_fx": "news",
        "label": "CapCut · BigTTS · Bản Tin 1 (Nữ biên tập viên thời sự)",
        "short_label": "CapCut · Bản Tin 1",
    },
    "capcut_ban_tin_nu": {
        "id": "capcut_ban_tin_nu", "gender": "ai", "group": "Nữ CapCut · BV & BigTTS",
        "bv_code": "multi_female_sisi_uranus_bigtts", "bv_tag": "BigTTS",
        "voice": "vi-VN-HoaiMyNeural", "base_pitch": -1, "base_rate": 3, "ai_fx": "crisp",
        "label": "CapCut · BigTTS · Bản Tin Nữ (Nữ dẫn chương trình)",
        "short_label": "CapCut · Bản Tin Nữ",
    },
    # --- Nhóm 4: Nam CapCut · BV & BigTTS (9 giọng) ---
    "capcut_anh_dung": {
        "id": "capcut_anh_dung", "gender": "ai", "group": "Nam CapCut · BV & BigTTS",
        "bv_code": "BV510_streaming", "bv_tag": "BV510",
        "voice": "vi-VN-NamMinhNeural", "base_pitch": -3, "base_rate": 1, "ai_fx": "narrator",
        "label": "CapCut · BV510 · Anh Dũng (BV510_streaming · Nam mạnh mẽ)",
        "short_label": "CapCut · BV510 · Anh Dũng",
    },
    "capcut_nam_tram": {
        "id": "capcut_nam_tram", "gender": "ai", "group": "Nam CapCut · BV & BigTTS",
        "bv_code": "multi_male_felipe_uranus_bigtts", "bv_tag": "BigTTS",
        "voice": "vi-VN-NamMinhNeural", "base_pitch": -6, "base_rate": -5, "ai_fx": "warm",
        "label": "CapCut · BigTTS · Giọng Nam Trầm (Kể chuyện, tài liệu)",
        "short_label": "CapCut · Giọng Nam Trầm",
    },
    "capcut_warm_guy": {
        "id": "capcut_warm_guy", "gender": "ai", "group": "Nam CapCut · BV & BigTTS",
        "bv_code": "BV507_streaming", "bv_tag": "BV507",
        "voice": "en-US-AndrewMultilingualNeural", "base_pitch": -2, "base_rate": -2, "ai_fx": "warm",
        "label": "CapCut · BV507 · Chàng Trai Ấm Áp (BV507_streaming)",
        "short_label": "CapCut · BV507 · Chàng Trai Ấm Áp",
    },
    "capcut_funny": {
        "id": "capcut_funny", "gender": "ai", "group": "Nam CapCut · BV & BigTTS",
        "bv_code": "BV213_streaming", "bv_tag": "BV213",
        "voice": "vi-VN-NamMinhNeural", "base_pitch": 7, "base_rate": 12, "ai_fx": "bright",
        "label": "CapCut · BV213 · Thanh Niên Hài Hước / Drama (BV213_streaming)",
        "short_label": "CapCut · BV213 · Hài Hước",
    },
    "capcut_adam_bua": {
        "id": "capcut_adam_bua", "gender": "ai", "group": "Nam CapCut · BV & BigTTS",
        "bv_code": "BV433_streaming", "bv_tag": "BV433",
        "voice": "en-US-AndrewMultilingualNeural", "base_pitch": 2, "base_rate": 11, "ai_fx": "sarcastic",
        "label": "CapCut · BV433 · Adam Bựa / Quảng Cáo (BV433_streaming)",
        "short_label": "CapCut · BV433 · Adam Bựa",
    },
    "capcut_tong_tai": {
        "id": "capcut_tong_tai", "gender": "ai", "group": "Nam CapCut · BV & BigTTS",
        "bv_code": "BV452_streaming", "bv_tag": "BV452",
        "voice": "en-AU-WilliamMultilingualNeural", "base_pitch": -4, "base_rate": -4, "ai_fx": "deep_king",
        "label": "CapCut · BV452 · Tổng Tài Lạnh Lùng (BV452_streaming)",
        "short_label": "CapCut · BV452 · Tổng Tài",
    },
    "capcut_co_trang": {
        "id": "capcut_co_trang", "gender": "ai", "group": "Nam CapCut · BV & BigTTS",
        "bv_code": "BV540_streaming", "bv_tag": "BV540",
        "voice": "vi-VN-NamMinhNeural", "base_pitch": -4, "base_rate": -3, "ai_fx": "deep_king",
        "label": "CapCut · BV540 · Cổ Trang Kiếm Hiệp (BV540_streaming)",
        "short_label": "CapCut · BV540 · Cổ Trang",
    },
    "capcut_nam_han": {
        "id": "capcut_nam_han", "gender": "ai", "group": "Nam CapCut · BV & BigTTS",
        "bv_code": "BV072_streaming", "bv_tag": "BV072",
        "voice": "ko-KR-HyunsuMultilingualNeural", "base_pitch": 0, "base_rate": 0, "ai_fx": "warm",
        "label": "CapCut · BV072 · Soái Ca Phim Hàn (BV072_streaming)",
        "short_label": "CapCut · BV072 · Soái Ca",
    },
    "capcut_ong_lao": {
        "id": "capcut_ong_lao", "gender": "ai", "group": "Nam CapCut · BV & BigTTS",
        "bv_code": "BV029_streaming", "bv_tag": "BV029",
        "voice": "en-AU-WilliamMultilingualNeural", "base_pitch": -6, "base_rate": -8, "ai_fx": "elder_m",
        "label": "CapCut · BV029 · Ông Lão Kể Chuyện (BV029_streaming)",
        "short_label": "CapCut · BV029 · Ông Lão",
    },
    # --- Nhóm 5: MC, Bản Tin & Hiệu Ứng Đặc Biệt (7 giọng) ---
    "ai_studio": {
        "id": "ai_studio", "gender": "ai", "group": "MC, Bản Tin & Hiệu Ứng",
        "bv_code": "BV505_streaming", "bv_tag": "BV505",
        "voice": "vi-VN-HoaiMyNeural", "base_pitch": 1, "base_rate": 5, "ai_fx": "news",
        "label": "CapCut · BV505 · MC Phòng Thu Nữ (BV505_streaming)",
        "short_label": "CapCut · BV505 · MC Phòng Thu",
    },
    "capcut_nam_ban_tin": {
        "id": "capcut_nam_ban_tin", "gender": "ai", "group": "MC, Bản Tin & Hiệu Ứng",
        "bv_code": "multi_female_xinwenjieshuo_uranus_bigtts", "bv_tag": "BigTTS",
        "voice": "vi-VN-NamMinhNeural", "base_pitch": -1, "base_rate": 4, "ai_fx": "news",
        "label": "CapCut · BigTTS · Nam Bản Tin / MC Tự Tin",
        "short_label": "CapCut · Nam Bản Tin",
    },
    "capcut_phong_vien": {
        "id": "capcut_phong_vien", "gender": "ai", "group": "MC, Bản Tin & Hiệu Ứng",
        "bv_code": "multi_female_tianmeijieshuo_uranus_bigtts", "bv_tag": "BigTTS",
        "voice": "en-US-BrianMultilingualNeural", "base_pitch": 2, "base_rate": 9, "ai_fx": "reporter",
        "label": "CapCut · BigTTS · Phóng Viên Hiện Trường (Nhanh, rõ chữ)",
        "short_label": "CapCut · Phóng Viên",
    },
    "capcut_cartoon": {
        "id": "capcut_cartoon", "gender": "ai", "group": "MC, Bản Tin & Hiệu Ứng",
        "bv_code": "BV567_streaming_dsp", "bv_tag": "BV567-DSP",
        "voice": "vi-VN-NamMinhNeural", "base_pitch": 8, "base_rate": 8, "ai_fx": "cartoon",
        "label": "CapCut · BV567-DSP · Sóc Chuột / Hoạt Hình (BV567_streaming_dsp)",
        "short_label": "CapCut · BV567-DSP · Hoạt Hình",
    },
    "capcut_mystery": {
        "id": "capcut_mystery", "gender": "ai", "group": "MC, Bản Tin & Hiệu Ứng",
        "bv_code": "BV567_streaming_demon_dsp", "bv_tag": "BV567-DEMON",
        "voice": "vi-VN-NamMinhNeural", "base_pitch": -6, "base_rate": -8, "ai_fx": "mystery",
        "label": "CapCut · BV567-DEMON · Đêm Khuya Ma Mị (BV567_streaming_demon_dsp)",
        "short_label": "CapCut · BV567-DEMON · Ma Mị",
    },
    "capcut_trailer": {
        "id": "capcut_trailer", "gender": "ai", "group": "MC, Bản Tin & Hiệu Ứng",
        "bv_code": "BV568_streaming", "bv_tag": "BV568",
        "voice": "en-US-AndrewMultilingualNeural", "base_pitch": -5, "base_rate": -5, "ai_fx": "trailer",
        "label": "CapCut · BV568 · Phim Điện Ảnh / Trailer (BV568_streaming)",
        "short_label": "CapCut · BV568 · Trailer Điện Ảnh",
    },
    "capcut_thien_dinh": {
        "id": "capcut_thien_dinh", "gender": "ai", "group": "MC, Bản Tin & Hiệu Ứng",
        "bv_code": "BV531_streaming", "bv_tag": "BV531",
        "voice": "en-US-AndrewMultilingualNeural", "base_pitch": -3, "base_rate": -11, "ai_fx": "zen",
        "label": "CapCut · BV531 · Thiền Định / Chữa Lành (BV531_streaming)",
        "short_label": "CapCut · BV531 · Thiền Định",
    },
}

DUB_STYLES: dict[str, dict] = {
    "natural": {
        "id": "natural", "label": "Khớp khẩu hình lời gốc",
        "rate_bias": 0, "pitch_bias": 0, "pitch_scale": 1.0,
    },
    "cinema": {
        "id": "cinema", "label": "Thuyết minh phim rạp",
        "rate_bias": -4, "pitch_bias": -2, "pitch_scale": 0.65,
    },
    "lively": {
        "id": "lively", "label": "Sôi động / Anime",
        "rate_bias": 5, "pitch_bias": 2, "pitch_scale": 1.25,
    },
}

TONE_PROSODY: dict[str, tuple[int, int, float]] = {
    "normal": (0, 0, 1.0),
    "calm": (-5, -2, 0.94),
    "sad": (-7, -3, 0.90),
    "whisper": (-6, -2, 0.78),
    "narrator": (-3, -1, 0.98),
    "excited": (5, 3, 1.07),
    "angry": (4, 2, 1.10),
}


def public_voice_catalog() -> dict:
    bp_enabled = config.has_byteplus_tts()
    female_list = [
        {"id": p["id"], "label": p["label"], "short_label": p.get("short_label", p["label"])}
        for p in VOICE_PRESETS.values() if p["gender"] == "female"
    ]
    male_list = [
        {"id": p["id"], "label": p["label"], "short_label": p.get("short_label", p["label"])}
        for p in VOICE_PRESETS.values() if p["gender"] == "male"
    ]
    ai_list = [
        {
            "id": p["id"],
            "label": p["label"],
            "short_label": p.get("short_label", p["label"]),
            "group": p.get("group", "CapCut AI"),
            "bv_code": p.get("bv_code"),
            "bv_tag": p.get("bv_tag"),
            "native_ready": bool(bp_enabled and p.get("bv_code")),
        }
        for p in VOICE_PRESETS.values() if p["gender"] == "ai"
    ]
    return {
        "female": female_list,
        "male": male_list,
        "ai": ai_list,
        "capcut_count": len(ai_list),
        "bv_count": sum(1 for x in ai_list if str(x.get("bv_code") or "").startswith("BV")),
        "total_count": len(VOICE_PRESETS),
        "byteplus_tts": bp_enabled,
        "styles": [
            {"id": s["id"], "label": s["label"]}
            for s in DUB_STYLES.values()
        ],
    }


def pick_bv_speaker(pref: str, ai_preset: str = "ai_review", gender: str = "unknown") -> str | None:
    """Trả về mã giọng gốc BytePlus/CapCut (`BV...` hoặc `*_bigtts`) tương ứng nếu đang ở chế độ AI CapCut."""
    if pref != "ai":
        return None
    preset = VOICE_PRESETS.get(ai_preset) or VOICE_PRESETS["ai_review"]
    if gender == "female" and preset.get("bv_code_female"):
        return str(preset["bv_code_female"])
    code = preset.get("bv_code")
    return str(code) if code else None


def pick_voice(lang: str, pref: str, gender: str) -> str:
    v = VOICES.get(lang, VOICES["vi"])
    if pref in ("female", "male"):
        return v[pref]
    return v["female"] if gender == "female" else v["male"]


def pick_voice_profile(
    lang: str,
    pref: str,
    gender: str,
    female_preset: str = "hoaimy",
    male_preset: str = "namminh",
    ai_preset: str = "ai_review",
) -> tuple[str, int, int, str, str | None]:
    """Chọn cấu hình giọng (edge_voice, base_pitch_hz, base_rate_pct, eff_gender, ai_fx)."""
    if pref == "ai":
        preset = VOICE_PRESETS.get(ai_preset) or VOICE_PRESETS["ai_review"]
        if preset["voice"] == GTTS_MARKER:
            edge_v = GTTS_MARKER
            eff = "female"
        elif preset.get("voice_female") and gender == "female":
            edge_v = preset["voice_female"]
            eff = "female"
        elif lang != "vi" and not preset.get("voice_female"):
            edge_v = pick_voice(lang, "auto", gender)
            eff = "female" if gender == "female" else "male"
        else:
            edge_v = preset["voice"]
            eff = "female" if any(k in edge_v for k in ("HoaiMy", "Ava", "Emma", "Thalita")) else "male"
        return edge_v, int(preset["base_pitch"]), int(preset["base_rate"]), eff, preset.get("ai_fx")

    eff_gender = pref if pref in ("female", "male") else ("female" if gender == "female" else "male")
    if lang == "vi":
        pid = female_preset if eff_gender == "female" else male_preset
        preset = VOICE_PRESETS.get(pid) or VOICE_PRESETS["hoaimy" if eff_gender == "female" else "namminh"]
        return preset["voice"], int(preset["base_pitch"]), int(preset["base_rate"]), eff_gender, preset.get("ai_fx")
    return pick_voice(lang, pref, gender), 0, 0, eff_gender, None


def compute_pitch_hz(
    gender: str,
    f0_hz: float,
    pref: str = "auto",
    *,
    base_pitch: int = 0,
    dub_style: str = "natural",
    tone: str = "normal",
) -> int:
    """Ánh xạ cao độ giọng gốc (F0) + tông cảm xúc + phong cách thuyết minh sang độ lệch pitch mượt mà."""
    st = DUB_STYLES.get(dub_style, DUB_STYLES["natural"])
    _, tone_pitch, _ = TONE_PROSODY.get(tone or "normal", TONE_PROSODY["normal"])

    f0_delta = 0.0
    if f0_hz > 50.0:
        eff_gender = pref if pref in ("female", "male") else ("female" if gender == "female" else "male")
        if eff_gender == "female":
            f0_delta = (f0_hz - 235.0) * 0.075
        else:
            f0_delta = (f0_hz - 142.0) * 0.095
        scale = 0.45 if pref == "ai" else float(st["pitch_scale"])
        f0_delta = max(-5.0, min(6.0, f0_delta)) * scale

    total = round(base_pitch + int(st["pitch_bias"]) + tone_pitch + f0_delta)
    return int(max(-9, min(10, total)))


def tone_volume_scale(tone: str = "normal") -> float:
    return float(TONE_PROSODY.get(tone or "normal", TONE_PROSODY["normal"])[2])


def _clean_for_tts(text: str) -> str:
    t = re.sub(r"[\[\]【】「」『』<>《》*#_~`♪♫🎵🎶🎤🎧]+", " ", (text or "").strip())
    t = re.sub(r"\s*([,;:])\s*", r"\1 ", t)
    t = re.sub(r"\.{2,}", "… ", t)
    t = re.sub(r"\s+", " ", t).strip()
    return t


def _estimate_natural_duration(text: str, lang: str) -> float:
    if lang in ("zh", "ja", "ko", "th"):
        chars = len(re.sub(r"[\s,.;:?!…—\-]", "", text))
        sec_per_unit = 0.19
        units = max(1, chars)
    else:
        words = [w for w in re.split(r"\s+", text) if w]
        sec_per_unit = 0.215
        units = max(1, len(words))
    pauses = max(0, len(re.findall(r"[,;:…—]", text)) + len(re.findall(r"[.?!](?!$)", text)))
    return units * sec_per_unit + pauses * 0.17 + 0.14


def _split_gtts_chunks(text: str, limit: int = 165) -> list[str]:
    if len(text) <= limit:
        return [text]
    parts: list[str] = []
    cur = ""
    for piece in re.split(r"(?<=[.!?,;…])\s+", text):
        if not piece:
            continue
        if len(cur) + len(piece) + 1 <= limit:
            cur = f"{cur} {piece}".strip()
        else:
            if cur:
                parts.append(cur)
            if len(piece) <= limit:
                cur = piece
            else:
                words = piece.split()
                cur = ""
                for w in words:
                    if len(cur) + len(w) + 1 <= limit:
                        cur = f"{cur} {w}".strip()
                    else:
                        if cur:
                            parts.append(cur)
                        cur = w
    if cur:
        parts.append(cur)
    return parts or [text[:limit]]


def _get_gtts_client() -> httpx.AsyncClient:
    global _GTTS_CLIENT
    if _GTTS_CLIENT is None or _GTTS_CLIENT.is_closed:
        _GTTS_CLIENT = httpx.AsyncClient(
            timeout=httpx.Timeout(12.0, connect=6.0),
            limits=httpx.Limits(max_connections=16, max_keepalive_connections=10, keepalive_expiry=55.0),
            headers={"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36"},
        )
    return _GTTS_CLIENT


async def _synth_gtts_mp3_bytes(text: str, lang: str = "vi", *, allow_edge_fallback: bool = True) -> bytes:
    """Tổng hợp giọng Chị Google chuẩn TikTok/CapCut (tự dự phòng sang Hoài My nếu Google tạm nghẽn)."""
    clean = _clean_for_tts(text)
    if not clean:
        return b""
    tl = "zh-CN" if lang == "zh" else lang
    chunks = _split_gtts_chunks(clean)
    buf = bytearray()
    try:
        hc = _get_gtts_client()
        for part in chunks:
            r = await hc.get(
                "https://translate.google.com/translate_tts",
                params={"ie": "UTF-8", "tl": tl, "client": "tw-ob", "q": part},
            )
            if r.status_code != 200 or len(r.content) < 200:
                raise RuntimeError(f"gtts HTTP {r.status_code}")
            buf += r.content
        if buf:
            return bytes(buf)
    except Exception as e:
        log.warning("Giọng Chị Google tạm bận (%s)%s", e, " → tự chuyển dự phòng Hoài My" if allow_edge_fallback else "")
    if not allow_edge_fallback:
        return b""
    fallback_voice = VOICES.get(lang, VOICES["vi"])["female"]
    return await _synth_mp3_bytes(clean, fallback_voice, rate=4, pitch_hz=0, lang=lang, allow_gtts_fallback=False)


def _get_bp_client() -> httpx.AsyncClient:
    global _BP_CLIENT
    if _BP_CLIENT is None or _BP_CLIENT.is_closed:
        _BP_CLIENT = httpx.AsyncClient(
            timeout=httpx.Timeout(22.0, connect=8.0),
            limits=httpx.Limits(max_connections=12, max_keepalive_connections=8, keepalive_expiry=55.0),
        )
    return _BP_CLIENT


def _extract_bp_stream_audio(raw_text: str) -> tuple[bytes, int | None, str]:
    """Giải mã luồng JSON trả về từ BytePlus /api/v3/tts/unidirectional thành mảng byte MP3."""
    decoder = json.JSONDecoder()
    audio_buf = bytearray()
    err_code: int | None = None
    err_msg = ""
    s = raw_text.strip()
    pos = 0
    n = len(s)
    while pos < n:
        while pos < n and s[pos] in " \t\r\n":
            pos += 1
        if pos >= n:
            break
        if s.startswith("data:", pos):
            pos += 5
            continue
        try:
            obj, next_pos = decoder.raw_decode(s, pos)
            pos = next_pos
        except json.JSONDecodeError:
            nl = s.find("\n", pos)
            if nl < 0:
                break
            pos = nl + 1
            continue
        if not isinstance(obj, dict):
            continue
        code = obj.get("code")
        msg = str(obj.get("message") or "")
        chunk_b64 = obj.get("data")
        if chunk_b64 and isinstance(chunk_b64, str):
            try:
                audio_buf += base64.b64decode(chunk_b64)
            except Exception:
                pass
        if code not in (None, 0, 20000000):
            err_code = int(code) if str(code).isdigit() else -1
            err_msg = msg
    return bytes(audio_buf), err_code, err_msg


def _bp_candidate_resources(speaker: str, override: str = "") -> list[str]:
    if override:
        return [override]
    if "bigtts" in speaker.lower():
        return ["seed-tts-2.0", "seed-tts-1.0"]
    return ["seed-tts-1.0", "volc.service_type.1000009", "seed-tts-2.0"]


async def _synth_byteplus_mp3(
    text: str,
    speaker: str,
    *,
    rate: int = 0,
    pitch_hz: int = 0,
    lang: str = "vi",
    tone: str = "normal",
) -> bytes:
    """Tổng hợp giọng CapCut BV / BigTTS gốc thông qua API chính thức BytePlus Seed Speech HTTP.
    Trả về b'' nếu chưa cấu hình khóa hoặc giọng tạm thời không khả dụng để tự dự phòng sang Edge Neural + FX.
    """
    global _BP_AUTH_COOLDOWN_UNTIL
    clean = _clean_for_tts(text)
    if not clean or not speaker:
        return b""
    now = time.time()
    if now < _BP_AUTH_COOLDOWN_UNTIL:
        return b""
    if now < _BP_SPEAKER_COOLDOWN.get(speaker, 0.0):
        return b""

    bp = config.get_byteplus_tts()
    if not (bp["api_key"] or (bp["app_id"] and bp["access_key"])):
        return b""

    speech_rate = int(max(-50, min(100, rate)))
    audio_params: dict = {
        "format": "mp3",
        "sample_rate": 24000,
        "bit_rate": 64000,
        "speech_rate": speech_rate,
    }
    emo = _BP_EMOTION_MAP.get(tone or "normal")
    if emo and "bigtts" in speaker.lower():
        audio_params["emotion"] = emo
        audio_params["emotion_scale"] = 4

    additions_obj: dict = {
        "disable_markdown_filter": True,
        "disable_emoji_filter": True,
        "cache_config": {"text_type": 1, "use_cache": True},
    }
    bp_lang = _BP_LANG_MAP.get(lang)
    if bp_lang:
        additions_obj["explicit_language"] = bp_lang
    bp_pitch = int(max(-12, min(12, round(pitch_hz * 0.75))))
    if bp_pitch != 0:
        additions_obj["post_process"] = {"pitch": bp_pitch}

    payload = {
        "user": {"uid": config.SITE_SLUG},
        "req_params": {
            "text": clean,
            "speaker": speaker,
            "audio_params": audio_params,
            "additions": json.dumps(additions_obj, ensure_ascii=False),
        },
    }

    resources = _bp_candidate_resources(speaker, bp["resource_id"])
    hc = _get_bp_client()
    all_denied = True

    for rid in resources:
        headers = {
            "X-Api-Resource-Id": rid,
            "X-Api-App-Key": _BP_FIXED_APP_KEY,
            "X-Api-Request-Id": str(uuid.uuid4()),
            "Content-Type": "application/json",
            "Connection": "keep-alive",
        }
        if bp["api_key"]:
            headers["X-Api-Key"] = bp["api_key"]
        else:
            headers["X-Api-App-Id"] = bp["app_id"]
            headers["X-Api-Access-Key"] = bp["access_key"]

        try:
            async with _BP_SEM:
                resp = await hc.post(bp["endpoint"], headers=headers, json=payload)
            logid = resp.headers.get("x-tt-logid", "")
            if resp.status_code in (401, 403):
                log.warning("BytePlus TTS từ chối xác thực HTTP %d (logid=%s) → dự phòng Edge TTS", resp.status_code, logid)
                _BP_AUTH_COOLDOWN_UNTIL = time.time() + 120.0
                return b""
            if resp.status_code >= 500:
                all_denied = False
                log.warning("BytePlus TTS lỗi máy chủ HTTP %d (speaker=%s, rid=%s)", resp.status_code, speaker, rid)
                continue
            audio_bytes, err_code, err_msg = _extract_bp_stream_audio(resp.text)
            if audio_bytes and len(audio_bytes) > 128:
                return audio_bytes
            if err_code == 45000000:
                log.info("BytePlus speaker=%s chưa mở trên resource=%s (%s) → thử resource khác", speaker, rid, err_msg[:80])
                continue
            all_denied = False
            if err_code is not None:
                log.warning("BytePlus TTS code=%s speaker=%s rid=%s msg=%s (logid=%s)", err_code, speaker, rid, err_msg[:120], logid)
        except Exception as e:
            all_denied = False
            log.warning("BytePlus TTS kết nối lỗi (speaker=%s, rid=%s): %s", speaker, rid, e)

    if all_denied:
        _BP_SPEAKER_COOLDOWN[speaker] = time.time() + 300.0
    return b""


async def _synth_mp3_bytes(
    text: str,
    voice: str,
    rate: int = 0,
    pitch_hz: int = 0,
    lang: str = "vi",
    *,
    allow_gtts_fallback: bool = True,
) -> bytes:
    clean = _clean_for_tts(text)
    if not clean:
        return b""
    if voice == GTTS_MARKER:
        return await _synth_gtts_mp3_bytes(clean, lang=lang)

    last_err = None
    for attempt in range(2):
        try:
            async with _WS_SEM:
                comm = edge_tts.Communicate(
                    clean,
                    voice,
                    rate=f"{rate:+d}%",
                    pitch=f"{pitch_hz:+d}Hz",
                    connect_timeout=5,
                    receive_timeout=9,
                )
                buf = bytearray()
                async for chunk in comm.stream():
                    if chunk["type"] == "audio":
                        buf += chunk["data"]
            if buf:
                return bytes(buf)
        except Exception as e:
            last_err = e
            log.warning("Edge TTS thử lại lần %d (%s): %s", attempt + 1, clean[:32], e)
        if attempt == 0:
            await asyncio.sleep(0.25)

    # Nếu giọng đa ngữ (Ava/Emma/Thalita/William...) lỗi trên câu tiếng Việt ngắn → thử ngay giọng bản địa chuẩn
    native_voice = VOICES.get(lang, VOICES["vi"])["female"]
    if voice != native_voice:
        try:
            async with _WS_SEM:
                comm = edge_tts.Communicate(
                    clean,
                    native_voice,
                    rate=f"{rate:+d}%",
                    pitch=f"{pitch_hz:+d}Hz",
                    connect_timeout=5,
                    receive_timeout=8,
                )
                buf = bytearray()
                async for chunk in comm.stream():
                    if chunk["type"] == "audio":
                        buf += chunk["data"]
            if buf:
                return bytes(buf)
        except Exception as e_nat:
            last_err = e_nat

    # Dự phòng cuối sang Google Translate TTS để câu thoại đã dịch tuyệt đối không bị câm thuyết minh!
    if allow_gtts_fallback:
        gtts_raw = await _synth_gtts_mp3_bytes(clean, lang=lang, allow_edge_fallback=False)
        if gtts_raw:
            return gtts_raw

    if last_err:
        raise last_err
    return b""


async def _synth(text: str, voice: str, rate: int = 0, pitch_hz: int = 0, lang: str = "vi") -> np.ndarray:
    raw = await _synth_mp3_bytes(text, voice, rate=rate, pitch_hz=pitch_hz, lang=lang)
    if not raw:
        return np.zeros((0, 2), np.float32)
    pcm = await media.decode_audio(raw)
    return media.trim_silence(pcm)


async def preview_mp3(preset_id: str, dub_style: str = "natural", dub_speed: float = 1.0) -> bytes:
    """Trả về đoạn MP3 nghe thử giọng thuyết minh theo phong cách & tốc độ đã chọn (có cache trong RAM)."""
    preset = VOICE_PRESETS.get(preset_id) or VOICE_PRESETS["hoaimy"]
    style = DUB_STYLES.get(dub_style) or DUB_STYLES["natural"]
    spd = round(min(1.50, max(0.75, float(dub_speed or 1.0))), 2)
    key = (preset["id"], style["id"], spd)
    if key in _PREVIEW_CACHE:
        return _PREVIEW_CACHE[key]
    sample_text = (
        "Xin chào, chúc bạn mùa Giáng sinh an lành và đón Xuân Đinh Mùi 2027 "
        "với thật nhiều bộ phim hay cùng giọng thuyết minh này nhé."
    )
    speed_delta = int(round((spd - 1.0) * 100))
    rate = int(max(-35, min(60, preset["base_rate"] + style["rate_bias"] + speed_delta)))
    pitch = int(max(-8, min(8, preset["base_pitch"] + style["pitch_bias"])))

    # Ưu tiên giọng BytePlus BV / BigTTS gốc nếu đã cấu hình API chính thức
    bv_code = preset.get("bv_code")
    data = b""
    if bv_code and config.has_byteplus_tts():
        bp_rate = int(max(-40, min(80, style["rate_bias"] + speed_delta)))
        bp_raw = await _synth_byteplus_mp3(sample_text, str(bv_code), rate=bp_rate, pitch_hz=style["pitch_bias"], lang="vi")
        if bp_raw:
            pcm = media.trim_silence(await media.decode_audio(bp_raw, sr=VSR, mono=True), sr=VSR)
            if len(pcm) > 0:
                pcm = media.master_voice_pcm(pcm, target_rms=0.20, peak_limit=0.94)
                data = await media.encode_mp3_bytes(pcm, mono=True, bitrate="48k", src_sr=VSR)

    if not data:
        if preset.get("ai_fx") or preset["voice"] == GTTS_MARKER:
            raw = await _synth_mp3_bytes(sample_text, preset["voice"], rate=rate, pitch_hz=pitch, lang="vi")
            gtts_tempo = spd if (preset["voice"] == GTTS_MARKER and abs(spd - 1.0) > 0.02) else None
            pcm = media.trim_silence(
                await media.decode_audio_with_fx(raw, ai_fx=preset.get("ai_fx"), tempo=gtts_tempo, sr=VSR, mono=True),
                sr=VSR,
            )
            pcm = media.master_voice_pcm(pcm, target_rms=0.20, peak_limit=0.94)
            data = await media.encode_mp3_bytes(pcm, mono=True, bitrate="48k", src_sr=VSR)
        else:
            data = await _synth_mp3_bytes(sample_text, preset["voice"], rate=rate, pitch_hz=pitch, lang="vi")
    if data:
        if len(_PREVIEW_CACHE) >= _PREVIEW_CACHE_MAX:
            _PREVIEW_CACHE.clear()
        _PREVIEW_CACHE[key] = data
    return data


async def synth_fit(
    text: str,
    voice: str,
    avail: float,
    *,
    orig_dur: float | None = None,
    lang: str = "vi",
    pitch_hz: int = 0,
    base_rate: int = 0,
    dub_style: str = "natural",
    dub_speed: float = 1.0,
    tone: str = "normal",
    ai_fx: str | None = None,
    bv_speaker: str | None = None,
    defer_fx: bool = False,
) -> np.ndarray:
    """Tổng hợp câu thuyết minh khớp sát khẩu hình (lip-sync) ở định dạng 24kHz mono siêu nhẹ (nhanh hơn ~4x):
    ưu tiên BytePlus BV gốc nếu đã cấu hình, tự dự phòng Edge Neural + FX PyAV in-process.
    Trả về mảng 1D float32 ở tần số VSR (24000 Hz).
    """
    if not re.search(r"[^\W_]", str(text or ""), re.UNICODE):
        return np.zeros((0,), np.float32)
    avail = max(avail, 0.38)
    orig = max(0.32, orig_dur if orig_dur is not None else avail)
    spd = round(min(1.50, max(0.75, float(dub_speed or 1.0))), 2)
    speed_delta = int(round((spd - 1.0) * 100))

    # Khớp sát khẩu hình (lip-sync): mục tiêu bám chặt orig_dur (chỉ nới tối đa ~0.08s ở tốc độ chuẩn, không tràn sang khoảng lặng)
    slot_pad = 0.20 if spd < 0.96 else 0.08
    lip_target = min(avail, max(orig * (1.06 if spd < 0.96 else 1.02), orig + slot_pad))

    st = DUB_STYLES.get(dub_style, DUB_STYLES["natural"])
    tone_rate, _, _ = TONE_PROSODY.get(tone or "normal", TONE_PROSODY["normal"])
    pref_rate = base_rate + int(st["rate_bias"]) + tone_rate + speed_delta

    est = _estimate_natural_duration(text, lang)
    est_with_pref = est / max(0.65, 1.0 + pref_rate / 100.0)

    if est_with_pref < orig * 0.65 and orig >= 1.8 and not ai_fx and abs(spd - 1.0) < 0.04:
        # Câu gốc nhân vật nói chậm/kéo dài: đọc thong thả hơn để khớp khẩu hình đến cuối câu
        slow = int(round((est / (orig * 0.88) - 1.0) * 100))
        rate = max(-18, min(pref_rate, slow))
    elif est_with_pref > lip_target * 0.96:
        needed = int(math.ceil((est / lip_target - 1.0) * 100))
        rate = min(58, max(pref_rate, needed))
    else:
        rate = max(-30, min(55, pref_rate))

    used_byteplus = False
    raw = b""
    if bv_speaker and config.has_byteplus_tts():
        bp_rate = int(max(-40, min(80, rate - base_rate)))
        raw = await _synth_byteplus_mp3(text, bv_speaker, rate=bp_rate, pitch_hz=int(st["pitch_bias"]), lang=lang, tone=tone)
        if raw:
            used_byteplus = True

    if not raw:
        raw = await _synth_mp3_bytes(text, voice, rate=rate, pitch_hz=pitch_hz, lang=lang)
    if not raw:
        return np.zeros((0,), np.float32)

    if used_byteplus:
        pcm = media.trim_silence(await media.decode_audio(raw, sr=VSR, mono=True), sr=VSR)
    else:
        gtts_tempo = spd if (voice == GTTS_MARKER and abs(spd - 1.0) > 0.02) else None
        line_fx = None if (defer_fx and media.fx_is_time_invariant(ai_fx)) else ai_fx
        pcm = media.trim_silence(
            await media.decode_audio_with_fx(raw, ai_fx=line_fx, tempo=gtts_tempo, sr=VSR, mono=True),
            sr=VSR,
        )
    if len(pcm) == 0:
        return pcm

    # Gộp tính tốc độ atempo vào DUY NHẤT 1 lượt (không chạy 2 lượt atempo liên tiếp!)
    d = len(pcm) / VSR
    max_tempo = 1.48 if voice == GTTS_MARKER else 1.42
    tempo = 1.0
    if d > lip_target * 1.02:
        tempo = max(tempo, min(d / lip_target, max_tempo))
    if (d / tempo) > avail * 1.01:
        tempo = max(tempo, min(d / avail, 1.55))
    if tempo > 1.02:
        pcm = await media.atempo(pcm, tempo, sr=VSR)

    max_len = int((avail + 0.04) * VSR)
    if len(pcm) > max_len:
        pcm = pcm[:max_len].copy()
    return media.shape_voice_clip(pcm, fade_in_s=0.008, fade_out_s=0.032, sr=VSR)
