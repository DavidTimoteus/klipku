"""Local ONNX Subject Cutout Engine untuk Thumbnail Studio v2.

Menggunakan model silueta.onnx (44 MB, U2Net-Silueta) langsung via onnxruntime
tanpa dependensi berat, dengan caching singleton thread-safe di RAM.
"""
import gc
import threading
import time
from pathlib import Path

import cv2
import numpy as np
from PIL import Image, ImageFilter

import hardware_profile as hp
import model_manager
import resource_manager

_LOCK = threading.Lock()
_SESSION = None
_INPUT_NAME = ""
_LAST_USED = 0.0
_REAPER_STARTED = False


def model_path() -> Path | None:
    return model_manager.resolve_model_file("rembg/silueta.onnx", "rembg/u2netp.onnx")


def cutout_available() -> bool:
    return model_path() is not None


def unload_session() -> bool:
    """Lepaskan sesi ONNX dari RAM (penting pada profil cloud-cpu hemat memori)."""
    global _SESSION, _INPUT_NAME, _LAST_USED
    with _LOCK:
        had = _SESSION is not None
        _SESSION = None
        _INPUT_NAME = ""
        _LAST_USED = 0.0
    if had:
        gc.collect()
    return had


def _idle_reaper():
    global _SESSION, _INPUT_NAME, _LAST_USED
    while True:
        time.sleep(20)
        idle_s = int(hp.defaults().get("onnx_idle_s", 0))
        if idle_s <= 0:
            continue
        should_gc = False
        with _LOCK:
            if _SESSION is not None and _LAST_USED > 0 and (time.time() - _LAST_USED) > idle_s:
                _SESSION = None
                _INPUT_NAME = ""
                _LAST_USED = 0.0
                should_gc = True
        if should_gc:
            gc.collect()


def _start_reaper_once():
    global _REAPER_STARTED
    if not _REAPER_STARTED:
        _REAPER_STARTED = True
        threading.Thread(target=_idle_reaper, name="klipku-onnx-reaper", daemon=True).start()


def _onnx_thread_counts() -> tuple[int, int]:
    if hp.is_cloud_cpu():
        return hp.thread_limit(), 1
    return 4, 1


def _get_session():
    global _SESSION, _INPUT_NAME, _LAST_USED
    with _LOCK:
        if _SESSION is not None:
            _LAST_USED = time.time()
            return _SESSION, _INPUT_NAME
        mp = model_path()
        if mp is None:
            return None, ""
        import onnxruntime as ort
        intra, inter = _onnx_thread_counts()
        opts = ort.SessionOptions()
        opts.intra_op_num_threads = intra
        opts.inter_op_num_threads = inter
        opts.graph_optimization_level = ort.GraphOptimizationLevel.ORT_ENABLE_ALL
        sess = ort.InferenceSession(str(mp), sess_options=opts, providers=["CPUExecutionProvider"])
        _SESSION = sess
        _INPUT_NAME = sess.get_inputs()[0].name
        _LAST_USED = time.time()
        _start_reaper_once()
        return _SESSION, _INPUT_NAME


def _preprocess(rgb_img: Image.Image) -> np.ndarray:
    im = rgb_img.convert("RGB").resize((320, 320), Image.Resampling.BILINEAR)
    arr = np.asarray(im, dtype=np.float32)
    mx = float(arr.max())
    if mx > 0:
        arr /= mx
    mean = np.array([0.485, 0.456, 0.406], dtype=np.float32)
    std = np.array([0.229, 0.224, 0.225], dtype=np.float32)
    arr = (arr - mean) / std
    return np.transpose(arr, (2, 0, 1))[None, :, :, :].astype(np.float32)


def extract_subject_mask(rgb_img: Image.Image) -> Image.Image | None:
    """Kembalikan alpha mask (mode 'L') subjek utama, atau None jika subjek tidak jelas."""
    global _LAST_USED
    if not cutout_available():
        return None
    try:
        tensor = _preprocess(rgb_img)
        with resource_manager.acquire_heavy("thumbnail_cutout", prefer_slot="onnx_cutout", timeout_s=120.0):
            if hp.is_cloud_cpu():
                resource_manager.require_ram(600, "Thumbnail ONNX Cutout")
            sess, in_name = _get_session()
            if sess is None:
                return None
            pred = sess.run(None, {in_name: tensor})[0]
            with _LOCK:
                _LAST_USED = time.time()
        mat = pred[0, 0] if pred.ndim == 4 else np.squeeze(pred)
        lo, hi = float(mat.min()), float(mat.max())
        if hi - lo < 1e-4:
            return None
        norm = (mat - lo) / (hi - lo)
        # Tingkatkan ketegasan tepi (soft S-curve) agar tidak buram/tembus
        norm = np.clip((norm - 0.18) / 0.68, 0.0, 1.0)
        cov = float((norm > 0.5).mean())
        if cov < 0.04 or cov > 0.90:
            return None
        mask_u8 = (norm * 255.0).astype(np.uint8)
        W, H = rgb_img.size
        resized = cv2.resize(mask_u8, (W, H), interpolation=cv2.INTER_CUBIC)
        # Hilangkan bintik noise kecil di luar subjek
        k = max(3, (min(W, H) // 180) | 1)
        kernel = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (k, k))
        cleaned = cv2.morphologyEx(resized, cv2.MORPH_OPEN, kernel)
        cleaned = cv2.GaussianBlur(cleaned, (0, 0), max(1.0, min(W, H) / 480.0))
        return Image.fromarray(cleaned, mode="L")
    except Exception:  # noqa: BLE001
        return None


def _hex_rgb(h: str) -> tuple[int, int, int]:
    h = (h or "#FFFFFF").strip().lstrip("#")
    if len(h) != 6:
        return (255, 255, 255)
    return int(h[0:2], 16), int(h[2:4], 16), int(h[4:6], 16)


def _shadow_layer(m_arr: np.ndarray, W: int, H: int) -> Image.Image:
    sh = np.zeros((H, W, 4), dtype=np.uint8)
    shifted = np.roll(np.roll(m_arr, max(8, W // 55), axis=1), max(8, H // 65), axis=0)
    sh[:, :, 3] = np.clip(cv2.GaussianBlur(shifted.astype(np.float32), (0, 0), max(10, W / 42)) * 0.72, 0, 255).astype(np.uint8)
    return Image.fromarray(sh, mode="RGBA")


def _rim_glow_layer(m_arr: np.ndarray, W: int, H: int, rim_color: str, rim_blur: int) -> Image.Image:
    rad = max(5, round(min(W, H) * 0.016))
    kern = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (rad * 2 + 1, rad * 2 + 1))
    glow_a = cv2.GaussianBlur(cv2.dilate(m_arr, kern).astype(np.float32), (0, 0), max(6.0, float(rim_blur)))
    glow_arr = np.zeros((H, W, 4), dtype=np.uint8)
    glow_arr[:, :, :3] = _hex_rgb(rim_color)
    glow_arr[:, :, 3] = np.clip(glow_a * 0.92, 0, 255).astype(np.uint8)
    return Image.fromarray(glow_arr, mode="RGBA")


def _outline_layer(m_arr: np.ndarray, W: int, H: int, outline_px: int, outline_color: str) -> Image.Image:
    kern = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (outline_px * 2 + 1, outline_px * 2 + 1))
    dil = cv2.GaussianBlur(cv2.dilate((m_arr > 125).astype(np.uint8) * 255, kern), (3, 3), 0)
    ol_arr = np.zeros((H, W, 4), dtype=np.uint8)
    ol_arr[:, :, :3] = _hex_rgb(outline_color)
    ol_arr[:, :, 3] = dil
    return Image.fromarray(ol_arr, mode="RGBA")


def _light_wrap_layer(m_arr: np.ndarray, W: int, H: int, rim_color: str) -> Image.Image:
    erode_k = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (9, 9))
    edge = np.clip(m_arr.astype(np.int16) - cv2.erode(m_arr, erode_k).astype(np.int16), 0, 255).astype(np.uint8)
    wrap = Image.new("RGBA", (W, H), (*_hex_rgb(rim_color), 0))
    wrap.putalpha(Image.fromarray((edge * 0.55).astype(np.uint8), mode="L").filter(ImageFilter.GaussianBlur(radius=3)))
    return wrap


def build_subject_layer(
    rgb_img: Image.Image,
    mask: Image.Image,
    *,
    outline_px: int = 0,
    outline_color: str = "#FFFFFF",
    rim_color: str | None = None,
    rim_blur: int = 20,
    drop_shadow: bool = False,
) -> Image.Image:
    """Bangun layer RGBA subjek dengan opsi sticker outline, rim-light glow, & drop shadow."""
    W, H = rgb_img.size
    m_arr = np.array(mask, dtype=np.uint8)
    out = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    if drop_shadow:
        out = Image.alpha_composite(out, _shadow_layer(m_arr, W, H))
    if rim_color:
        out = Image.alpha_composite(out, _rim_glow_layer(m_arr, W, H, rim_color, rim_blur))
    if outline_px > 0:
        out = Image.alpha_composite(out, _outline_layer(m_arr, W, H, outline_px, outline_color))
    fg = rgb_img.convert("RGBA")
    fg.putalpha(mask)
    out = Image.alpha_composite(out, fg)
    if rim_color:
        out = Image.alpha_composite(out, _light_wrap_layer(m_arr, W, H, rim_color))
    return out
