"""Tách giọng nói khỏi nhạc nền bằng Demucs (Meta AI) – giữ lại nhạc/hiệu ứng, bỏ lời thoại gốc."""
import logging
import os
import threading

import numpy as np

from . import config

log = logging.getLogger("dichphim.sep")
_model = None
_device = "cpu"
_lock = threading.Lock()
_available = None

SR = config.SAMPLE_RATE


def available() -> bool:
    global _available
    if _available is None:
        if config.DISABLE_DEMUCS:
            _available = False
        else:
            try:
                import demucs  # noqa: F401
                import torch  # noqa: F401
                _available = True
            except Exception:
                _available = False
    return _available


def _get_model():
    global _model, _device
    if _model is None:
        import torch
        from demucs.pretrained import get_model

        _device = "cuda" if torch.cuda.is_available() else "cpu"
        if _device == "cpu":
            torch.set_num_threads(max(1, os.cpu_count() or 1))

        env_model = os.getenv("DEMUCS_MODEL")
        # Trên CPU không có GPU: dùng 1 submodel MDX của Demucs (nhanh gấp ~2.7 lần htdemucs, >1.3x realtime trên 2 nhân)
        if env_model:
            loaded = get_model(env_model)
            _model = loaded.models[0] if (_device == "cpu" and hasattr(loaded, "models")) else loaded
            chosen = env_model
        elif _device == "cpu":
            loaded = get_model("mdx")
            _model = loaded.models[0] if hasattr(loaded, "models") else loaded
            chosen = "mdx-fast (CPU)"
        else:
            _model = get_model("htdemucs")
            chosen = "htdemucs (GPU)"

        _model.to(_device)
        _model.eval()
        log.info("Đã nạp mô hình tách giọng Demucs: %s trên %s", chosen, _device)
    return _model


def warmup() -> None:
    if available():
        try:
            with _lock:
                _get_model()
        except Exception as e:
            log.warning("Không nạp được Demucs: %s", e)


def _merge_spans(spans: list[tuple[float, float]], total_dur: float,
                 pad: float = 0.35, min_gap: float = 1.2) -> list[tuple[int, int]]:
    if not spans:
        return []
    merged: list[list[float]] = []
    for s, e in sorted(spans):
        a = max(0.0, s - pad)
        b = min(total_dur, e + pad)
        if b <= a:
            continue
        if merged and a - merged[-1][1] <= min_gap:
            merged[-1][1] = max(merged[-1][1], b)
        else:
            merged.append([a, b])
    return [(int(a * SR), int(b * SR)) for a, b in merged]


def _separate_chunk(model, chunk: np.ndarray) -> np.ndarray:
    import torch
    from demucs.apply import apply_model

    if len(chunk) < int(0.25 * SR):
        return chunk * 0.2
    wav = torch.from_numpy(np.ascontiguousarray(chunk.T))
    ref = wav.mean(0)
    mean, std = ref.mean(), ref.std() + 1e-8
    with torch.no_grad():
        inp = ((wav - mean) / std)[None].to(_device)
        src = apply_model(model, inp, device=_device,
                          shifts=0, split=True, overlap=0.1, progress=False)[0].cpu()
    src = src * std + mean
    vi = model.sources.index("vocals")
    bg = sum(src[i] for i in range(len(model.sources)) if i != vi)
    out = bg.T.contiguous().numpy().astype(np.float32)
    return out[:len(chunk)] if len(out) >= len(chunk) else np.pad(out, ((0, len(chunk) - len(out)), (0, 0)))


def background(audio: np.ndarray, spans: list[tuple[float, float]] | None = None) -> np.ndarray:
    """
    audio: (n, 2) float32 @44.1kHz → nhạc nền + hiệu ứng không lời, cùng shape.
    Nếu truyền `spans` (các khoảng có lời thoại), chỉ chạy Demucs trên vùng có thoại và
    crossfade mượt với âm thanh gốc ở vùng không thoại để bảo toàn 100% nhạc gốc & tăng tốc CPU.
    """
    n = len(audio)
    if n == 0:
        return audio
    if spans is not None and len(spans) == 0:
        return audio.copy()

    total_dur = n / SR
    windows = _merge_spans(spans, total_dur) if spans is not None else None
    covered = sum(b - a for a, b in windows) / max(1, n) if windows else 1.0

    with _lock:  # CPU có hạn: chạy tuần tự, mỗi lần tận dụng toàn bộ nhân
        model = _get_model()
        if not windows or covered >= 0.82:
            return _separate_chunk(model, audio)

        out = audio.copy()
        fade = int(0.06 * SR)  # 60ms raised-cosine crossfade
        for a, b in windows:
            b = min(n, b)
            if b <= a:
                continue
            bg_slice = _separate_chunk(model, audio[a:b])
            m = len(bg_slice)
            w = np.ones(m, dtype=np.float32)
            f_in = min(fade, m // 2)
            if a > 0 and f_in > 0:
                w[:f_in] = 0.5 * (1.0 - np.cos(np.linspace(0, np.pi, f_in, dtype=np.float32)))
            if b < n and f_in > 0:
                w[-f_in:] = 0.5 * (1.0 + np.cos(np.linspace(0, np.pi, f_in, dtype=np.float32)))
            out[a:b] = audio[a:b] * (1.0 - w[:, None]) + bg_slice * w[:, None]
        return out
