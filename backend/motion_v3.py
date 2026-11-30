"""True 30 FPS Physics Motion Engine untuk Subtitle Kacaunk v3.

Menghilangkan kesan patah-patah / statis 1-PNG-per-kata dengan:
- Zero-jitter anchor layout (kata lain tidak bergeser saat kata aktif pop/tilt)
- Kurva fisika terukur (Penner back.out, damped spring, smootherstep)
- 5 preset kinetic: kacaunk_spring, bounce_karaoke, word_pop, glow_pill, hero_punch
- Hybrid 30fps concat (animasi multi-frame saat onset/transisi + 1 hold frame saat diam)
"""
import math
from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw, ImageFilter

FPS = 30.0
DT = 1.0 / FPS

MOTION_PRESETS = {
    "kacaunk_spring": {
        "id": "kacaunk_spring",
        "name": "Kacaunk Spring (30fps)",
        "desc": "Overshoot elastis, naik halus, miring bergantian kiri-kanan, & chunk fade.",
    },
    "bounce_karaoke": {
        "id": "bounce_karaoke",
        "name": "Bounce Karaoke",
        "desc": "Pantulan vertikal energik per kata aktif ala CapCut / Hormozi.",
    },
    "word_pop": {
        "id": "word_pop",
        "name": "Word-by-Word Pop",
        "desc": "Kata muncul satu per satu dengan pop-in elastis dan slide naik.",
    },
    "glow_pill": {
        "id": "glow_pill",
        "name": "Glow Pill Slide",
        "desc": "Kapsul neon meluncur mulus (interpolasi posisi) mengikuti kata aktif.",
    },
    "hero_punch": {
        "id": "hero_punch",
        "name": "Hero Impact Punch",
        "desc": "Spring 30fps + micro-shake deterministik & scale burst pada kata Hero.",
    },
}


def clamp01(t: float) -> float:
    return 0.0 if t <= 0.0 else (1.0 if t >= 1.0 else t)


def smootherstep(t: float) -> float:
    u = clamp01(t)
    return u * u * u * (u * (6.0 * u - 15.0) + 10.0)


def ease_out_cubic(t: float) -> float:
    u = 1.0 - clamp01(t)
    return 1.0 - u * u * u


def back_out(t: float, c1: float = 1.70158) -> float:
    """Kurva Penner back.out terukur (max overshoot ~1.0877 saat c1=1.70158)."""
    u = clamp01(t) - 1.0
    c3 = c1 + 1.0
    return 1.0 + c3 * (u ** 3) + c1 * (u ** 2)


def spring_ease(t: float, omega: float = 14.5, zeta: float = 0.56) -> float:
    """Damped harmonic spring: mulai 0 -> overshoot halus ~1.12 -> settle 1.0."""
    u = clamp01(t)
    if u >= 1.0:
        return 1.0
    wd = omega * math.sqrt(max(0.05, 1.0 - zeta * zeta))
    env = math.exp(-zeta * omega * u)
    val = 1.0 - env * (math.cos(wd * u) + (zeta * omega / wd) * math.sin(wd * u))
    return val


def _apply_alpha(img: Image.Image, alpha_mul: float) -> Image.Image:
    if alpha_mul >= 0.995:
        return img
    if alpha_mul <= 0.01:
        return Image.new("RGBA", img.size, (0, 0, 0, 0))
    arr = np.array(img, dtype=np.uint8)
    arr[:, :, 3] = np.clip(arr[:, :, 3].astype(np.float32) * alpha_mul, 0, 255).astype(np.uint8)
    return Image.fromarray(arr, mode="RGBA")


def _transform_sprite(sprite: Image.Image, scale: float, rot_deg: float, alpha_mul: float = 1.0) -> Image.Image:
    out = sprite
    if abs(scale - 1.0) > 0.008:
        nw = max(4, round(out.width * scale))
        nh = max(4, round(out.height * scale))
        out = out.resize((nw, nh), Image.Resampling.BILINEAR)
    if abs(rot_deg) > 0.15:
        out = out.rotate(rot_deg, resample=Image.Resampling.BICUBIC, expand=True)
    if alpha_mul < 0.995:
        out = _apply_alpha(out, alpha_mul)
    return out


def compute_chunk_anchors(base_sprites: list[Image.Image], width: int, height: int, y_px: int,
                          word_gap: int, pad_x: int) -> list[dict]:
    """Hitung pusat (cx, cy) tetap untuk tiap kata dalam chunk (zero-jitter layout)."""
    max_line_w = max(200, width - pad_x * 2)
    rows: list[list[tuple[int, Image.Image]]] = []
    cur_row: list[tuple[int, Image.Image]] = []
    cur_w = 0
    for idx, img in enumerate(base_sprites):
        add_w = img.width + (word_gap if cur_row else 0)
        if cur_row and cur_w + add_w > max_line_w:
            rows.append(cur_row)
            cur_row, cur_w = [(idx, img)], img.width
        else:
            cur_row.append((idx, img))
            cur_w += add_w
    if cur_row:
        rows.append(cur_row)

    row_hs = [max(im.height for _, im in r) for r in rows]
    total_h = sum(row_hs)
    cur_y = max(28, min(height - total_h - 28, y_px - total_h // 2))

    anchors: list[dict] = [{} for _ in base_sprites]
    for row, rh in zip(rows, row_hs):
        rw = sum(im.width for _, im in row) + word_gap * (len(row) - 1)
        cx_left = max(pad_x, (width - rw) // 2)
        for idx, im in row:
            cy_top = cur_y + (rh - im.height) // 2
            anchors[idx] = {
                "cx": cx_left + im.width // 2,
                "cy": cy_top + im.height // 2,
                "w": im.width,
                "h": im.height,
            }
            cx_left += im.width + word_gap
        cur_y += rh
    return anchors


def _motion_bounce(p: float, pop_scale: float, rise_px: float, rot_max: float, sign: float, _hero: bool, _wi: int, _sf: float):
    arc = math.sin(math.pi * min(1.0, p * 1.15))
    return 1.0 + (pop_scale - 1.0 + 0.09) * arc + 0.04 * ease_out_cubic(p), -rise_px * 2.1 * arc, sign * rot_max * 0.75 * arc, 0.0


def _motion_word_pop(p: float, _pop: float, rise_px: float, rot_max: float, sign: float, _hero: bool, _wi: int, _sf: float):
    decay = 1.0 - smootherstep(p)
    return 0.62 + 0.44 * back_out(p, c1=2.1), (1.0 - ease_out_cubic(p)) * rise_px * 1.6, sign * rot_max * 0.6 * decay, 0.0


def _motion_glow_pill(p: float, _pop: float, rise_px: float, _rot: float, _sign: float, _hero: bool, _wi: int, _sf: float):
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


def _motion_spring(p: float, pop_scale: float, rise_px: float, rot_max: float, sign: float, _hero: bool, _wi: int, _sf: float):
    decay = 1.0 - smootherstep(p)
    sc = 0.90 + (pop_scale - 0.90 + 0.04) * spring_ease(p, omega=14.0, zeta=0.55)
    return sc, -rise_px * 1.25 * decay, sign * rot_max * decay, 0.0


_MOTION_FN = {
    "bounce_karaoke": _motion_bounce,
    "word_pop": _motion_word_pop,
    "glow_pill": _motion_glow_pill,
    "hero_punch": _motion_hero_punch,
    "kacaunk_spring": _motion_spring,
}


def _word_motion_params(preset: str, progress: float, word_idx: int, is_hero: bool,
                        theme: dict, scale_f: float) -> tuple[float, float, float, float]:
    """Kembalikan (scale, dy_px, rot_deg, dx_px) pada progress 0..1 untuk kata aktif."""
    mot = theme.get("motion") or {}
    pop_scale = float(mot.get("popScale", 1.07))
    rise_px = float(mot.get("popRisePx", 10.0)) * scale_f
    rot_max = float(mot.get("popRotateDeg", 3.8))
    sign = (1.0 if word_idx % 2 == 0 else -1.0) if mot.get("alternateRotation", True) else 1.0
    fn = _MOTION_FN.get(preset, _motion_spring)
    return fn(clamp01(progress), pop_scale, rise_px, rot_max, sign, is_hero, word_idx, scale_f)


def _draw_glow_pill(canvas: Image.Image, anchors: list[dict], active_wi: int, progress: float,
                    accent_rgb: tuple[int, int, int], scale_f: float, chunk_alpha: float):
    """Gambar kapsul neon yang meluncur halus dari kata sebelumnya ke kata aktif."""
    cur = anchors[active_wi]
    prev = anchors[active_wi - 1] if active_wi > 0 else cur
    eased = smootherstep(min(1.0, progress * 1.35))
    cx = prev["cx"] + (cur["cx"] - prev["cx"]) * eased
    cy = prev["cy"] + (cur["cy"] - prev["cy"]) * eased
    pw = prev["w"] + (cur["w"] - prev["w"]) * eased + round(26 * scale_f)
    ph = prev["h"] + (cur["h"] - prev["h"]) * eased + round(10 * scale_f)

    x0, y0 = round(cx - pw / 2), round(cy - ph / 2)
    x1, y1 = round(cx + pw / 2), round(cy + ph / 2)
    rad = max(10, round(ph * 0.28))

    layer = Image.new("RGBA", canvas.size, (0, 0, 0, 0))
    draw = ImageDraw.Draw(layer)
    a_fill = round(215 * chunk_alpha)
    draw.rounded_rectangle((x0, y0, x1, y1), radius=rad, fill=(*accent_rgb, a_fill))
    glow = layer.filter(ImageFilter.GaussianBlur(radius=max(4, round(10 * scale_f))))
    canvas.alpha_composite(glow)
    canvas.alpha_composite(layer)


def _paste_centered(canvas: Image.Image, img: Image.Image, cx: int, cy: int):
    W, H = canvas.size
    x = cx - img.width // 2
    y = cy - img.height // 2
    if x >= W or y >= H or x + img.width <= 0 or y + img.height <= 0:
        return
    sx0, sy0 = max(0, -x), max(0, -y)
    dx0, dy0 = max(0, x), max(0, y)
    cw = min(img.width - sx0, W - dx0)
    ch = min(img.height - sy0, H - dy0)
    if cw <= 0 or ch <= 0:
        return
    crop = img.crop((sx0, sy0, sx0 + cw, sy0 + ch)) if (sx0 or sy0 or cw < img.width or ch < img.height) else img
    canvas.alpha_composite(crop, (dx0, dy0))


def compose_animated_frame(
    width: int,
    height: int,
    anchors: list[dict],
    settled_sprites: list[Image.Image],
    active_sprites: list[Image.Image],
    hero_flags: list[bool],
    active_wi: int,
    word_progress: float,
    preset: str,
    theme: dict,
    scale_f: float,
    accent_rgb: tuple[int, int, int],
    *,
    chunk_alpha: float = 1.0,
    chunk_dy: float = 0.0,
    chunk_scale: float = 1.0,
) -> Image.Image:
    """Komposit 1 frame 30fps dengan zero-jitter anchors & transformasi fisika."""
    canvas = Image.new("RGBA", (width, height), (0, 0, 0, 0))
    if chunk_alpha <= 0.02:
        return canvas

    if preset == "glow_pill" and 0 <= active_wi < len(anchors):
        _draw_glow_pill(canvas, anchors, active_wi, word_progress, accent_rgb, scale_f, chunk_alpha)

    n = len(anchors)
    for k in range(n):
        if preset == "word_pop" and k > active_wi:
            continue
        anc = anchors[k]
        if k == active_wi:
            sc, dy, rot, dx = _word_motion_params(preset, word_progress, k, hero_flags[k], theme, scale_f)
            a_mul = chunk_alpha * (ease_out_cubic(min(1.0, word_progress * 2.2)) if preset == "word_pop" else 1.0)
            sprite = _transform_sprite(active_sprites[k], sc * chunk_scale, rot, a_mul)
            _paste_centered(canvas, sprite, round(anc["cx"] + dx), round(anc["cy"] + dy + chunk_dy))
        else:
            sprite = _transform_sprite(settled_sprites[k], chunk_scale, 0.0, chunk_alpha)
            _paste_centered(canvas, sprite, anc["cx"], round(anc["cy"] + chunk_dy))
    return canvas


def _fade_out_slices(body_end: float, out_dur: float, wi: int) -> list[dict]:
    steps, out = 3, []
    step_dt = out_dur / steps
    for oi in range(steps):
        a = max(0.05, 1.0 - smootherstep((oi + 1) / (steps + 0.3)))
        out.append({
            "s": body_end + oi * step_dt, "e": body_end + (oi + 1) * step_dt,
            "wi": wi, "prog": 1.0,
            "chunk_alpha": a, "chunk_dy": (oi + 1) * 3.0, "chunk_scale": 1.0 - 0.015 * (oi + 1),
        })
    return out


def _word_onset_slices(s: float, body_end: float, wi: int, anim_frames: int, is_first: bool) -> tuple[list[dict], float]:
    out: list[dict] = []
    t_cur = s
    for fi in range(anim_frames):
        if t_cur >= body_end - 0.004:
            break
        t_next = min(body_end, s + (fi + 1) * DT)
        c_in = min(1.0, (fi + 1) / 4.0) if is_first else 1.0
        out.append({
            "s": t_cur, "e": t_next, "wi": wi, "prog": (fi + 1) / anim_frames,
            "chunk_alpha": smootherstep(c_in),
            "chunk_dy": (1.0 - ease_out_cubic(c_in)) * 18.0,
            "chunk_scale": 0.94 + 0.06 * ease_out_cubic(c_in),
        })
        t_cur = t_next
    return out, t_cur


def build_animated_slices(chunk_events: list[tuple], theme: dict) -> list[dict]:
    """Bangun daftar irisan waktu hybrid 30fps (multi-frame saat gerak + 1 hold frame saat diam)."""
    anim_frames = max(5, min(9, round(float((theme.get("motion") or {}).get("decayFrames", 6.0)) + 1.5)))
    slices: list[dict] = []
    n_ev = len(chunk_events)
    for ei, (s, e, _g, wi) in enumerate(chunk_events):
        dur = max(0.015, e - s)
        out_dur = min(3 * DT, dur * 0.25) if (ei == n_ev - 1 and dur > 0.14) else 0.0
        body_end = e - out_dur
        onset, t_cur = _word_onset_slices(s, body_end, wi, anim_frames, ei == 0)
        slices.extend(onset)
        if body_end - t_cur > 0.005:
            slices.append({"s": t_cur, "e": body_end, "wi": wi, "prog": 1.0,
                           "chunk_alpha": 1.0, "chunk_dy": 0.0, "chunk_scale": 1.0})
        if out_dur > 0.01:
            slices.extend(_fade_out_slices(body_end, out_dur, wi))
    return slices


def write_concat_file(entries: list[tuple[str, float]], blank_name: str, total_dur: float, out_path: Path) -> Path:
    lines = ["ffconcat version 1.0"]
    cur_t = 0.0
    for fn, dur in entries:
        if dur <= 0.001:
            continue
        lines.extend([f"file '{fn}'", f"duration {dur:.4f}"])
        cur_t += dur
    if cur_t < total_dur + 0.05:
        lines.extend([f"file '{blank_name}'", f"duration {max(0.05, total_dur - cur_t + 0.05):.4f}"])
    lines.append(f"file '{blank_name}'")
    out_path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return out_path
