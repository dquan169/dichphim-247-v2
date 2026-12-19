"""Lồng tiếng bằng Microsoft Edge Neural TTS, Google Translate TTS (Chị Google) & xử lý âm sắc chuẩn phòng thu:
54 giọng thuyết minh gồm bộ 41 giọng dịch CapCut AI / TikTok chuẩn cùng 6 giọng Nữ và 7 giọng Nam đa ngôn ngữ.
"""
import asyncio
import logging
import math
import re

import edge_tts
import httpx
import numpy as np

from . import media

log = logging.getLogger("dichphim.tts")
SR = media.SR

# Cho phép 8 kết nối WebSocket song song tới Bing TTS để lồng tiếng & đổi giọng trực tiếp siêu tốc
_WS_SEM = asyncio.Semaphore(8)
_PREVIEW_CACHE: dict[tuple[str, str, float], bytes] = {}
GTTS_MARKER = "__gtts__"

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
    # ==================== BỘ 41 GIỌNG DỊCH CAPCUT AI & TIKTOK ====================
    # --- Nhóm 1: Phổ biến & Review Phim (8 giọng) ---
    "capcut_google": {
        "id": "capcut_google", "gender": "ai", "group": "Phổ biến & Review Phim",
        "voice": GTTS_MARKER, "base_pitch": 0, "base_rate": 0, "ai_fx": "gtts",
        "label": "CapCut · Chị Google (Huyền thoại TikTok)",
        "short_label": "CapCut · Chị Google",
    },
    "ai_review": {
        "id": "ai_review", "gender": "ai", "group": "Phổ biến & Review Phim",
        "voice": "vi-VN-NamMinhNeural", "base_pitch": 2, "base_rate": 11, "ai_fx": "review",
        "label": "CapCut · Review Phim Hot (Nam tốc độ, cuốn)",
        "short_label": "CapCut · Review Phim Hot",
    },
    "capcut_review_new": {
        "id": "capcut_review_new", "gender": "ai", "group": "Phổ biến & Review Phim",
        "voice": "vi-VN-HoaiMyNeural", "base_pitch": 2, "base_rate": 12, "ai_fx": "review_fast",
        "label": "CapCut · Review Phim New (Nữ cuốn, nhịp nhanh)",
        "short_label": "CapCut · Review Phim New",
    },
    "capcut_review_2": {
        "id": "capcut_review_2", "gender": "ai", "group": "Phổ biến & Review Phim",
        "voice": "en-US-AvaMultilingualNeural", "base_pitch": 0, "base_rate": 8, "ai_fx": "review",
        "label": "CapCut · Review Phim 2 (Nữ kể chuyện hồi hộp)",
        "short_label": "CapCut · Review Phim 2",
    },
    "capcut_review_3": {
        "id": "capcut_review_3", "gender": "ai", "group": "Phổ biến & Review Phim",
        "voice": "en-US-EmmaMultilingualNeural", "base_pitch": 3, "base_rate": 10, "ai_fx": "review_fast",
        "label": "CapCut · Review Phim 3 (Nữ sắc sảo, kịch tính)",
        "short_label": "CapCut · Review Phim 3",
    },
    "capcut_energetic": {
        "id": "capcut_energetic", "gender": "ai", "group": "Phổ biến & Review Phim",
        "voice": "vi-VN-HoaiMyNeural", "base_pitch": 6, "base_rate": 10, "ai_fx": "bright",
        "label": "CapCut · Cô Gái Hoạt Ngôn (Nữ trẻ, đối đáp nhanh)",
        "short_label": "CapCut · Cô Gái Hoạt Ngôn",
    },
    "capcut_confident_guy": {
        "id": "capcut_confident_guy", "gender": "ai", "group": "Phổ biến & Review Phim",
        "voice": "vi-VN-NamMinhNeural", "base_pitch": 3, "base_rate": 7, "ai_fx": "crisp",
        "label": "CapCut · Thanh Niên Tự Tin (Nam trẻ, năng lượng)",
        "short_label": "CapCut · Thanh Niên Tự Tin",
    },
    "ai_multilingual": {
        "id": "ai_multilingual", "gender": "ai", "group": "Phổ biến & Review Phim",
        "voice": "en-US-AndrewMultilingualNeural", "voice_female": "en-US-AvaMultilingualNeural",
        "base_pitch": 0, "base_rate": 2, "ai_fx": "crisp",
        "label": "CapCut · AI Đa Vai Siêu Mượt (Tự phân Nam/Nữ)",
        "short_label": "CapCut · AI Đa Vai Siêu Mượt",
    },
    # --- Nhóm 2: Nữ CapCut (9 giọng) ---
    "capcut_sweet": {
        "id": "capcut_sweet", "gender": "ai", "group": "Nữ CapCut",
        "voice": "vi-VN-HoaiMyNeural", "base_pitch": 3, "base_rate": -2, "ai_fx": "sweet",
        "label": "CapCut · Cô Gái Ngọt Ngào (Nữ dịu dàng)",
        "short_label": "CapCut · Cô Gái Ngọt Ngào",
    },
    "capcut_nu_pho_thong": {
        "id": "capcut_nu_pho_thong", "gender": "ai", "group": "Nữ CapCut",
        "voice": "vi-VN-HoaiMyNeural", "base_pitch": 0, "base_rate": 2, "ai_fx": "crisp",
        "label": "CapCut · Giọng Nữ Phổ Thông (Tự nhiên, chuẩn rõ)",
        "short_label": "CapCut · Giọng Nữ Phổ Thông",
    },
    "capcut_chi_mai": {
        "id": "capcut_chi_mai", "gender": "ai", "group": "Nữ CapCut",
        "voice": "vi-VN-HoaiMyNeural", "base_pitch": 4, "base_rate": 4, "ai_fx": "bright",
        "label": "CapCut · Chí Mai / Ban Mai (Nữ trong trẻo, tươi sáng)",
        "short_label": "CapCut · Chí Mai / Ban Mai",
    },
    "capcut_nhung_ngot": {
        "id": "capcut_nhung_ngot", "gender": "ai", "group": "Nữ CapCut",
        "voice": "en-US-AvaMultilingualNeural", "base_pitch": 2, "base_rate": -3, "ai_fx": "sweet",
        "label": "CapCut · Nhung Ngọt Ngào (Nữ tâm sự, êm ái)",
        "short_label": "CapCut · Nhung Ngọt Ngào",
    },
    "capcut_fangirl": {
        "id": "capcut_fangirl", "gender": "ai", "group": "Nữ CapCut",
        "voice": "vi-VN-HoaiMyNeural", "base_pitch": 7, "base_rate": 9, "ai_fx": "teen",
        "label": "CapCut · Fangirl Ngọt Ngào (Nữ phấn khích, idol)",
        "short_label": "CapCut · Fangirl Ngọt Ngào",
    },
    "capcut_gai_moi_lon": {
        "id": "capcut_gai_moi_lon", "gender": "ai", "group": "Nữ CapCut",
        "voice": "en-US-EmmaMultilingualNeural", "base_pitch": 5, "base_rate": 5, "ai_fx": "teen",
        "label": "CapCut · Giọng Gái Mới Lớn (Nữ teen, trong sáng)",
        "short_label": "CapCut · Giọng Gái Mới Lớn",
    },
    "capcut_sunny_idol": {
        "id": "capcut_sunny_idol", "gender": "ai", "group": "Nữ CapCut",
        "voice": "en-US-EmmaMultilingualNeural", "base_pitch": 4, "base_rate": 7, "ai_fx": "bright",
        "label": "CapCut · Sunny Idol (Nữ rạng rỡ, vlog trẻ trung)",
        "short_label": "CapCut · Sunny Idol",
    },
    "capcut_tieu_thu": {
        "id": "capcut_tieu_thu", "gender": "ai", "group": "Nữ CapCut",
        "voice": "vi-VN-HoaiMyNeural", "base_pitch": 5, "base_rate": 6, "ai_fx": "sarcastic",
        "label": "CapCut · Tiểu Thư Kiêu Kỳ (Nữ sang chảnh, đanh đá)",
        "short_label": "CapCut · Tiểu Thư Kiêu Kỳ",
    },
    "capcut_asmr": {
        "id": "capcut_asmr", "gender": "ai", "group": "Nữ CapCut",
        "voice": "en-US-AvaMultilingualNeural", "base_pitch": -2, "base_rate": -10, "ai_fx": "asmr",
        "label": "CapCut · ASMR Thì Thầm (Nữ êm dịu, chữa lành)",
        "short_label": "CapCut · ASMR Thì Thầm",
    },
    # --- Nhóm 3: Nam CapCut (9 giọng) ---
    "capcut_anh_dung": {
        "id": "capcut_anh_dung", "gender": "ai", "group": "Nam CapCut",
        "voice": "vi-VN-NamMinhNeural", "base_pitch": -3, "base_rate": 1, "ai_fx": "narrator",
        "label": "CapCut · Anh Dũng (Nam trầm, mạnh mẽ)",
        "short_label": "CapCut · Anh Dũng",
    },
    "capcut_nam_tram": {
        "id": "capcut_nam_tram", "gender": "ai", "group": "Nam CapCut",
        "voice": "vi-VN-NamMinhNeural", "base_pitch": -6, "base_rate": -5, "ai_fx": "warm",
        "label": "CapCut · Giọng Nam Trầm (Kể chuyện, phim tài liệu)",
        "short_label": "CapCut · Giọng Nam Trầm",
    },
    "capcut_warm_guy": {
        "id": "capcut_warm_guy", "gender": "ai", "group": "Nam CapCut",
        "voice": "en-US-AndrewMultilingualNeural", "base_pitch": -2, "base_rate": -2, "ai_fx": "warm",
        "label": "CapCut · Chàng Trai Ấm Áp (Nam ngôn tình)",
        "short_label": "CapCut · Chàng Trai Ấm Áp",
    },
    "capcut_funny": {
        "id": "capcut_funny", "gender": "ai", "group": "Nam CapCut",
        "voice": "vi-VN-NamMinhNeural", "base_pitch": 7, "base_rate": 12, "ai_fx": "bright",
        "label": "CapCut · Thanh Niên Hài Hước (Nam lầy lội)",
        "short_label": "CapCut · Thanh Niên Hài Hước",
    },
    "capcut_adam_bua": {
        "id": "capcut_adam_bua", "gender": "ai", "group": "Nam CapCut",
        "voice": "en-US-AndrewMultilingualNeural", "base_pitch": 2, "base_rate": 11, "ai_fx": "sarcastic",
        "label": "CapCut · Adam Bựa (Nam review cà khịa, hài hước)",
        "short_label": "CapCut · Adam Bựa",
    },
    "capcut_tong_tai": {
        "id": "capcut_tong_tai", "gender": "ai", "group": "Nam CapCut",
        "voice": "en-AU-WilliamMultilingualNeural", "base_pitch": -4, "base_rate": -4, "ai_fx": "deep_king",
        "label": "CapCut · Tổng Tài Lạnh Lùng (Nam bá đạo, ngôn tình)",
        "short_label": "CapCut · Tổng Tài Lạnh Lùng",
    },
    "capcut_co_trang": {
        "id": "capcut_co_trang", "gender": "ai", "group": "Nam CapCut",
        "voice": "vi-VN-NamMinhNeural", "base_pitch": -4, "base_rate": -3, "ai_fx": "deep_king",
        "label": "CapCut · Cổ Trang Kiếm Hiệp (Nam hào sảng, khí chất)",
        "short_label": "CapCut · Cổ Trang Kiếm Hiệp",
    },
    "capcut_alex_dai_de": {
        "id": "capcut_alex_dai_de", "gender": "ai", "group": "Nam CapCut",
        "voice": "en-AU-WilliamMultilingualNeural", "base_pitch": -5, "base_rate": -2, "ai_fx": "trailer",
        "label": "CapCut · Alex Đại Đế (Nam uy quyền, hùng tráng)",
        "short_label": "CapCut · Alex Đại Đế",
    },
    "capcut_nam_han": {
        "id": "capcut_nam_han", "gender": "ai", "group": "Nam CapCut",
        "voice": "ko-KR-HyunsuMultilingualNeural", "base_pitch": 0, "base_rate": 0, "ai_fx": "warm",
        "label": "CapCut · Soái Ca Phim Hàn (Nam lịch lãm, truyền cảm)",
        "short_label": "CapCut · Soái Ca Phim Hàn",
    },
    # --- Nhóm 4: MC & Bản Tin (5 giọng) ---
    "ai_studio": {
        "id": "ai_studio", "gender": "ai", "group": "MC & Bản Tin",
        "voice": "vi-VN-HoaiMyNeural", "base_pitch": 1, "base_rate": 5, "ai_fx": "news",
        "label": "CapCut · MC Phòng Thu Nữ (Tin tức sắc nét)",
        "short_label": "CapCut · MC Phòng Thu Nữ",
    },
    "capcut_ban_tin_1": {
        "id": "capcut_ban_tin_1", "gender": "ai", "group": "MC & Bản Tin",
        "voice": "en-US-AvaMultilingualNeural", "base_pitch": 0, "base_rate": 4, "ai_fx": "news",
        "label": "CapCut · Bản Tin 1 (Nữ biên tập viên thời sự)",
        "short_label": "CapCut · Bản Tin 1",
    },
    "capcut_ban_tin_nu": {
        "id": "capcut_ban_tin_nu", "gender": "ai", "group": "MC & Bản Tin",
        "voice": "vi-VN-HoaiMyNeural", "base_pitch": -1, "base_rate": 3, "ai_fx": "crisp",
        "label": "CapCut · Bản Tin Nữ (Nữ dẫn chương trình chuyên nghiệp)",
        "short_label": "CapCut · Bản Tin Nữ",
    },
    "capcut_nam_ban_tin": {
        "id": "capcut_nam_ban_tin", "gender": "ai", "group": "MC & Bản Tin",
        "voice": "vi-VN-NamMinhNeural", "base_pitch": -1, "base_rate": 4, "ai_fx": "news",
        "label": "CapCut · Nam Bản Tin / MC Tự Tin (Thời sự chuẩn mực)",
        "short_label": "CapCut · Nam Bản Tin",
    },
    "capcut_phong_vien": {
        "id": "capcut_phong_vien", "gender": "ai", "group": "MC & Bản Tin",
        "voice": "en-US-BrianMultilingualNeural", "base_pitch": 2, "base_rate": 9, "ai_fx": "reporter",
        "label": "CapCut · Phóng Viên Hiện Trường (Nam nhanh, rõ chữ)",
        "short_label": "CapCut · Phóng Viên",
    },
    # --- Nhóm 5: Nhân Vật, Kể Chuyện & Hiệu Ứng (10 giọng) ---
    "capcut_chibi": {
        "id": "capcut_chibi", "gender": "ai", "group": "Nhân Vật & Hiệu Ứng",
        "voice": "vi-VN-HoaiMyNeural", "base_pitch": 8, "base_rate": 4, "ai_fx": "chibi",
        "label": "CapCut · Giọng Bé / Em Bé Dễ Thương (Chibi)",
        "short_label": "CapCut · Em Bé Dễ Thương",
    },
    "capcut_cartoon": {
        "id": "capcut_cartoon", "gender": "ai", "group": "Nhân Vật & Hiệu Ứng",
        "voice": "vi-VN-NamMinhNeural", "base_pitch": 8, "base_rate": 8, "ai_fx": "cartoon",
        "label": "CapCut · Sóc Chuột / Hoạt Hình (Vui nhộn)",
        "short_label": "CapCut · Sóc Chuột Hoạt Hình",
    },
    "capcut_mystery": {
        "id": "capcut_mystery", "gender": "ai", "group": "Nhân Vật & Hiệu Ứng",
        "voice": "vi-VN-NamMinhNeural", "base_pitch": -6, "base_rate": -8, "ai_fx": "mystery",
        "label": "CapCut · Kể Chuyện Đêm Khuya (Trầm ma mị)",
        "short_label": "CapCut · Đêm Khuya Ma Mị",
    },
    "capcut_trailer": {
        "id": "capcut_trailer", "gender": "ai", "group": "Nhân Vật & Hiệu Ứng",
        "voice": "en-US-AndrewMultilingualNeural", "base_pitch": -5, "base_rate": -5, "ai_fx": "trailer",
        "label": "CapCut · Phim Điện Ảnh / Trailer (Nam rạp trầm vang)",
        "short_label": "CapCut · Trailer Điện Ảnh",
    },
    "capcut_ba_ngoai": {
        "id": "capcut_ba_ngoai", "gender": "ai", "group": "Nhân Vật & Hiệu Ứng",
        "voice": "pt-BR-ThalitaMultilingualNeural", "base_pitch": -3, "base_rate": -9, "ai_fx": "elder_f",
        "label": "CapCut · Bà Ngoại Kể Chuyện (Ấm áp, cổ tích)",
        "short_label": "CapCut · Bà Ngoại Kể Chuyện",
    },
    "capcut_ong_lao": {
        "id": "capcut_ong_lao", "gender": "ai", "group": "Nhân Vật & Hiệu Ứng",
        "voice": "en-AU-WilliamMultilingualNeural", "base_pitch": -6, "base_rate": -8, "ai_fx": "elder_m",
        "label": "CapCut · Ông Lão Kể Chuyện (Trầm đục, kinh nghiệm)",
        "short_label": "CapCut · Ông Lão Kể Chuyện",
    },
    "capcut_thien_dinh": {
        "id": "capcut_thien_dinh", "gender": "ai", "group": "Nhân Vật & Hiệu Ứng",
        "voice": "en-US-AndrewMultilingualNeural", "base_pitch": -3, "base_rate": -11, "ai_fx": "zen",
        "label": "CapCut · Thiền Định / Chữa Lành (Trầm ấm, thư thái)",
        "short_label": "CapCut · Thiền Định Chữa Lành",
    },
    "capcut_viet_rung": {
        "id": "capcut_viet_rung", "gender": "ai", "group": "Nhân Vật & Hiệu Ứng",
        "voice": "vi-VN-NamMinhNeural", "base_pitch": 4, "base_rate": 6, "ai_fx": "vibrato",
        "label": "CapCut · Việt Rung / Việt Méo (Hiệu ứng rung hài hước)",
        "short_label": "CapCut · Việt Rung / Méo",
    },
    "capcut_kenny_quy": {
        "id": "capcut_kenny_quy", "gender": "ai", "group": "Nhân Vật & Hiệu Ứng",
        "voice": "vi-VN-NamMinhNeural", "base_pitch": -8, "base_rate": -6, "ai_fx": "demon",
        "label": "CapCut · Kenny Đại Đế / Quỷ Việt (Trầm khàn, phản diện)",
        "short_label": "CapCut · Quỷ Việt / Kenny",
    },
    "ai_digital": {
        "id": "ai_digital", "gender": "ai", "group": "Nhân Vật & Hiệu Ứng",
        "voice": "vi-VN-NamMinhNeural", "base_pitch": -2, "base_rate": 6, "ai_fx": "robot",
        "label": "CapCut · Robot VN / Kỹ Thuật Số (Sci-Fi)",
        "short_label": "CapCut · Robot VN",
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
        }
        for p in VOICE_PRESETS.values() if p["gender"] == "ai"
    ]
    return {
        "female": female_list,
        "male": male_list,
        "ai": ai_list,
        "capcut_count": len(ai_list),
        "total_count": len(VOICE_PRESETS),
        "styles": [
            {"id": s["id"], "label": s["label"]}
            for s in DUB_STYLES.values()
        ],
    }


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


async def _synth_gtts_mp3_bytes(text: str, lang: str = "vi") -> bytes:
    """Tổng hợp giọng Chị Google chuẩn TikTok/CapCut (tự dự phòng sang Hoài My nếu Google tạm nghẽn)."""
    clean = _clean_for_tts(text)
    if not clean:
        return b""
    tl = "zh-CN" if lang == "zh" else lang
    chunks = _split_gtts_chunks(clean)
    buf = bytearray()
    try:
        async with httpx.AsyncClient(
            timeout=12.0,
            headers={"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36"},
        ) as hc:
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
        log.warning("Giọng Chị Google tạm bận (%s) → tự chuyển dự phòng Hoài My", e)
    fallback_voice = VOICES.get(lang, VOICES["vi"])["female"]
    return await _synth_mp3_bytes(clean, fallback_voice, rate=4, pitch_hz=0, lang=lang)


async def _synth_mp3_bytes(text: str, voice: str, rate: int = 0, pitch_hz: int = 0, lang: str = "vi") -> bytes:
    clean = _clean_for_tts(text)
    if not clean:
        return b""
    if voice == GTTS_MARKER:
        return await _synth_gtts_mp3_bytes(clean, lang=lang)

    last_err = None
    for attempt in range(3):
        try:
            async with _WS_SEM:
                comm = edge_tts.Communicate(
                    clean,
                    voice,
                    rate=f"{rate:+d}%",
                    pitch=f"{pitch_hz:+d}Hz",
                    connect_timeout=12,
                    receive_timeout=25,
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
        await asyncio.sleep(0.55 * (attempt + 1))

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
    if preset.get("ai_fx") or preset["voice"] == GTTS_MARKER:
        raw = await _synth_mp3_bytes(sample_text, preset["voice"], rate=rate, pitch_hz=pitch, lang="vi")
        gtts_tempo = spd if (preset["voice"] == GTTS_MARKER and abs(spd - 1.0) > 0.02) else None
        pcm = media.trim_silence(await media.decode_audio_with_fx(raw, ai_fx=preset.get("ai_fx"), tempo=gtts_tempo))
        pcm = media.master_voice_pcm(pcm, target_rms=0.20, peak_limit=0.94)
        tmp = await media.run([
            "ffmpeg", "-v", "error", "-f", "f32le", "-ar", str(SR), "-ac", "2", "-i", "pipe:0",
            "-ac", "1", "-ar", "24000", "-c:a", "libmp3lame", "-b:a", "48k", "-f", "mp3", "-",
        ], input=pcm.astype(np.float32).tobytes())
        data = tmp
    else:
        data = await _synth_mp3_bytes(sample_text, preset["voice"], rate=rate, pitch_hz=pitch, lang="vi")
    if data:
        if len(_PREVIEW_CACHE) > 120:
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
) -> np.ndarray:
    """Tổng hợp câu thuyết minh khớp sát khẩu hình (lip-sync): mở tiếng đúng lúc nhân vật nói và kết thúc gọn khi khép miệng."""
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

    raw = await _synth_mp3_bytes(text, voice, rate=rate, pitch_hz=pitch_hz, lang=lang)
    if not raw:
        return np.zeros((0, 2), np.float32)

    gtts_tempo = spd if (voice == GTTS_MARKER and abs(spd - 1.0) > 0.02) else None
    pcm = media.trim_silence(await media.decode_audio_with_fx(raw, ai_fx=ai_fx, tempo=gtts_tempo))
    if len(pcm) == 0:
        return pcm

    d = len(pcm) / SR
    max_tempo = 1.48 if voice == GTTS_MARKER else 1.40
    # Nén nhẹ nhịp nếu lời đọc dài hơn khung khẩu hình (lip_target) để không nói thừa sau khi nhân vật khép miệng
    if d > lip_target * 1.02:
        tempo = min(d / lip_target, max_tempo)
        if tempo > 1.02:
            pcm = await media.atempo(pcm, tempo)
            d = len(pcm) / SR

    if d > avail * 1.01:
        tempo2 = min(d / avail, 1.35)
        if tempo2 > 1.02:
            pcm = await media.atempo(pcm, tempo2)

    max_len = int((avail + 0.04) * SR)
    if len(pcm) > max_len:
        pcm = pcm[:max_len].copy()
    return media.shape_voice_clip(pcm, fade_in_s=0.008, fade_out_s=0.032)
