"""High-CTR Thumbnail Typography & Studio Lighting Rig (v3).

Mengadopsi resep terukur MrBeast Text Stack (Anton ALL CAPS, thick stroke under fill,
hard sticker shadow, 5 gaya teks teruji: beast_white, fire_grad, neon_lime, marker_box, clean_glass)
+ YouTube Studio Face-Pop Grading (CLAHE luminance + micro-sharpen).
"""
import cv2
import numpy as np
from PIL import Image, ImageDraw, ImageEnhance, ImageFilter, ImageFont

from config import FONTS

TEXT_STYLES = {
    "beast_white": {"id": "beast_white", "name": "Beast Bold (Anton)", "font": "Anton-Regular.ttf"},
    "fire_grad": {"id": "fire_grad", "name": "Fire Gradient", "font": "Anton-Regular.ttf"},
    "neon_lime": {"id": "neon_lime", "name": "Acid Neon Lime", "font": "ArchivoBlack-Regular.ttf"},
    "marker_box": {"id": "marker_box", "name": "Marker Highlight Box", "font": "Anton-Regular.ttf"},
    "clean_glass": {"id": "clean_glass", "name": "Clean Glass Pill", "font": "Poppins-ExtraBold.ttf"},
    "kacaunk_gloss": {"id": "kacaunk_gloss", "name": "Kacaunk Gloss Italic", "font": "Kanit-BlackItalic.ttf"},
}


def hex_rgb(h: str) -> tuple[int, int, int]:
    h = (h or "#FFFFFF").strip().lstrip("#")
    if len(h) != 6:
        return (255, 255, 255)
    return int(h[0:2], 16), int(h[2:4], 16), int(h[4:6], 16)


def load_font(fname: str, px: int) -> ImageFont.FreeTypeFont:
    for cand in (FONTS / fname, FONTS / "Anton-Regular.ttf", FONTS / "Poppins-ExtraBold.ttf"):
        if cand.is_file():
            return ImageFont.truetype(str(cand), max(16, px))
    return ImageFont.load_default()


def studio_grade_subject(rgb_img: Image.Image) -> Image.Image:
    """YouTube Studio Lighting Rig: angkat kontras lokal (CLAHE) & ketajaman mikro pada subjek."""
    bgr = cv2.cvtColor(np.array(rgb_img, dtype=np.uint8), cv2.COLOR_RGB2BGR)
    lab = cv2.cvtColor(bgr, cv2.COLOR_BGR2LAB)
    l_ch, a_ch, b_ch = cv2.split(lab)
    clahe = cv2.createCLAHE(clipLimit=1.8, tileGridSize=(8, 8))
    l_up = cv2.addWeighted(l_ch, 0.55, clahe.apply(l_ch), 0.45, 4)
    merged = cv2.cvtColor(cv2.merge((l_up, a_ch, b_ch)), cv2.COLOR_LAB2RGB)
    im = Image.fromarray(merged, mode="RGB")
    im = ImageEnhance.Color(im).enhance(1.16)
    im = ImageEnhance.Sharpness(im).enhance(1.22)
    return im


def _vertical_gradient(mask: Image.Image, stops: list[str], pad: int, th: int) -> Image.Image:
    cw, ch = mask.size
    c0, c1, c2 = (hex_rgb(c) for c in stops)
    ys = np.linspace(0.0, 1.0, max(2, th), dtype=np.float32)
    g1d = np.zeros((max(2, th), 3), dtype=np.uint8)
    for ci in range(3):
        g1d[:, ci] = np.where(
            ys <= 0.5,
            c0[ci] + (c1[ci] - c0[ci]) * (ys * 2.0),
            c1[ci] + (c2[ci] - c1[ci]) * ((ys - 0.5) * 2.0),
        ).astype(np.uint8)
    out = np.zeros((ch, cw, 4), dtype=np.uint8)
    y0, y1 = max(0, pad), min(ch, max(0, pad) + g1d.shape[0])
    out[y0:y1, :, :3] = g1d[: y1 - y0, None, :]
    out[:, :, 3] = np.array(mask, dtype=np.uint8)
    return Image.fromarray(out, mode="RGBA")


def _hard_sticker_shadow(alpha_src: Image.Image, dy: int, blur_px: int, opacity: float = 0.65) -> Image.Image:
    arr = np.array(alpha_src, dtype=np.uint8)
    a = arr[:, :, 3] if arr.ndim == 3 else arr
    shifted = np.roll(a, dy, axis=0)
    hard = np.zeros((a.shape[0], a.shape[1], 4), dtype=np.uint8)
    hard[:, :, 3] = np.clip(shifted.astype(np.float32) * 0.48, 0, 255).astype(np.uint8)
    soft_a = cv2.GaussianBlur(np.roll(a, int(dy * 1.4), axis=0).astype(np.float32), (0, 0), max(2.0, blur_px * 0.5))
    soft = np.zeros((a.shape[0], a.shape[1], 4), dtype=np.uint8)
    soft[:, :, 3] = np.clip(soft_a * opacity, 0, 255).astype(np.uint8)
    return Image.alpha_composite(Image.fromarray(soft, mode="RGBA"), Image.fromarray(hard, mode="RGBA"))


def _crop_tight(img: Image.Image, margin: int = 8) -> Image.Image:
    bb = img.getbbox()
    if not bb:
        return img
    return img.crop((max(0, bb[0] - margin), max(0, bb[1] - margin), min(img.width, bb[2] + margin), min(img.height, bb[3] + margin)))


def _render_marker_word(text: str, is_hi: bool, px: int, accent: str) -> Image.Image:
    font = load_font("Anton-Regular.ttf", px)
    shown = text.upper()
    bb = font.getbbox(shown)
    tw, th = max(8, bb[2] - bb[0]), max(8, bb[3] - bb[1])
    pad_x, pad_y = round(px * 0.24), round(px * 0.14)
    cw, ch = tw + pad_x * 2 + 24, th + pad_y * 2 + 28
    bg_col = hex_rgb(accent if is_hi else "#FFFFFF")
    img = Image.new("RGBA", (cw, ch), (0, 0, 0, 0))
    d = ImageDraw.Draw(img)
    # Hard offset shadow box
    d.rounded_rectangle((12, 18, cw - 8, ch - 4), radius=round(px * 0.12), fill=(0, 0, 0, 175))
    d.rounded_rectangle((8, 10, cw - 12, ch - 12), radius=round(px * 0.12), fill=(*bg_col, 255), outline=(0, 0, 0, 255), width=4)
    d.text((8 + pad_x - bb[0], 10 + pad_y - bb[1]), shown, font=font, fill=(10, 10, 12, 255))
    return _crop_tight(img, 6)


def _render_glass_word(text: str, is_hi: bool, px: int, accent: str) -> Image.Image:
    font = load_font("Poppins-ExtraBold.ttf", px)
    shown = text.upper()
    bb = font.getbbox(shown)
    tw, th = max(8, bb[2] - bb[0]), max(8, bb[3] - bb[1])
    pad_x, pad_y = round(px * 0.30), round(px * 0.16)
    cw, ch = tw + pad_x * 2 + 20, th + pad_y * 2 + 24
    img = Image.new("RGBA", (cw, ch), (0, 0, 0, 0))
    d = ImageDraw.Draw(img)
    d.rounded_rectangle((8, 8, cw - 8, ch - 10), radius=round(px * 0.22),
                        fill=(15, 18, 28, 205), outline=(*hex_rgb(accent), 220) if is_hi else (255, 255, 255, 70), width=3)
    tcol = (*hex_rgb(accent), 255) if is_hi else (255, 255, 255, 255)
    d.text((8 + pad_x - bb[0], 8 + pad_y - bb[1]), shown, font=font, fill=tcol)
    return _crop_tight(img, 6)


def _ctr_palette(st: str, is_hi: bool, accent: str) -> tuple[list[str], str, str | None]:
    if st == "fire_grad":
        return (["#FFE24B", "#FF9A1F", "#FF2E2E"] if is_hi else ["#FFFFFF", "#F8FAFC", "#CBD5E1"]), "#1A0A00", "#FF7800"
    if st == "neon_lime":
        return (["#E8FF8A", "#D4FF3F", "#84CC16"] if is_hi else ["#FFFFFF", "#F1F5F9", "#CBD5E1"]), "#0A1400", "#B4FF28"
    return ([accent, accent, accent] if is_hi else ["#FFFFFF", "#F8FAFC", "#E2E8F0"]), "#000000", (accent if is_hi else None)


def render_ctr_word(text: str, is_hi: bool, style_id: str, px: int, accent: str) -> Image.Image:
    """Render 1 kata dengan gaya High-CTR (paint-order: stroke under fill + hard sticker shadow)."""
    st = style_id if style_id in TEXT_STYLES else "beast_white"
    if st == "marker_box":
        return _render_marker_word(text, is_hi, px, accent)
    if st == "clean_glass":
        return _render_glass_word(text, is_hi, px, accent)

    font = load_font(TEXT_STYLES[st]["font"], round(px * (1.14 if is_hi else 1.0)))
    shown = text.upper()
    stroke_w = max(5, round(px * 0.11))
    pad = max(24, stroke_w * 3)
    bb = font.getbbox(shown, stroke_width=stroke_w)
    tw, th = max(8, bb[2] - bb[0]), max(8, bb[3] - bb[1])
    cw, ch = tw + pad * 2, th + pad * 2 + round(px * 0.15)
    ox, oy = pad - bb[0], pad - bb[1]

    stops, stroke_col, glow_col = _ctr_palette(st, is_hi, accent)
    fill_mask = Image.new("L", (cw, ch), 0)
    ImageDraw.Draw(fill_mask).text((ox, oy), shown, font=font, fill=255)
    sr, sg, sb = hex_rgb(stroke_col)
    stroke_img = Image.new("RGBA", (cw, ch), (0, 0, 0, 0))
    ImageDraw.Draw(stroke_img).text((ox, oy), shown, font=font, fill=(sr, sg, sb, 255),
                                    stroke_width=stroke_w, stroke_fill=(sr, sg, sb, 255))
    fill_img = _vertical_gradient(fill_mask, stops, pad, th)
    shadow = _hard_sticker_shadow(stroke_img, max(6, round(px * 0.085)), max(10, round(px * 0.16)))
    out = Image.alpha_composite(Image.alpha_composite(shadow, stroke_img), fill_img)
    if glow_col:
        glow_a = cv2.GaussianBlur(np.array(fill_mask, dtype=np.float32), (0, 0), max(5.0, px * 0.12))
        glow = np.zeros((ch, cw, 4), dtype=np.uint8)
        glow[:, :, :3] = hex_rgb(glow_col)
        glow[:, :, 3] = np.clip(glow_a * 0.45, 0, 255).astype(np.uint8)
        out = Image.alpha_composite(Image.fromarray(glow, mode="RGBA"), out)
    return _crop_tight(out, 10)
