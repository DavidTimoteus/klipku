"""True 30 FPS Sub-Pixel Physics Motion Engine untuk Subtitle Kacaunk v4.

Perbaikan fundamental agar animasi 100% silky smooth (setara CapCut / Remotion):
- Sub-pixel float affine transform via cv2.warpAffine (INTER_CUBIC) -> 0% integer-pixel jitter!
- Color crossfade 4-frame saat kata aktif berubah menjadi putih settled (tidak jepret kasar).
- Direct 30fps raw RGBA pipe -> pre-baked lossless alpha MOV (qtrle) -> 0% FFmpeg concat PTS snap!
- Pola 2-kata bergantian (kacaunk_duo_alt, kacaunk_duo_progressive, kacaunk_duo_swap) + 5 preset klasik.
"""
import math
import subprocess
from pathlib import Path

import cv2
import numpy as np
from PIL import Image, ImageDraw, ImageFilter

from config import FFMPEG, NO_WINDOW

FPS = 30.0
DT = 1.0 / FPS

DUO_PRESETS = {"kacaunk_duo_alt", "kacaunk_duo_progressive", "kacaunk_duo_swap"}

MOTION_PRESETS = {
    "kacaunk_ori_1line": {
        "id": "kacaunk_ori_1line",
        "name": "Kacaunk Ori 1-Baris (Karaoke 4–5 Kata)",
        "desc": "Gaya @kacaunk asli: 1 baris 4–5 kata utuh, 0° miring, pop dari bawah 0.75x→1.14x→1.07x + reflow inline.",
        "max_words": 5,
    },
    "kacaunk_duo_alt": {
        "id": "kacaunk_duo_alt",
        "name": "Kacaunk Duo 2-Kata (Kuning ↔ Putih)",
        "desc": "Default v4: 2 kata per blok, aktif Kuning-Emas <-> non-aktif Putih crossfade halus 30fps sub-pixel.",
        "max_words": 2,
    },
    "kacaunk_duo_progressive": {
        "id": "kacaunk_duo_progressive",
        "name": "Kacaunk Duo Slide (1 → 2 Kata)",
        "desc": "Kata #1 muncul Kuning di tengah, lalu meluncur halus ke kiri jadi Putih saat kata #2 pop-in Kuning.",
        "max_words": 2,
    },
    "kacaunk_duo_swap": {
        "id": "kacaunk_duo_swap",
        "name": "Kacaunk Duo Kontras (Kuning | Putih)",
        "desc": "2 kata berpasangan kontras Kuning & Putih bergantian tiap blok dengan spring pop aktif.",
        "max_words": 2,
    },
    "kacaunk_spring": {
        "id": "kacaunk_spring",
        "name": "Kacaunk Spring (3–4 Kata)",
        "desc": "3–4 kata per blok dengan overshoot elastis sub-pixel, naik halus, & miring bergantian.",
        "max_words": 4,
    },
    "bounce_karaoke": {
        "id": "bounce_karaoke",
        "name": "Bounce Karaoke",
        "desc": "Pantulan vertikal energik per kata aktif ala CapCut / Hormozi.",
        "max_words": 3,
    },
    "word_pop": {
        "id": "word_pop",
        "name": "Word-by-Word Pop",
        "desc": "Kata muncul satu per satu dengan pop-in elastis dan slide naik.",
        "max_words": 3,
    },
    "glow_pill": {
        "id": "glow_pill",
        "name": "Glow Pill Slide",
        "desc": "Kapsul neon meluncur sub-pixel mulus mengikuti kata aktif.",
        "max_words": 3,
    },
    "hero_punch": {
        "id": "hero_punch",
        "name": "Hero Impact Punch",
        "desc": "Spring sub-pixel + micro-shake deterministik & scale burst pada kata Hero.",
        "max_words": 3,
    },
}


def preset_max_words(preset: str, theme_default: int = 4) -> int:
    meta = MOTION_PRESETS.get(preset)
    if meta and "max_words" in meta:
        return int(meta["max_words"])
    return max(1, int(theme_default))


def clamp01(t: float) -> float:
    return 0.0 if t <= 0.0 else (1.0 if t >= 1.0 else t)


def smootherstep(t: float) -> float:
    u = clamp01(t)
    return u * u * u * (u * (6.0 * u - 15.0) + 10.0)


def ease_out_cubic(t: float) -> float:
    u = 1.0 - clamp01(t)
    return 1.0 - u * u * u


def back_out(t: float, c1: float = 1.70158) -> float:
    u = clamp01(t) - 1.0
    return 1.0 + (c1 + 1.0) * (u ** 3) + c1 * (u ** 2)


def spring_ease(t: float, omega: float = 14.5, zeta: float = 0.56) -> float:
    u = clamp01(t)
    if u >= 1.0:
        return 1.0
    wd = omega * math.sqrt(max(0.05, 1.0 - zeta * zeta))
    env = math.exp(-zeta * omega * u)
    return 1.0 - env * (math.cos(wd * u) + (zeta * omega / wd) * math.sin(wd * u))


def _wrap_single_line_rows(base_sprites: list[Image.Image], max_line_w: int, word_gap: int,
                           breaks: set[int]) -> list[list[tuple[int, Image.Image]]]:
    rows, cur_row, cur_w = [], [], 0
    for idx, img in enumerate(base_sprites):
        add_w = img.width + (word_gap if cur_row else 0)
        if cur_row and (idx in breaks or cur_w + add_w > max_line_w):
            rows.append(cur_row)
            cur_row, cur_w = [(idx, img)], img.width
        else:
            cur_row.append((idx, img))
            cur_w += add_w
    if cur_row:
        rows.append(cur_row)
    return rows


def _split_sprites_into_rows(base_sprites: list[Image.Image], max_line_w: int, word_gap: int,
                             max_lines: int = 1, words_per_line: int = 0,
                             line_breaks: set[int] | None = None) -> list[list[tuple[int, Image.Image]]]:
    n = len(base_sprites)
    if n == 0:
        return []
    breaks = {i for i in (line_breaks or set()) if 0 < i < n}
    if max_lines >= 2 and n >= 2:
        cut = min(breaks) if breaks else (
            min(n - 1, words_per_line) if (words_per_line >= 1 and n > words_per_line) else math.ceil(n / 2)
        )
        return [r for r in ([(i, base_sprites[i]) for i in range(cut)], [(i, base_sprites[i]) for i in range(cut, n)]) if r]
    return _wrap_single_line_rows(base_sprites, max_line_w, word_gap, breaks)


def _layout_w(idx: int, im: Image.Image, slot_widths: list[float] | None) -> float:
    return float(slot_widths[idx]) if (slot_widths is not None and 0 <= idx < len(slot_widths)) else float(im.width)


def _row_cx_offset(im: Image.Image, slot_w: float, idx: int, ink_cxs: list[float] | None) -> float:
    if ink_cxs is not None and 0 <= idx < len(ink_cxs):
        return (im.width / 2.0) - float(ink_cxs[idx]) + (slot_w / 2.0)
    return slot_w / 2.0


def _chunk_rows(base_sprites: list[Image.Image], max_line_w: int, word_gap: int,
                max_lines: int, words_per_line: int, line_breaks: set[int] | None, force_single_row: bool):
    if force_single_row and not line_breaks:
        return [[(i, im) for i, im in enumerate(base_sprites)]] if base_sprites else []
    return _split_sprites_into_rows(base_sprites, max_line_w, word_gap, max_lines, words_per_line, line_breaks)


def _row_raw_left(align: str, target_cx: float, block_w: float, rw: float) -> float:
    if align == "left":
        return target_cx - block_w / 2.0
    return (target_cx + block_w / 2.0 - rw) if align == "right" else (target_cx - rw / 2.0)


def _row_cy(cur_y: int, rh: int, im: Image.Image, idx: int, row_base_off: float, ink_bys: list[float] | None) -> float:
    if ink_bys is not None and 0 <= idx < len(ink_bys):
        return float(cur_y + row_base_off + (im.height / 2.0 - float(ink_bys[idx])))
    return float(cur_y + (rh - im.height) // 2 + im.height / 2.0)


def compute_chunk_anchors(base_sprites: list[Image.Image], width: int, height: int, y_px: int,
                          word_gap: int, pad_x: int, center_x_frac: float = 0.5, *,
                          max_lines: int = 1, words_per_line: int = 0,
                          line_breaks: set[int] | None = None, line_gap: float = 1.0,
                          align: str = "center", slot_widths: list[float] | None = None,
                          ink_cxs: list[float] | None = None, ink_bys: list[float] | None = None,
                          force_single_row: bool = False) -> list[dict]:
    """Hitung pusat (cx, cy) float tetap untuk tiap kata dalam chunk (1/2 baris, align, line_gap, & custom X/Y)."""
    eff_pad = 12 if force_single_row else pad_x
    rows = _chunk_rows(
        base_sprites, (width - 16) if force_single_row else max(200, width - pad_x * 2),
        word_gap, max_lines, words_per_line, line_breaks, force_single_row,
    )
    if not rows:
        return []
    row_hs = [max(im.height for _, im in r) for r in rows]
    gap_factor = max(0.6, min(1.8, float(line_gap or 1.0)))
    row_gap = max(0, round((sum(row_hs) / len(row_hs)) * 0.10 * gap_factor)) if len(rows) > 1 else 0
    total_h = sum(row_hs) + row_gap * (len(rows) - 1)
    cur_y = max(28, min(height - total_h - 28, y_px - total_h // 2))
    target_cx = max(0.08, min(0.92, float(center_x_frac))) * width
    row_ws = [sum(_layout_w(idx, im, slot_widths) for idx, im in r) + word_gap * (len(r) - 1) for r in rows]
    block_w = max(row_ws)

    anchors: list[dict] = [{} for _ in base_sprites]
    for row, rh, rw in zip(rows, row_hs, row_ws):
        raw_left = _row_raw_left(align, target_cx, block_w, rw)
        min_left = max(4.0, (width - rw) / 2.0) if rw > (width - eff_pad * 2) else float(eff_pad)
        cx_left = max(min_left, min(width - min_left - rw, raw_left))
        base_off = max(float(ink_bys[idx]) for idx, _ in row) if ink_bys is not None else 0.0
        for idx, im in row:
            sw_slot = _layout_w(idx, im, slot_widths)
            anchors[idx] = {
                "cx": float(cx_left + _row_cx_offset(im, sw_slot, idx, ink_cxs)),
                "cy": _row_cy(cur_y, rh, im, idx, base_off, ink_bys),
                "w": im.width,
                "h": im.height,
            }
            cx_left += sw_slot + word_gap
        cur_y += rh + row_gap
    return anchors


def _motion_ori_1line(p: float, pop_scale: float, rise_px: float, _rot_max: float, _sign: float, _h: bool, _wi: int, scale_f: float):
    """Kurva @kacaunk asli (@60fps): muncul dari bawah (+19px, 0.75x) -> overshoot (-5px, 1.14x) -> tahan (-2px, 1.07x)."""
    end_sc = max(1.02, pop_scale)
    peak_sc = end_sc + 0.07
    peak_dy = -min(8.0 * scale_f, max(3.0 * scale_f, rise_px))
    end_dy = -2.0 * scale_f
    if p <= 0.50:
        u = smootherstep(p / 0.50)
        sc = 0.75 + (peak_sc - 0.75) * u
        dy = (19.0 * scale_f) + (peak_dy - 19.0 * scale_f) * u
    else:
        v = smootherstep((p - 0.50) / 0.50)
        sc = peak_sc + (end_sc - peak_sc) * v
        dy = peak_dy + (end_dy - peak_dy) * v
    return sc, dy, 0.0, 0.0


def _motion_duo(p: float, pop_scale: float, rise_px: float, rot_max: float, sign: float, _h: bool, _wi: int, _sf: float):
    """Kurva khusus Kacaunk Duo: pop-in elastis mulus tanpa overshoot berlebih."""
    bo = back_out(p, c1=1.55)
    decay = 1.0 - smootherstep(p)
    sc = 0.84 + (pop_scale - 0.84 + 0.05) * bo
    dy = -rise_px * 1.15 * decay
    rot = sign * (rot_max * 0.82) * decay
    return sc, dy, rot, 0.0


def _motion_bounce(p: float, pop_scale: float, rise_px: float, rot_max: float, sign: float, _h: bool, _wi: int, _sf: float):
    arc = math.sin(math.pi * min(1.0, p * 1.15))
    return 1.0 + (pop_scale - 1.0 + 0.09) * arc + 0.04 * ease_out_cubic(p), -rise_px * 2.1 * arc, sign * rot_max * 0.75 * arc, 0.0


def _motion_word_pop(p: float, _pop: float, rise_px: float, rot_max: float, sign: float, _h: bool, _wi: int, _sf: float):
    decay = 1.0 - smootherstep(p)
    return 0.68 + 0.36 * back_out(p, c1=1.9), (1.0 - ease_out_cubic(p)) * rise_px * 1.5, sign * rot_max * 0.55 * decay, 0.0


def _motion_glow_pill(p: float, _pop: float, rise_px: float, _rot: float, _sign: float, _h: bool, _wi: int, _sf: float):
    s = math.sin(math.pi * p)
    return 1.0 + 0.06 * s + 0.03 * ease_out_cubic(p), -rise_px * 0.55 * s, 0.0, 0.0


def _motion_hero_punch(p: float, pop_scale: float, rise_px: float, rot_max: float, sign: float, is_hero: bool, word_idx: int, scale_f: float):
    decay = 1.0 - smootherstep(p)
    sp = spring_ease(p, omega=15.5, zeta=0.48)
    sc = 0.90 + (pop_scale - 0.90 + (0.14 if is_hero else 0.06)) * sp
    dy = -rise_px * 1.35 * decay
    rot = sign * rot_max * (1.25 if is_hero else 0.85) * decay
    dx = 0.0
    if is_hero and p < 0.45:
        amp = 7.0 * scale_f * (1.0 - p / 0.45)
        dx = amp * math.sin(p * 38.0 + word_idx * 1.618)
        dy += amp * 0.6 * math.cos(p * 31.0 + word_idx)
    return sc, dy, rot, dx


def _motion_spring(p: float, pop_scale: float, rise_px: float, rot_max: float, sign: float, _h: bool, _wi: int, _sf: float):
    decay = 1.0 - smootherstep(p)
    sc = 0.90 + (pop_scale - 0.90 + 0.04) * spring_ease(p, omega=14.0, zeta=0.55)
    return sc, -rise_px * 1.25 * decay, sign * rot_max * decay, 0.0


_MOTION_FN = {
    "kacaunk_ori_1line": _motion_ori_1line,
    "kacaunk_duo_alt": _motion_duo,
    "kacaunk_duo_progressive": _motion_duo,
    "kacaunk_duo_swap": _motion_duo,
    "bounce_karaoke": _motion_bounce,
    "word_pop": _motion_word_pop,
    "glow_pill": _motion_glow_pill,
    "hero_punch": _motion_hero_punch,
    "kacaunk_spring": _motion_spring,
}


def _word_motion_params(preset: str, progress: float, word_idx: int, is_hero: bool,
                        theme: dict, scale_f: float) -> tuple[float, float, float, float]:
    mot = theme.get("motion") or {}
    pop_scale = float(mot.get("popScale", 1.07))
    rise_px = float(mot.get("popRisePx", 10.0)) * scale_f
    rot_max = float(mot.get("popRotateDeg", 3.6))
    sign = (1.0 if word_idx % 2 == 0 else -1.0) if mot.get("alternateRotation", True) else 1.0
    return _MOTION_FN.get(preset, _motion_duo)(clamp01(progress), pop_scale, rise_px, rot_max, sign, is_hero, word_idx, scale_f)


def _blend_sprite_rgba(dst: np.ndarray, src_rgba: np.ndarray, cx: float, cy: float,
                       scale: float, rot_deg: float, alpha_mul: float):
    """Tempel sprite dengan transformasi affine sub-pixel (float cx/cy, scale, rotasi) ke kanvas RGBA."""
    if alpha_mul <= 0.015:
        return
    H, W = dst.shape[:2]
    sh, sw = src_rgba.shape[:2]
    # Bounding ROI lokal agar warpAffine hanya memproses area di sekitar kata (sangat cepat!)
    diag = math.hypot(sw, sh) * max(1.0, scale) * 0.62 + 8.0
    x0 = max(0, int(math.floor(cx - diag)))
    y0 = max(0, int(math.floor(cy - diag)))
    x1 = min(W, int(math.ceil(cx + diag)))
    y1 = min(H, int(math.ceil(cy + diag)))
    rw, rh = x1 - x0, y1 - y0
    if rw <= 1 or rh <= 1:
        return

    M = cv2.getRotationMatrix2D((sw / 2.0, sh / 2.0), rot_deg, scale)
    M[0, 2] += (cx - x0) - sw / 2.0
    M[1, 2] += (cy - y0) - sh / 2.0
    warped = cv2.warpAffine(
        src_rgba, M, (rw, rh),
        flags=cv2.INTER_CUBIC, borderMode=cv2.BORDER_CONSTANT, borderValue=(0, 0, 0, 0),
    )
    sa = (warped[:, :, 3].astype(np.float32) / 255.0) * alpha_mul
    if sa.max() <= 0.002:
        return
    roi = dst[y0:y1, x0:x1]
    da = roi[:, :, 3].astype(np.float32) / 255.0
    out_a = sa + da * (1.0 - sa)
    safe_a = np.where(out_a > 1e-5, out_a, 1.0)
    for c in range(3):
        sc_f = warped[:, :, c].astype(np.float32)
        dc_f = roi[:, :, c].astype(np.float32)
        roi[:, :, c] = np.clip((sc_f * sa + dc_f * da * (1.0 - sa)) / safe_a, 0, 255).astype(np.uint8)
    roi[:, :, 3] = np.clip(out_a * 255.0, 0, 255).astype(np.uint8)


def _draw_glow_pill_np(canvas: np.ndarray, anchors: list[dict], active_wi: int, progress: float,
                       accent_rgb: tuple[int, int, int], scale_f: float, chunk_alpha: float):
    H, W = canvas.shape[:2]
    cur = anchors[active_wi]
    prev = anchors[active_wi - 1] if active_wi > 0 else cur
    eased = smootherstep(min(1.0, progress * 1.35))
    cx = prev["cx"] + (cur["cx"] - prev["cx"]) * eased
    cy = prev["cy"] + (cur["cy"] - prev["cy"]) * eased
    pw = prev["w"] + (cur["w"] - prev["w"]) * eased + round(26 * scale_f)
    ph = prev["h"] + (cur["h"] - prev["h"]) * eased + round(10 * scale_f)
    layer = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    d = ImageDraw.Draw(layer)
    d.rounded_rectangle((round(cx - pw / 2), round(cy - ph / 2), round(cx + pw / 2), round(cy + ph / 2)),
                        radius=max(10, round(ph * 0.28)), fill=(*accent_rgb, round(215 * chunk_alpha)))
    glow = layer.filter(ImageFilter.GaussianBlur(radius=max(4, round(10 * scale_f))))
    pil_c = Image.alpha_composite(Image.alpha_composite(Image.fromarray(canvas, mode="RGBA"), glow), layer)
    canvas[:] = np.array(pil_c, dtype=np.uint8)


def _duo_progressive_cx(anc_k: dict, width: int, k: int, active_wi: int, word_progress: float, n: int) -> float:
    """Pada mode 1->2 kata: kata #1 mulai di tengah lalu meluncur halus ke anchor kiri saat kata #2 masuk."""
    if n < 2 or k != 0:
        return anc_k["cx"]
    center_x = width / 2.0
    if active_wi == 0:
        return center_x
    if active_wi == 1:
        eased = smootherstep(min(1.0, word_progress * 1.35))
        return center_x + (anc_k["cx"] - center_x) * eased
    return anc_k["cx"]


def _choose_sprite_pair(k: int, active_wi: int, preset: str, chunk_idx: int,
                        word_progress: float, settled_np: list[np.ndarray], active_np: list[np.ndarray]):
    """Kembalikan (primary_np, blend_np, blend_w) untuk mendukung color crossfade halus."""
    if preset == "kacaunk_duo_swap":
        is_yellow = ((k + chunk_idx) % 2 == 0)
        return (active_np[k] if is_yellow else settled_np[k]), None, 0.0
    if k == active_wi:
        return active_np[k], None, 0.0
    # Crossfade halus 4 frame ketika kata sebelumnya (k == active_wi - 1) turun dari kuning ke putih!
    if k == active_wi - 1 and word_progress < 0.55:
        fade_k = 1.0 - smootherstep(word_progress / 0.55)
        return settled_np[k], active_np[k], fade_k
    return settled_np[k], None, 0.0


def _blend_inactive_word(canvas: np.ndarray, k: int, active_wi: int, preset: str, chunk_idx: int,
                         word_progress: float, settled_np: list[np.ndarray], active_np: list[np.ndarray],
                         cx: float, cy: float, chunk_alpha: float, chunk_scale: float,
                         pop_target: float, scale_f: float):
    prim, cross, cw = _choose_sprite_pair(k, active_wi, preset, chunk_idx, word_progress, settled_np, active_np)
    _blend_sprite_rgba(canvas, prim, cx, cy, chunk_scale, 0.0, chunk_alpha)
    if cross is not None and cw > 0.03:
        deact_sc = chunk_scale * (1.0 + ((pop_target - 1.0) if preset == "kacaunk_ori_1line" else 0.03) * cw)
        deact_dy = (-2.0 * scale_f * cw) if preset == "kacaunk_ori_1line" else 0.0
        _blend_sprite_rgba(canvas, cross, cx, cy + deact_dy, deact_sc, 0.0, chunk_alpha * cw)


def compose_animated_frame_np(
    width: int,
    height: int,
    anchors: list[dict],
    settled_np: list[np.ndarray],
    active_np: list[np.ndarray],
    hero_flags: list[bool],
    active_wi: int,
    word_progress: float,
    preset: str,
    theme: dict,
    scale_f: float,
    accent_rgb: tuple[int, int, int],
    *,
    chunk_idx: int = 0,
    chunk_alpha: float = 1.0,
    chunk_dy: float = 0.0,
    chunk_scale: float = 1.0,
    anchors_by_wi: list[list[dict]] | None = None,
) -> np.ndarray:
    """Komposit 1 frame 30fps sub-pixel (NumPy RGBA) dengan zero jitter & smooth crossfade."""
    canvas = np.zeros((height, width, 4), dtype=np.uint8)
    if chunk_alpha <= 0.02:
        return canvas

    cur_anchors = anchors_by_wi[active_wi] if (anchors_by_wi and 0 <= active_wi < len(anchors_by_wi)) else anchors
    if preset == "glow_pill" and 0 <= active_wi < len(cur_anchors):
        _draw_glow_pill_np(canvas, cur_anchors, active_wi, word_progress, accent_rgb, scale_f, chunk_alpha)

    n = len(cur_anchors)
    pop_target = max(1.02, float((theme.get("motion") or {}).get("popScale", 1.07)))
    hide_future = preset in ("word_pop", "kacaunk_duo_progressive")
    for k in range(n):
        if hide_future and k > active_wi:
            continue
        anc = cur_anchors[k]
        cx = _duo_progressive_cx(anc, width, k, active_wi, word_progress, n) if preset == "kacaunk_duo_progressive" else anc["cx"]
        if k == active_wi:
            sc, dy, rot, dx = _word_motion_params(preset, word_progress, k, hero_flags[k], theme, scale_f)
            a_mul = chunk_alpha * (ease_out_cubic(min(1.0, word_progress * 2.4)) if hide_future else 1.0)
            prim, _, _ = _choose_sprite_pair(k, active_wi, preset, chunk_idx, word_progress, settled_np, active_np)
            _blend_sprite_rgba(canvas, prim, cx + dx, anc["cy"] + dy + chunk_dy, sc * chunk_scale, rot, a_mul)
        else:
            _blend_inactive_word(
                canvas, k, active_wi, preset, chunk_idx, word_progress, settled_np, active_np,
                cx, anc["cy"] + chunk_dy, chunk_alpha, chunk_scale, pop_target, scale_f,
            )
    return canvas


def compose_animated_frame(
    width: int, height: int, anchors: list[dict], settled_sprites: list[Image.Image],
    active_sprites: list[Image.Image], hero_flags: list[bool], active_wi: int, word_progress: float,
    preset: str, theme: dict, scale_f: float, accent_rgb: tuple[int, int, int],
    *, chunk_idx: int = 0, chunk_alpha: float = 1.0, chunk_dy: float = 0.0, chunk_scale: float = 1.0,
    anchors_by_wi: list[list[dict]] | None = None,
) -> Image.Image:
    settled_np = [np.array(im, dtype=np.uint8) for im in settled_sprites]
    active_np = [np.array(im, dtype=np.uint8) for im in active_sprites]
    arr = compose_animated_frame_np(
        width, height, anchors, settled_np, active_np, hero_flags, active_wi, word_progress,
        preset, theme, scale_f, accent_rgb, chunk_idx=chunk_idx, chunk_alpha=chunk_alpha,
        chunk_dy=chunk_dy, chunk_scale=chunk_scale, anchors_by_wi=anchors_by_wi,
    )
    return Image.fromarray(arr, mode="RGBA")


def _chunk_state_at(t: float, evs: list[tuple], anim_dur: float, preset: str = "") -> tuple[int, float, float, float, float] | None:
    """Hitung state animasi (wi, word_prog, chunk_alpha, chunk_dy, chunk_scale) tepat pada waktu t."""
    if not evs or t < evs[0][0] or t >= evs[-1][1]:
        return None
    if preset == "kacaunk_ori_1line":
        c_alpha, c_dy, c_scale = 1.0, 0.0, 1.0
    else:
        s0, e_end = evs[0][0], evs[-1][1]
        c_in = min(1.0, (t - s0) / 0.13)
        c_out = min(1.0, (e_end - t) / 0.10) if (e_end - s0) > 0.25 else 1.0
        c_alpha = smootherstep(c_in) * smootherstep(c_out)
        c_dy = (1.0 - ease_out_cubic(c_in)) * 16.0 + (1.0 - smootherstep(c_out)) * 8.0
        c_scale = (0.94 + 0.06 * ease_out_cubic(c_in)) * (0.96 + 0.04 * smootherstep(c_out))

    for s, e, _g, wi in evs:
        if s <= t < e:
            prog = min(1.0, max(0.0, (t - s) / anim_dur))
            return wi, prog, c_alpha, c_dy, c_scale
    return None


def _frame_bytes_at(
    t: float, ci: int, b: dict, width: int, height: int, anim_dur: float,
    preset: str, theme: dict, blank_bytes: bytes, cache: dict,
) -> bytes:
    st = _chunk_state_at(t, b["evs"], anim_dur, preset=preset)
    if st is None:
        cache["key"] = None
        return blank_bytes
    wi, prog, ca, cdy, csc = st
    is_hold = (prog >= 0.999 and ca >= 0.995 and abs(cdy) < 0.05)
    if is_hold and cache.get("key") == (ci, wi, "hold"):
        return cache["bytes"]
    arr = compose_animated_frame_np(
        width, height, b["anchors"], b["settled_np"], b["active_np"], b["heroes"],
        wi, 1.0 if is_hold else prog, preset, theme, b["scale_f"], b["acc_rgb"],
        chunk_idx=ci, chunk_alpha=1.0 if is_hold else ca,
        chunk_dy=0.0 if is_hold else cdy * b["scale_f"], chunk_scale=1.0 if is_hold else csc,
        anchors_by_wi=b.get("anchors_by_wi"),
    )
    raw = arr.tobytes()
    if is_hold:
        cache["key"], cache["bytes"] = (ci, wi, "hold"), raw
    else:
        cache["key"] = None
    return raw


def compute_bundles_roi(chunk_bundles: list[dict], width: int, height: int) -> tuple[int, int, int, int]:
    """Hitung bounding-box ROI minimal untuk semua chunk subtitle guna memangkas bandwidth pipe RGBA."""
    xs0, ys0, xs1, ys1 = [], [], [], []
    for b in chunk_bundles:
        sf = float(b.get("scale_f") or 1.0)
        pad_x = max(40.0, 56.0 * sf)
        pad_y = max(48.0, 72.0 * sf)
        anc_groups = list(b.get("anchors_by_wi") or ()) + [b.get("anchors") or []]
        for anc_list in anc_groups:
            for anc in anc_list:
                hw = float(anc["w"]) * 0.72 + pad_x
                hh = float(anc["h"]) * 0.78 + pad_y
                xs0.append(anc["cx"] - hw)
                xs1.append(anc["cx"] + hw)
                ys0.append(anc["cy"] - hh)
                ys1.append(anc["cy"] + hh)
    if not xs0:
        return 0, 0, width, height
    x0 = max(0, int(math.floor(min(xs0))) & ~1)
    y0 = max(0, int(math.floor(min(ys0))) & ~1)
    x1 = min(width, (int(math.ceil(max(xs1))) + 1) & ~1)
    y1 = min(height, (int(math.ceil(max(ys1))) + 1) & ~1)
    rw, rh = max(64, x1 - x0), max(64, y1 - y0)
    if x0 + rw > width:
        x0 = max(0, width - rw)
    if y0 + rh > height:
        y0 = max(0, height - rh)
    if (rw * rh) >= (width * height * 0.85):
        return 0, 0, width, height
    return x0, y0, rw, rh


def _shift_bundles(chunk_bundles: list[dict], dx: int, dy: int) -> list[dict]:
    if dx == 0 and dy == 0:
        return chunk_bundles
    shifted = []
    for b in chunk_bundles:
        ancs = [{**a, "cx": a["cx"] - dx, "cy": a["cy"] - dy} for a in b["anchors"]]
        by_wi = [[{**a, "cx": a["cx"] - dx, "cy": a["cy"] - dy} for a in row] for row in b["anchors_by_wi"]] if b.get("anchors_by_wi") else None
        shifted.append({**b, "anchors": ancs, **({"anchors_by_wi": by_wi} if by_wi is not None else {})})
    return shifted


def render_overlay_mov_30fps_roi(
    chunk_bundles: list[dict],
    width: int,
    height: int,
    total_dur: float,
    preset: str,
    theme: dict,
    out_mov: Path,
) -> tuple[Path, tuple[int, int, int, int]]:
    """Pipe frame RGBA 30fps hanya pada bounding-box ROI subtitle (~75-85% lebih hemat bandwidth)."""
    rx, ry, rw, rh = compute_bundles_roi(chunk_bundles, width, height)
    bundles = _shift_bundles(chunk_bundles, rx, ry)
    render_overlay_mov_30fps(bundles, rw, rh, total_dur, preset, theme, out_mov)
    return out_mov, (rx, ry, rw, rh)


def _pipe_motion_mov(cmd: list[str], chunk_bundles: list[dict], width: int, height: int,
                     total_frames: int, anim_dur: float, preset: str, theme: dict, blank_bytes: bytes):
    import os
    import proc as proc_mod
    extra = {"start_new_session": True} if os.name != "nt" else {}
    proc = subprocess.Popen(cmd, stdin=subprocess.PIPE, stderr=subprocess.PIPE, creationflags=NO_WINDOW, **extra)
    cache: dict = {"key": None, "bytes": blank_bytes}
    ci = 0
    try:
        assert proc.stdin is not None
        for fi in range(total_frames):
            t = fi / FPS
            while ci < len(chunk_bundles) and t >= chunk_bundles[ci]["end"]:
                ci += 1
            if ci >= len(chunk_bundles) or t < chunk_bundles[ci]["start"]:
                proc.stdin.write(blank_bytes)
                cache["key"] = None
                continue
            proc.stdin.write(_frame_bytes_at(t, ci, chunk_bundles[ci], width, height, anim_dur, preset, theme, blank_bytes, cache))
        proc.stdin.close()
        err = proc.stderr.read().decode("utf-8", errors="replace") if proc.stderr else ""
        if proc.wait(timeout=180) != 0:
            raise RuntimeError(f"FFmpeg qtrle subtitle overlay gagal: {err[:300]}")
    finally:
        if proc.stderr is not None:
            proc.stderr.close()
        if proc.poll() is None:
            proc_mod.kill_process_tree(proc)


def render_overlay_mov_30fps(
    chunk_bundles: list[dict],
    width: int,
    height: int,
    total_dur: float,
    preset: str,
    theme: dict,
    out_mov: Path,
) -> Path:
    """Pipe frame RGBA 30fps murni langsung ke FFmpeg qtrle lossless alpha MOV (zero PTS snap)."""
    import hardware_profile as hp
    anim_dur = 0.20 if preset == "kacaunk_ori_1line" else max(0.18, min(0.32, float((theme.get("motion") or {}).get("decayFrames", 6.5)) / FPS + 0.05))
    total_frames = max(1, int(math.ceil((total_dur + 0.05) * FPS)))
    blank_bytes = bytes(width * height * 4)
    cmd = [
        str(FFMPEG), "-hide_banner", "-loglevel", "error", "-y",
        "-f", "rawvideo", "-pix_fmt", "rgba", "-s", f"{width}x{height}", "-r", str(int(FPS)), "-i", "pipe:0",
        "-c:v", "qtrle", "-pix_fmt", "argb", str(out_mov),
    ]
    if hp.is_cloud_cpu():
        import resource_manager
        resource_manager.require_ram(800, "Subtitle animasi 30fps RGBA")
        with resource_manager.acquire("cpu_heavy", "motion_v3_overlay", timeout_s=1800.0):
            _pipe_motion_mov(cmd, chunk_bundles, width, height, total_frames, anim_dur, preset, theme, blank_bytes)
    else:
        _pipe_motion_mov(cmd, chunk_bundles, width, height, total_frames, anim_dur, preset, theme, blank_bytes)
    return out_mov
