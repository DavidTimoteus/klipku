"""Sistem Subtitle Terpadu v2 untuk Klipku:
- Satu engine, tema token JSON (kacaunk, neon-biru, merah-gta, mono-putih, + override).
- Pewarnaan kata per posisi (word_styles[str(orig_idx)]): solid, 3-stop gradasi, hero, accent, danger, stroke, bloom, uppercase, scale.
- Dual-mode renderer:
  1) ass_v2  : FFmpeg libass cepat dengan warna per-kata, hero size, pop scale, sensor.
  2) gloss_v2: Pixel-accurate 3-stop vertical gradient + outer stroke + colored bloom + drop shadow (Pillow + NumPy + OpenCV) -> transparent RGBA overlay untuk FFmpeg.
- Auto-sensor kata terlarang + ekstraksi jendela waktu audio beep 1000 Hz.
"""
import json
import re
from pathlib import Path

import cv2
import numpy as np
from PIL import Image, ImageDraw, ImageFont

from config import ENGINE, FONTS, THEMES

DEFAULT_THEME_ID = "kacaunk"

_FALLBACK_THEME = {
    "id": "kacaunk",
    "name": "Kacaunk (Default v2)",
    "font": {"family": "Kanit", "file": "Kanit-BlackItalic.ttf", "weight": 900, "style": "italic", "sizeNormal": 72, "sizeHero": 80, "lineHeight": 1.15, "letterSpacing": 0},
    "layout": {"top": 1240, "paddingX": 40, "align": "center", "wordGap": 26},
    "stroke": {"color": "#000000", "widthNormal": 6, "widthHero": 7},
    "gloss": {
        "active": {"stops": ["#FFF8BE", "#FFE100", "#FF8E00"], "bloom": {"color": "#FFE100", "blur": 18, "opacity": 0.55}},
        "hero": {"stops": ["#FFFFFF", "#FFE500", "#FF6200"], "bloom": {"color": "#FFC400", "blur": 22, "opacity": 0.65}, "uppercase": True},
        "settled": {"stops": ["#FFFFFF", "#F2F6FC", "#DAE2F0"], "shadow": {"color": "#000000", "blur": 8, "dy": 3, "opacity": 0.75}},
        "accent": {"stops": ["#D9FBFF", "#45E0FF", "#0077FF"], "bloom": {"color": "#45E0FF", "blur": 18, "opacity": 0.55}},
        "danger": {"stops": ["#FFD6D6", "#FF3B30", "#9E0000"], "bloom": {"color": "#FF3B30", "blur": 20, "opacity": 0.60}, "uppercase": True},
    },
    "counter": {"suffix": "{n}x", "kind": "active", "separator": " "},
    "motion": {"popScale": 1.07, "popRisePx": 10, "popRotateDeg": 3.8, "decayFrames": 5.4, "alternateRotation": True},
    "timing": {"lingerFrames": 60, "dissolveSwitchOffset": 15, "maxWordsPerChunk": 4},
    "editorial": {
        "censorMap": {"anjir": "*nj*r", "anjing": "*nj*ng", "bangsat": "b*ngs*t", "kontol": "k*nt*l", "memek": "m*m*k", "fuck": "f*ck", "shit": "sh*t"},
        "censorExempt": ["anjay"],
        "plainWords": ["guys"],
    },
}


def deep_merge(base: dict, over: dict | None) -> dict:
    out = dict(base)
    for k, v in (over or {}).items():
        if isinstance(v, dict) and isinstance(out.get(k), dict):
            out[k] = deep_merge(out[k], v)
        else:
            out[k] = v
    return out


def _theme_dirs() -> list[Path]:
    repo_themes = Path(__file__).resolve().parent.parent / "themes"
    return [d for d in dict.fromkeys((repo_themes, THEMES)) if d.exists()]


def list_themes() -> list[dict]:
    items = []
    seen = set()
    for tdir in _theme_dirs():
        for fp in sorted(tdir.glob("*.json")):
            try:
                data = json.loads(fp.read_text(encoding="utf-8"))
                tid = data.get("id") or fp.stem
                if tid in seen:
                    continue
                seen.add(tid)
                items.append({**deep_merge(_FALLBACK_THEME, data), "id": tid})
            except Exception:  # noqa: BLE001
                continue
    return items or [dict(_FALLBACK_THEME)]


def load_theme(theme_id: str | None = None, override: dict | None = None) -> dict:
    tid = (theme_id or DEFAULT_THEME_ID).strip() or DEFAULT_THEME_ID
    base = dict(_FALLBACK_THEME)
    for tdir in _theme_dirs():
        fp = tdir / f"{tid}.json"
        if fp.is_file():
            try:
                base = deep_merge(base, json.loads(fp.read_text(encoding="utf-8")))
                break
            except Exception:  # noqa: BLE001
                pass
    return deep_merge(base, override)


def _hex_rgb(hex_color: str) -> tuple[int, int, int]:
    h = (hex_color or "#FFFFFF").strip().lstrip("#")
    if len(h) == 3:
        h = "".join(c * 2 for c in h)
    if len(h) < 6:
        return (255, 255, 255)
    return int(h[0:2], 16), int(h[2:4], 16), int(h[4:6], 16)


def luminance(hex_color: str) -> float:
    r, g, b = (c / 255.0 for c in _hex_rgb(hex_color))
    return 0.2126 * r + 0.7152 * g + 0.0722 * b


def validate_theme(theme: dict) -> list[str]:
    """Validator tema sesuai kontrak Sistem Subtitle Terpadu v2."""
    warn = []
    if theme["stroke"]["widthNormal"] < 4:
        warn.append("stroke < 4px: teks berisiko tenggelam di gameplay terang")
    stroke_lum = luminance(theme["stroke"]["color"])
    for kind, g in theme["gloss"].items():
        stops = g.get("stops") or []
        if len(stops) != 3:
            warn.append(f"{kind}: harus 3 stop gradasi")
        elif luminance(stops[-1]) > 0.75 and stroke_lum > 0.30:
            warn.append(f"{kind}: isi terang + stroke terang, kontras rendah")
    if theme["font"]["sizeHero"] <= theme["font"]["sizeNormal"]:
        warn.append("sizeHero harus lebih besar dari sizeNormal")
    if theme["layout"]["top"] + theme["font"]["sizeHero"] * 2 > 1920 * 0.92:
        warn.append("zona subtitle terlalu bawah, berisiko tertutup UI Shorts")
    return warn


def _norm_token(text: str) -> str:
    return re.sub(r"^[^a-zA-Z0-9]+|[^a-zA-Z0-9]+$", "", (text or "").lower())


def apply_editorial(sel: list[dict], theme: dict, censor_enabled: bool = True) -> tuple[list[dict], list[tuple[float, float]]]:
    """Terapkan aturan sensor kata & ekstrak jendela waktu beep 1000 Hz."""
    if not censor_enabled:
        return sel, []
    ed = theme.get("editorial") or {}
    cmap = {k.lower(): v for k, v in (ed.get("censorMap") or {}).items()}
    exempt = {x.lower() for x in (ed.get("censorExempt") or [])}
    beeps: list[tuple[float, float]] = []
    out = []
    for w in sel:
        item = dict(w)
        norm = _norm_token(item["t"])
        if norm and norm not in exempt and norm in cmap:
            item["t"] = re.sub(re.escape(norm), cmap[norm], item["t"], flags=re.I)
            item["censored"] = True
            beeps.append((round(item["s"], 3), round(item["e"], 3)))
        out.append(item)
    return out, beeps


def _solid_to_stops(hex_color: str) -> list[str]:
    """Buat 3-stop subtle gloss dari 1 warna solid bebas."""
    r, g, b = _hex_rgb(hex_color)
    hi = f"#{min(255, int(r + (255 - r) * 0.45)):02X}{min(255, int(g + (255 - g) * 0.45)):02X}{min(255, int(b + (255 - b) * 0.45)):02X}"
    lo = f"#{int(r * 0.72):02X}{int(g * 0.72):02X}{int(b * 0.72):02X}"
    return [hi, hex_color.upper(), lo]


def _apply_word_color_override(spec: dict, ws: dict, is_active: bool, role: str):
    if isinstance(ws.get("stops"), list) and len(ws["stops"]) == 3:
        spec["stops"] = list(ws["stops"])
    elif ws.get("color"):
        spec["stops"] = _solid_to_stops(ws["color"])
        if is_active or role in ("hero", "accent", "danger", "custom"):
            spec["bloom"] = {"color": ws["color"], "blur": 18, "opacity": 0.55}
    if ws.get("bloom") is False:
        spec.pop("bloom", None)
    elif isinstance(ws.get("bloom"), str) and ws["bloom"].startswith("#"):
        spec["bloom"] = {"color": ws["bloom"], "blur": 20, "opacity": 0.60}


_GAME_ACTIVE_SPEC = {
    "stops": ["#D9FBFF", "#45E0FF", "#0077FF"],
    "bloom": {"color": "#45E0FF", "blur": 16, "opacity": 0.55},
}
_GAME_SETTLED_SPEC = {
    "stops": ["#EBF8FF", "#B8E6FF", "#88CEFF"],
    "shadow": {"color": "#000000", "blur": 8, "dy": 3, "opacity": 0.80},
}


def resolve_word_visual(w: dict, is_active: bool, theme: dict, word_styles: dict, speaker_sub_mode: str = "off") -> dict:
    """Resolve visual 1 kata berdasarkan POSISI (orig_idx) + pemisahan visual Streamer vs Karakter Game."""
    ws = (word_styles or {}).get(str(w.get("orig_idx", ""))) or {}
    role = (ws.get("role") or "").strip().lower()
    gloss_map = theme["gloss"]
    is_game_dual = (speaker_sub_mode == "dual_style" and w.get("speaker") == "game" and not role)
    if is_game_dual:
        spec = dict(_GAME_ACTIVE_SPEC if is_active else _GAME_SETTLED_SPEC)
    else:
        spec = dict(gloss_map[role]) if role in gloss_map else dict(gloss_map["active" if is_active else "settled"])
    is_hero = (role == "hero")
    _apply_word_color_override(spec, ws, is_active, role)
    spec_upper = bool(spec.get("uppercase", False))
    if spec_upper and spec.get("activeOnlyUppercase") and not is_active:
        spec_upper = False
    uppercase = bool(ws["uppercase"]) if "uppercase" in ws else spec_upper
    base_scale = (theme["font"]["sizeHero"] / theme["font"]["sizeNormal"]) if is_hero else (0.86 if is_game_dual else 1.0)
    return {
        "stops": spec.get("stops") or ["#FFFFFF", "#F2F6FC", "#DAE2F0"],
        "bloom": spec.get("bloom"),
        "shadow": spec.get("shadow"),
        "uppercase": uppercase,
        "scale": max(0.70, min(1.6, float(ws.get("scale") or base_scale))),
        "stroke_color": ws.get("stroke") or theme["stroke"]["color"],
        "stroke_w": theme["stroke"]["widthHero"] if is_hero else theme["stroke"]["widthNormal"],
        "is_hero": is_hero,
        "is_active": is_active,
    }


def _clamp_word_gap(sp: dict | None) -> float:
    raw = (sp or {}).get("word_gap")
    try:
        return max(0.30, min(2.40, float(raw if raw is not None else 1.0)))
    except (TypeError, ValueError):
        return 1.0


def _resolve_layout_cfg(sub_pos: dict | None, preset: str, theme_default: int) -> dict:
    import motion_v3
    sp = sub_pos or {}
    lines = max(1, min(2, int(sp.get("lines") or 1)))
    wpl = max(0, min(5, int(sp.get("words_per_line") or 0)))
    if lines == 2:
        eff_wpl = wpl if wpl > 0 else 2
        max_words = eff_wpl * 2
    else:
        eff_wpl = wpl if wpl > 0 else motion_v3.preset_max_words(preset, theme_default)
        max_words = eff_wpl
    align = sp.get("align") if sp.get("align") in ("left", "center", "right") else "center"
    line_gap = max(0.6, min(1.8, float(sp.get("line_gap") or 1.0)))
    raw_br = sp.get("breaks") or []
    breaks = {str(x) for x in raw_br} if isinstance(raw_br, (list, tuple, set)) else set()
    return {
        "lines": lines,
        "wpl": eff_wpl,
        "max_words": max_words,
        "align": align,
        "line_gap": line_gap,
        "word_gap": _clamp_word_gap(sp),
        "breaks": breaks,
    }


def _make_line_budget_helper(theme: dict | None, width: int, height: int, sub_pos: dict | None,
                             max_lines: int, preset: str | None):
    layout = (theme or {}).get("layout") or {}
    if max_lines != 1 or not theme or (preset != "kacaunk_ori_1line" and not layout.get("maxLineWidth")):
        return None, 0, 0
    sp = sub_pos or {}
    user_scale = max(0.65, min(1.5, float(sp.get("scale") or 1.0)))
    scale_f = ((height / 1920.0) if width <= height else (height / 1080.0 * 0.72)) * user_scale
    px = max(16, round(theme["font"]["sizeNormal"] * scale_f))
    font = _load_font(theme, px)
    stroke_w = max(2, round(theme["stroke"]["widthNormal"] * scale_f))
    pop_sc = max(1.0, float((theme.get("motion") or {}).get("popScale", 1.07)))
    word_gap_px = max(2, round(layout.get("wordGap", 24) * scale_f * _clamp_word_gap(sp)))
    pad_x = round(layout.get("paddingX", 40) * scale_f)
    cfg_max = float(layout.get("maxLineWidth") or (1080 - 100)) * scale_f
    max_line_w = min(round(cfg_max), max(240, width - pad_x * 2))
    cache: dict[str, int] = {}

    def _width_of(w: dict) -> int:
        txt = (w.get("t") or "").strip()
        if txt not in cache:
            bb = font.getbbox(txt, stroke_width=stroke_w)
            cache[txt] = round(max(4, bb[2] - bb[0]) * pop_sc)
        return cache[txt]

    return _width_of, max_line_w, word_gap_px


def _word_chunk_break(w: dict, nxt: dict | None, cur: list[dict], cur_w: int, max_words: int,
                      max_lines: int, width_fn, max_line_w: int, word_gap_px: int) -> bool:
    if nxt is None or len(cur) >= max_words or re.search(r"[.,?!…;:]$", w["t"]) or (nxt["s"] - w["e"] > 0.5):
        return True
    if (w.get("speaker") or "streamer") != (nxt.get("speaker") or "streamer"):
        return True
    return bool(max_lines == 1 and max_line_w > 0 and width_fn is not None and (cur_w + word_gap_px + width_fn(nxt)) > max_line_w)


def _group_words_local(words: list[dict], max_words: int, breaks: set[str] | None = None, max_lines: int = 1,
                       width_fn=None, max_line_w: int = 0, word_gap_px: int = 0) -> list[list[dict]]:
    br = breaks or set()
    groups, cur, cur_w, used_line2 = [], [], 0, False
    for i, w in enumerate(words):
        if width_fn is not None:
            cur_w += (word_gap_px if cur else 0) + width_fn(w)
        cur.append(w)
        nxt = words[i + 1] if i + 1 < len(words) else None
        nxt_break = nxt is not None and str(nxt.get("orig_idx")) in br
        if nxt_break and max_lines >= 2 and not used_line2 and len(cur) < max_words:
            nxt["break_before"] = True
            used_line2 = True
            continue
        if nxt_break or _word_chunk_break(w, nxt, cur, cur_w, max_words, max_lines, width_fn, max_line_w, word_gap_px):
            groups.append(cur)
            cur, cur_w, used_line2 = [], 0, False
    return groups


def _apply_word_timing(idx: int, ws: float, we: float, word_timings: dict | None, total_limit: float) -> tuple[float, float]:
    wt = (word_timings or {}).get(str(idx))
    if not isinstance(wt, dict):
        return ws, we
    try:
        ns = float(wt["s"]) if wt.get("s") is not None else ws
        ne = float(wt["e"]) if wt.get("e") is not None else we
        ns = max(0.0, min(total_limit, ns))
        ne = max(ns + 0.05, min(total_limit + 0.5, ne))
        return round(ns, 3), round(ne, 3)
    except (TypeError, ValueError):
        return ws, we


def _collect_segment_words(words, seg_s: float, seg_e: float, offset: float, overrides: dict,
                           word_timings: dict | None, total_dur: float,
                           word_speakers: dict | None = None, speaker_sub_mode: str = "off") -> list[dict]:
    sel = []
    ws_map = word_speakers or {}
    for idx, w in enumerate(words):
        if w["e"] <= seg_s or w["s"] >= seg_e:
            continue
        txt = (overrides.get(str(idx), w["t"]) or "").strip()
        if not txt:
            continue
        sp = str(ws_map.get(str(idx)) or "streamer").strip().lower()
        if sp == "hide":
            continue
        if speaker_sub_mode == "streamer_only" and sp == "game":
            continue
        if speaker_sub_mode == "game_only" and sp != "game":
            continue
        rs, re_ = _apply_word_timing(idx, offset + (max(w["s"], seg_s) - seg_s),
                                     offset + (min(w["e"], seg_e) - seg_s), word_timings, total_dur)
        sel.append({"orig_idx": idx, "t": txt, "s": rs, "e": re_, "speaker": sp})
    sel.sort(key=lambda x: x["s"])
    return sel


def collect_words(words, segs, overrides, max_words, theme, censor_enabled=True, word_timings=None,
                  word_speakers=None, speaker_sub_mode: str = "off", *,
                  breaks: set[str] | None = None, max_lines: int = 1, seg_offsets: list[float] | None = None,
                  preset: str | None = None, width: int = 1080, height: int = 1920, sub_pos: dict | None = None):
    """Kumpulkan kata per segmen dengan orig_idx, word_timings, filter speaker, & kompensasi offset transisi."""
    overrides = overrides or {}
    all_beeps: list[tuple[float, float]] = []
    chunks_out = []
    offset = 0.0
    total_dur = (
        max(0.0, seg_offsets[-1] + (segs[-1][1] - segs[-1][0]))
        if (seg_offsets and len(seg_offsets) == len(segs) and segs)
        else sum(max(0.0, se - ss) for ss, se in segs)
    )
    width_fn, max_line_w, word_gap_px = _make_line_budget_helper(theme, width, height, sub_pos, max_lines, preset)
    for si, (seg_s, seg_e) in enumerate(segs):
        cur_off = float(seg_offsets[si]) if (seg_offsets and si < len(seg_offsets)) else offset
        sel = _collect_segment_words(words, seg_s, seg_e, cur_off, overrides, word_timings, total_dur,
                                     word_speakers=word_speakers, speaker_sub_mode=speaker_sub_mode)
        sel, beeps = apply_editorial(sel, theme, censor_enabled=censor_enabled)
        all_beeps.extend(beeps)
        groups = _group_words_local(
            sel, max_words, breaks=breaks, max_lines=max_lines,
            width_fn=width_fn, max_line_w=max_line_w, word_gap_px=word_gap_px,
        )
        seg_end_out = cur_off + max(0.0, seg_e - seg_s)
        for gi, g in enumerate(groups):
            nxt_s = groups[gi + 1][0]["s"] if gi + 1 < len(groups) else seg_end_out
            hold = min(nxt_s, g[-1]["e"] + min(2.0, theme["timing"]["lingerFrames"] / 30.0), seg_end_out)
            chunks_out.append((g, hold))
        offset = seg_end_out
    return chunks_out, all_beeps, total_dur


def _apply_font_variation(font: ImageFont.FreeTypeFont, theme: dict) -> ImageFont.FreeTypeFont:
    target_w = int((theme.get("font") or {}).get("weight") or 0)
    if target_w > 0 and hasattr(font, "get_variation_axes"):
        try:
            axes = font.get_variation_axes()
            if len(axes) == 1 and b"weight" in (axes[0].get("name") or b"").lower():
                lo, hi = int(axes[0]["minimum"]), int(axes[0]["maximum"])
                font.set_variation_by_axes([max(lo, min(hi, target_w))])
        except Exception:  # noqa: BLE001
            pass
    return font


def _load_font(theme: dict, px: int) -> ImageFont.FreeTypeFont:
    fname = theme["font"].get("file") or "Kanit-BlackItalic.ttf"
    repo_fonts = Path(__file__).resolve().parent.parent / "ui" / "fonts"
    cands = [
        FONTS / fname,
        ENGINE / "ui" / "fonts" / fname,
        repo_fonts / fname,
    ]
    if "arimo" in fname.lower() or "arimo" in (theme["font"].get("family") or "").lower():
        cands.extend([
            Path("C:/Windows/Fonts/arialbi.ttf"),
            Path("/usr/share/fonts/truetype/liberation/LiberationSans-BoldItalic.ttf"),
            Path("/usr/share/fonts/truetype/liberation2/LiberationSans-BoldItalic.ttf"),
        ])
    cands.extend([
        FONTS / "Kanit-BlackItalic.ttf",
        FONTS / "Poppins-ExtraBold.ttf",
        repo_fonts / "Poppins-SemiBold.ttf",
    ])
    for cand in cands:
        if cand.is_file():
            return _apply_font_variation(ImageFont.truetype(str(cand), max(14, px)), theme)
    return ImageFont.load_default()


def _build_gradient_fill(fill_mask: Image.Image, stops: list[str], pad: int, th: int) -> Image.Image:
    cw, ch = fill_mask.size
    c0, c1, c2 = (_hex_rgb(c) for c in stops)
    ys = np.linspace(0.0, 1.0, max(2, th), dtype=np.float32)
    grad_1d = np.zeros((max(2, th), 3), dtype=np.uint8)
    for ch_i in range(3):
        grad_1d[:, ch_i] = np.where(
            ys <= 0.5,
            c0[ch_i] + (c1[ch_i] - c0[ch_i]) * (ys * 2.0),
            c1[ch_i] + (c2[ch_i] - c1[ch_i]) * ((ys - 0.5) * 2.0),
        ).astype(np.uint8)
    grad_canvas = np.zeros((ch, cw, 4), dtype=np.uint8)
    y0, y1 = max(0, pad), min(ch, max(0, pad) + grad_1d.shape[0])
    grad_canvas[y0:y1, :, :3] = grad_1d[: y1 - y0, None, :]
    grad_canvas[:, :, 3] = np.array(fill_mask, dtype=np.uint8)
    return Image.fromarray(grad_canvas, mode="RGBA")


def _build_glow_or_shadow(fill_mask: Image.Image, stroke_img: Image.Image, vis: dict, scale_f: float) -> Image.Image:
    cw, ch = fill_mask.size
    if vis.get("bloom"):
        b = vis["bloom"]
        sigma = max(1.0, float(b.get("blur", 18)) * scale_f * 0.45)
        blurred = cv2.GaussianBlur(np.array(fill_mask, dtype=np.float32), (0, 0), sigma)
        arr = np.zeros((ch, cw, 4), dtype=np.uint8)
        arr[:, :, :3] = _hex_rgb(b["color"])
        arr[:, :, 3] = np.clip(blurred * float(b.get("opacity", 0.55)), 0, 255).astype(np.uint8)
        return Image.fromarray(arr, mode="RGBA")
    if vis.get("shadow"):
        sh = vis["shadow"]
        sigma = max(1.0, float(sh.get("blur", 8)) * scale_f * 0.45)
        shifted = np.roll(np.array(stroke_img)[:, :, 3].astype(np.float32), round(float(sh.get("dy", 3)) * scale_f), axis=0)
        blurred = cv2.GaussianBlur(shifted, (0, 0), sigma)
        arr = np.zeros((ch, cw, 4), dtype=np.uint8)
        arr[:, :, :3] = _hex_rgb(sh["color"])
        arr[:, :, 3] = np.clip(blurred * float(sh.get("opacity", 0.75)), 0, 255).astype(np.uint8)
        return Image.fromarray(arr, mode="RGBA")
    return Image.new("RGBA", (cw, ch), (0, 0, 0, 0))


def _crop_tight_meta(img: Image.Image, margin: int = 8) -> tuple[Image.Image, int, int]:
    bb = img.getbbox()
    if not bb:
        return img, 0, 0
    x0 = max(0, bb[0] - margin)
    y0 = max(0, bb[1] - margin)
    return img.crop((x0, y0, min(img.width, bb[2] + margin), min(img.height, bb[3] + margin))), x0, y0


def _crop_tight(img: Image.Image, margin: int = 8) -> Image.Image:
    cropped, _, _ = _crop_tight_meta(img, margin)
    return cropped


def _render_gloss_word_meta(text: str, vis: dict, theme: dict, scale_f: float, apply_static_pop: bool = False) -> tuple[Image.Image, int, float, float]:
    """Render 1 kata GlossWord + kembalikan (sprite_tercrop, lebar_stroke_ink, pusat_x_ink, baseline_y_dlm_sprite)."""
    shown = text.upper() if vis["uppercase"] else text
    px = max(16, round(theme["font"]["sizeNormal"] * vis["scale"] * scale_f))
    font = _load_font(theme, px)
    stroke_w = max(2, round(vis["stroke_w"] * scale_f))
    pad = max(24, round(28 * scale_f))

    bbox = font.getbbox(shown, stroke_width=stroke_w, anchor="ls")
    tw, th = max(4, bbox[2] - bbox[0]), max(4, bbox[3] - bbox[1])
    cw, ch = tw + pad * 2, th + pad * 2
    ox, oy = pad - bbox[0], pad - bbox[1]

    fill_mask = Image.new("L", (cw, ch), 0)
    ImageDraw.Draw(fill_mask).text((ox, oy), shown, font=font, fill=255, anchor="ls")
    stroke_img = Image.new("RGBA", (cw, ch), (0, 0, 0, 0))
    sr, sg, sb = _hex_rgb(vis["stroke_color"])
    ImageDraw.Draw(stroke_img).text((ox, oy), shown, font=font, fill=(sr, sg, sb, 255), stroke_width=stroke_w, stroke_fill=(sr, sg, sb, 255), anchor="ls")

    fill_img = _build_gradient_fill(fill_mask, vis["stops"], pad, th)
    bg_layer = _build_glow_or_shadow(fill_mask, stroke_img, vis, scale_f)
    out = Image.alpha_composite(Image.alpha_composite(bg_layer, stroke_img), fill_img)

    if apply_static_pop and vis["is_active"]:
        mot = theme.get("motion") or {}
        pop = float(mot.get("popScale", 1.07))
        rot = float(mot.get("popRotateDeg", 3.0)) * 0.55
        if pop > 1.01:
            out = out.resize((round(out.width * pop), round(out.height * pop)), Image.Resampling.LANCZOS)
        if abs(rot) > 0.2:
            out = out.rotate(rot, resample=Image.Resampling.BICUBIC, expand=True)
        cropped, _, _ = _crop_tight_meta(out)
        return cropped, round(tw * pop), cropped.width / 2.0, cropped.height / 2.0
    cropped, crop_x0, crop_y0 = _crop_tight_meta(out)
    ink_cx = (pad + tw / 2.0) - crop_x0
    ink_by = float(oy - crop_y0)
    return cropped, tw, ink_cx, ink_by


def _render_gloss_word_rgba(text: str, vis: dict, theme: dict, scale_f: float, apply_static_pop: bool = False) -> Image.Image:
    """Render 1 kata GlossWord (3-stop vertical gradient + outer stroke + bloom/shadow) ke RGBA Image."""
    img, _, _, _ = _render_gloss_word_meta(text, vis, theme, scale_f, apply_static_pop=apply_static_pop)
    return img


def _ori_reflow_anchors(settled_meta: list[tuple[Image.Image, int, float, float]],
                        active_meta: list[tuple[Image.Image, int, float, float]], theme: dict, anchor_kw: dict) -> list[list[dict]]:
    import motion_v3
    pop_sc = max(1.02, float((theme.get("motion") or {}).get("popScale", 1.07)))
    n = len(settled_meta)
    out = []
    for awi in range(n):
        row_sprites_i = [active_meta[k][0] if k == awi else settled_meta[k][0] for k in range(n)]
        slots_i = [float(active_meta[k][1]) * pop_sc if k == awi else float(settled_meta[k][1]) for k in range(n)]
        cxs_i = [float(active_meta[k][2]) if k == awi else float(settled_meta[k][2]) for k in range(n)]
        bys_i = [float(active_meta[k][3]) if k == awi else float(settled_meta[k][3]) for k in range(n)]
        out.append(motion_v3.compute_chunk_anchors(row_sprites_i, slot_widths=slots_i, ink_cxs=cxs_i, ink_bys=bys_i, **anchor_kw))
    return out


def _build_chunk_anchor_params(group: list[dict], theme: dict, sub_pos: dict | None, scale_f: float, y_px: int,
                               settled_meta: list[tuple[Image.Image, int, float, float]],
                               active_meta: list[tuple[Image.Image, int, float, float]],
                               preset: str | None = None, width: int = 1080, height: int = 1920):
    import motion_v3
    sp = sub_pos or {}
    layout = theme.get("layout") or {}
    max_lines = max(1, min(2, int(sp.get("lines") or 1)))
    anchor_kw = {
        "width": width,
        "height": height,
        "y_px": y_px,
        "word_gap": max(2, round(layout.get("wordGap", 26) * scale_f * _clamp_word_gap(sp))),
        "pad_x": round(layout.get("paddingX", 40) * scale_f),
        "center_x_frac": float(sp["x"]) if sp.get("x") is not None else 0.5,
        "max_lines": max_lines,
        "words_per_line": max(0, min(5, int(sp.get("words_per_line") or 0))),
        "line_breaks": {idx for idx, w in enumerate(group) if w.get("break_before")},
        "line_gap": max(0.6, min(1.8, float(sp.get("line_gap") or 1.0))),
        "align": sp.get("align") if sp.get("align") in ("left", "center", "right") else "center",
        "force_single_row": (preset == "kacaunk_ori_1line" and max_lines == 1),
    }
    settled_sprites = [m[0] for m in settled_meta]
    use_slots = (preset == "kacaunk_ori_1line" or layout.get("wordGapRef") == "stroke")
    anchors = motion_v3.compute_chunk_anchors(
        settled_sprites,
        slot_widths=([float(m[1]) for m in settled_meta] if use_slots else None),
        ink_cxs=([float(m[2]) for m in settled_meta] if use_slots else None),
        ink_bys=([float(m[3]) for m in settled_meta] if use_slots else None),
        **anchor_kw,
    )
    anchors_by_wi = _ori_reflow_anchors(settled_meta, active_meta, theme, anchor_kw) if (preset == "kacaunk_ori_1line" and settled_meta) else None
    return anchors, anchors_by_wi


def _prepare_chunk_bundle_data(group: list[dict], width: int, height: int, y_px: int, theme: dict,
                               word_styles: dict, sub_pos: dict | None = None, speaker_sub_mode: str = "off",
                               preset: str | None = None) -> dict:
    sp = sub_pos or {}
    user_scale = max(0.65, min(1.5, float(sp.get("scale") or 1.0)))
    scale_f = ((height / 1920.0) if width <= height else (height / 1080.0 * 0.72)) * user_scale

    settled_meta, active_meta, hero_flags = [], [], []
    for w in group:
        v_set = resolve_word_visual(w, False, theme, word_styles, speaker_sub_mode=speaker_sub_mode)
        v_act = resolve_word_visual(w, True, theme, word_styles, speaker_sub_mode=speaker_sub_mode)
        settled_meta.append(_render_gloss_word_meta(w["t"], v_set, theme, scale_f, apply_static_pop=False))
        active_meta.append(_render_gloss_word_meta(w["t"], v_act, theme, scale_f, apply_static_pop=False))
        hero_flags.append(bool(v_act["is_hero"]))

    anchors, anchors_by_wi = _build_chunk_anchor_params(
        group, theme, sub_pos, scale_f, y_px, settled_meta, active_meta, preset=preset, width=width, height=height,
    )
    accent_hex = (theme["gloss"].get("active") or {}).get("stops", ["#FFE100", "#FFE100", "#FFE100"])[1]
    return {
        "anchors": anchors,
        "anchors_by_wi": anchors_by_wi,
        "settled": [m[0] for m in settled_meta],
        "active": [m[0] for m in active_meta],
        "heroes": hero_flags,
        "scale_f": scale_f,
        "acc_rgb": _hex_rgb(accent_hex),
    }


def _prepare_chunk_sprites(group: list[dict], width: int, height: int, y_px: int, theme: dict,
                           word_styles: dict, sub_pos: dict | None = None, speaker_sub_mode: str = "off"):
    """Render & cache sprite settled+active sekali per chunk + hitung zero-jitter anchors."""
    d = _prepare_chunk_bundle_data(group, width, height, y_px, theme, word_styles, sub_pos, speaker_sub_mode=speaker_sub_mode)
    return d["anchors"], d["settled"], d["active"], d["heroes"], d["scale_f"], d["acc_rgb"]


def render_chunk_frame(group: list[dict], active_wi: int, width: int, height: int, y_px: int,
                       theme: dict, word_styles: dict, *, preset: str = "kacaunk_duo_alt",
                       word_progress: float = 0.42, chunk_idx: int = 0, sub_pos: dict | None = None,
                       speaker_sub_mode: str = "off") -> Image.Image:
    """Komposit 1 frame chunk GlossWord v4 sub-pixel pada progress tertentu (untuk preview & test)."""
    import motion_v3
    d = _prepare_chunk_bundle_data(
        group, width, height, y_px, theme, word_styles, sub_pos, speaker_sub_mode=speaker_sub_mode, preset=preset,
    )
    return motion_v3.compose_animated_frame(
        width, height, d["anchors"], d["settled"], d["active"], d["heroes"], active_wi, word_progress, preset, theme, d["scale_f"], d["acc_rgb"],
        chunk_idx=chunk_idx, anchors_by_wi=d["anchors_by_wi"],
    )


def _y_at_positions(t: float, positions, height: int, default_y: float, sub_pos: dict | None = None) -> int:
    if sub_pos and sub_pos.get("y") is not None:
        return round(height * max(0.08, min(0.94, float(sub_pos["y"]))))
    pos_list = positions or []
    for k, (ps, pe, py) in enumerate(pos_list):
        if ps <= t and (t < pe or k == len(pos_list) - 1 or pe <= ps):
            return round(height * (py if py is not None else default_y))
    return round(height * default_y)


def _chunk_events(group: list[dict], hold: float) -> list[tuple]:
    evs = []
    for wi, w in enumerate(group):
        e = group[wi + 1]["s"] if wi + 1 < len(group) else hold
        if e > w["s"] + 0.01:
            evs.append((w["s"], e, group, wi))
    return evs


def _build_chunk_bundles(chunks, width: int, height: int, positions, style_pos_y: float,
                         theme: dict, word_styles: dict, sub_pos: dict | None = None,
                         speaker_sub_mode: str = "off", preset: str | None = None) -> list[dict]:
    bundles: list[dict] = []
    for g, hold in chunks:
        evs = _chunk_events(g, hold)
        if not evs:
            continue
        y_px = _y_at_positions(evs[0][0], positions, height, style_pos_y, sub_pos)
        d = _prepare_chunk_bundle_data(
            g, width, height, y_px, theme, word_styles, sub_pos, speaker_sub_mode=speaker_sub_mode, preset=preset,
        )
        bundles.append({
            "start": evs[0][0],
            "end": evs[-1][1],
            "evs": evs,
            "anchors": d["anchors"],
            "anchors_by_wi": d["anchors_by_wi"],
            "settled_np": [np.array(im, dtype=np.uint8) for im in d["settled"]],
            "active_np": [np.array(im, dtype=np.uint8) for im in d["active"]],
            "heroes": d["heroes"],
            "scale_f": d["scale_f"],
            "acc_rgb": d["acc_rgb"],
        })
    return bundles


def _find_preview_frame(chunks, preview_t: float, width: int, height: int, positions, style_pos_y: float,
                        theme: dict, word_styles: dict, preset: str, sub_pos: dict | None = None,
                        speaker_sub_mode: str = "off") -> Image.Image:
    anim_span = 0.20 if preset == "kacaunk_ori_1line" else max(0.08, 7.0 / 30.0)
    for ci, (g, hold) in enumerate(chunks):
        for s, e, grp, wi in _chunk_events(g, hold):
            if s <= preview_t < e:
                prog = min(1.0, max(0.05, (preview_t - s) / anim_span))
                return render_chunk_frame(grp, wi, width, height, _y_at_positions(s, positions, height, style_pos_y, sub_pos),
                                          theme, word_styles, preset=preset, word_progress=prog, chunk_idx=ci,
                                          sub_pos=sub_pos, speaker_sub_mode=speaker_sub_mode)
    return Image.new("RGBA", (width, height), (0, 0, 0, 0))


def build_gloss_overlay_concat(words, segs, width, height, work: Path, theme_id: str,
                               overrides=None, word_styles=None, positions=None,
                               style_pos_y=0.70, censor_enabled=True, preview_t: float | None = None,
                               motion_preset: str = "kacaunk_duo_alt", word_timings=None, sub_pos=None,
                               roi_out: dict | None = None, word_speakers=None, speaker_sub_mode: str = "off",
                               seg_offsets: list[float] | None = None):
    """Bangun overlay 30fps sub-pixel lossless MOV (qtrle) atau 1 PNG preview untuk mode gloss_v2."""
    import motion_v3
    theme = load_theme(theme_id)
    preset = motion_preset if motion_preset in motion_v3.MOTION_PRESETS else "kacaunk_duo_alt"
    lcfg = _resolve_layout_cfg(sub_pos, preset, int(theme["timing"].get("maxWordsPerChunk", 4)))
    chunks, beeps, total_dur = collect_words(
        words, segs, overrides, lcfg["max_words"], theme, censor_enabled=censor_enabled,
        word_timings=word_timings, word_speakers=word_speakers, speaker_sub_mode=speaker_sub_mode,
        breaks=lcfg["breaks"], max_lines=lcfg["lines"], seg_offsets=seg_offsets,
        preset=preset, width=width, height=height, sub_pos=sub_pos,
    )

    ov_dir = work / ("sub_v2_prev" if preview_t is not None else "sub_v2")
    ov_dir.mkdir(parents=True, exist_ok=True)

    if preview_t is not None:
        out_png = ov_dir / "preview_sub.png"
        _find_preview_frame(chunks, preview_t, width, height, positions, style_pos_y, theme, word_styles or {},
                            preset, sub_pos, speaker_sub_mode=speaker_sub_mode).save(out_png, format="PNG", compress_level=1)
        return out_png, beeps

    bundles = _build_chunk_bundles(chunks, width, height, positions, style_pos_y, theme, word_styles or {},
                                   sub_pos, speaker_sub_mode=speaker_sub_mode, preset=preset)
    out_mov = ov_dir / "sub_overlay_30fps.mov"
    if roi_out is not None:
        _, (rx, ry, rw, rh) = motion_v3.render_overlay_mov_30fps_roi(bundles, width, height, total_dur, preset, theme, out_mov)
        roi_out.update({"x": rx, "y": ry, "w": rw, "h": rh})
    else:
        motion_v3.render_overlay_mov_30fps(bundles, width, height, total_dur, preset, theme, out_mov)
    return out_mov, beeps


def build_beep_audio_filter(audio_in: str, beep_windows: list[tuple[float, float]], dur: float) -> tuple[str, str]:
    """Bangun filtergraph FFmpeg untuk mute suara asli & sisipkan beep 1000 Hz pada jendela kata bersensor."""
    if not beep_windows:
        return "", audio_in
    cond = "+".join(f"between(t,{s:.3f},{e:.3f})" for s, e in beep_windows)
    filt = (
        f";{audio_in}volume=0:enable='{cond}'[amuted];"
        f"sine=frequency=1000:duration={max(0.5, dur):.3f},volume=0.22,"
        f"volume=0:enable='not({cond})'[abeep];"
        "[amuted][abeep]amix=inputs=2:duration=first:normalize=0[abeeped]"
    )
    return filt, "[abeeped]"
