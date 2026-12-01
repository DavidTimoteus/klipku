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

VIDEO_EXTS = (".mp4", ".mov", ".m4v", ".webm")
IMAGE_EXTS = (".png", ".jpg", ".jpeg", ".webp")
ALL_EXTS = VIDEO_EXTS + IMAGE_EXTS
PREVIEW_PROXY = "outro_preview.mp4"


def outro_media_path() -> Path | None:
    for ext in ALL_EXTS:
        p = DATA / f"outro{ext}"
        if p.is_file():
            return p
    return None


def clear_outro_media():
    for ext in ALL_EXTS:
        (DATA / f"outro{ext}").unlink(missing_ok=True)
    (DATA / PREVIEW_PROXY).unlink(missing_ok=True)


def _validate_outro_image(path: Path) -> dict:
    try:
        with Image.open(path) as im:
            im.verify()
        with Image.open(path) as im2:
            w, h = im2.size
    except Exception as exc:
        raise ValueError(f"File gambar outro korup atau tidak valid: {exc}") from None
    if w < 32 or h < 32 or w > 8192 or h > 8192:
        raise ValueError(f"Dimensi gambar outro tidak valid ({w}x{h}).")
    return {"kind": "image", "width": w, "height": h, "duration": None}


def _validate_outro_video(path: Path) -> dict:
    import json
    import subprocess
    from config import FFPROBE, NO_WINDOW
    r = subprocess.run(
        [str(FFPROBE), "-v", "error", "-show_entries", "format=duration:stream=codec_type,width,height",
         "-of", "json", str(path)],
        capture_output=True, text=True, timeout=15, creationflags=NO_WINDOW,
    )
    if r.returncode != 0:
        raise ValueError("File video outro gagal dibaca ffprobe (korup atau bukan video valid).")
    info = json.loads(r.stdout or "{}")
    vstream = next((s for s in (info.get("streams") or []) if s.get("codec_type") == "video"), None)
    if not vstream:
        raise ValueError("File video outro tidak memiliki stream video.")
    dur = float((info.get("format") or {}).get("duration") or 0.0)
    if dur < 0.5 or dur > 30.0:
        raise ValueError(f"Durasi video outro harus antara 0.5 - 30 detik (terdeteksi {dur:.2f} dtk).")
    return {"kind": "video", "width": int(vstream.get("width") or 0), "height": int(vstream.get("height") or 0), "duration": round(dur, 3)}


def validate_outro_file(path: Path) -> dict:
    """Validasi media outro secara nyata (Pillow untuk gambar, ffprobe untuk video) sebelum diterima."""
    ext = path.suffix.lower()
    if ext in IMAGE_EXTS:
        return _validate_outro_image(path)
    if ext in VIDEO_EXTS:
        return _validate_outro_video(path)
    raise ValueError(f"Format outro tidak didukung ({ext}).")


def _build_preview_proxy_if_needed(dst: Path):
    """Buat proxy H.264 ringan untuk .mov/.m4v agar pasti tampil di <video> Chromium Electron."""
    import subprocess
    import hardware_profile as hp
    import resource_manager
    from config import NO_WINDOW
    proxy = DATA / PREVIEW_PROXY
    proxy.unlink(missing_ok=True)
    if dst.suffix.lower() not in (".mov", ".m4v"):
        return
    cmd = [
        str(FFMPEG), "-hide_banner", "-loglevel", "error", "-y", "-i", str(dst),
        "-vf", "scale='min(720,iw)':-2:flags=fast_bilinear,format=yuv420p",
        "-c:v", "libx264", "-preset", "ultrafast", "-crf", "24",
    ]
    if hp.is_cloud_cpu():
        cmd.extend(["-threads", str(hp.thread_limit())])
    cmd.extend(["-c:a", "aac", "-b:a", "128k", "-movflags", "+faststart", str(proxy)])
    try:
        if hp.is_cloud_cpu():
            with resource_manager.acquire("cpu_heavy", "outro_proxy", timeout_s=120.0):
                subprocess.run(cmd, capture_output=True, timeout=45, creationflags=NO_WINDOW)
        else:
            subprocess.run(cmd, capture_output=True, timeout=30, creationflags=NO_WINDOW)
    except Exception:  # noqa: BLE001
        proxy.unlink(missing_ok=True)


def save_outro_media(filename: str, raw_bytes: bytes) -> dict:
    ext = Path(filename or "outro.mp4").suffix.lower()
    if ext not in ALL_EXTS:
        raise ValueError(f"Format outro tidak didukung ({ext}). Gunakan MP4, MOV, M4V, WEBM, PNG, JPG, atau WEBP.")
    if not raw_bytes or len(raw_bytes) > 60 * 1024 * 1024:
        raise ValueError("File outro kosong atau melebihi batas 60 MB.")
    DATA.mkdir(parents=True, exist_ok=True)
    tmp = DATA / f"outro_upload.part{ext}"
    try:
        tmp.write_bytes(raw_bytes)
        meta = validate_outro_file(tmp)
        clear_outro_media()
        dst = DATA / f"outro{ext}"
        tmp.replace(dst)
        _build_preview_proxy_if_needed(dst)
    except Exception:
        tmp.unlink(missing_ok=True)
        raise
    return {**outro_status(), "probe": meta}


def outro_preview_file() -> tuple[Path | None, str]:
    """Kembalikan (path_file_preview, mime_type) untuk preview live di UI (bangun proxy .mov/.m4v on-demand)."""
    p = outro_media_path()
    if p is None:
        return None, ""
    ext = p.suffix.lower()
    if ext in VIDEO_EXTS:
        proxy = DATA / PREVIEW_PROXY
        if ext in (".mov", ".m4v") and not (proxy.is_file() and proxy.stat().st_size > 1024):
            _build_preview_proxy_if_needed(p)
        if proxy.is_file() and proxy.stat().st_size > 1024:
            return proxy, "video/mp4"
        mime = "video/webm" if ext == ".webm" else "video/mp4"
        return p, mime
    mime = {".png": "image/png", ".webp": "image/webp"}.get(ext, "image/jpeg")
    return p, mime


def render_auto_outro_preview_bytes(cfg: dict, watermark_img: Path | None) -> bytes:
    """Render kartu Auto-Outro 540x960 langsung ke bytes PNG untuk preview cepat di UI."""
    import io
    from tempfile import TemporaryDirectory
    with TemporaryDirectory(prefix="klipku-outro-prev-") as td:
        out_png = render_auto_outro_card(540, 960, cfg, watermark_img, Path(td) / "card.png")
        buf = io.BytesIO(out_png.read_bytes())
        return buf.getvalue()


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


def _build_audio_graph(main_has_aud: bool, outro_has_aud: bool, main_dur: float, outro_dur: float, tdur: float) -> str:
    if main_has_aud and outro_has_aud:
        return (
            f";[0:a]aformat=sample_rates=48000:channel_layouts=stereo[a0];"
            f"[1:a]aformat=sample_rates=48000:channel_layouts=stereo[a1];"
            f"[a0][a1]acrossfade=d={tdur:.3f}:c1=tri:c2=tri[aout]"
        )
    if main_has_aud and not outro_has_aud:
        return (
            f";anullsrc=r=48000:cl=stereo:d={outro_dur:.3f}[as];"
            f"[0:a]aformat=sample_rates=48000:channel_layouts=stereo[a0];"
            f"[a0][as]acrossfade=d={tdur:.3f}:c1=tri:c2=tri[aout]"
        )
    if not main_has_aud and outro_has_aud:
        return (
            f";anullsrc=r=48000:cl=stereo:d={main_dur:.3f}[am];"
            f"[1:a]aformat=sample_rates=48000:channel_layouts=stereo[a1];"
            f"[am][a1]acrossfade=d={tdur:.3f}:c1=tri:c2=tri[aout]"
        )
    return f";anullsrc=r=48000:cl=stereo:d={max(0.5, main_dur + outro_dur - tdur):.3f}[aout]"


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
    """Gabungkan outro ke akhir main_mp4 dengan transisi xfade + acrossfade (validasi ketat & error eksplisit)."""
    if main_dur < 1.2:
        raise ValueError(f"Durasi klip terlalu pendek ({main_dur:.2f} dtk) untuk transisi outro (minimal 1.2 dtk).")
    tr = cfg.get("transition") if cfg.get("transition") in OUTRO_TRANSITIONS else "fade"
    in_args, has_aud, outro_dur = _prepare_outro_input(W, H, cfg, watermark_img, work)
    tdur = max(0.25, min(1.2, float(cfg.get("transition_s") or 0.6), main_dur * 0.4, outro_dur * 0.55))
    offset = max(0.1, main_dur - tdur)

    fit = f"scale={W}:{H}:force_original_aspect_ratio=decrease,pad={W}:{H}:(ow-iw)/2:(oh-ih)/2:color=black,setsar=1,fps=30,format=yuv420p"
    v_graph = f"[0:v]fps=30,format=yuv420p,settb=AVTB[v0];[1:v]{fit},settb=AVTB[v1];[v0][v1]xfade=transition={tr}:duration={tdur:.3f}:offset={offset:.3f}[vout]"
    a_graph = _build_audio_graph(_probe_has_audio(main_mp4), has_aud, main_dur, outro_dur, tdur)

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
        if not tmp.is_file() or tmp.stat().st_size <= 20_000:
            raise RuntimeError("Output video outro kosong atau korup setelah encode.")
        os.replace(tmp, main_mp4)
        return True
    except Exception as exc:
        tmp.unlink(missing_ok=True)
        raise RuntimeError(f"Gagal menggabungkan outro ({tr}): {exc}") from exc
