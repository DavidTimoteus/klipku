"""Klipku backend - API lokal untuk UI Electron.

Hanya listen di 127.0.0.1. Setiap request wajib bawa token (header X-Klipku-Token,
atau query ?t= untuk <video>/<img> yang tidak bisa kirim header).
"""
import argparse
import asyncio
import json
import math
import platform
import secrets
import sys
import threading
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import Annotated, Literal

# Pastikan folder backend yang dijalankan (termasuk folder hot-patch) selalu jadi prioritas pertama di sys.path
# mengalahkan entri ..\backend di python311._pth Windows embeddable.
_BACKEND_DIR = str(Path(__file__).resolve().parent)
if sys.path[:1] != [_BACKEND_DIR]:
    sys.path.insert(0, _BACKEND_DIR)

import hardware_profile  # noqa: E402

hardware_profile.apply_thread_env()
hardware_profile.apply_cv2_threads()

from fastapi import FastAPI, HTTPException, Request  # noqa: E402
from fastapi.middleware.cors import CORSMiddleware  # noqa: E402
from fastapi.responses import FileResponse, JSONResponse, Response, StreamingResponse  # noqa: E402
from pydantic import BaseModel, Field  # noqa: E402

import config  # noqa: E402
import ytdlp_update  # noqa: E402

ytdlp_update.activate()  # harus sebelum yt_dlp di-import di mana pun

import ai_router  # noqa: E402
import db  # noqa: E402
import keys  # noqa: E402
import pipeline  # noqa: E402
import styles  # noqa: E402
from variants import Format, Resolution, router as export_router  # noqa: E402
from config import COOKIES_FILE, DENO, FFMPEG, GITHUB_REPO, PROVIDERS, SHELL_VERSION, TOKEN, YUNET  # noqa: E402
from server_util import first_line, run  # noqa: E402

VERSION = config.APP_VERSION
app = FastAPI(title="Klipku backend", version=VERSION)
app.include_router(export_router)
app.add_middleware(
    CORSMiddleware,
    allow_origins=["null", "file://"],
    allow_methods=["GET", "POST", "PATCH", "PUT", "DELETE"],
    allow_headers=["X-Klipku-Token", "Content-Type"],
    expose_headers=["X-Klipku-Provisional"],
)


def _token_ok(got: str | None) -> bool:
    if not TOKEN:
        return True
    if not got:
        return False
    return secrets.compare_digest(got.encode("utf-8"), TOKEN.encode("utf-8"))


@app.middleware("http")
async def check_token(request: Request, call_next):
    path = request.url.path
    is_public_font = request.method == "GET" and path.startswith("/fonts/")
    if request.method != "OPTIONS" and TOKEN and not is_public_font:
        got = (
            request.headers.get("X-Klipku-Token")
            or request.query_params.get("t")
            or (request.cookies.get("klipku_session") if config.WEB else None)
        )
        if not _token_ok(got):
            return JSONResponse({"detail": "token salah"}, status_code=401)
    try:
        return await call_next(request)
    except Exception as exc:  # noqa: BLE001
        import traceback
        traceback.print_exc()
        return JSONResponse({"detail": f"Kesalahan server ({exc.__class__.__name__}): {exc}"}, status_code=500)


@app.on_event("startup")
def startup():
    db.init()
    styles.seed()
    pipeline.start_worker()


# ---------- sistem ----------

@app.get("/health")
def health():
    ok_ff, ff = run([FFMPEG, "-hide_banner", "-version"])
    ok_dn, dn = run([DENO, "--version"])
    try:
        import yt_dlp.version as ytv
        ytdlp = ytv.__version__
    except Exception as e:  # noqa: BLE001
        ytdlp = f"error: {e}"
    try:
        import cv2
        opencv = cv2.__version__
    except Exception as e:  # noqa: BLE001
        opencv = f"error: {e}"
    return {
        "app": VERSION,
        "channel": config.VERSION_META.get("channel", "engineering-preview"),
        "fork_repo": config.FORK_REPO,
        "upstream_repo": config.UPSTREAM_REPO,
        "license_status": config.LICENSE_STATUS,
        "python": sys.version.split()[0],
        "platform": platform.platform(),
        "engine_dir": str(config.ENGINE),
        "output_dir": str(pipeline.output_root()),
        "ffmpeg": first_line(ff) if ok_ff else f"error: {first_line(ff)}",
        "deno": first_line(dn) if ok_dn else f"error: {first_line(dn)}",
        "yt_dlp": ytdlp,
        "opencv": opencv,
        "yunet_model": YUNET.exists(),
        "profile": hardware_profile.current()["name"],
    }


@app.get("/system/profile")
def system_profile():
    """Profil perangkat keras aktif, kuota CPU/RAM, default, dan fitur yang dinonaktifkan."""
    import resource_manager
    prof = dict(hardware_profile.current())
    prof["ram_available_mb"] = hardware_profile.available_ram_mb()
    prof["resources"] = resource_manager.snapshot()
    return prof


@app.post("/selftest")
def selftest_route():
    import selftest
    return selftest.selftest()


# ---------- settings ----------

GamingSplit = Annotated[float, Field(ge=0.25, le=0.60, allow_inf_nan=False)]


class WatermarkSlotIn(BaseModel):
    id: int = Field(default=1, ge=1, le=3)
    enabled: bool = True
    x: float = 0.94
    y: float = 0.04
    opacity: float = 0.85
    size: float = 0.18


class WatermarkIn(BaseModel):
    mode: str = "off"
    text: str = ""
    position: str = "tr"
    x: float = 0.94
    y: float = 0.04
    opacity: float = 0.85
    size: float = 0.18
    slots: list[WatermarkSlotIn] | None = None


class OutroIn(BaseModel):
    enabled: bool = False
    mode: str = "auto_card"
    transition: str = "fade"
    duration_s: float = 2.5
    transition_s: float = 0.6
    title: str = "FOLLOW & SUBSCRIBE!"
    subtitle: str = ""
    bg_color: str = "#0B0F19"
    accent_color: str = "#FFE100"


class SettingsIn(BaseModel):
    transcribe_mode: str | None = None
    whisper_model: str | None = None
    watermark: WatermarkIn | None = None
    outro: OutroIn | None = None
    cookies_mode: str | None = None
    cookies_browser: str | None = None
    caption_style_id: str | None = None
    provider: str | None = None
    model: str | None = None
    output_dir: str | None = None
    clip_count: int | None = None
    clip_duration: str | None = None
    resolution: Resolution | None = None
    welcome_seen: bool | None = None
    auto_model: bool | None = None
    fallback_enabled: bool | None = None
    fallback_order: list[str] | None = None
    provider_bases: dict[str, str] | None = None
    subtitle_engine: str | None = None
    subtitle_theme: str | None = None
    subtitle_motion: str | None = None
    vfx_peak_flash: bool | None = None
    vfx_sfx_hits: bool | None = None
    gpu_encode: bool | None = None
    audio_loudnorm: bool | None = None
    censor_beep: bool | None = None
    proxy_url: str | None = None
    whisper_gpu: bool | None = None
    yt_vtt_fast: bool | None = None
    local_only: bool | None = None
    speaker_sub_mode: Literal["off", "dual_style", "streamer_only", "game_only"] | None = None


@app.get("/themes")
def list_subtitle_themes():
    import motion_v3
    import subtitle_v2
    import thumbnail
    out = []
    for th in subtitle_v2.list_themes():
        out.append({**th, "warnings": subtitle_v2.validate_theme(th)})
    return {
        "themes": out,
        "motion_presets": list(motion_v3.MOTION_PRESETS.values()),
        "thumbnail_archetypes": thumbnail.list_archetypes(),
        "thumbnail_text_styles": thumbnail.list_text_styles(),
    }


@app.get("/settings")
def get_settings():
    import fetch
    import fetch_fallback
    import model_manager
    import outro_engine
    import resource_manager
    import whisper_local
    st = db.get_settings()
    st["output_dir_effective"] = str(pipeline.output_root())
    st["watermark_image"] = pipeline.WATERMARK_IMG.exists()
    wm_cur = dict(st.get("watermark") or {})
    wm_cur["slots"] = pipeline.normalize_watermark_slots(wm_cur)
    st["watermark"] = wm_cur
    st["watermark_slots"] = wm_cur["slots"]
    st["outro_media"] = outro_engine.outro_status()
    st["downloader"] = fetch_fallback.backup_status()
    st["cookies_file"] = fetch.cookies_file_info(COOKIES_FILE)
    st["whisper"] = whisper_local.status()
    st["whisper_cuda_ready"] = whisper_local.cuda_available()
    st["models"] = model_manager.catalog_status()
    st["resources"] = resource_manager.snapshot()
    st["last_ai_route"] = ai_router.last_route()
    return {
        "settings": st,
        "keys": keys.status(PROVIDERS),
        "key_pools": keys.pool_info(PROVIDERS),
        "providers": ai_router.effective_providers(st),
    }


def _clean_watermark_setting(wm_body: WatermarkIn) -> dict:
    w = wm_body.model_dump()
    if w["mode"] not in ("off", "text", "image") or w["position"] not in ("tl", "tr", "bl", "br", "custom"):
        raise HTTPException(400, "pengaturan watermark tidak valid")
    w["x"] = round(max(0.0, min(1.0, float(w.get("x", 0.94)))), 4)
    w["y"] = round(max(0.0, min(1.0, float(w.get("y", 0.04)))), 4)
    w["opacity"] = max(0.05, min(1.0, float(w["opacity"])))
    w["size"] = max(0.05, min(1.50, float(w["size"])))
    w["text"] = (w["text"] or "")[:60]
    if w.get("slots") is not None:
        clean_slots = [
            {
                "id": max(1, min(3, int(sl.get("id", 1)))),
                "enabled": bool(sl.get("enabled", True)),
                "x": round(max(0.0, min(1.0, float(sl.get("x", 0.94)))), 4),
                "y": round(max(0.0, min(1.0, float(sl.get("y", 0.04)))), 4),
                "opacity": round(max(0.05, min(1.0, float(sl.get("opacity", 0.85)))), 3),
                "size": round(max(0.05, min(1.50, float(sl.get("size", 0.18)))), 4),
            }
            for sl in w["slots"][:3]
        ]
        w["slots"] = clean_slots
        s1 = next((x for x in clean_slots if x["id"] == 1), None)
        if s1:
            w.update(x=s1["x"], y=s1["y"], opacity=s1["opacity"], size=s1["size"])
    else:
        prev_slots = pipeline.normalize_watermark_slots(dict(db.get_settings().get("watermark") or {}))
        prev_slots[0].update(x=w["x"], y=w["y"], opacity=w["opacity"], size=w["size"])
        w["slots"] = [{k: s[k] for k in ("id", "enabled", "x", "y", "opacity", "size")} for s in prev_slots]
    return w


def _merge_provider_bases(raw_bases: dict) -> dict:
    cur_bases = dict(db.get_settings().get("provider_bases") or {})
    for pid, url in raw_bases.items():
        if pid not in PROVIDERS:
            continue
        val = (url or "").strip().rstrip("/")
        if val:
            cur_bases[pid] = val
        else:
            cur_bases.pop(pid, None)
    return cur_bases


def _validate_provider_fields(data: dict) -> None:
    if "provider" in data and data["provider"] not in PROVIDERS:
        raise HTTPException(400, "provider tidak dikenal")
    if "proxy_url" in data and data["proxy_url"] is not None:
        data["proxy_url"] = data["proxy_url"].strip()
    if "fallback_order" in data and data["fallback_order"] is not None:
        clean_order = [p for p in data["fallback_order"] if p in PROVIDERS]
        if not clean_order:
            raise HTTPException(400, "urutan fallback kosong atau tidak valid")
        data["fallback_order"] = clean_order
    if "provider_bases" in data and data["provider_bases"] is not None:
        data["provider_bases"] = _merge_provider_bases(data["provider_bases"])


def _validate_settings_fields(data: dict) -> None:
    import fetch
    if "resolution" in data and data["resolution"] is None:
        raise HTTPException(400, "Pilih resolusi video")
    if "subtitle_engine" in data and data["subtitle_engine"] not in ("gloss_v2", "ass_v2", "classic"):
        raise HTTPException(400, "engine subtitle tidak dikenal")
    _validate_provider_fields(data)
    if "transcribe_mode" in data and data["transcribe_mode"] not in ("online", "offline"):
        raise HTTPException(400, "mode transkrip tidak dikenal")
    if "cookies_mode" in data and data["cookies_mode"] not in fetch.COOKIES_MODES:
        raise HTTPException(400, "mode cookies tidak dikenal")
    if "cookies_browser" in data and data["cookies_browser"] not in fetch.COOKIES_BROWSERS:
        raise HTTPException(400, "browser cookies tidak dikenal")
    if "whisper_model" in data:
        import whisper_local
        if data["whisper_model"] not in whisper_local.MODELS:
            raise HTTPException(400, "model tidak dikenal")


@app.put("/settings")
def put_settings(body: SettingsIn):
    data = body.model_dump(exclude_unset=True)
    _validate_settings_fields(data)
    if body.watermark is not None:
        data["watermark"] = _clean_watermark_setting(body.watermark)
    if body.outro is not None:
        data["outro"] = o = body.outro.model_dump()
        o["duration_s"] = max(1.2, min(8.0, float(o.get("duration_s", 2.5))))
        o["transition_s"] = max(0.25, min(1.2, float(o.get("transition_s", 0.6))))
        o["title"] = (o.get("title") or "")[:40]
        o["subtitle"] = (o.get("subtitle") or "")[:48]
    if data.get("output_dir"):
        p = Path(data["output_dir"])
        try:
            p.mkdir(parents=True, exist_ok=True)
            (p / ".klipku-write-test").write_text("ok")
            (p / ".klipku-write-test").unlink()
        except OSError as e:
            raise HTTPException(400, f"Folder output tidak bisa ditulis: {e}") from None
    for k, v in data.items():
        db.set_setting(k, v)
    return get_settings()


class KeyIn(BaseModel):
    key: str


@app.put("/settings/keys/{provider}")
def put_key(provider: str, body: KeyIn):
    if provider not in PROVIDERS:
        raise HTTPException(404, "provider tidak dikenal")
    keys.set_(provider, body.key)
    return {"ok": True, "keys": keys.status(PROVIDERS), "key_pools": keys.pool_info(PROVIDERS)}


@app.post("/settings/keys/{provider}/add")
def add_keys(provider: str, body: KeyIn):
    if provider not in PROVIDERS:
        raise HTTPException(404, "provider tidak dikenal")
    keys.add(provider, body.key)
    return {"ok": True, "keys": keys.status(PROVIDERS), "key_pools": keys.pool_info(PROVIDERS)}


@app.delete("/settings/keys/{provider}/{index}")
def delete_key_at(provider: str, index: int):
    if provider not in PROVIDERS:
        raise HTTPException(404, "provider tidak dikenal")
    keys.remove_at(provider, index)
    return {"ok": True, "keys": keys.status(PROVIDERS), "key_pools": keys.pool_info(PROVIDERS)}


class CookiesIn(BaseModel):
    content: str


@app.put("/settings/cookies")
def put_cookies(body: CookiesIn):
    """Simpan file Netscape cookies.txt ke folder data lokal (tidak pernah diekspos ulang)."""
    import os
    import fetch

    raw = body.content or ""
    if len(raw.encode("utf-8", errors="ignore")) > 5 * 1024 * 1024:
        raise HTTPException(400, "File cookies.txt terlalu besar (maks 5 MB).")
    ok, total, yt, msg = fetch.validate_cookies_text(raw)
    if not ok:
        raise HTTPException(400, msg)
    COOKIES_FILE.parent.mkdir(parents=True, exist_ok=True)
    COOKIES_FILE.write_text(raw, encoding="utf-8")
    if os.name != "nt":
        try:
            os.chmod(COOKIES_FILE, 0o600)
        except OSError:
            pass
    db.set_setting("cookies_mode", "file")
    return {"ok": True, "message": msg, "yt_entries": yt, "entries": total, "cookies_file": fetch.cookies_file_info(COOKIES_FILE)}


@app.delete("/settings/cookies")
def delete_cookies():
    import fetch
    COOKIES_FILE.unlink(missing_ok=True)
    if db.get_settings().get("cookies_mode") == "file":
        db.set_setting("cookies_mode", "off")
    return {"ok": True, "cookies_file": fetch.cookies_file_info(COOKIES_FILE)}


@app.post("/settings/test-cookies")
def test_cookies():
    import fetch
    st = db.get_settings()
    return fetch.test_cookies_config(st.get("cookies_mode") or "off", st.get("cookies_browser") or "firefox", COOKIES_FILE)


class WatermarkUploadIn(BaseModel):
    data_url: str
    slot: int = Field(default=1, ge=1, le=3)


@app.post("/settings/watermark-upload")
def upload_watermark_image(body: WatermarkUploadIn):
    """Upload logo watermark manual ke slot 1..3 via base64/data URL (PNG/JPG/WEBP)."""
    import base64
    import io
    from PIL import Image

    raw_b64 = (body.data_url or "").split(",", 1)[-1].strip()
    if not raw_b64 or len(raw_b64) > 16 * 1024 * 1024:
        raise HTTPException(400, "File logo kosong atau terlalu besar (maks 12 MB).")
    dst = pipeline.watermark_slot_path(body.slot)
    try:
        im = Image.open(io.BytesIO(base64.b64decode(raw_b64))).convert("RGBA")
        if im.width > 1920 or im.height > 1920:
            im.thumbnail((1920, 1920), Image.Resampling.LANCZOS)
        dst.parent.mkdir(parents=True, exist_ok=True)
        im.save(dst, format="PNG")
    except Exception as exc:  # noqa: BLE001
        raise HTTPException(400, f"Gagal membaca gambar logo: {exc}") from exc
    st = db.get_settings()
    wm = dict(st.get("watermark") or {})
    wm["mode"] = "image"
    slots = pipeline.normalize_watermark_slots(wm)
    for sl in slots:
        if sl["id"] == body.slot:
            sl["enabled"] = True
    wm["slots"] = [{k: s[k] for k in ("id", "enabled", "x", "y", "opacity", "size")} for s in slots]
    db.set_setting("watermark", wm)
    return {"ok": True, "slot": body.slot, "watermark_image": pipeline.WATERMARK_IMG.exists(),
            "watermark": {**wm, "slots": pipeline.normalize_watermark_slots(wm)}}


@app.get("/settings/watermark-image")
def get_watermark_image(slot: int = 1):
    p = pipeline.watermark_slot_path(slot)
    if not p.is_file():
        raise HTTPException(404, f"Logo watermark slot #{slot} belum diunggah")
    return FileResponse(p, media_type="image/png", headers={"Cache-Control": "no-store"})


@app.delete("/settings/watermark-image")
def delete_watermark_image(slot: int = 1):
    p = pipeline.watermark_slot_path(slot)
    p.unlink(missing_ok=True)
    st = db.get_settings()
    wm = dict(st.get("watermark") or {})
    slots = pipeline.normalize_watermark_slots(wm)
    wm["slots"] = [{k: s[k] for k in ("id", "enabled", "x", "y", "opacity", "size")} for s in slots]
    if not any(s["has_image"] for s in slots) and wm.get("mode") == "image":
        wm["mode"] = "off"
    db.set_setting("watermark", wm)
    return {"ok": True, "slot": slot, "watermark": {**wm, "slots": pipeline.normalize_watermark_slots(wm)}}


class PathIn(BaseModel):
    path: str


@app.put("/settings/watermark-image")
def put_watermark_image(body: PathIn):
    """Salin gambar logo ke folder data sebagai PNG (ffmpeg mengonversi JPG/WEBP/PNG)."""
    src = Path(body.path)
    if not src.is_file():
        raise HTTPException(400, "File gambar tidak ditemukan")
    with TemporaryDirectory(dir=pipeline.WATERMARK_IMG.parent) as directory:
        logo = Path(directory) / "watermark.png"
        ok, out = run([FFMPEG, "-hide_banner", "-loglevel", "error", "-y", "-i", src, "-frames:v", "1",
                       "-vf", "scale='min(1920,iw)':-2", logo])
        if not ok:
            raise HTTPException(400, f"Gambar tidak bisa dibaca: {out[-200:]}")
        logo.replace(pipeline.WATERMARK_IMG)
    return {"ok": True}


@app.post("/models/whisper/{name}/download")
def whisper_download(name: str):
    import whisper_local
    reason = whisper_local.model_disabled_reason(name)
    if reason:
        raise HTTPException(400, reason)
    try:
        whisper_local.start_download(name)
    except ValueError as e:
        raise HTTPException(404, str(e)) from None
    return whisper_local.status()


@app.delete("/models/whisper/{name}")
def whisper_delete(name: str):
    import whisper_local
    whisper_local.delete(name)
    return whisper_local.status()


@app.get("/models/whisper")
def whisper_status():
    import whisper_local
    return whisper_local.status()


@app.get("/engine/ytdlp")
def ytdlp_status():
    try:
        latest, _ = ytdlp_update.check_latest()
    except Exception:  # noqa: BLE001
        latest = None
    return {"active": ytdlp_update.active_version(), "latest": latest}


@app.post("/engine/update-ytdlp")
def ytdlp_do_update():
    try:
        return ytdlp_update.update()
    except Exception as e:  # noqa: BLE001
        raise HTTPException(400, f"Update yt-dlp gagal: {e}") from None


@app.get("/engine/app-update")
def check_app_update():
    """Cek versi terbaru Klipku & aset installer dari GitHub Releases."""
    import app_update
    import httpx
    try:
        info = app_update.check(VERSION)
        info["download"] = app_update.status()
        return info
    except RuntimeError as e:
        raise HTTPException(503, str(e)) from None
    except httpx.HTTPError as e:
        raise HTTPException(502, f"Tidak bisa terhubung ke GitHub: {e}") from None


@app.post("/engine/app-update/download")
def start_app_update_download():
    import app_update
    import httpx
    try:
        return app_update.start_download(VERSION)
    except RuntimeError as e:
        raise HTTPException(400, str(e)) from None
    except httpx.HTTPError as e:
        raise HTTPException(502, f"Tidak bisa terhubung ke GitHub: {e}") from None


@app.get("/engine/app-update/status")
def app_update_status():
    import app_update
    return app_update.status()


@app.post("/engine/app-update/cancel")
def cancel_app_update():
    import app_update
    app_update.cancel()
    return app_update.status()


def _filter_provider_models(provider: str, data: list) -> list[str]:
    import re
    defaults = list(PROVIDERS[provider]["models"])
    raw_ids = []
    for item in data or []:
        if not isinstance(item, dict):
            continue
        mid = str(item.get("id") or "").strip()
        if not mid:
            continue
        if provider == "gemini" and mid.startswith("models/"):
            mid = mid[7:]
        raw_ids.append(mid)

    seen = set()
    uniq = []
    for m in raw_ids:
        if m not in seen:
            seen.add(m)
            uniq.append(m)

    if provider == "gemini":
        skip = ("embedding", "imagen", "veo", "aqa", "tts", "whisper", "audio", "lyria",
                "robotics", "computer-use", "live", "tuning", "image-generation", "deep-research")
        filtered = [
            m for m in uniq
            if m.lower().startswith(("gemini-", "gemma-")) and not any(s in m.lower() for s in skip)
        ]

        def _gem_key(m: str):
            ml = m.lower()
            is_gem = 0 if ml.startswith("gemini-") else 1
            nums = [int(x) for x in re.findall(r"\d+", ml)[:2]]
            ver = tuple(-n for n in (nums + [0, 0])[:2])
            is_preview = 1 if any(t in ml for t in ("preview", "exp", "001", "002")) else 0
            tier = 0 if "flash" in ml and "lite" not in ml else 1 if "flash-lite" in ml else 2 if "pro" in ml else 3
            return (is_gem, ver, is_preview, tier, ml)

        filtered.sort(key=_gem_key)
        return filtered or defaults

    if provider == "groq":
        skip = ("whisper", "playai-tts", "orpheus", "prompt-guard", "llama-guard", "safeguard")
        filtered = [m for m in uniq if not any(s in m.lower() for s in skip)]
        prioritized = [m for m in defaults if m in filtered]
        rest = sorted(m for m in filtered if m not in prioritized)
        return (prioritized + rest) or defaults

    if provider == "openrouter":
        free_models = sorted(m for m in uniq if m.endswith(":free"))
        others = [m for m in uniq if not m.endswith(":free")]
        out = []
        for m in defaults + free_models[:40] + others[:40]:
            if m not in out:
                out.append(m)
        return out or defaults

    return uniq or defaults


@app.get("/settings/models/{provider}")
def list_provider_models(provider: str):
    """Ambil daftar model chat yang tersedia langsung dari API key / gateway lokal."""
    import httpx
    if provider not in PROVIDERS:
        raise HTTPException(404, "provider tidak dikenal")
    defaults = list(PROVIDERS[provider]["models"])
    base = ai_router.get_base_url(provider)
    k = keys.get(provider)
    if not k and not PROVIDERS[provider].get("key_optional"):
        return {"ok": False, "models": defaults, "source": "default", "message": "Key belum diisi"}
    headers = {"Authorization": f"Bearer {k}"} if k else {}
    timeout = httpx.Timeout(8.0, connect=3.0) if ai_router.is_local_url(base) else httpx.Timeout(20.0, connect=10.0)
    try:
        r = httpx.get(base + "/models", headers=headers, timeout=timeout)
    except httpx.HTTPError as e:
        return {"ok": False, "models": defaults, "source": "default", "message": f"Tidak bisa terhubung: {e}"}
    if r.status_code != 200:
        return {"ok": False, "models": defaults, "source": "default", "message": f"Ditolak (HTTP {r.status_code})"}
    try:
        payload = r.json()
        items = payload.get("data") if isinstance(payload, dict) else (payload if isinstance(payload, list) else [])
    except Exception:  # noqa: BLE001
        items = []
    models = _filter_provider_models(provider, items)
    return {"ok": True, "models": models, "source": "api", "count": len(models)}


@app.post("/settings/test-key/{provider}")
def test_key(provider: str):
    if provider not in PROVIDERS:
        raise HTTPException(404, "provider tidak dikenal")
    return ai_router.test_provider(provider)


# ---------- sesi & klip ----------

class SessionIn(BaseModel):
    url: str | None = None
    file_path: str | None = None
    provider: str | None = None
    model: str | None = None
    clip_count: int | None = None
    clip_duration: str | None = None
    format: Format | None = None
    resolution: Resolution | None = None
    subtitle_on: bool = True
    subtitle_lang: str | None = None
    gaming_split: GamingSplit | None = None
    language: str | None = None
    caption_style_id: str | None = None
    subtitle_engine: str | None = None
    subtitle_theme: str | None = None
    subtitle_motion: str | None = None
    title_overlay: bool = False
    hook_clip_on: bool = False
    prompt: str | None = None
    compile_mode: bool = False
    clip_style: Literal["single", "jump_cut", "compile"] = "single"
    scene_transition: Literal["cut", "fade", "fadeblack", "fadewhite", "slideleft", "smoothup", "zoomin", "wipeleft"] = "cut"
    scene_transition_s: float = Field(default=0.35, ge=0.15, le=0.80)
    manual_clips: list[dict] | None = None
    gaming_crop: dict | None = None
    speaker_sub_mode: Literal["off", "dual_style", "streamer_only", "game_only"] | None = None


class ManualClipIn(BaseModel):
    start_s: float | str
    end_s: float | str
    title: str = ""
    format: Format | None = None
    render_now: bool = True


@app.post("/sessions/{sid}/clips/manual")
def create_manual_clip(sid: str, body: ManualClipIn):
    try:
        s0 = pipeline.parse_timestamp_s(body.start_s)
        e0 = pipeline.parse_timestamp_s(body.end_s)
        clip = pipeline.add_manual_clip(sid, s0, e0, title=body.title, fmt=body.format, render_now=body.render_now)
        return {"ok": True, "clip": clip}
    except pipeline.SessionBusy as exc:
        raise HTTPException(409, str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(400, str(exc)) from None


FORMATS = {"face916", "blurbg916", "square", "landscape", "gaming916"}
CLIP_DURATIONS = {"30", "60", "90", "30-60", "60-90"}
SUBTITLE_LANGS = {"", "id", "en", "ms", "ja", "ko"}


@app.post("/sessions")
def create_session(body: SessionIn):
    if bool(body.url) == bool(body.file_path):
        raise HTTPException(400, "Isi salah satu: link video atau file lokal")
    if body.url and not body.url.strip().lower().startswith(("http://", "https://")):
        raise HTTPException(400, "Link harus diawali http:// atau https://")
    if body.file_path:
        try:
            exists = Path(body.file_path).is_file()
        except OSError as e:
            raise HTTPException(400, f"File tidak bisa diakses: {e}") from None
        if not exists:
            raise HTTPException(400, f"File tidak ditemukan: {body.file_path}")
    if body.format and body.format not in FORMATS:
        raise HTTPException(400, "format tidak dikenal")
    if body.clip_duration and body.clip_duration not in CLIP_DURATIONS:
        raise HTTPException(400, "durasi klip tidak dikenal")
    if body.subtitle_lang is not None and body.subtitle_lang.strip().lower() not in SUBTITLE_LANGS:
        raise HTTPException(400, "bahasa terjemahan subtitle tidak dikenal")
    if body.clip_count is not None and not 1 <= body.clip_count <= 10:
        raise HTTPException(400, "Jumlah klip 1 sampai 10")
    try:
        return pipeline.create_session(body.model_dump())
    except (ValueError, OSError) as e:
        raise HTTPException(400, str(e)) from None


@app.get("/sessions")
def list_sessions(limit: int = 50, offset: int = 0):
    rows = db.all_(
        "SELECT s.*, (SELECT COUNT(*) FROM clips c WHERE c.session_id=s.id AND c.status='done' AND c.deleted_at IS NULL) AS done_count, "
        "(SELECT c.id FROM clips c WHERE c.session_id=s.id AND c.thumb_path IS NOT NULL AND c.deleted_at IS NULL ORDER BY c.rank LIMIT 1) AS cover_clip "
        "FROM sessions s ORDER BY s.created_at DESC LIMIT ? OFFSET ?", (limit, offset))
    return {"sessions": rows}


class RedetectIn(BaseModel):
    prompt: str = Field(default="", max_length=500)
    clip_count: int = Field(default=3, ge=1, le=10)
    clip_duration: Literal["30", "60", "90", "30-60", "60-90"] = "30-60"
    format: Format | None = None
    compile_mode: bool = False
    clip_style: Literal["single", "jump_cut", "compile"] = "single"
    scene_transition: Literal["cut", "fade", "fadeblack", "fadewhite", "slideleft", "smoothup", "zoomin", "wipeleft"] = "cut"
    scene_transition_s: float = Field(default=0.35, ge=0.15, le=0.80)
    exclude_existing: bool = True
    exclude_other_sessions: bool = True
    subtitle_lang: Literal["", "id", "en", "ms", "ja", "ko"] = ""
    speaker_sub_mode: Literal["", "off", "dual_style", "streamer_only", "game_only"] = ""
    render_now: bool = True


@app.post("/sessions/{sid}/redetect")
def redetect_session_moments(sid: str, body: RedetectIn):
    try:
        return pipeline.redetect_moments(sid, body.model_dump())
    except pipeline.SessionBusy as exc:
        raise HTTPException(409, str(exc)) from exc
    except (ValueError, RuntimeError) as exc:
        raise HTTPException(400, str(exc)) from exc


class ClearTempIn(BaseModel):
    include_source: bool = False


@app.post("/sessions/{sid}/clear-temp")
def clear_session_temp_endpoint(sid: str, body: ClearTempIn | None = None):
    try:
        return pipeline.clear_session_temp(sid, include_source=bool(body and body.include_source))
    except pipeline.SessionBusy as exc:
        raise HTTPException(409, str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(404, str(exc)) from exc


@app.delete("/clips/{cid}")
def soft_delete_clip_endpoint(cid: str):
    try:
        return pipeline.soft_delete_clip(cid)
    except pipeline.SessionBusy as exc:
        raise HTTPException(409, str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(404, str(exc)) from exc


@app.get("/sessions/{sid}")
def get_session(sid: str):
    s = db.one("SELECT * FROM sessions WHERE id=?", (sid,))
    if not s:
        raise HTTPException(404, "sesi tidak ada")
    s["clips"] = db.all_("SELECT * FROM clips WHERE session_id=? AND deleted_at IS NULL ORDER BY score_total DESC, rank", (sid,))
    sd_row = db.one("SELECT COUNT(*) AS n FROM clips WHERE session_id=? AND deleted_at IS NOT NULL", (sid,))
    s["soft_deleted_count"] = int((sd_row or {}).get("n") or 0)
    for c in s["clips"]:
        t = db.one("SELECT path FROM crop_tracks WHERE clip_id=?", (c["id"],))
        c["tracking"] = None
        if t:
            a = json.loads(t["path"] or "{}")
            shots_list = a.get("shots") or []
            c["tracking"] = {
                "shots": len(shots_list),
                "dual_shots": sum(1 for sh in shots_list if len(sh.get("tracks") or []) >= 2),
                "face_shots": sum(1 for sh in shots_list if sh.get("tracks")),
                "facecam": bool(a.get("facecam")),
            }
    s["result_dir"] = str(pipeline.result_dir(s))
    rd = pipeline.redetect_readiness(sid)
    s["can_redetect"] = rd["can_redetect"]
    s["redetect_reason"] = rd["redetect_reason"]
    s["excluded_stats"] = rd["excluded_stats"]
    return s


@app.get("/sessions/{sid}/events")
async def session_events(sid: str, since: int = 0):
    async def gen():
        seq = since
        while True:
            evs = await asyncio.to_thread(pipeline.events_since, sid, seq, 15.0)
            if not evs:
                yield ": ping\n\n"
                continue
            for e in evs:
                seq = e["seq"] + 1
                yield f"data: {json.dumps(e)}\n\n"
    return StreamingResponse(gen(), media_type="text/event-stream", headers={"Cache-Control": "no-cache"})


@app.post("/sessions/{sid}/cancel")
def cancel_session(sid: str):
    pipeline.cancel(sid)
    return {"ok": True}


@app.post("/sessions/{sid}/retry")
def retry_session(sid: str):
    s = db.one("SELECT stage FROM sessions WHERE id=?", (sid,))
    if not s:
        raise HTTPException(404, "sesi tidak ada")
    if s["stage"] not in ("error", "cancelled"):
        raise HTTPException(400, "Sesi ini tidak sedang gagal atau dibatalkan")
    try:
        pipeline.retry(sid)
    except pipeline.SessionBusy as exc:
        raise HTTPException(409, str(exc)) from exc
    return {"ok": True}


@app.get("/active")
def active_session():
    """Sesi yang sedang berjalan (untuk indikator di sidebar)."""
    s = db.one("SELECT id, title, source_url, stage FROM sessions WHERE stage IN "
               "('queued','fetch','transcribe','detect','render') ORDER BY updated_at DESC LIMIT 1")
    if not s:
        return {"session": None}
    last = next((e for e in reversed(pipeline._events.get(s["id"], [])) if e["kind"] == "progress"), None)
    s["pct"] = last["pct"] if last and last["stage"] == s["stage"] else 0
    s["detail"] = last.get("detail") if last and last["stage"] == s["stage"] else None
    return {"session": s}


@app.post("/sessions/{sid}/render-all")
def render_all(sid: str):
    if not db.one("SELECT id FROM sessions WHERE id=?", (sid,)):
        raise HTTPException(404, "sesi tidak ada")
    try:
        pipeline.render_again(sid)
    except pipeline.SessionBusy as exc:
        raise HTTPException(409, str(exc)) from exc
    return {"ok": True}


@app.delete("/sessions/{sid}")
def delete_session(sid: str):
    if config.WEB:
        row = db.one("SELECT source_path FROM sessions WHERE id=?", (sid,))
    pipeline.cancel(sid)
    pipeline.cleanup_work(sid)
    db.exec_("DELETE FROM sessions WHERE id=?", (sid,))
    if config.WEB and row and row["source_path"]:
        import shutil

        directory = Path(row["source_path"]).resolve().parent
        if directory.parent == (config.DATA / "uploads").resolve() and directory.name.startswith("upload-"):
            shutil.rmtree(directory, ignore_errors=True)
    return {"ok": True}


def _clean_rect(v):
    if not isinstance(v, (list, tuple)) or len(v) != 4:
        return None
    try:
        x, y, w, h = (float(n) for n in v)
    except (TypeError, ValueError):
        return None
    if not all(math.isfinite(n) for n in (x, y, w, h)):
        raise HTTPException(400, "Koordinat crop harus berupa angka terbatas")
    w = max(0.05, min(1.0, w))
    h = max(0.05, min(1.0, h))
    x = max(0.0, min(1.0 - w, x))
    y = max(0.0, min(1.0 - h, y))
    return [round(x, 4), round(y, 4), round(w, 4), round(h, 4)]


def _clean_pip_fields(raw: dict, out: dict):
    import re
    if raw.get("placement") in ("split", "pip"):
        out["placement"] = raw["placement"]
    if raw.get("pip_pos") in ("tl", "tc", "tr", "bl", "bc", "br", "custom"):
        out["pip_pos"] = raw["pip_pos"]
    if raw.get("pip_shape") in ("rect", "square", "circle"):
        out["pip_shape"] = raw["pip_shape"]
    for fk, lo, hi in (("pip_x", 0.0, 1.0), ("pip_y", 0.0, 1.0), ("pip_size", 0.16, 0.55)):
        if raw.get(fk) is not None:
            try:
                v = float(raw[fk])
                if math.isfinite(v):
                    out[fk] = round(max(lo, min(hi, v)), 4)
            except (TypeError, ValueError):
                pass
    bcol = str(raw.get("pip_border") or "").strip()
    if bcol and re.fullmatch(r"#[0-9A-Fa-f]{6}", bcol):
        out["pip_border"] = bcol.upper()


def _clean_gaming_crop(raw) -> str:
    if not isinstance(raw, dict):
        return "{}"
    mode = raw.get("mode") if raw.get("mode") in ("auto", "manual") else "auto"
    out = {"mode": mode}
    for key in ("swap", "gameplay_fit"):
        if raw.get(key) is True:
            out[key] = True
    if raw.get("no_facecam") == "fit":
        out["no_facecam"] = "fit"
    for k in ("facecam", "gameplay"):
        rect = _clean_rect(raw.get(k))
        if rect:
            out[k] = rect
    _clean_pip_fields(raw, out)
    return json.dumps(out)


def _clean_segments(raw, max_dur: float | None = None) -> list[dict]:
    if not isinstance(raw, list):
        return []
    out = []
    for item in raw[:30]:
        if not isinstance(item, dict):
            continue
        try:
            s, e = float(item["s"]), float(item["e"])
        except (KeyError, TypeError, ValueError):
            continue
        if not math.isfinite(s) or not math.isfinite(e):
            continue
        s, e = max(0.0, s), max(0.0, e)
        if max_dur and max_dur > 0:
            s = min(s, max_dur)
            e = min(e, max_dur)
        if e - s < 0.5:
            continue
        note = str(item.get("note") or "")[:80].strip()
        out.append({"s": round(s, 3), "e": round(e, 3), "note": note})
    return out


class ShotCropIn(BaseModel):
    s: Annotated[float, Field(ge=0, allow_inf_nan=False)]
    e: Annotated[float, Field(gt=0, allow_inf_nan=False)]
    x: Annotated[float, Field(ge=0, le=1, allow_inf_nan=False)]
    y: Annotated[float, Field(ge=0, le=1, allow_inf_nan=False)]
    zoom: Annotated[float, Field(ge=1, le=3, allow_inf_nan=False)]


class FramingIn(BaseModel):
    shots: list[ShotCropIn] = Field(default_factory=list, max_length=150)
    mode: Literal["auto", "fit", "fill"] = "auto"
    x: Annotated[float, Field(ge=0, le=1, allow_inf_nan=False)] = 0.5
    y: Annotated[float, Field(ge=0, le=1, allow_inf_nan=False)] = 0.5
    zoom: Annotated[float, Field(ge=1, le=3, allow_inf_nan=False)] = 1
    background: Literal["black", "solid", "blur"] | None = None
    color: Annotated[str, Field(pattern=r"^#[0-9A-Fa-f]{6}$")] = "#000000"
    blur: Annotated[int, Field(ge=2, le=48)] = 24
    dim: Annotated[float, Field(ge=0, le=0.5, allow_inf_nan=False)] = 0.08


class ClipPatch(BaseModel):
    caption_style_id: str | None = None
    caption_overrides: dict[str, str] | None = None
    title_overlay: bool | None = None
    hook_clip_on: bool | None = None
    peak_s: float | None = None
    segments: list[dict] | None = None
    hook_title: str | None = None
    face_tracking: bool | None = None
    format: Format | None = None
    subtitle_on: bool | None = None
    resolution: Resolution | None = None
    gaming_split: GamingSplit | None = None
    gaming_crop: dict | None = None
    format_options: dict[Format, FramingIn] | None = None
    start_s: float | None = None
    end_s: float | None = None
    word_styles: dict[str, dict] | None = None
    word_timings: dict[str, dict] | None = None
    word_speakers: dict[str, str] | None = None
    speaker_sub_mode: Literal["off", "dual_style", "streamer_only", "game_only"] | None = None
    sub_pos: dict | None = None
    outro_on: bool | None = None
    scene_transition: Literal["cut", "fade", "fadeblack", "fadewhite", "slideleft", "smoothup", "zoomin", "wipeleft"] | None = None
    scene_transition_s: float | None = Field(default=None, ge=0.15, le=0.80)
    subtitle_engine: str | None = None
    subtitle_theme: str | None = None
    subtitle_motion: str | None = None
    vfx_peak_flash: bool | None = None
    vfx_sfx_hits: bool | None = None


@app.patch("/clips/{cid}")
def patch_clip(cid: str, body: ClipPatch):
    c = db.one("SELECT * FROM clips WHERE id=?", (cid,))
    if not c:
        raise HTTPException(404, "klip tidak ada")
    sess = db.one("SELECT duration_s FROM sessions WHERE id=?", (c["session_id"],))
    max_dur = float(sess["duration_s"]) if sess and sess.get("duration_s") else None
    data = body.model_dump(exclude_unset=True)
    for key in ("start_s", "end_s"):
        if key in data and (data[key] is None or not math.isfinite(data[key])):
            raise HTTPException(400, "Waktu mulai dan akhir klip harus valid")
    if data.get("peak_s") is not None and not math.isfinite(data["peak_s"]):
        raise HTTPException(400, "Posisi hook harus valid")
    if any(k in data and data[k] is None for k in ("resolution", "gaming_split")):
        raise HTTPException(400, "Resolusi dan tinggi facecam wajib diisi")
    if "format" in data and data["format"] not in FORMATS:
        raise HTTPException(400, "format tidak dikenal")
    if "subtitle_on" in data:
        data["subtitle_on"] = 1 if data["subtitle_on"] else 0
    if "face_tracking" in data:
        data["face_tracking"] = 1 if data["face_tracking"] else 0
    if "title_overlay" in data:
        data["title_overlay"] = 1 if data["title_overlay"] else 0
    if "hook_clip_on" in data:
        data["hook_clip_on"] = 1 if data["hook_clip_on"] else 0
    if "peak_s" in data and data["peak_s"] is not None:
        pk = max(0.0, round(float(data["peak_s"]), 3))
        if max_dur and max_dur > 0:
            pk = min(pk, max_dur)
        data["peak_s"] = pk
    if "format_options" in data:
        data["format_options"] = json.dumps(data["format_options"] or {})
    if "gaming_crop" in data:
        data["gaming_crop"] = _clean_gaming_crop(data["gaming_crop"])
    if "caption_overrides" in data:
        clean = {str(int(k)): str(v)[:60] for k, v in (data["caption_overrides"] or {}).items() if k.isascii() and k.isdecimal() and len(k) < 12}
        data["caption_overrides"] = json.dumps(clean, ensure_ascii=False)
    if "word_styles" in data:
        clean_ws = {str(int(k)): v for k, v in (data["word_styles"] or {}).items() if k.isascii() and k.isdecimal() and len(k) < 12 and isinstance(v, dict) and v}
        data["word_styles"] = json.dumps(clean_ws, ensure_ascii=False)
    if "word_timings" in data:
        clean_wt = {str(int(k)): v for k, v in (data["word_timings"] or {}).items() if k.isascii() and k.isdecimal() and len(k) < 12 and isinstance(v, dict)}
        data["word_timings"] = json.dumps(clean_wt, ensure_ascii=False)
    if "word_speakers" in data:
        clean_wsp = {
            str(int(k)): str(v).strip().lower()
            for k, v in (data["word_speakers"] or {}).items()
            if k.isascii() and k.isdecimal() and len(k) < 12 and str(v).strip().lower() in ("streamer", "game", "hide")
        }
        data["word_speakers"] = json.dumps(clean_wsp, ensure_ascii=False)
    if "sub_pos" in data:
        data["sub_pos"] = json.dumps(data["sub_pos"] or {})
    if "outro_on" in data and data["outro_on"] is not None:
        data["outro_on"] = 1 if data["outro_on"] else 0
    if "subtitle_engine" in data and data["subtitle_engine"] not in (None, "", "gloss_v2", "ass_v2", "classic"):
        raise HTTPException(400, "engine subtitle tidak dikenal")
    if "vfx_peak_flash" in data and data["vfx_peak_flash"] is not None:
        data["vfx_peak_flash"] = 1 if data["vfx_peak_flash"] else 0
    if "vfx_sfx_hits" in data and data["vfx_sfx_hits"] is not None:
        data["vfx_sfx_hits"] = 1 if data["vfx_sfx_hits"] else 0
    if data.get("caption_style_id") and not db.one("SELECT id FROM caption_styles WHERE id=?",
                                                    (data["caption_style_id"],)):
        raise HTTPException(400, "preset caption tidak ada")
    if "hook_title" in data:
        data["hook_title"] = (data["hook_title"] or "").strip()[:100] or c["hook_title"]
    if "segments" in data:
        segs = _clean_segments(data["segments"] or [], max_dur=max_dur)
        if data["segments"] and not segs:
            raise HTTPException(400, "Minimal 1 potongan segmen valid (>= 0.5 detik)")
        data["segments"] = json.dumps(segs, ensure_ascii=False)
        if segs:
            if sum(x["e"] - x["s"] for x in segs) < 1.5:
                raise HTTPException(400, "Total durasi potongan minimal 1.5 detik")
            data["start_s"] = min(x["s"] for x in segs)
            data["end_s"] = max(max(x["e"] for x in segs), data["start_s"] + 0.5)
    elif "start_s" in data or "end_s" in data:
        s_ = round(max(0.0, float(data.get("start_s", c["start_s"]))), 3)
        e_ = round(max(0.0, float(data.get("end_s", c["end_s"]))), 3)
        if max_dur and max_dur > 0:
            s_ = min(s_, max(0.0, max_dur - 3.0))
            e_ = min(e_, max_dur)
        if e_ - s_ < 3.0:
            raise HTTPException(400, "Durasi klip minimal 3 detik")
        data["start_s"] = s_
        data["end_s"] = e_
    with db.conn() as conn:
        conn.execute("BEGIN IMMEDIATE")
        current = db.one("SELECT * FROM clips WHERE id=?", (cid,))
        if not current:
            raise HTTPException(404, "klip tidak ada")
        if pipeline.clip_segments(current, max_dur) != pipeline.clip_segments({**current, **data}, max_dur):
            conn.execute("DELETE FROM crop_tracks WHERE clip_id=?", (cid,))
        db.update("clips", cid, data, transaction=conn)
        return db.one("SELECT * FROM clips WHERE id=?", (cid,))


class LayoutIn(BaseModel):
    format: Format
    face_tracking: bool
    gaming_split: GamingSplit = 0.40
    gaming_crop: dict = Field(default_factory=dict)
    format_options: dict[Format, FramingIn] = Field(default_factory=dict)
    start_s: float
    end_s: float
    segments: list[dict] = Field(default_factory=list)
    hook_clip_on: bool = False
    peak_s: float | None = None


def _carry_gaming_facecam(row: dict, segs: list[tuple[float, float]]) -> dict | None:
    """Pertahankan facecam yang sudah diketahui (dari klip ini atau sesi sama) saat user toggle hook_clip_on."""
    fc = None
    if row.get("analysis"):
        try:
            cached = json.loads(row["analysis"])
            if isinstance(cached, dict):
                fc = cached.get("facecam")
        except (ValueError, TypeError):
            fc = None
    if not fc and row.get("session_id"):
        fc = pipeline._session_fallback_facecam(row["session_id"])
    if not fc:
        return None
    fcs, off = [], 0.0
    for ss, se in segs:
        d = max(0.1, se - ss)
        fcs.append({"s": off, "e": off + d, "facecam": dict(fc)})
        off += d
    return {"shots": [], "facecam": dict(fc), "facecams": fcs, "samples": 0}


@app.post("/clips/{cid}/layout")
def clip_layout(cid: str, body: LayoutIn):
    from render import clip_segments, format_layout, out_size

    row = db.one("SELECT c.*, s.width, s.height, s.duration_s, t.path AS analysis "
                 "FROM clips c JOIN sessions s ON s.id=c.session_id LEFT JOIN crop_tracks t ON t.clip_id=c.id "
                 "WHERE c.id=?", (cid,))
    if not row:
        raise HTTPException(404, "klip tidak ada")
    sw, sh = row["width"], row["height"]
    if not sw or not sh:
        raise HTTPException(409, "Ukuran video sumber belum tersedia")
    draft = {**row, **body.model_dump(), "segments": json.dumps(_clean_segments(body.segments, row["duration_s"]))}
    tracked = (body.face_tracking and body.format in pipeline.TRACKED
               and not (body.format == "gaming916" and body.gaming_crop.get("mode") == "manual"))
    analysis = None
    draft_segs = clip_segments(draft, row["duration_s"])
    if tracked and row["analysis"] and draft_segs == clip_segments(row, row["duration_s"]):
        analysis = pipeline.read_tracking_cache(row["analysis"], body.format, draft_segs)
    if tracked and analysis is None and body.format == "gaming916":
        analysis = _carry_gaming_facecam(row, draft_segs)
    W, H = out_size(body.format, row["resolution"])
    return {"width": W, "height": H, "source_width": sw, "source_height": sh,
            "provisional": tracked and analysis is None,
            "shots": format_layout(body.format, sw, sh, W, H, body.gaming_split, analysis, json.loads(_clean_gaming_crop(body.gaming_crop)),
                                   framing=body.model_dump()["format_options"].get(body.format))}


class PreviewIn(ClipPatch):
    timestamp: Annotated[float, Field(ge=0, allow_inf_nan=False)] = 0


_preview_slot = threading.BoundedSemaphore(1)
PREVIEW_ANALYSIS_MAX_S = 120.0
PREVIEW_ANALYSIS_MAX_SEGMENTS = 12
PREVIEW_ANALYSIS_TIMEOUT_S = 12.0


def _preview_analysis(src: Path, info: dict, segs: list[tuple[float, float]]) -> dict | None:
    """Run bounded on-demand face/shot analysis for an eligible draft timeline without touching DB."""
    from proc import Cancelled, Job

    total_s = sum(max(0.0, se - ss) for ss, se in segs)
    if not segs or len(segs) > PREVIEW_ANALYSIS_MAX_SEGMENTS or total_s > PREVIEW_ANALYSIS_MAX_S:
        return None
    job = Job()
    timer = threading.Timer(PREVIEW_ANALYSIS_TIMEOUT_S, job.cancel)
    timer.daemon = True
    timer.start()
    try:
        return pipeline.analyze_segments(src, info["width"], info["height"], info.get("fps") or 30.0, segs, job)
    except (Cancelled, OSError, RuntimeError, ImportError, ValueError):
        return None
    except Exception:  # noqa: BLE001  OpenCV/YuNet failure falls back to provisional framing
        return None
    finally:
        timer.cancel()


def _build_preview_draft(row: dict, body: PreviewIn) -> dict:
    draft = {**row, **body.model_dump(exclude_none=True, exclude={"timestamp"})}
    for key in ("start_s", "end_s", "peak_s"):
        if draft.get(key) is not None and not math.isfinite(draft[key]):
            raise HTTPException(400, "Waktu klip tidak valid")
    duration = row["duration_s"]
    if body.segments is not None:
        draft["segments"] = json.dumps(_clean_segments(body.segments, duration))
    for jf in ("caption_overrides", "word_styles", "word_timings", "word_speakers", "sub_pos", "format_options"):
        val = getattr(body, jf, None)
        if val is not None:
            draft[jf] = json.dumps(draft[jf] if jf == "format_options" else val)
    if body.gaming_crop is not None:
        draft["gaming_crop"] = _clean_gaming_crop(body.gaming_crop)
    if duration is not None and not 0 <= draft["start_s"] < draft["end_s"] <= duration:
        raise HTTPException(400, "Rentang klip di luar video sumber")
    return draft


def _resolve_preview_analysis(row: dict, draft: dict, src: Path, info: dict, duration) -> tuple[bool, dict | None]:
    from render import clip_segments
    gc_mode = json.loads(draft.get("gaming_crop") or "{}").get("mode")
    framing = json.loads(draft.get("format_options") or "{}").get(draft["format"]) or {}
    tracked = (
        draft["format"] in pipeline.TRACKED
        and bool(draft["face_tracking"])
        and (gc_mode != "manual" if draft["format"] == "gaming916" else framing.get("mode", "auto") == "auto")
    )
    if not tracked:
        return False, None
    segs = clip_segments(draft, duration)
    analysis = None
    if (row["analysis"] and (info["width"], info["height"]) == (row["width"], row["height"])
            and segs == clip_segments(row, duration)):
        analysis = pipeline.read_tracking_cache(row["analysis"], draft["format"], segs)
    if analysis is None:
        analysis = _preview_analysis(src, info, segs)
    if draft["format"] == "gaming916" and (analysis is None or not analysis.get("facecam")):
        carried = _carry_gaming_facecam(row, segs)
        if carried:
            analysis = carried
    return True, analysis


@app.post("/clips/{cid}/preview")
def clip_preview(cid: str, body: PreviewIn):
    from proc import Job, probe
    from render import render_preview

    row = db.one("SELECT c.*, s.source_path, s.width, s.height, s.duration_s, t.path AS analysis, tr.words "
                 "FROM clips c JOIN sessions s ON s.id=c.session_id LEFT JOIN crop_tracks t ON t.clip_id=c.id "
                 "LEFT JOIN transcripts tr ON tr.session_id=c.session_id WHERE c.id=?", (cid,))
    if not row:
        raise HTTPException(404, "klip tidak ada")
    src = Path(row["source_path"] or "")
    if not src.is_file():
        raise HTTPException(404, "Video sumber sudah tidak tersedia")
    draft = _build_preview_draft(row, body)
    duration = row["duration_s"]
    if not _preview_slot.acquire(blocking=False):
        raise HTTPException(409, "Preview lain sedang diproses")
    try:
        info = probe(src)
        tracked, analysis = _resolve_preview_analysis(row, draft, src, info, duration)
        with TemporaryDirectory(prefix="klipku-preview-") as tmp:
            image = render_preview(src, info["width"], info["height"], draft, json.loads(row["words"] or "[]"),
                                   body.timestamp, Path(tmp), Job(), styles.get(draft["caption_style_id"]),
                                   analysis, pipeline.watermark_settings(), duration)
    except (OSError, RuntimeError) as exc:
        raise HTTPException(422, f"Preview gagal: {exc}") from exc
    finally:
        _preview_slot.release()
    return Response(image, media_type="image/jpeg", headers={
        "Cache-Control": "no-store",
        "X-Klipku-Provisional": str(tracked and analysis is None).lower(),
    })


class SessionGamingCropIn(BaseModel):
    gaming_crop: dict
    gaming_split: GamingSplit | None = None
    set_format: bool = True


@app.put("/sessions/{sid}/gaming-crop")
def apply_session_gaming_crop(sid: str, body: SessionGamingCropIn):
    if not db.one("SELECT id FROM sessions WHERE id=?", (sid,)):
        raise HTTPException(404, "sesi tidak ada")
    gc_json = _clean_gaming_crop(body.gaming_crop)
    fields = {"gaming_crop": gc_json}
    if body.gaming_split is not None:
        fields["gaming_split"] = max(0.25, min(0.60, float(body.gaming_split)))
    if body.set_format:
        fields["format"] = "gaming916"
    clips = db.all_("SELECT id FROM clips WHERE session_id=?", (sid,))
    for c in clips:
        db.update("clips", c["id"], fields)
    return {"ok": True, "updated": len(clips)}


@app.post("/clips/{cid}/render")
def render_clip(cid: str):
    c = db.one("SELECT session_id FROM clips WHERE id=?", (cid,))
    if not c:
        raise HTTPException(404, "klip tidak ada")
    try:
        pipeline.render_again(c["session_id"], [cid])
    except pipeline.SessionBusy as exc:
        raise HTTPException(409, str(exc)) from exc
    return {"ok": True}


def _collect_clip_timeline_words(draft: dict, words: list[dict], ov: dict, wt_map: dict,
                                 wsp_map: dict, max_dur: float | None) -> tuple[list[dict], list[dict]]:
    from render import clip_segments, segment_timeline_offsets
    segs = clip_segments(draft, max_dur)
    offsets, _, _ = segment_timeline_offsets(
        segs, draft.get("scene_transition") or "cut", float(draft.get("scene_transition_s") or 0.35)
    )
    timeline, out = [], []
    for si, (ss, se) in enumerate(segs):
        offset = offsets[si] if si < len(offsets) else 0.0
        timeline.append({"s": ss, "e": se, "offset": round(offset, 3)})
        for i, w in enumerate(words):
            if w["e"] <= ss or w["s"] >= se:
                continue
            ws, we = max(w["s"], ss), min(w["e"], se)
            rel_s, rel_e = round(offset + ws - ss, 3), round(offset + we - ss, 3)
            wt = wt_map.get(str(i))
            if isinstance(wt, dict):
                rel_s = round(float(wt.get("s", rel_s)), 3)
                rel_e = round(max(rel_s + 0.05, float(wt.get("e", rel_e))), 3)
            out.append({
                "i": i, "orig": w["t"], "t": ov.get(str(i), w["t"]),
                "s": rel_s, "e": rel_e, "src_s": round(ws, 3), "seg": si,
                "sp": wsp_map.get(str(i), "streamer"),
            })
    return timeline, out


def _apply_word_query_draft(c: dict, max_dur: float | None, start_s, end_s, segments, hook_clip_on, peak_s) -> dict:
    draft = dict(c)
    if start_s is not None:
        draft["start_s"] = max(0.0, start_s)
    if end_s is not None:
        draft["end_s"] = min(end_s, max_dur) if max_dur else end_s
    if segments is not None:
        try:
            draft["segments"] = _clean_segments(json.loads(segments), max_dur=max_dur)
        except ValueError as exc:
            raise HTTPException(400, "Segmen tidak valid") from exc
    if hook_clip_on is not None:
        draft["hook_clip_on"] = hook_clip_on
    if peak_s is not None:
        draft["peak_s"] = peak_s
    return draft


@app.get("/clips/{cid}/words")
def clip_words(cid: str, start_s: float | None = None, end_s: float | None = None, segments: str | None = None,
               hook_clip_on: bool | None = None, peak_s: float | None = None):
    """Kata-kata di rentang klip atau daftar segmen kompilasi, waktu relatif ke timeline klip."""
    c = db.one("SELECT * FROM clips WHERE id=?", (cid,))
    if not c:
        raise HTTPException(404, "klip tidak ada")
    s = db.one("SELECT width, height, duration_s FROM sessions WHERE id=?", (c["session_id"],))
    max_dur = float(s["duration_s"]) if s and s.get("duration_s") else None
    tr = db.one("SELECT words FROM transcripts WHERE session_id=?", (c["session_id"],))
    ct = db.one("SELECT path FROM crop_tracks WHERE clip_id=?", (cid,))
    fc = json.loads(ct["path"]).get("facecam") if ct else None
    words = json.loads(tr["words"]) if tr else []
    draft = _apply_word_query_draft(c, max_dur, start_s, end_s, segments, hook_clip_on, peak_s)
    timeline, out = _collect_clip_timeline_words(
        draft, words, json.loads(c["caption_overrides"] or "{}"),
        json.loads(c.get("word_timings") or "{}"), json.loads(c.get("word_speakers") or "{}"), max_dur,
    )
    return {
        "clip": c, "words": out, "timeline": timeline,
        "style": styles.get(c["caption_style_id"]),
        "source": {
            "width": s["width"] if s else 1920,
            "height": s["height"] if s else 1080,
            "duration_s": s["duration_s"] if s else c["end_s"],
        },
        "facecam": fc,
    }


class TitleIn(BaseModel):
    hint: str | None = None


@app.post("/clips/{cid}/regenerate-title")
def regenerate_title(cid: str, body: TitleIn):
    from detect import regenerate_titles
    from proc import Job
    c = db.one("SELECT * FROM clips WHERE id=?", (cid,))
    if not c:
        raise HTTPException(404, "klip tidak ada")
    s = db.one("SELECT provider, model FROM sessions WHERE id=?", (c["session_id"],))
    st = db.get_settings()
    provider = st["provider"] or s["provider"]
    model = st["model"] or s["model"]
    text = " ".join(w["t"] for w in clip_words(cid)["words"])
    try:
        titles = regenerate_titles(text, c["hook_title"], provider, model, keys.get(provider), Job(), body.hint)
    except RuntimeError as e:
        raise HTTPException(400, str(e)) from None
    return {"titles": titles}


class TranslateIn(BaseModel):
    target_lang: str
    translate_title: bool = True
    start_s: float | None = None
    end_s: float | None = None
    segments: list[dict] | None = None


@app.post("/clips/{cid}/translate")
def translate_clip(cid: str, body: TranslateIn):
    from proc import Job
    from render import clip_segments
    from translate import TARGET_LANGUAGES, translate_clip_words

    lang = (body.target_lang or "").strip().lower()
    if lang not in TARGET_LANGUAGES:
        raise HTTPException(400, "Bahasa terjemahan tidak dikenal")
    c = db.one("SELECT * FROM clips WHERE id=?", (cid,))
    if not c:
        raise HTTPException(404, "klip tidak ada")
    s = db.one("SELECT provider, model, duration_s FROM sessions WHERE id=?", (c["session_id"],))
    tr = db.one("SELECT words FROM transcripts WHERE session_id=?", (c["session_id"],))
    if not tr:
        raise HTTPException(400, "Transkrip sesi ini tidak ditemukan")
    words = json.loads(tr["words"] or "[]")
    max_dur = float(s["duration_s"]) if s and s.get("duration_s") else None

    if body.segments is not None:
        cleaned = _clean_segments(body.segments, max_dur=max_dur)
        segs = [(x["s"], x["e"]) for x in cleaned]
    elif body.start_s is not None and body.end_s is not None:
        cs = max(0.0, float(body.start_s))
        ce = max(cs + 0.5, float(body.end_s))
        if max_dur and max_dur > 0:
            ce = min(ce, max_dur)
        segs = [(cs, ce)]
    else:
        segs = clip_segments(c, max_dur)

    if not segs:
        raise HTTPException(400, "Rentang klip tidak valid untuk diterjemahkan")

    st = db.get_settings()
    provider = st["provider"] or s["provider"]
    model = st["model"] or s["model"]
    try:
        res = translate_clip_words(
            words, segs, lang, provider, model, keys.get(provider), Job(),
            hook_title=c["hook_title"] if body.translate_title else None,
        )
    except RuntimeError as e:
        raise HTTPException(400, str(e)) from None
    return res


# ---------- preset caption & font ----------

class StyleIn(BaseModel):
    name: str
    font_family: str
    font_size: int
    color: str
    highlight_color: str
    outline_color: str = "#000000"
    outline_px: int = 6
    bold: int = 0
    uppercase: int = 1
    box: int = 0
    words_per_line: int = 3
    position_y: float = 0.70


def _check_style(b: StyleIn):
    import re
    if b.font_family not in styles.FONT_FILES:
        raise HTTPException(400, "font tidak tersedia")
    for col in (b.color, b.highlight_color, b.outline_color):
        if not re.fullmatch(r"#[0-9A-Fa-f]{6}", col):
            raise HTTPException(400, f"warna tidak valid: {col}")
    if not (20 <= b.font_size <= 200 and 0 <= b.outline_px <= 40 and 1 <= b.words_per_line <= 8
            and 0.05 <= b.position_y <= 0.95 and b.name.strip()):
        raise HTTPException(400, "nilai gaya di luar batas")


@app.get("/caption-styles")
def list_styles():
    return {"styles": styles.all_(), "fonts": list(styles.FONT_FILES), "default": db.get_settings()["caption_style_id"]}


@app.post("/caption-styles")
def create_style(b: StyleIn):
    _check_style(b)
    if db.one("SELECT id FROM caption_styles WHERE name=?", (b.name.strip(),)):
        raise HTTPException(400, "Nama preset sudah dipakai")
    sid = db.new_id()
    d = b.model_dump()
    d["name"] = d["name"].strip()
    cols = ["id", *d.keys(), "builtin", "created_at", "updated_at"]
    db.exec_(f"INSERT INTO caption_styles({', '.join(cols)}) VALUES({', '.join('?' * len(cols))})",
             (sid, *d.values(), 0, db.now(), db.now()))
    return styles.get(sid)


@app.delete("/caption-styles/{sid}")
def delete_style(sid: str):
    s = db.one("SELECT builtin FROM caption_styles WHERE id=?", (sid,))
    if not s:
        raise HTTPException(404, "preset tidak ada")
    if s["builtin"]:
        raise HTTPException(400, "Preset bawaan tidak bisa dihapus")
    db.exec_("DELETE FROM caption_styles WHERE id=?", (sid,))
    return {"ok": True}


@app.get("/fonts/{name}")
def font_file(name: str):
    if name not in styles.FONT_FILES.values():
        raise HTTPException(404, "font tidak ada")
    for cand in (config.FONTS / name, Path(__file__).resolve().parent.parent / "ui" / "fonts" / name):
        if cand.is_file():
            return FileResponse(cand, media_type="font/ttf")
    raise HTTPException(404, "file font tidak ditemukan")


@app.get("/sessions/{sid}/source")
def session_source(sid: str):
    s = db.one("SELECT source_path FROM sessions WHERE id=?", (sid,))
    if not s or not s["source_path"] or not Path(s["source_path"]).exists():
        raise HTTPException(404, "video sumber tidak ada")
    return FileResponse(s["source_path"])


def _clip_file(cid, field):
    c = db.one(f"SELECT {field} FROM clips WHERE id=?", (cid,))
    if not c or not c[field] or not Path(c[field]).exists():
        raise HTTPException(404, "file tidak ada")
    return c[field]


@app.get("/clips/{cid}/video")
def clip_video(cid: str):
    return FileResponse(_clip_file(cid, "output_path"), media_type="video/mp4")


@app.get("/clips/{cid}/thumb")
def clip_thumb(cid: str):
    return FileResponse(_clip_file(cid, "thumb_path"), media_type="image/jpeg")


class ThumbnailIn(BaseModel):
    template: str = "depth_behind"
    ratio: str = "916"
    theme_id: str | None = None
    text_style: str = "beast_white"
    title: str | None = None
    badge: str = ""
    timestamp: float | None = None
    highlight_color: str | None = None
    auto_frame: bool = True
    face_image_b64: str | None = None
    save: bool = False


class ThumbnailVariantsIn(BaseModel):
    ratio: str = "916"
    theme_id: str | None = None
    use_ai: bool = True
    face_image_b64: str | None = None


def _clip_transcript_excerpt(session_id: str, start_s: float, end_s: float) -> str:
    tr_row = db.one("SELECT words FROM transcripts WHERE session_id=?", (session_id,))
    if not tr_row or not tr_row.get("words"):
        return ""
    try:
        wlist = json.loads(tr_row["words"])
        return " ".join(w["t"] for w in wlist if start_s <= float(w.get("s", -1)) <= end_s)[:600]
    except Exception:  # noqa: BLE001
        return ""


@app.post("/clips/{cid}/thumbnail-variants")
def clip_thumbnail_variants(cid: str, body: ThumbnailVariantsIn):
    import thumbnail
    row = db.one(
        "SELECT c.*, s.source_path, s.output_dir FROM clips c JOIN sessions s ON s.id=c.session_id WHERE c.id=?",
        (cid,),
    )
    if not row:
        raise HTTPException(404, "klip tidak ada")
    src = Path(row["source_path"] or "")
    if not src.is_file():
        raise HTTPException(404, "Video sumber sudah tidak tersedia")
    excerpt = _clip_transcript_excerpt(row["session_id"], float(row.get("start_s") or 0), float(row.get("end_s") or 0))
    try:
        variants = thumbnail.generate_variants(
            src, row, ratio=body.ratio, theme_id=body.theme_id,
            transcript_excerpt=excerpt, use_ai=body.use_ai,
            face_image_b64=body.face_image_b64,
        )
    except Exception as exc:  # noqa: BLE001
        raise HTTPException(422, f"Variasi thumbnail gagal dibuat: {exc}") from exc
    return {"variants": variants}


@app.post("/clips/{cid}/thumbnail")
def clip_thumbnail(cid: str, body: ThumbnailIn):
    import thumbnail
    row = db.one(
        "SELECT c.*, s.source_path, s.output_dir FROM clips c JOIN sessions s ON s.id=c.session_id WHERE c.id=?",
        (cid,),
    )
    if not row:
        raise HTTPException(404, "klip tidak ada")
    src = Path(row["source_path"] or "")
    if not src.is_file():
        raise HTTPException(404, "Video sumber sudah tidak tersedia")
    out_png = None
    if body.save:
        if row.get("output_path"):
            op = Path(row["output_path"])
            out_png = op.with_name(op.stem + "_thumbnail.png")
        else:
            out_png = Path(row["output_dir"]) / f"thumbnail_{cid[:8]}.png"
    try:
        png_bytes = thumbnail.generate_thumbnail(
            src, row, out_png,
            template=body.template, ratio=body.ratio, theme_id=body.theme_id,
            text_style=body.text_style, title=body.title, badge=body.badge,
            timestamp=body.timestamp, highlight_color=body.highlight_color,
            auto_frame=body.auto_frame, face_image_b64=body.face_image_b64,
        )
    except Exception as exc:  # noqa: BLE001
        raise HTTPException(422, f"Thumbnail gagal dibuat: {exc}") from exc
    hdrs = {"Cache-Control": "no-store"}
    if out_png is not None:
        hdrs["X-Klipku-Thumb-Path"] = str(out_png)
    return Response(png_bytes, media_type="image/png", headers=hdrs)


class OutroUploadIn(BaseModel):
    filename: str
    data_url: str


@app.post("/settings/outro-upload")
def upload_outro_media(body: OutroUploadIn):
    import base64
    import outro_engine
    raw_b64 = (body.data_url or "").split(",", 1)[-1].strip()
    if not raw_b64:
        raise HTTPException(400, "File outro kosong")
    try:
        st_outro = outro_engine.save_outro_media(body.filename, base64.b64decode(raw_b64))
    except ValueError as exc:
        raise HTTPException(400, str(exc)) from None
    st = db.get_settings()
    o = dict(st.get("outro") or {})
    o["mode"] = "media"
    o["enabled"] = True
    db.set_setting("outro", o)
    return {"ok": True, "outro": o, "outro_media": st_outro}


@app.delete("/settings/outro-media")
def delete_outro_media():
    import outro_engine
    outro_engine.clear_outro_media()
    st = db.get_settings()
    o = dict(st.get("outro") or {})
    if o.get("mode") == "media":
        o["mode"] = "auto_card"
        db.set_setting("outro", o)
    return {"ok": True, "outro_media": outro_engine.outro_status()}


@app.get("/settings/outro-media/file")
def get_outro_media_file():
    import outro_engine
    p, mime = outro_engine.outro_preview_file()
    if p is None or not p.is_file():
        raise HTTPException(404, "Belum ada file outro yang diunggah")
    return FileResponse(p, media_type=mime, headers={"Cache-Control": "no-store"})


@app.get("/settings/outro-card/preview")
def get_outro_card_preview(title: str | None = None, subtitle: str | None = None):
    import outro_engine
    st = db.get_settings()
    cfg = dict(st.get("outro") or {})
    if title is not None:
        cfg["title"] = title[:40]
    if subtitle is not None:
        cfg["subtitle"] = subtitle[:48]
    wm_img = pipeline.WATERMARK_IMG if pipeline.WATERMARK_IMG.is_file() else None
    png = outro_engine.render_auto_outro_preview_bytes(cfg, wm_img)
    return Response(png, media_type="image/png", headers={"Cache-Control": "no-store"})


class ClassifySpeakersIn(BaseModel):
    use_llm: bool = True
    streamer_name: str = Field(default="Streamer", max_length=40)


@app.post("/clips/{cid}/classify-speakers")
def classify_clip_speakers_route(cid: str, body: ClassifySpeakersIn):
    import speaker_classifier
    from proc import Job
    from render import clip_segments

    row = db.one(
        "SELECT c.*, s.source_path, s.duration_s, tr.words FROM clips c "
        "JOIN sessions s ON s.id=c.session_id LEFT JOIN transcripts tr ON tr.session_id=c.session_id WHERE c.id=?",
        (cid,),
    )
    if not row:
        raise HTTPException(404, "klip tidak ada")
    words = json.loads(row.get("words") or "[]")
    if not words:
        raise HTTPException(400, "Transkrip klip kosong")
    src = Path(row.get("source_path") or "")
    segs = clip_segments(row, row.get("duration_s"))
    st = db.get_settings()
    prov = st.get("provider") or "gemini"
    res = speaker_classifier.classify_clip_speakers(
        src, segs, words, use_llm=body.use_llm, provider=prov, model=st.get("model"),
        key=keys.get(prov), streamer_name=body.streamer_name, job=Job(),
    )
    ws_json = json.dumps(res.get("word_speakers") or {}, ensure_ascii=False)
    cur_mode = row.get("speaker_sub_mode") or "off"
    new_mode = "dual_style" if cur_mode == "off" else cur_mode
    db.update("clips", cid, {"word_speakers": ws_json, "speaker_sub_mode": new_mode})
    return {"ok": True, "speaker_sub_mode": new_mode, **res}


@app.get("/settings/downloader/status")
def downloader_status():
    import fetch_fallback
    return fetch_fallback.backup_status()


@app.post("/settings/downloader/install-backup")
def install_backup_downloader():
    import fetch_fallback
    try:
        return fetch_fallback.install_backup_binary()
    except Exception as exc:  # noqa: BLE001
        raise HTTPException(422, f"Gagal mengunduh mesin cadangan yt-dlp: {exc}") from exc


@app.get("/clips/{cid}/scene-strip")
def clip_scene_strip(cid: str, count: int = 8):
    import thumbnail
    row = db.one("SELECT c.*, s.source_path FROM clips c JOIN sessions s ON s.id=c.session_id WHERE c.id=?", (cid,))
    if not row:
        raise HTTPException(404, "klip tidak ada")
    src = Path(row["source_path"] or "")
    if not src.is_file():
        raise HTTPException(404, "Video sumber sudah tidak tersedia")
    scenes = thumbnail.extract_scene_strip(src, float(row.get("start_s") or 0), float(row.get("end_s") or 5), count=count)
    return {"scenes": scenes}


@app.get("/offline-ai/status")
def offline_ai_status():
    import offline_llm
    return offline_llm.status()


@app.get("/system/resources")
def system_resources():
    import resource_manager
    return {"resources": resource_manager.snapshot()}


@app.get("/models/status")
def models_status():
    import model_manager
    return model_manager.catalog_status()


@app.post("/models/silueta/install")
def install_silueta_model():
    import model_manager
    return model_manager.start_install_silueta()


@app.post("/offline-ai/start")
def offline_ai_start():
    import offline_llm
    ok = offline_llm.ensure_running()
    return {"ok": ok, **offline_llm.status()}


@app.post("/offline-ai/stop")
def offline_ai_stop():
    import offline_llm
    offline_llm.stop()
    return {"ok": True, **offline_llm.status()}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--port", type=int, required=True)
    args = ap.parse_args()
    import uvicorn
    uvicorn.run(app, host="127.0.0.1", port=args.port, log_level="warning")


if __name__ == "__main__":
    main()
