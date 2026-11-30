"""Auto-Thumbnail Studio Pro untuk Klipku:
- Smart Best-Frame Picker berbasis OpenCV YuNet (deteksi wajah) + Laplacian sharpness + eksposur.
- 4 Template Viral (viral_bold, shorts_cover, podcast_clean, cinematic_blur) untuk 9:16 (1080x1920) & 16:9 (1280x720).
- Tipografi GlossWord 3-stop gradasi + stroke tebal + bloom dari subtitle_v2, dengan penanda *kata* untuk highlight warna bebas.
"""
import io
import re
from pathlib import Path

import cv2
import numpy as np
from PIL import Image, ImageDraw, ImageEnhance, ImageFilter, ImageFont

import subtitle_v2
from config import FONTS, YUNET

TEMPLATES = ("viral_bold", "shorts_cover", "podcast_clean", "cinematic_blur")
RATIOS = {"916": (1080, 1920), "169": (1280, 720)}


def _create_detector():
    if not YUNET.is_file():
        return None
    try:
        return cv2.FaceDetectorYN.create(str(YUNET), "", (320, 320), 0.6, 0.3, 5)
    except Exception:  # noqa: BLE001
        return None


def _score_frame(bgr: np.ndarray, detector) -> tuple[float, tuple[float, float] | None]:
    h, w = bgr.shape[:2]
    small = cv2.resize(bgr, (320, max(120, round(320 * h / max(1, w)))))
    gray = cv2.cvtColor(small, cv2.COLOR_BGR2GRAY)
    sharp = min(1.0, float(cv2.Laplacian(gray, cv2.CV_64F).var()) / 350.0)
    mean_luma = float(gray.mean())
    expo = max(0.0, 1.0 - abs(mean_luma - 135.0) / 135.0)

    face_bonus = 0.0
    face_center = None
    if detector is not None:
        try:
            detector.setInputSize((small.shape[1], small.shape[0]))
            _, faces = detector.detect(small)
            if faces is not None and len(faces) > 0:
                best = max(faces, key=lambda f: float(f[2] * f[3]) * float(f[-1]))
                fx, fy, fw, fh, conf = float(best[0]), float(best[1]), float(best[2]), float(best[3]), float(best[-1])
                area_ratio = min(1.0, (fw * fh) / max(1.0, small.shape[0] * small.shape[1]) * 8.0)
                face_bonus = conf * (0.4 + 0.6 * area_ratio)
                face_center = ((fx + fw * 0.5) / small.shape[1], (fy + fh * 0.5) / small.shape[0])
        except Exception:  # noqa: BLE001
            pass

    return sharp * 0.45 + expo * 0.20 + face_bonus * 0.35, face_center


def pick_best_frame(src: Path, start_s: float, end_s: float, peak_s: float | None = None) -> tuple[float, tuple[float, float] | None]:
    """Pilih timestamp frame terbaik (tajam + terang + wajah jelas) di rentang klip."""
    dur = max(0.5, end_s - start_s)
    samples = [start_s + dur * (i + 0.5) / 8.0 for i in range(8)]
    if peak_s is not None and start_s <= peak_s <= end_s:
        samples.extend([peak_s, min(end_s - 0.1, peak_s + 1.0)])
    cap = cv2.VideoCapture(str(src))
    detector = _create_detector()
    best_ts, best_score, best_face = samples[0], -1.0, None
    try:
        for ts in samples:
            cap.set(cv2.CAP_PROP_POS_MSEC, max(0.0, ts) * 1000.0)
            ok, frame = cap.read()
            if not ok or frame is None:
                continue
            sc, fc = _score_frame(frame, detector)
            if sc > best_score:
                best_score, best_ts, best_face = sc, ts, fc
    finally:
        cap.release()
    return round(best_ts, 3), best_face


def _read_frame_rgb(src: Path, ts: float) -> Image.Image:
    cap = cv2.VideoCapture(str(src))
    try:
        cap.set(cv2.CAP_PROP_POS_MSEC, max(0.0, ts) * 1000.0)
        ok, bgr = cap.read()
        if not ok or bgr is None:
            cap.set(cv2.CAP_PROP_POS_MSEC, 0.0)
            ok, bgr = cap.read()
        if not ok or bgr is None:
            raise RuntimeError("Gagal membaca frame video untuk thumbnail.")
        return Image.fromarray(cv2.cvtColor(bgr, cv2.COLOR_BGR2RGB))
    finally:
        cap.release()


def _smart_crop(img: Image.Image, target_w: int, target_h: int, face_center: tuple[float, float] | None) -> Image.Image:
    sw, sh = img.size
    target_ratio = target_w / target_h
    src_ratio = sw / sh
    if src_ratio > target_ratio:
        crop_h = sh
        crop_w = round(sh * target_ratio)
    else:
        crop_w = sw
        crop_h = round(sw / target_ratio)
    cx = int((face_center[0] if face_center else 0.5) * sw)
    cy = int((face_center[1] if face_center else 0.45) * sh)
    x0 = max(0, min(sw - crop_w, cx - crop_w // 2))
    y0 = max(0, min(sh - crop_h, cy - crop_h // 2))
    return img.crop((x0, y0, x0 + crop_w, y0 + crop_h)).resize((target_w, target_h), Image.Resampling.LANCZOS)


def _apply_visual_grade(img: Image.Image, template: str) -> Image.Image:
    W, H = img.size
    base = ImageEnhance.Color(ImageEnhance.Contrast(img).enhance(1.12)).enhance(1.18).convert("RGBA")

    if template == "cinematic_blur":
        blurred = base.filter(ImageFilter.GaussianBlur(radius=max(6, W // 90)))
        mask = Image.new("L", (W, H), 0)
        ImageDraw.Draw(mask).ellipse((int(W * 0.12), int(H * 0.08), int(W * 0.88), int(H * 0.72)), fill=255)
        mask = mask.filter(ImageFilter.GaussianBlur(radius=max(24, W // 18)))
        base = Image.composite(base, blurred, mask)

    # Bottom gradient scrim agar teks selalu terbaca kontras tinggi
    scrim = np.zeros((H, W, 4), dtype=np.uint8)
    start_y = int(H * (0.48 if template == "podcast_clean" else 0.54))
    ys = np.linspace(0.0, 1.0, max(2, H - start_y), dtype=np.float32)
    alpha = (ys ** 1.35 * (215 if template != "podcast_clean" else 230)).astype(np.uint8)
    scrim[start_y:, :, 3] = alpha[:, None]
    out = Image.alpha_composite(base, Image.fromarray(scrim, mode="RGBA"))

    if template in ("viral_bold", "shorts_cover"):
        # Subtle top darkening for badge/eye-focus
        top_scrim = np.zeros((H, W, 4), dtype=np.uint8)
        th = int(H * 0.16)
        top_scrim[:th, :, 3] = np.linspace(115, 0, max(2, th), dtype=np.uint8)[:, None]
        out = Image.alpha_composite(out, Image.fromarray(top_scrim, mode="RGBA"))
    return out


def _parse_title_tokens(title: str) -> list[tuple[str, bool]]:
    raw = [w for w in (title or "").strip().split() if w]
    if not raw:
        return []
    has_star = any(len(w) >= 2 and w.startswith("*") and w.endswith("*") for w in raw)
    if has_star:
        out = []
        for w in raw:
            hi = len(w) >= 2 and w.startswith("*") and w.endswith("*")
            clean = w.strip("*") if hi else w
            if clean:
                out.append((clean, hi))
        return out
    # Auto-highlight angka atau kata terpanjang (>4 huruf)
    best_i = max(range(len(raw)), key=lambda i: (any(c.isdigit() for c in raw[i]), len(re.sub(r"\W", "", raw[i]))))
    return [(w, i == best_i) for i, w in enumerate(raw)]


def _draw_hook_text(canvas: Image.Image, title: str, theme: dict, template: str, highlight_color: str | None):
    tokens = _parse_title_tokens(title)
    if not tokens:
        return
    W, H = canvas.size
    is_land = W > H
    scale_f = (H / 1080.0 * 1.18) if is_land else (H / 1920.0 * 1.32)
    word_gap = max(14, round(26 * scale_f))
    max_w = int(W * 0.88)

    hero_stops = subtitle_v2._solid_to_stops(highlight_color) if highlight_color else theme["gloss"]["hero"]["stops"]
    hero_bloom = {"color": highlight_color or theme["gloss"]["hero"]["bloom"]["color"], "blur": 24, "opacity": 0.68}
    settled_stops = theme["gloss"]["settled"]["stops"]
    settled_shadow = theme["gloss"]["settled"].get("shadow")

    imgs = []
    for text, is_hi in tokens[:10]:
        vis = {
            "stops": hero_stops if is_hi else settled_stops,
            "bloom": hero_bloom if is_hi else None,
            "shadow": None if is_hi else settled_shadow,
            "uppercase": True,
            "scale": 1.16 if is_hi else 1.0,
            "stroke_color": theme["stroke"]["color"],
            "stroke_w": max(7, theme["stroke"]["widthHero"]),
            "is_hero": is_hi,
            "is_active": False,
        }
        im = subtitle_v2._render_gloss_word_rgba(text, vis, theme, scale_f)
        bb = im.getbbox()
        if bb:
            im = im.crop((max(0, bb[0] - 8), max(0, bb[1] - 8), min(im.width, bb[2] + 8), min(im.height, bb[3] + 8)))
        imgs.append(im)

    rows, cur, cw = [], [], 0
    for im in imgs:
        add = im.width + (word_gap if cur else 0)
        if cur and cw + add > max_w:
            rows.append(cur)
            cur, cw = [im], im.width
        else:
            cur.append(im)
            cw += add
    if cur:
        rows.append(cur)
    rows = rows[:3]

    y_frac = {"shorts_cover": 0.64, "viral_bold": 0.68 if is_land else 0.72, "podcast_clean": 0.76, "cinematic_blur": 0.70}.get(template, 0.72)
    row_hs = [max(im.height for im in r) for r in rows]
    total_h = sum(row_hs)
    cy = max(40, min(H - total_h - 40, int(H * y_frac) - total_h // 2))

    for r, rh in zip(rows, row_hs):
        rw = sum(im.width for im in r) + word_gap * (len(r) - 1)
        cx = max(24, (W - rw) // 2)
        for im in r:
            canvas.alpha_composite(im, (cx, cy + (rh - im.height) // 2))
            cx += im.width + word_gap
        cy += int(rh * 0.92)


def _draw_badge(canvas: Image.Image, badge: str, accent_hex: str):
    txt = (badge or "").strip().upper()[:24]
    if not txt:
        return
    W, H = canvas.size
    px = max(24, round(min(W, H) * 0.042))
    font_path = FONTS / "Poppins-ExtraBold.ttf"
    font = ImageFont.truetype(str(font_path), px) if font_path.is_file() else ImageFont.load_default()
    draw = ImageDraw.Draw(canvas)
    bb = draw.textbbox((0, 0), txt, font=font)
    tw, th = bb[2] - bb[0], bb[3] - bb[1]
    pad_x, pad_y = round(px * 0.7), round(px * 0.35)
    x0, y0 = round(W * 0.05), round(H * 0.05)
    r, g, b = subtitle_v2._hex_rgb(accent_hex or "#FFE100")
    draw.rounded_rectangle((x0, y0, x0 + tw + pad_x * 2, y0 + th + pad_y * 2), radius=round(px * 0.4), fill=(r, g, b, 245), outline=(0, 0, 0, 255), width=3)
    text_col = (18, 18, 18, 255) if subtitle_v2.luminance(accent_hex or "#FFE100") > 0.45 else (255, 255, 255, 255)
    draw.text((x0 + pad_x - bb[0], y0 + pad_y - bb[1]), txt, font=font, fill=text_col)


def generate_thumbnail(
    src: Path,
    clip: dict,
    out_path: Path | None = None,
    *,
    template: str = "viral_bold",
    ratio: str = "916",
    theme_id: str | None = None,
    title: str | None = None,
    badge: str = "",
    timestamp: float | None = None,
    highlight_color: str | None = None,
    auto_frame: bool = True,
) -> bytes:
    """Bangun thumbnail viral high-res PNG (9:16 atau 16:9) dari video klip."""
    tpl = template if template in TEMPLATES else "viral_bold"
    W, H = RATIOS.get(ratio, RATIOS["916"])
    start_s = float(clip.get("start_s") or 0.0)
    end_s = float(clip.get("end_s") or (start_s + 5.0))
    peak_s = float(clip["peak_s"]) if clip.get("peak_s") is not None else None

    face_center = None
    if auto_frame or timestamp is None:
        ts, face_center = pick_best_frame(src, start_s, end_s, peak_s)
    else:
        ts = max(0.0, float(timestamp))

    frame = _read_frame_rgb(src, ts)
    cropped = _smart_crop(frame, W, H, face_center)
    canvas = _apply_visual_grade(cropped, tpl)
    theme = subtitle_v2.load_theme(theme_id or clip.get("subtitle_theme") or "kacaunk")
    _draw_hook_text(canvas, (title if title is not None else (clip.get("hook_title") or "")), theme, tpl, highlight_color)
    _draw_badge(canvas, badge, highlight_color or theme["gloss"]["active"]["stops"][1])

    buf = io.BytesIO()
    canvas.convert("RGB").save(buf, format="PNG", optimize=True)
    png_bytes = buf.getvalue()
    if out_path is not None:
        out_path.parent.mkdir(parents=True, exist_ok=True)
        out_path.write_bytes(png_bytes)
    return png_bytes
