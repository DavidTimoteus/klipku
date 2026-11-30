"""Auto-Thumbnail Studio Pro v2 untuk Klipku:
- Smart Best-Frame Picker (YuNet wajah + Laplacian sharpness + eksposur).
- Local ONNX Subject Cutout (silueta.onnx) untuk Text-Behind-Person, Sticker Outline, & Rim-Light.
- 6 Archetype Komposisi Berbeda Total (depth_behind, split_editorial, reaction_zoom,
  magazine_spotlight, comic_card, dual_versus).
- AI Visual Director (meringkas hook 2-4 kata & menghasilkan 3 variasi konsep berbeda).
"""
import base64
import hashlib
import io
import json
import re
from pathlib import Path

import cv2
from PIL import Image

import subtitle_v2
import thumbnail_cutout as cutout
import thumbnail_layouts as layouts
import thumbnail_typography as typo
from config import YUNET

TEMPLATES = tuple(layouts.ARCHETYPES.keys())
RATIOS = {"916": (1080, 1920), "169": (1280, 720)}
PALETTE_CYCLE = ("#FFE100", "#FF3B3B", "#22D3EE", "#D4FF3F", "#F97316", "#E879F9")


def list_archetypes() -> list[dict]:
    return [
        {**meta, "cutout_ready": cutout.cutout_available()}
        for meta in layouts.ARCHETYPES.values()
    ]


def list_text_styles() -> list[dict]:
    return list(typo.TEXT_STYLES.values())


def _create_detector():
    if not YUNET.is_file():
        return None
    try:
        return cv2.FaceDetectorYN.create(str(YUNET), "", (320, 320), 0.6, 0.3, 5)
    except Exception:  # noqa: BLE001
        return None


def _score_frame(bgr, detector) -> tuple[float, tuple[float, float] | None]:
    h, w = bgr.shape[:2]
    small = cv2.resize(bgr, (320, max(120, round(320 * h / max(1, w)))))
    gray = cv2.cvtColor(small, cv2.COLOR_BGR2GRAY)
    sharp = min(1.0, float(cv2.Laplacian(gray, cv2.CV_64F).var()) / 350.0)
    expo = max(0.0, 1.0 - abs(float(gray.mean()) - 135.0) / 135.0)
    face_bonus, face_center = 0.0, None
    if detector is not None:
        try:
            detector.setInputSize((small.shape[1], small.shape[0]))
            _, faces = detector.detect(small)
            if faces is not None and len(faces) > 0:
                best = max(faces, key=lambda f: float(f[2] * f[3]) * float(f[-1]))
                fx, fy, fw, fh, conf = (float(best[0]), float(best[1]), float(best[2]), float(best[3]), float(best[-1]))
                area = min(1.0, (fw * fh) / max(1.0, small.shape[0] * small.shape[1]) * 8.0)
                face_bonus = conf * (0.4 + 0.6 * area)
                face_center = ((fx + fw * 0.5) / small.shape[1], (fy + fh * 0.5) / small.shape[0])
        except Exception:  # noqa: BLE001
            pass
    return sharp * 0.45 + expo * 0.20 + face_bonus * 0.35, face_center


def pick_best_frame(src: Path, start_s: float, end_s: float, peak_s: float | None = None) -> tuple[float, tuple[float, float] | None]:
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
    tr, sr = target_w / target_h, sw / sh
    crop_w, crop_h = (round(sh * tr), sh) if sr > tr else (sw, round(sw / tr))
    cx = int((face_center[0] if face_center else 0.5) * sw)
    cy = int((face_center[1] if face_center else 0.44) * sh)
    x0 = max(0, min(sw - crop_w, cx - crop_w // 2))
    y0 = max(0, min(sh - crop_h, cy - crop_h // 2))
    return img.crop((x0, y0, x0 + crop_w, y0 + crop_h)).resize((target_w, target_h), Image.Resampling.LANCZOS)


def _auto_archetype_for_clip(clip: dict) -> tuple[str, str]:
    """Pilih archetype & warna aksen beragam per klip agar tidak pernah seragam."""
    seed_src = f"{clip.get('id', '')}:{clip.get('hook_title', '')}:{clip.get('start_s', 0)}"
    h = int(hashlib.sha256(seed_src.encode("utf-8")).hexdigest()[:8], 16)
    return TEMPLATES[h % len(TEMPLATES)], PALETTE_CYCLE[(h >> 4) % len(PALETTE_CYCLE)]


def _condense_hook(raw_title: str, max_words: int = 4) -> str:
    words = [w for w in re.sub(r"[^\w\s*?!]", " ", raw_title or "").split() if w]
    if not words:
        return "MOMEN *GILA!*"
    stop = {"yang", "dan", "di", "ke", "dari", "ini", "itu", "untuk", "dengan", "pada", "adalah", "the", "and", "of"}
    picked = [w for w in words if w.lower().strip("*") not in stop] or words
    short = picked[:max_words]
    if not any(w.startswith("*") and w.endswith("*") for w in short):
        bi = max(range(len(short)), key=lambda i: (any(c.isdigit() for c in short[i]), len(short[i])))
        short[bi] = f"*{short[bi]}*"
    return " ".join(short).upper()


def _fallback_concepts(clip: dict) -> list[dict]:
    title = clip.get("hook_title") or "Momen Viral"
    hook = _condense_hook(title, 4)
    hook_short = _condense_hook(title, 3)
    h = int(hashlib.sha256((clip.get("id") or title).encode("utf-8")).hexdigest()[:6], 16)
    picks = [TEMPLATES[(h + i * 3) % len(TEMPLATES)] for i in range(3)]
    colors = [PALETTE_CYCLE[(h + i * 2) % len(PALETTE_CYCLE)] for i in range(3)]
    styles_cycle = ["beast_white", "fire_grad", "neon_lime"]
    badges = ["VIRAL", "FAKTA", "PLOT TWIST"]
    titles = [hook, hook_short, hook]
    return [
        {"template": picks[i], "text_style": styles_cycle[i], "title": titles[i],
         "badge": badges[i], "highlight_color": colors[i], "source": "smart_local"}
        for i in range(3)
    ]


def _normalize_concept(it: dict, idx: int, used_tpl: set, fallback: list[dict]) -> dict:
    tpl = layouts.resolve_archetype(it.get("template"))
    if tpl in used_tpl:
        tpl = next((t for t in TEMPLATES if t not in used_tpl), tpl)
    used_tpl.add(tpl)
    col = str(it.get("highlight_color") or PALETTE_CYCLE[idx]).strip()
    if not re.fullmatch(r"#[0-9A-Fa-f]{6}", col):
        col = PALETTE_CYCLE[idx]
    ts = str(it.get("text_style") or "").strip().lower()
    if ts not in typo.TEXT_STYLES:
        ts = fallback[idx]["text_style"]
    return {
        "template": tpl,
        "text_style": ts,
        "title": (str(it.get("title") or "").strip() or fallback[idx]["title"])[:48],
        "badge": str(it.get("badge") or "").strip()[:18],
        "highlight_color": col.upper(),
        "source": "ai_director",
    }


def _parse_director_concepts(raw: str, fallback: list[dict]) -> list[dict]:
    m = re.search(r"\{.*\}", raw, re.DOTALL)
    parsed = json.loads(m.group(0) if m else raw)
    items = parsed.get("concepts") if isinstance(parsed, dict) else None
    if not isinstance(items, list) or len(items) < 2:
        return fallback
    used_tpl: set[str] = set()
    out = [_normalize_concept(it, idx, used_tpl, fallback) for idx, it in enumerate(items[:3]) if isinstance(it, dict)]
    return out if len(out) >= 2 else fallback


def ai_direct_concepts(clip: dict, transcript_excerpt: str = "", use_ai: bool = True) -> list[dict]:
    """AI Visual Director: buat 3 konsep thumbnail berbeda (archetype, hook 2-4 kata, warna, badge)."""
    fallback = _fallback_concepts(clip)
    if not use_ai:
        return fallback
    try:
        import ai_router
        import db
        st = dict(db.get_settings())
        # Batasi hanya 2 provider teratas agar AI Director selalu responsif (<10 detik)
        st["fallback_order"] = (st.get("fallback_order") or ["gemini", "openrouter"])[:2]
        prompt = (
            "Kamu adalah YouTube/TikTok High-CTR Thumbnail Visual Director. Buat TEPAT 3 konsep thumbnail BERBEDA TOTAL "
            "berbasis Information Gap. Pilih 3 template BERBEDA dari: depth_behind, stat_giant, split_editorial, "
            "breaking_news, callout_arrow, social_quote, reaction_zoom, magazine_spotlight, comic_card, dual_versus.\n"
            "Pilih text_style dari: beast_white, fire_grad, neon_lime, marker_box, clean_glass, kacaunk_gloss.\n"
            "Aturan: title WAJIB sangat singkat (2-4 kata), punchy, bungkus 1 kata paling penting dengan *bintang* "
            "(mis. 'HANCUR *TOTAL*?'), badge 1-2 kata, highlight_color hex kontras.\n"
            'Balas JSON valid saja: {"concepts":[{"template":"...","text_style":"beast_white","title":"...","badge":"...","highlight_color":"#FFE100"}]}\n\n'
            f"Judul klip: {clip.get('hook_title') or ''}\n"
            f"Alasan: {clip.get('reason') or ''}\n"
            f"Kutipan transkrip: {(transcript_excerpt or '')[:450]}"
        )
        raw, _meta = ai_router.chat(st, [{"role": "user", "content": prompt}], task="fast", json_mode=True, max_tokens=420, timeout=10)
        return _parse_director_concepts(raw, fallback)
    except Exception:  # noqa: BLE001
        return fallback


def _render_dual_from_clip(src: Path, start_s: float, end_s: float, peak_s: float | None,
                           W: int, H: int, face_center, hook_title: str, badge: str, theme: dict, accent: str) -> Image.Image:
    ts_a = start_s + max(0.3, (end_s - start_s) * 0.18)
    ts_b = peak_s if (peak_s is not None and start_s <= peak_s <= end_s) else (start_s + max(0.5, (end_s - start_s) * 0.78))
    if abs(ts_b - ts_a) < 0.8:
        ts_b = min(end_s - 0.1, start_s + max(0.8, (end_s - start_s) * 0.85))
    fa = _smart_crop(_read_frame_rgb(src, ts_a), W, H, face_center)
    fb = _smart_crop(_read_frame_rgb(src, ts_b), W, H, face_center)
    return layouts.render_dual_versus(fa, fb, hook_title, badge, theme, accent)


_SINGLE_RENDERERS = {
    "depth_behind": layouts.render_depth_behind,
    "stat_giant": layouts.render_stat_giant,
    "split_editorial": layouts.render_split_editorial,
    "breaking_news": layouts.render_breaking_news,
    "social_quote": layouts.render_social_quote,
    "magazine_spotlight": layouts.render_magazine_spotlight,
    "comic_card": layouts.render_comic_card,
}


def _apply_custom_face(base_rgb: Image.Image, face_image_b64: str | None) -> Image.Image:
    """Jika user mengunggah foto wajah/ekspresi sendiri, cutout via ONNX dan komposit ke atas latar video."""
    if not face_image_b64:
        return base_rgb
    try:
        raw_b64 = face_image_b64.split(",", 1)[-1]
        face_im = Image.open(io.BytesIO(base64.b64decode(raw_b64))).convert("RGB")
        W, H = base_rgb.size
        target_h = int(H * (0.86 if W > H else 0.62))
        target_w = max(120, round(face_im.width * (target_h / max(1, face_im.height))))
        face_resized = face_im.resize((target_w, target_h), Image.Resampling.LANCZOS)
        mask = cutout.extract_subject_mask(face_resized)
        fg = typo.studio_grade_subject(face_resized)
        layer = cutout.build_subject_layer(fg, mask, drop_shadow=True) if mask else fg.convert("RGBA")
        out = base_rgb.convert("RGBA")
        px = int(W * 0.56 - layer.width * 0.35) if W > H else (W - layer.width) // 2
        py = H - layer.height
        layouts._safe_composite(out, layer, px, py)
        return out.convert("RGB")
    except Exception:  # noqa: BLE001
        return base_rgb


def _resolve_hook_and_accent(clip: dict, template: str, theme: dict, title: str | None,
                             highlight_color: str | None, auto_col: str) -> tuple[str, str]:
    accent = highlight_color or (auto_col if template in ("", "auto") else theme["gloss"]["hero"]["stops"][1])
    hook = (title if title is not None else (clip.get("hook_title") or "")).strip() or "MOMEN *VIRAL*"
    if title is None and len(hook.split()) > 5:
        hook = _condense_hook(hook, 4)
    return hook, accent


def generate_thumbnail(
    src: Path,
    clip: dict,
    out_path: Path | None = None,
    *,
    template: str = "auto",
    ratio: str = "916",
    theme_id: str | None = None,
    text_style: str = "beast_white",
    title: str | None = None,
    badge: str = "",
    timestamp: float | None = None,
    highlight_color: str | None = None,
    auto_frame: bool = True,
    face_image_b64: str | None = None,
) -> bytes:
    """Bangun thumbnail viral high-res PNG (9:16 atau 16:9) dari video klip dengan 10 archetype berbeda."""
    auto_tpl, auto_col = _auto_archetype_for_clip(clip)
    tpl = auto_tpl if not template or template == "auto" else layouts.resolve_archetype(template)
    W, H = RATIOS.get(ratio, RATIOS["916"])
    start_s = float(clip.get("start_s") or 0.0)
    end_s = float(clip.get("end_s") or (start_s + 5.0))
    peak_s = float(clip["peak_s"]) if clip.get("peak_s") is not None else None

    ts, face_center = pick_best_frame(src, start_s, end_s, peak_s) if (auto_frame or timestamp is None) else (max(0.0, float(timestamp)), None)
    base_rgb = _apply_custom_face(_smart_crop(_read_frame_rgb(src, ts), W, H, face_center), face_image_b64)
    theme = {**subtitle_v2.load_theme(theme_id or "kacaunk"), "_text_style": text_style or "beast_white"}
    hook_title, accent = _resolve_hook_and_accent(clip, template, theme, title, highlight_color, auto_col)

    if tpl == "dual_versus":
        canvas = _render_dual_from_clip(src, start_s, end_s, peak_s, W, H, face_center, hook_title, badge, theme, accent)
    elif tpl == "reaction_zoom":
        canvas = layouts.render_reaction_zoom(base_rgb, hook_title, badge, theme, accent, face_center)
    elif tpl == "callout_arrow":
        canvas = layouts.render_callout_arrow(base_rgb, hook_title, badge, theme, accent, face_center)
    else:
        canvas = _SINGLE_RENDERERS.get(tpl, layouts.render_depth_behind)(base_rgb, hook_title, badge, theme, accent)

    buf = io.BytesIO()
    canvas.convert("RGB").save(buf, format="PNG", optimize=True)
    png_bytes = buf.getvalue()
    if out_path is not None:
        out_path.parent.mkdir(parents=True, exist_ok=True)
        out_path.write_bytes(png_bytes)
    return png_bytes


def extract_scene_strip(src: Path, start_s: float, end_s: float, count: int = 8) -> list[dict]:
    """Ekstrak 8 frame scene kandidat (JPEG kecil base64 + timestamp) untuk Thumbnail Scene Picker."""
    dur = max(0.5, end_s - start_s)
    n = max(3, min(12, int(count)))
    cap = cv2.VideoCapture(str(src))
    out: list[dict] = []
    try:
        for i in range(n):
            ts = round(start_s + dur * (i + 0.5) / n, 2)
            cap.set(cv2.CAP_PROP_POS_MSEC, max(0.0, ts) * 1000.0)
            ok, bgr = cap.read()
            if not ok or bgr is None:
                continue
            h, w = bgr.shape[:2]
            tw = 240
            th = max(80, round(tw * h / max(1, w)))
            small = cv2.resize(bgr, (tw, th), interpolation=cv2.INTER_AREA)
            ok_enc, buf = cv2.imencode(".jpg", small, [int(cv2.IMWRITE_JPEG_QUALITY), 78])
            if ok_enc:
                out.append({
                    "ts": ts,
                    "data_url": "data:image/jpeg;base64," + base64.b64encode(buf.tobytes()).decode("ascii"),
                })
    finally:
        cap.release()
    return out


def generate_variants(
    src: Path,
    clip: dict,
    *,
    ratio: str = "916",
    theme_id: str | None = None,
    transcript_excerpt: str = "",
    use_ai: bool = True,
    face_image_b64: str | None = None,
) -> list[dict]:
    """Generate 3 variasi thumbnail dengan archetype, gaya teks, warna, & hook berbeda sekaligus."""
    concepts = ai_direct_concepts(clip, transcript_excerpt=transcript_excerpt, use_ai=use_ai)
    start_s = float(clip.get("start_s") or 0.0)
    end_s = float(clip.get("end_s") or (start_s + 5.0))
    peak_s = float(clip["peak_s"]) if clip.get("peak_s") is not None else None
    best_ts, _ = pick_best_frame(src, start_s, end_s, peak_s)
    results = []
    for c in concepts:
        png = generate_thumbnail(
            src, clip, None,
            template=c["template"], ratio=ratio, theme_id=theme_id,
            text_style=c.get("text_style", "beast_white"),
            title=c["title"], badge=c["badge"], highlight_color=c["highlight_color"],
            timestamp=best_ts, auto_frame=False, face_image_b64=face_image_b64,
        )
        results.append({
            **c,
            "archetype_name": layouts.ARCHETYPES.get(c["template"], {}).get("name", c["template"]),
            "data_url": "data:image/png;base64," + base64.b64encode(png).decode("ascii"),
        })
    return results
