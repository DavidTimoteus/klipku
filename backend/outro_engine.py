"""Outro Video & Smooth Transition Engine (FFmpeg xfade + acrossfade) untuk Klipku Pro v5.

Mendukung:
- Upload video/gambar outro kustom (MP4 / MOV / WEBM / PNG / JPG / WEBP)
- Auto-Outro Card (teks CTA + logo channel) jika tidak memakai video kustom
- 6 transisi smooth FFmpeg xfade + acrossfade:
  fade, fadeblack, slideleft, smoothup, zoomin, wipeleft
"""
import os
from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw, ImageFont

from config import DATA, FFMPEG, FONTS

OUTRO_TRANSITIONS = {
    "fade": {"id": "fade", "name": "Cross Dissolve (Halus)"},
    "fadeblack": {"id": "fadeblack", "name": "Fade Through Black (Sinematik)"},
    "slideleft": {"id": "slideleft", "name": "Smooth Slide Left (Energik)"},
    "smoothup": {"id": "smoothup", "name": "Smooth Lift Up (Modern)"},
    "zoomin": {"id": "zoomin", "name": "Zoom Reveal (Punchy)"},
    "wipeleft": {"id": "wipeleft", "name": "Clean Wipe"},
}

VIDEO_EXTS = (".mp4", ".mov", ".webm")
IMAGE_EXTS = (".png", ".jpg", ".jpeg", ".webp")
ALL_EXTS = VIDEO_EXTS + IMAGE_EXTS


def outro_media_path() -> Path | None:
    for ext in ALL_EXTS:
        p = DATA / f"outro{ext}"
        if p.is_file():
            return p
    return None


def clear_outro_media():
    for ext in ALL_EXTS:
        (DATA / f"outro{ext}").unlink(missing_ok=True)


def save_outro_media(filename: str, raw_bytes: bytes) -> dict:
    ext = Path(filename or "outro.mp4").suffix.lower()
    if ext not in ALL_EXTS:
        raise ValueError(f"Format outro tidak didukung ({ext}). Gunakan MP4, MOV, WEBM, PNG, JPG, atau WEBP.")
    if not raw_bytes or len(raw_bytes) > 60 * 1024 * 1024:
        raise ValueError("File outro kosong atau melebihi batas 60 MB.")
    DATA.mkdir(parents=True, exist_ok=True)
    clear_outro_media()
    dst = DATA / f"outro{ext}"
    dst.write_bytes(raw_bytes)
    return outro_status()


def outro_status() -> dict:
    p = outro_media_path()
    kind = "video" if (p and p.suffix.lower() in VIDEO_EXTS) else ("image" if p else None)
    return {
        "has_media": p is not None,
        "media_kind": kind,
        "media_name": p.name if p else None,
        "media_size": p.stat().st_size if p else 0,
        "transitions": list(OUTRO_TRANSITIONS.values()),
    }


def _hex_rgb(h: str, default=(11, 15, 25)) -> tuple[int, int, int]:
    s = (h or "").strip().lstrip("#")
    if len(s) != 6:
        return default
    return int(s[0:2], 16), int(s[2:4], 16), int(s[4:6], 16)


def _load_font(fname: str, px: int) -> ImageFont.FreeTypeFont:
    for cand in (FONTS / fname, FONTS / "Anton-Regular.ttf", FONTS / "Poppins-ExtraBold.ttf"):
        if cand.is_file():
            return ImageFont.truetype(str(cand), max(16, px))
    return ImageFont.load_default()


def _outro_bg_canvas(W: int, H: int, bg: tuple, acc: tuple) -> Image.Image:
    yy, xx = np.mgrid[0:H, 0:W].astype(np.float32)
    dist = np.sqrt(((xx - W * 0.5) / max(1.0, W * 0.65)) ** 2 + ((yy - H * 0.45) / max(1.0, H * 0.65)) ** 2)
    glow = np.clip(1.0 - dist, 0.0, 1.0) ** 2.1 * 0.28
    arr = np.zeros((H, W, 3), dtype=np.uint8)
    for ci in range(3):
        arr[:, :, ci] = np.clip(bg[ci] * (1.0 - glow) + acc[ci] * glow, 0, 255).astype(np.uint8)
    return Image.fromarray(arr, mode="RGB").convert("RGBA")


def _paste_outro_logo(canvas: Image.Image, watermark_img: Path | None, y_cur: int):
    if not (watermark_img and watermark_img.is_file()):
        return
    W, H = canvas.size
    try:
        logo = Image.open(watermark_img).convert("RGBA")
        lh = round(min(W, H) * 0.16)
        lw = max(40, round(logo.width * (lh / max(1, logo.height))))
        canvas.alpha_composite(logo.resize((lw, lh), Image.Resampling.LANCZOS), ((W - lw) // 2, y_cur - lh - round(H * 0.04)))
    except Exception:  # noqa: BLE001
        pass


def render_auto_outro_card(W: int, H: int, cfg: dict, watermark_img: Path | None, out_png: Path) -> Path:
    """Bangun kartu outro modern (radial accent glow + logo + CTA teks) ke PNG."""
    acc = _hex_rgb(cfg.get("accent_color"), (255, 225, 0))
    canvas = _outro_bg_canvas(W, H, _hex_rgb(cfg.get("bg_color"), (11, 15, 25)), acc)
    y_cur = int(H * 0.34)
    _paste_outro_logo(canvas, watermark_img, y_cur)

    d = ImageDraw.Draw(canvas)
    title = (cfg.get("title") or "FOLLOW & SUBSCRIBE!").strip().upper()[:40]
    sub = (cfg.get("subtitle") or "").strip()[:48]
    f_big = _load_font("Anton-Regular.ttf", round(min(W, H) * 0.095))
    f_sub = _load_font("Poppins-ExtraBold.ttf", round(min(W, H) * 0.042))
    tb = d.textbbox((0, 0), title, font=f_big)
    tw, th = tb[2] - tb[0], tb[3] - tb[1]
    d.text(((W - tw) // 2 - tb[0], y_cur - tb[1]), title, font=f_big, fill=(*acc, 255), stroke_width=6, stroke_fill=(0, 0, 0, 255))
    y_bar, bw = y_cur + th + round(H * 0.025), round(W * 0.24)
    d.rounded_rectangle(((W - bw) // 2, y_bar, (W + bw) // 2, y_bar + 8), radius=4, fill=(*acc, 240))
    if sub:
        sb = d.textbbox((0, 0), sub, font=f_sub)
        d.text(((W - (sb[2] - sb[0])) // 2 - sb[0], y_bar + round(H * 0.035) - sb[1]), sub, font=f_sub, fill=(242, 246, 252, 245))
    canvas.convert("RGB").save(out_png, format="PNG")
    return out_png


def _probe_has_audio(path: Path) -> bool:
    import subprocess
    from config import FFPROBE, NO_WINDOW
    try:
        r = subprocess.run([str(FFPROBE), "-v", "error", "-select_streams", "a", "-show_entries", "stream=codec_type", "-of", "csv=p=0", str(path)],
                           capture_output=True, text=True, timeout=10, creationflags=NO_WINDOW)
        return "audio" in (r.stdout or "")
    except Exception:  # noqa: BLE001
        return False


def _prepare_outro_input(W: int, H: int, cfg: dict, watermark_img: Path | None, work: Path) -> tuple[list, bool, float]:
    """Kembalikan (ffmpeg_input_args, has_audio, outro_dur_s)."""
    dur = max(1.2, min(8.0, float(cfg.get("duration_s") or 2.5)))
    mode = cfg.get("mode") or "auto_card"
    media = outro_media_path() if mode == "media" else None
    if media is not None and media.suffix.lower() in VIDEO_EXTS:
        from proc import probe
        info = probe(media)
        vdur = max(1.0, min(15.0, float(info.get("duration") or dur)))
        return ["-i", str(media)], _probe_has_audio(media), vdur
    img_path = media if (media is not None and media.suffix.lower() in IMAGE_EXTS) else render_auto_outro_card(W, H, cfg, watermark_img, work / "auto_outro.png")
    return ["-loop", "1", "-t", f"{dur:.3f}", "-i", str(img_path)], False, dur


def append_outro_transition(
    main_mp4: Path,
    W: int,
    H: int,
    main_dur: float,
    cfg: dict,
    watermark_img: Path | None,
    work: Path,
    job,
    vcodec_args: list[str],
) -> bool:
    """Gabungkan outro ke akhir main_mp4 dengan transisi xfade + acrossfade (fail-safe)."""
    if main_dur < 1.2:
        return False
    tr = cfg.get("transition") if cfg.get("transition") in OUTRO_TRANSITIONS else "fade"
    in_args, has_aud, outro_dur = _prepare_outro_input(W, H, cfg, watermark_img, work)
    tdur = max(0.25, min(1.2, float(cfg.get("transition_s") or 0.6), main_dur * 0.4, outro_dur * 0.55))
    offset = max(0.1, main_dur - tdur)

    fit = f"scale={W}:{H}:force_original_aspect_ratio=decrease,pad={W}:{H}:(ow-iw)/2:(oh-ih)/2:color=black,setsar=1,fps=30,format=yuv420p"
    v_graph = f"[0:v]fps=30,format=yuv420p,settb=AVTB[v0];[1:v]{fit},settb=AVTB[v1];[v0][v1]xfade=transition={tr}:duration={tdur:.3f}:offset={offset:.3f}[vout]"
    if has_aud:
        a_graph = f";[0:a]aformat=sample_rates=48000:channel_layouts=stereo[a0];[1:a]aformat=sample_rates=48000:channel_layouts=stereo[a1];[a0][a1]acrossfade=d={tdur:.3f}:c1=tri:c2=tri[aout]"
    else:
        a_graph = f";anullsrc=r=48000:cl=stereo:d={outro_dur:.3f}[as];[0:a]aformat=sample_rates=48000:channel_layouts=stereo[a0];[a0][as]acrossfade=d={tdur:.3f}:c1=tri:c2=tri[aout]"

    tmp = main_mp4.with_name(main_mp4.stem + ".outro.mp4")
    cmd = [
        str(FFMPEG), "-hide_banner", "-loglevel", "error", "-y",
        "-i", str(main_mp4), *in_args,
        "-filter_complex", v_graph + a_graph,
        "-map", "[vout]", "-map", "[aout]",
        *vcodec_args, "-pix_fmt", "yuv420p",
        "-c:a", "aac", "-b:a", "160k", "-movflags", "+faststart", str(tmp),
    ]
    try:
        job.run(cmd, cwd=work)
        if tmp.is_file() and tmp.stat().st_size > 50_000:
            os.replace(tmp, main_mp4)
            return True
    except Exception:  # noqa: BLE001
        tmp.unlink(missing_ok=True)
    return False
