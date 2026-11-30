"""6 Archetype Komposisi Visual Thumbnail Studio v2 yang Benar-Benar Berbeda.

1. depth_behind       : Text-Behind-Person (3-layer: BG -> Giant Text -> Cutout Subject + Rim Light)
2. split_editorial    : Asymmetric Split (Panel tipografi rata kiri + Subjek Cutout Sticker di sisi lain)
3. reaction_zoom      : Shock Zoom + Radial Speedlines + Lingkaran/Panah Fokus + Teks Miring
4. magazine_spotlight : Documentary Dark + Spotlight Kerucut + Subjek Full-Color + Editorial Bar
5. comic_card         : GTA / Comic Frame + Halftone Pattern + Sticker Subject + Badge Miring
6. dual_versus        : 2-Frame Diagonal Split (Awal vs Puncak) + Garis Kilat Pemisah
"""
import math
import re

import numpy as np
from PIL import Image, ImageDraw, ImageEnhance, ImageFilter, ImageFont

import subtitle_v2
import thumbnail_cutout as cutout
import thumbnail_typography as typo
from config import FONTS

ARCHETYPES = {
    "depth_behind": {
        "id": "depth_behind",
        "name": "Text-Behind-Person",
        "desc": "Teks raksasa di belakang subjek cutout + rim-light neon (gaya MrBeast / Ali Abdaal).",
    },
    "stat_giant": {
        "id": "stat_giant",
        "name": "Giant Stat / Year Behind",
        "desc": "Angka/tahun raksasa menyala di belakang kepala + subjek studio grade + headline tegas.",
    },
    "split_editorial": {
        "id": "split_editorial",
        "name": "Split Editorial",
        "desc": "Komposisi asimetris: panel tipografi kontras + subjek sticker outline.",
    },
    "breaking_news": {
        "id": "breaking_news",
        "name": "Breaking News Chyron",
        "desc": "Gaya berita viral: lower-third merah/kuning tebal + subjek sharp full-color.",
    },
    "callout_arrow": {
        "id": "callout_arrow",
        "name": "Callout Arrow & Focus",
        "desc": "Panah melengkung neon menunjuk objek/ekspresi + teks punchy di area kosong.",
    },
    "social_quote": {
        "id": "social_quote",
        "name": "Social Quote Card",
        "desc": "Kartu kutipan/bubble viral modern di samping wajah cutout (ideal podcast/opini).",
    },
    "reaction_zoom": {
        "id": "reaction_zoom",
        "name": "Reaction Speedlines",
        "desc": "Zoom ekspresi wajah + garis kecepatan radial di belakang subjek & teks miring.",
    },
    "magazine_spotlight": {
        "id": "magazine_spotlight",
        "name": "Dark Spotlight",
        "desc": "Background dokumenter gelap + spotlight di belakang subjek + bar editorial.",
    },
    "comic_card": {
        "id": "comic_card",
        "name": "Comic / GTA Frame",
        "desc": "Bingkai pop tebal + pola halftone + subjek cutout + badge miring.",
    },
    "dual_versus": {
        "id": "dual_versus",
        "name": "Dual Split (2 Momen)",
        "desc": "Belah diagonal 2 frame berbeda dari awal & puncak klip + garis cahaya pemisah.",
    },
}

LEGACY_MAP = {
    "viral_bold": "depth_behind",
    "shorts_cover": "reaction_zoom",
    "podcast_clean": "magazine_spotlight",
    "cinematic_blur": "split_editorial",
}


def resolve_archetype(name: str | None) -> str:
    n = (name or "depth_behind").strip().lower()
    if n in ARCHETYPES:
        return n
    return LEGACY_MAP.get(n, "depth_behind")


def parse_tokens(title: str) -> list[tuple[str, bool]]:
    raw = [w for w in (title or "").strip().split() if w]
    if not raw:
        return []
    if any(len(w) >= 2 and w.startswith("*") and w.endswith("*") for w in raw):
        return [(w.strip("*"), len(w) >= 2 and w.startswith("*") and w.endswith("*")) for w in raw if w.strip("*")]
    best_i = max(range(len(raw)), key=lambda i: (any(c.isdigit() for c in raw[i]), len(re.sub(r"\W", "", raw[i]))))
    return [(w, i == best_i) for i, w in enumerate(raw)]


def _render_word_imgs(tokens: list[tuple[str, bool]], theme: dict, scale_f: float,
                      highlight_color: str | None, max_words: int = 8,
                      text_style: str = "beast_white") -> list[Image.Image]:
    if text_style != "kacaunk_gloss" and text_style in typo.TEXT_STYLES:
        px = max(36, round(92 * scale_f))
        accent = highlight_color or theme["gloss"]["hero"]["stops"][1]
        return [typo.render_ctr_word(txt, is_hi, text_style, px, accent) for txt, is_hi in tokens[:max_words]]

    hero_stops = subtitle_v2._solid_to_stops(highlight_color) if highlight_color else theme["gloss"]["hero"]["stops"]
    hero_bloom = {"color": highlight_color or theme["gloss"]["hero"]["bloom"]["color"], "blur": 26, "opacity": 0.72}
    settled_stops = theme["gloss"]["settled"]["stops"]
    settled_shadow = theme["gloss"]["settled"].get("shadow")
    imgs = []
    for text, is_hi in tokens[:max_words]:
        vis = {
            "stops": hero_stops if is_hi else settled_stops,
            "bloom": hero_bloom if is_hi else None,
            "shadow": None if is_hi else settled_shadow,
            "uppercase": True,
            "scale": 1.18 if is_hi else 1.0,
            "stroke_color": theme["stroke"]["color"],
            "stroke_w": max(7, theme["stroke"]["widthHero"]),
            "is_hero": is_hi,
            "is_active": False,
        }
        im = subtitle_v2._render_gloss_word_rgba(text, vis, theme, scale_f, apply_static_pop=False)
        imgs.append(subtitle_v2._crop_tight(im, margin=8))
    return imgs


def _wrap_rows(imgs: list[Image.Image], max_w: int, gap: int, max_rows: int = 3) -> list[list[Image.Image]]:
    rows, cur, cw = [], [], 0
    for im in imgs:
        add = im.width + (gap if cur else 0)
        if cur and cw + add > max_w:
            rows.append(cur)
            cur, cw = [im], im.width
        else:
            cur.append(im)
            cw += add
    if cur:
        rows.append(cur)
    return rows[:max_rows]


def _compose_rows_block(rows: list[list[Image.Image]], bw: int, gap: int, align: str) -> Image.Image:
    row_hs = [max(im.height for im in r) for r in rows]
    total_h = sum(round(h * 0.90) for h in row_hs)
    block = Image.new("RGBA", (bw + 80, total_h + 80), (0, 0, 0, 0))
    cy = 40
    for r, rh in zip(rows, row_hs):
        rw = sum(im.width for im in r) + gap * (len(r) - 1)
        cx = 40 if align == "left" else (max(40, bw + 40 - rw) if align == "right" else max(40, (bw + 80 - rw) // 2))
        for im in r:
            block.alpha_composite(im, (cx, cy + (rh - im.height) // 2))
            cx += im.width + gap
        cy += round(rh * 0.90)
    return block


def _draw_text_block(canvas: Image.Image, title: str, theme: dict, highlight_color: str | None, *,
                     box: tuple[int, int, int, int], align: str = "center", scale_mult: float = 1.25,
                     rotate_deg: float = 0.0, max_rows: int = 3, text_style: str | None = None):
    tokens = parse_tokens(title)
    if not tokens:
        return
    W, H = canvas.size
    bx0, by0, bx1, by1 = box
    bw, bh = max(120, bx1 - bx0), max(80, by1 - by0)
    scale_f = (H / 1080.0 if W > H else H / 1920.0) * scale_mult
    gap = max(12, round(24 * scale_f))
    eff_style = text_style or theme.get("_text_style") or "beast_white"
    rows = _wrap_rows(_render_word_imgs(tokens, theme, scale_f, highlight_color, text_style=eff_style), bw, gap, max_rows=max_rows)
    if not rows:
        return
    block = _compose_rows_block(rows, bw, gap, align)
    if abs(rotate_deg) > 0.2:
        block = block.rotate(rotate_deg, resample=Image.Resampling.BICUBIC, expand=True)
    px = bx0 + (bw - block.width) // 2 if align == "center" else (bx0 - 40 if align == "left" else bx1 - block.width + 40)
    _safe_composite(canvas, block, px, by0 + (bh - block.height) // 2)


def _safe_composite(canvas: Image.Image, layer: Image.Image, x: int, y: int):
    W, H = canvas.size
    sx0, sy0 = max(0, -x), max(0, -y)
    dx0, dy0 = max(0, x), max(0, y)
    cw = min(layer.width - sx0, W - dx0)
    ch = min(layer.height - sy0, H - dy0)
    if cw <= 0 or ch <= 0:
        return
    crop = layer.crop((sx0, sy0, sx0 + cw, sy0 + ch))
    canvas.alpha_composite(crop, (dx0, dy0))


def _radial_glow(W: int, H: int, cx_f: float, cy_f: float, color_hex: str, strength: float = 0.58) -> Image.Image:
    yy, xx = np.mgrid[0:H, 0:W].astype(np.float32)
    dx = (xx - W * cx_f) / max(1.0, W * 0.55)
    dy = (yy - H * cy_f) / max(1.0, H * 0.55)
    dist = np.sqrt(dx * dx + dy * dy)
    alpha = np.clip(1.0 - dist, 0.0, 1.0) ** 1.8 * (255.0 * strength)
    arr = np.zeros((H, W, 4), dtype=np.uint8)
    arr[:, :, :3] = subtitle_v2._hex_rgb(color_hex)
    arr[:, :, 3] = alpha.astype(np.uint8)
    return Image.fromarray(arr, mode="RGBA")


def _bottom_scrim(W: int, H: int, start_frac: float = 0.52, max_a: int = 215) -> Image.Image:
    scrim = np.zeros((H, W, 4), dtype=np.uint8)
    y0 = int(H * start_frac)
    ys = np.linspace(0.0, 1.0, max(2, H - y0), dtype=np.float32)
    scrim[y0:, :, 3] = (ys ** 1.35 * max_a).astype(np.uint8)[:, None]
    return Image.fromarray(scrim, mode="RGBA")


def _draw_badge_styled(canvas: Image.Image, badge: str, accent_hex: str, *, pos: str = "tl", tilt: float = 0.0):
    txt = (badge or "").strip().upper()[:22]
    if not txt:
        return
    W, H = canvas.size
    px = max(24, round(min(W, H) * 0.042))
    fp = FONTS / "Poppins-ExtraBold.ttf"
    font = ImageFont.truetype(str(fp), px) if fp.is_file() else ImageFont.load_default()
    tmp_draw = ImageDraw.Draw(Image.new("RGBA", (10, 10)))
    bb = tmp_draw.textbbox((0, 0), txt, font=font)
    tw, th = bb[2] - bb[0], bb[3] - bb[1]
    pad_x, pad_y = round(px * 0.72), round(px * 0.34)
    bw, bh = tw + pad_x * 2 + 12, th + pad_y * 2 + 12
    pill = Image.new("RGBA", (bw, bh), (0, 0, 0, 0))
    d = ImageDraw.Draw(pill)
    r, g, b = subtitle_v2._hex_rgb(accent_hex or "#FFE100")
    d.rounded_rectangle((4, 4, bw - 4, bh - 4), radius=round(px * 0.38), fill=(r, g, b, 248), outline=(0, 0, 0, 255), width=4)
    tcol = (14, 14, 14, 255) if subtitle_v2.luminance(accent_hex or "#FFE100") > 0.45 else (255, 255, 255, 255)
    d.text((4 + pad_x - bb[0], 4 + pad_y - bb[1]), txt, font=font, fill=tcol)
    if abs(tilt) > 0.2:
        pill = pill.rotate(tilt, resample=Image.Resampling.BICUBIC, expand=True)
    x = round(W * 0.05) if "l" in pos else (W - pill.width - round(W * 0.05))
    y = round(H * 0.05) if "t" in pos else (H - pill.height - round(H * 0.06))
    _safe_composite(canvas, pill, x, y)


def render_depth_behind(base_rgb: Image.Image, title: str, badge: str, theme: dict, accent: str) -> Image.Image:
    """Archetype 1: Text-Behind-Person (Background -> Giant Text -> Cutout Subject + Rim Glow)."""
    W, H = base_rgb.size
    mask = cutout.extract_subject_mask(base_rgb)
    bg = ImageEnhance.Brightness(ImageEnhance.Contrast(base_rgb).enhance(1.18)).enhance(0.68 if mask else 0.90)
    if mask:
        bg = bg.filter(ImageFilter.GaussianBlur(radius=max(4, W // 140)))
    canvas = bg.convert("RGBA")
    canvas = Image.alpha_composite(canvas, _radial_glow(W, H, 0.5, 0.42, accent, 0.52))

    if mask:
        # Teks raksasa tepat di atas & sedikit menyentuh ubun-ubun subjek (terbaca 100% + depth nyata)
        _draw_text_block(canvas, title, theme, accent,
                         box=(int(W * 0.04), int(H * 0.07), int(W * 0.96), int(H * 0.35)),
                         align="center", scale_mult=1.95 if W > H else 1.88, max_rows=2)
        subj = cutout.build_subject_layer(base_rgb, mask, rim_color=accent, rim_blur=max(16, W // 48), drop_shadow=True)
        canvas = Image.alpha_composite(canvas, subj)
        canvas = Image.alpha_composite(canvas, _bottom_scrim(W, H, 0.72, 160))
    else:
        canvas = Image.alpha_composite(canvas, _bottom_scrim(W, H, 0.50, 220))
        _draw_text_block(canvas, title, theme, accent,
                         box=(int(W * 0.06), int(H * 0.54), int(W * 0.94), int(H * 0.92)),
                         align="center", scale_mult=1.38)
    _draw_badge_styled(canvas, badge, accent, pos="tl", tilt=-2.5)
    return canvas


def render_split_editorial(base_rgb: Image.Image, title: str, badge: str, theme: dict, accent: str) -> Image.Image:
    """Archetype 2: Asymmetric Split (Panel tipografi kontras + Subjek Cutout Sticker)."""
    W, H = base_rgb.size
    is_land = W > H
    mask = cutout.extract_subject_mask(base_rgb)
    bg = ImageEnhance.Color(ImageEnhance.Brightness(base_rgb).enhance(0.45)).enhance(0.45).filter(
        ImageFilter.GaussianBlur(radius=max(10, W // 65))
    ).convert("RGBA")
    canvas = bg

    # Panel geometris diagonal gelap dengan garis aksen menyala
    panel = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    d = ImageDraw.Draw(panel)
    r, g, b = subtitle_v2._hex_rgb(accent)
    if is_land:
        poly = [(0, 0), (int(W * 0.56), 0), (int(W * 0.46), H), (0, H)]
        d.polygon(poly, fill=(11, 14, 22, 238))
        d.line([(int(W * 0.56), 0), (int(W * 0.46), H)], fill=(r, g, b, 255), width=max(8, W // 110))
    else:
        poly = [(0, int(H * 0.53)), (W, int(H * 0.47)), (W, H), (0, H)]
        d.polygon(poly, fill=(11, 14, 22, 242))
        d.line([(0, int(H * 0.53)), (W, int(H * 0.47))], fill=(r, g, b, 255), width=max(8, H // 140))
    canvas = Image.alpha_composite(canvas, panel)

    if mask:
        subj = cutout.build_subject_layer(base_rgb, mask, outline_px=max(5, min(W, H) // 130),
                                          outline_color="#FFFFFF", rim_color=accent, drop_shadow=True)
        shift_x = int(W * 0.16) if is_land else 0
        shift_y = 0 if is_land else -int(H * 0.10)
        _safe_composite(canvas, subj, shift_x, shift_y)
    else:
        inset = base_rgb.convert("RGBA")
        _safe_composite(canvas, inset, int(W * 0.45) if is_land else 0, 0)
        canvas = Image.alpha_composite(canvas, panel)

    if is_land:
        _draw_text_block(canvas, title, theme, accent,
                         box=(int(W * 0.04), int(H * 0.22), int(W * 0.46), int(H * 0.86)),
                         align="left", scale_mult=1.55, max_rows=3)
    else:
        _draw_text_block(canvas, title, theme, accent,
                         box=(int(W * 0.07), int(H * 0.55), int(W * 0.93), int(H * 0.93)),
                         align="left", scale_mult=1.42, max_rows=3)
    _draw_badge_styled(canvas, badge, accent, pos="tl")
    return canvas


def render_reaction_zoom(base_rgb: Image.Image, title: str, badge: str, theme: dict, accent: str,
                         face_center: tuple[float, float] | None = None) -> Image.Image:
    """Archetype 3: Shock Zoom + Radial Speedlines di belakang subjek + Teks Miring."""
    W, H = base_rgb.size
    fcx, fcy = face_center if face_center else (0.5, 0.40)
    zw, zh = int(W / 1.24), int(H / 1.24)
    x0 = max(0, min(W - zw, int(fcx * W - zw / 2)))
    y0 = max(0, min(H - zh, int(fcy * H - zh / 2)))
    zoomed_rgb = base_rgb.crop((x0, y0, x0 + zw, y0 + zh)).resize((W, H), Image.Resampling.LANCZOS)
    mask = cutout.extract_subject_mask(zoomed_rgb)
    zoomed = ImageEnhance.Color(ImageEnhance.Contrast(zoomed_rgb).enhance(1.26)).enhance(1.30).convert("RGBA")

    # Radial speedlines di belakang subjek agar ekspresi wajah tetap 100% bersih
    speed = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    d = ImageDraw.Draw(speed)
    cx, cy = int(W * 0.5), int(H * 0.38)
    max_r = int(math.hypot(W, H))
    r_col, g_col, b_col = subtitle_v2._hex_rgb(accent)
    for deg in range(0, 360, 6):
        ang = math.radians(deg)
        r_in = int(min(W, H) * (0.28 + (deg % 3) * 0.07))
        x1, y1 = cx + int(math.cos(ang) * r_in), cy + int(math.sin(ang) * r_in)
        x2, y2 = cx + int(math.cos(ang) * max_r), cy + int(math.sin(ang) * max_r)
        col = (r_col, g_col, b_col, 130) if deg % 12 == 0 else (255, 255, 255, 75)
        d.line([(x1, y1), (x2, y2)], fill=col, width=max(4, W // 220))

    canvas = Image.alpha_composite(zoomed, speed)
    if mask:
        subj = cutout.build_subject_layer(zoomed_rgb, mask, rim_color=accent, rim_blur=16)
        canvas = Image.alpha_composite(canvas, subj)
    canvas = Image.alpha_composite(canvas, _bottom_scrim(W, H, 0.52, 225))
    _draw_text_block(canvas, title, theme, accent,
                     box=(int(W * 0.05), int(H * 0.58), int(W * 0.95), int(H * 0.94)),
                     align="center", scale_mult=1.45, rotate_deg=-3.5, max_rows=3)
    _draw_badge_styled(canvas, badge, accent, pos="tr", tilt=4.0)
    return canvas


def render_magazine_spotlight(base_rgb: Image.Image, title: str, badge: str, theme: dict, accent: str) -> Image.Image:
    """Archetype 4: Documentary Dark + Spotlight + Subjek Full-Color + Editorial Bar."""
    W, H = base_rgb.size
    mask = cutout.extract_subject_mask(base_rgb)
    bg = ImageEnhance.Color(ImageEnhance.Brightness(base_rgb).enhance(0.42)).enhance(0.18).convert("RGBA")
    canvas = Image.alpha_composite(bg, _radial_glow(W, H, 0.5, 0.36, accent, 0.65))
    if mask:
        sharp_fg = ImageEnhance.Contrast(ImageEnhance.Color(base_rgb).enhance(1.18)).enhance(1.15)
        subj = cutout.build_subject_layer(sharp_fg, mask, rim_color=accent, rim_blur=24, drop_shadow=True)
        canvas = Image.alpha_composite(canvas, subj)
    canvas = Image.alpha_composite(canvas, _bottom_scrim(W, H, 0.48, 240))

    # Editorial accent bar vertikal kiri
    bar = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    d = ImageDraw.Draw(bar)
    r, g, b = subtitle_v2._hex_rgb(accent)
    bx = int(W * 0.06)
    d.rounded_rectangle((bx, int(H * 0.60), bx + max(10, W // 85), int(H * 0.90)), radius=6, fill=(r, g, b, 255))
    canvas = Image.alpha_composite(canvas, bar)

    _draw_text_block(canvas, title, theme, accent,
                     box=(int(W * 0.10), int(H * 0.58), int(W * 0.94), int(H * 0.93)),
                     align="left", scale_mult=1.26, max_rows=3)
    _draw_badge_styled(canvas, badge, accent, pos="tl")
    return canvas


def _halftone_overlay(W: int, H: int, accent: str) -> Image.Image:
    dots = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    dd = ImageDraw.Draw(dots)
    r, g, b = subtitle_v2._hex_rgb(accent)
    step = max(24, min(W, H) // 32)
    for y in range(0, H, step):
        edge_f = max(0.0, 1.0 - min(y, H - y) / (H * 0.30))
        if edge_f <= 0.05:
            continue
        rad = max(2, int(step * 0.28 * edge_f))
        for x in range(0, W, step):
            dd.ellipse((x - rad, y - rad, x + rad, y + rad), fill=(r, g, b, int(115 * edge_f)))
    return dots


def render_comic_card(base_rgb: Image.Image, title: str, badge: str, theme: dict, accent: str) -> Image.Image:
    """Archetype 5: GTA / Comic Frame + Halftone + Sticker Subject + Badge Miring."""
    W, H = base_rgb.size
    mask = cutout.extract_subject_mask(base_rgb)
    pop = ImageEnhance.Color(ImageEnhance.Contrast(base_rgb).enhance(1.25)).enhance(1.38).convert("RGBA")
    canvas = Image.alpha_composite(pop, _halftone_overlay(W, H, accent))
    if mask:
        subj = cutout.build_subject_layer(base_rgb, mask, outline_px=max(8, min(W, H) // 95),
                                          outline_color=accent, drop_shadow=True)
        canvas = Image.alpha_composite(canvas, subj)

    canvas = Image.alpha_composite(canvas, _bottom_scrim(W, H, 0.56, 215))
    r, g, b = subtitle_v2._hex_rgb(accent)
    bw = max(12, min(W, H) // 65)
    frame = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    fd = ImageDraw.Draw(frame)
    fd.rectangle((bw // 2, bw // 2, W - bw // 2, H - bw // 2), outline=(r, g, b, 255), width=bw)
    fd.rectangle((bw + 4, bw + 4, W - bw - 4, H - bw - 4), outline=(0, 0, 0, 255), width=5)
    canvas = Image.alpha_composite(canvas, frame)
    _draw_text_block(canvas, title, theme, accent,
                     box=(int(W * 0.07), int(H * 0.60), int(W * 0.93), int(H * 0.93)),
                     align="center", scale_mult=1.34, rotate_deg=2.2, max_rows=3)
    _draw_badge_styled(canvas, badge or "HOT", accent, pos="tr", tilt=-5.0)
    return canvas


def render_dual_versus(frame_a: Image.Image, frame_b: Image.Image, title: str, badge: str,
                       theme: dict, accent: str) -> Image.Image:
    """Archetype 6: 2-Frame Diagonal Split (Momen Awal vs Puncak) + Garis Cahaya Pemisah."""
    W, H = frame_a.size
    a = ImageEnhance.Contrast(ImageEnhance.Color(frame_a).enhance(1.18)).enhance(1.15).convert("RGBA")
    b = ImageEnhance.Contrast(ImageEnhance.Color(frame_b).enhance(1.22)).enhance(1.18).convert("RGBA")
    yy, xx = np.mgrid[0:H, 0:W].astype(np.float32)
    if W > H:
        # Belahan diagonal vertikal di tengah
        split_mask = (xx > (W * 0.53 - (yy - H * 0.5) * 0.22)).astype(np.uint8) * 255
        p0, p1 = (int(W * 0.53 + H * 0.11), 0), (int(W * 0.53 - H * 0.11), H)
    else:
        # Belahan diagonal horizontal di tengah
        split_mask = (yy > (H * 0.48 - (xx - W * 0.5) * 0.18)).astype(np.uint8) * 255
        p0, p1 = (0, int(H * 0.48 + W * 0.09)), (W, int(H * 0.48 - W * 0.09))

    canvas = Image.composite(b, a, Image.fromarray(split_mask, mode="L"))
    slash = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    sd = ImageDraw.Draw(slash)
    rc, gc, bc = subtitle_v2._hex_rgb(accent)
    sd.line([p0, p1], fill=(rc, gc, bc, 255), width=max(12, min(W, H) // 65))
    glow = slash.filter(ImageFilter.GaussianBlur(radius=14))
    sd.line([p0, p1], fill=(255, 255, 255, 255), width=max(4, min(W, H) // 180))
    canvas = Image.alpha_composite(Image.alpha_composite(canvas, glow), slash)
    canvas = Image.alpha_composite(canvas, _bottom_scrim(W, H, 0.56, 225))

    _draw_text_block(canvas, title, theme, accent,
                     box=(int(W * 0.06), int(H * 0.58), int(W * 0.94), int(H * 0.94)),
                     align="center", scale_mult=1.34, max_rows=3)
    _draw_badge_styled(canvas, badge or "VS", accent, pos="tl", tilt=-3.0)
    return canvas


def _extract_giant_stat(title: str) -> str:
    clean = re.sub(r"[*]", "", title or "")
    nums = re.findall(r"\b\d+[A-Za-z%+]?\b", clean)
    if nums:
        return nums[0].upper()[:6]
    words = [w for w in clean.split() if len(w) >= 3]
    return (max(words, key=len) if words else "2026").upper()[:6]


def render_stat_giant(base_rgb: Image.Image, title: str, badge: str, theme: dict, accent: str) -> Image.Image:
    """Archetype 7: Angka/Kata Raksasa Menyala di Belakang Kepala + Subjek Studio Grade."""
    W, H = base_rgb.size
    mask = cutout.extract_subject_mask(base_rgb)
    bg = ImageEnhance.Brightness(ImageEnhance.Color(base_rgb).enhance(0.35)).enhance(0.45).filter(
        ImageFilter.GaussianBlur(radius=max(8, W // 90))
    ).convert("RGBA")
    canvas = Image.alpha_composite(bg, _radial_glow(W, H, 0.5, 0.34, accent, 0.62))

    stat_txt = _extract_giant_stat(title)
    big_px = round(min(W, H) * (0.46 if W > H else 0.36))
    big_im = typo.render_ctr_word(stat_txt, True, "fire_grad" if accent.upper() in ("#FF3B3B", "#F97316") else "beast_white", big_px, accent)
    _safe_composite(canvas, big_im, (W - big_im.width) // 2, int(H * 0.06))

    if mask:
        fg = typo.studio_grade_subject(base_rgb)
        subj = cutout.build_subject_layer(fg, mask, rim_color=accent, rim_blur=22, drop_shadow=True)
        canvas = Image.alpha_composite(canvas, subj)
    canvas = Image.alpha_composite(canvas, _bottom_scrim(W, H, 0.56, 230))
    _draw_text_block(canvas, title, theme, accent,
                     box=(int(W * 0.06), int(H * 0.64), int(W * 0.94), int(H * 0.94)),
                     align="center", scale_mult=1.28, max_rows=2)
    _draw_badge_styled(canvas, badge, accent, pos="tl")
    return canvas


def render_breaking_news(base_rgb: Image.Image, title: str, badge: str, theme: dict, accent: str) -> Image.Image:
    """Archetype 8: News Clip Lower-Third Chyron Generik + Subjek Studio Pop."""
    W, H = base_rgb.size
    mask = cutout.extract_subject_mask(base_rgb)
    bg = ImageEnhance.Contrast(ImageEnhance.Brightness(base_rgb).enhance(0.75)).enhance(1.18).convert("RGBA")
    canvas = bg
    if mask:
        fg = typo.studio_grade_subject(base_rgb)
        subj = cutout.build_subject_layer(fg, mask, rim_color="#FFFFFF", rim_blur=14, drop_shadow=True)
        canvas = Image.alpha_composite(canvas, subj)

    chy = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    d = ImageDraw.Draw(chy)
    y0, y1 = int(H * 0.68), int(H * 0.93)
    d.rectangle((0, y0, W, y1), fill=(12, 16, 26, 236))
    r, g, b = subtitle_v2._hex_rgb("#EF4444")
    d.rectangle((0, y0 - max(8, H // 120), W, y0), fill=(r, g, b, 255))
    # Tag "BREAKING" di kiri atas chyron
    tag = (badge or "BREAKING").strip().upper()[:16]
    tpx = max(22, round(min(W, H) * 0.036))
    tf = typo.load_font("Anton-Regular.ttf", tpx)
    tb = d.textbbox((0, 0), tag, font=tf)
    tw = tb[2] - tb[0] + round(tpx * 1.1)
    th = tb[3] - tb[1] + round(tpx * 0.45)
    d.rectangle((int(W * 0.04), y0 - th - 6, int(W * 0.04) + tw, y0 - 4), fill=(r, g, b, 255))
    d.text((int(W * 0.04) + round(tpx * 0.55) - tb[0], y0 - th + round(tpx * 0.16) - tb[1]), tag, font=tf, fill=(255, 255, 255, 255))
    canvas = Image.alpha_composite(canvas, chy)

    _draw_text_block(canvas, title, theme, accent,
                     box=(int(W * 0.05), y0 + 8, int(W * 0.95), y1 - 6),
                     align="left", scale_mult=1.18, max_rows=2)
    return canvas


def _draw_curved_arrow(W: int, H: int, start: tuple[int, int], end: tuple[int, int], color_hex: str) -> Image.Image:
    layer = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    d = ImageDraw.Draw(layer)
    r, g, b = subtitle_v2._hex_rgb(color_hex)
    sx, sy = start
    ex, ey = end
    cx, cy = (sx + ex) // 2 + int(W * 0.08), min(sy, ey) - int(H * 0.08)
    pts = []
    for i in range(25):
        t = i / 24.0
        px = (1 - t) ** 2 * sx + 2 * (1 - t) * t * cx + t ** 2 * ex
        py = (1 - t) ** 2 * sy + 2 * (1 - t) * t * cy + t ** 2 * ey
        pts.append((px, py))
    lw = max(10, min(W, H) // 68)
    d.line(pts, fill=(0, 0, 0, 220), width=lw + 8, joint="curve")
    d.line(pts, fill=(r, g, b, 255), width=lw, joint="curve")
    # Kepala panah di ujung
    ang = math.atan2(pts[-1][1] - pts[-3][1], pts[-1][0] - pts[-3][0])
    ah = lw * 3.1
    p1 = (ex - ah * math.cos(ang - 0.52), ey - ah * math.sin(ang - 0.52))
    p2 = (ex - ah * math.cos(ang + 0.52), ey - ah * math.sin(ang + 0.52))
    d.polygon([(ex, ey), p1, p2], fill=(r, g, b, 255), outline=(0, 0, 0, 255))
    return layer


def render_callout_arrow(base_rgb: Image.Image, title: str, badge: str, theme: dict, accent: str,
                         face_center: tuple[float, float] | None = None) -> Image.Image:
    """Archetype 9: Callout Panah Melengkung Neon + Fokus Objek + Teks Punchy."""
    W, H = base_rgb.size
    canvas = ImageEnhance.Color(ImageEnhance.Contrast(base_rgb).enhance(1.22)).enhance(1.25).convert("RGBA")
    canvas = Image.alpha_composite(canvas, _bottom_scrim(W, H, 0.52, 220))
    tx = int((face_center[0] if face_center else 0.55) * W)
    ty = int((face_center[1] if face_center else 0.42) * H)
    sx = int(W * (0.18 if tx > W * 0.48 else 0.82))
    sy = int(H * 0.22)
    arrow = _draw_curved_arrow(W, H, (sx, sy), (tx, ty), accent)
    canvas = Image.alpha_composite(canvas, arrow)
    _draw_text_block(canvas, title, theme, accent,
                     box=(int(W * 0.05), int(H * 0.60), int(W * 0.95), int(H * 0.94)),
                     align="center", scale_mult=1.35, rotate_deg=-2.0, max_rows=2)
    _draw_badge_styled(canvas, badge or "LIHAT INI", accent, pos="tl")
    return canvas


def render_social_quote(base_rgb: Image.Image, title: str, badge: str, theme: dict, accent: str) -> Image.Image:
    """Archetype 10: Kartu Kutipan / Bubble Sosial Modern di Samping Subjek Cutout."""
    W, H = base_rgb.size
    mask = cutout.extract_subject_mask(base_rgb)
    bg = ImageEnhance.Brightness(base_rgb.filter(ImageFilter.GaussianBlur(radius=max(10, W // 70)))).enhance(0.55).convert("RGBA")
    canvas = Image.alpha_composite(bg, _radial_glow(W, H, 0.65 if W > H else 0.5, 0.38, accent, 0.45))

    if mask:
        fg = typo.studio_grade_subject(base_rgb)
        subj = cutout.build_subject_layer(fg, mask, outline_px=max(5, min(W, H) // 140),
                                          outline_color="#FFFFFF", rim_color=accent, drop_shadow=True)
        _safe_composite(canvas, subj, int(W * 0.16) if W > H else 0, 0 if W > H else -int(H * 0.08))

    card = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    d = ImageDraw.Draw(card)
    r, g, b = subtitle_v2._hex_rgb(accent)
    box = (int(W * 0.04), int(H * 0.20), int(W * 0.52), int(H * 0.80)) if W > H else (int(W * 0.06), int(H * 0.57), int(W * 0.94), int(H * 0.92))
    d.rounded_rectangle(box, radius=24, fill=(15, 20, 32, 232), outline=(r, g, b, 240), width=5)
    canvas = Image.alpha_composite(canvas, card)
    _draw_text_block(canvas, title, theme, accent,
                     box=(box[0] + 18, box[1] + 18, box[2] - 18, box[3] - 18),
                     align="left" if W > H else "center", scale_mult=1.18, max_rows=3)
    _draw_badge_styled(canvas, badge or "KUTIPAN", accent, pos="tl")
    return canvas
