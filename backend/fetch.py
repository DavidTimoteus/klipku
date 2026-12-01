"""Tahap fetch: unduh dari URL dengan yt-dlp (paket Python) atau pakai file lokal."""
import re
from pathlib import Path

from config import BIN
from proc import Cancelled

RES_HEIGHT = {"720p": 720, "1080p": 1080, "2k": 1440, "4k": 2160}
COOKIES_MODES = ("off", "file", "browser")
COOKIES_BROWSERS = ("firefox", "chrome", "edge", "brave", "opera", "safari")
_ANSI_RE = re.compile(r"\x1b\[[0-9;]*m")


def safe_name(text: str, limit=60) -> str:
    text = re.sub(r'[<>:"/\\|?*\x00-\x1f\']', "", text or "video").strip(" .")
    return (text[:limit] or "video").strip()


def validate_cookies_text(content: str) -> tuple[bool, int, int, str]:
    """Validasi isi file Netscape cookies.txt. Kembalikan (ok, total_entries, yt_entries, message)."""
    if not content or not content.strip():
        return False, 0, 0, "File cookies.txt kosong."
    total = 0
    yt = 0
    for raw_line in content.splitlines():
        line = raw_line.strip()
        if not line or line.startswith("#"):
            continue
        parts = raw_line.split("\t")
        if len(parts) >= 7:
            total += 1
            dom = parts[0].lower()
            if "youtube.com" in dom or "youtu.be" in dom or "google.com" in dom:
                yt += 1
    if total == 0:
        return (
            False, 0, 0,
            "Format file bukan Netscape cookies.txt (baris harus dipisah Tab). "
            "Ekspor dari browser pakai ekstensi 'Get cookies.txt LOCALLY'.",
        )
    if yt == 0:
        return (
            True, total, 0,
            f"Terbaca {total} cookies, tapi belum ada cookies youtube.com. Pastikan buka youtube.com (sudah login) saat mengekspor.",
        )
    return True, total, yt, f"Valid · {yt} cookies YouTube/Google ({total} total)."


def cookies_file_info(path: Path) -> dict:
    if not path.is_file():
        return {"exists": False, "entries": 0, "yt_entries": 0, "size": 0}
    try:
        txt = path.read_text(encoding="utf-8", errors="ignore")
        _, total, yt, _ = validate_cookies_text(txt)
        return {"exists": True, "entries": total, "yt_entries": yt, "size": path.stat().st_size}
    except OSError:
        return {"exists": False, "entries": 0, "yt_entries": 0, "size": 0}


def _test_browser_cookies(browser: str) -> dict:
    if browser not in COOKIES_BROWSERS:
        return {"ok": False, "message": f"Browser tidak dikenal: {browser}"}
    try:
        from yt_dlp.cookies import extract_cookies_from_browser
        jar = extract_cookies_from_browser(browser)
        total, yt = 0, 0
        for c in jar:
            total += 1
            dom = (getattr(c, "domain", "") or "").lower()
            if "youtube.com" in dom or "youtu.be" in dom or "google.com" in dom:
                yt += 1
        if yt == 0:
            return {"ok": False, "message": f"Browser {browser} terbaca ({total} cookies), tapi tidak ada sesi login YouTube."}
        return {"ok": True, "message": f"Berhasil! Terbaca {yt} cookies YouTube/Google dari {browser}."}
    except Exception as e:  # noqa: BLE001
        return {"ok": False, "message": _friendly_browser_cookie_error(_ANSI_RE.sub("", str(e)).strip(), browser)}


def test_cookies_config(mode: str, browser: str, cookies_file: Path) -> dict:
    """Uji apakah cookies (file atau browser) bisa dibaca oleh yt-dlp."""
    if mode == "off":
        return {"ok": True, "message": "Cookies dimatikan (mode default tanpa login)."}
    if mode == "file":
        if not cookies_file.is_file():
            return {"ok": False, "message": "Belum ada file cookies.txt. Unggah file dulu."}
        ok, total, yt, msg = validate_cookies_text(cookies_file.read_text(encoding="utf-8", errors="ignore"))
        return {"ok": ok and yt > 0, "message": msg, "entries": total, "yt_entries": yt}
    if mode == "browser":
        return _test_browser_cookies(browser)
    return {"ok": False, "message": "Mode cookies tidak dikenal."}


def _friendly_browser_cookie_error(raw: str, browser: str) -> str:
    low = raw.lower()
    if any(k in low for k in ("could not copy", "database is locked", "permission", "being used by another process")):
        return (
            f"Browser {browser} sedang mengunci database cookies-nya. Tutup semua jendela {browser} dulu lalu coba lagi, "
            "atau pakai mode Upload file cookies.txt."
        )
    if any(k in low for k in ("dpapi", "decrypt", "app-bound", "keyring", "secretstorage", "v20")):
        return (
            f"Cookies {browser} terenkripsi oleh sistem/browser terbaru sehingga tidak bisa dibaca otomatis. "
            "Pakai Firefox atau ubah ke mode Upload file cookies.txt (paling stabil)."
        )
    if any(k in low for k in ("could not find", "no such file", "not found", "profile")):
        return f"Profil browser {browser} tidak ditemukan di komputer ini. Pilih browser lain atau unggah cookies.txt."
    return f"Gagal baca cookies {browser}: {raw[:240]}"


def _friendly_download_error(raw: str, cookies_mode: str, cookies_browser: str) -> str:
    msg = _ANSI_RE.sub("", raw).replace("ERROR: ", "").strip()
    low = msg.lower()
    if cookies_mode == "browser" and any(
        k in low for k in ("could not copy", "cookie database", "dpapi", "failed to decrypt", "cookiesfrombrowser", "could not find")
    ):
        return _friendly_browser_cookie_error(msg, cookies_browser)
    if any(k in low for k in ("sign in to confirm you're not a bot", "sign in to confirm you’re not a bot", "confirm you're not a bot")):
        import config
        import hardware_profile as hp
        if config.WEB or hp.is_cloud_cpu():
            extra = (
                " Pastikan file cookies.txt masih baru (ekspor ulang saat login YouTube dari browser laptop)."
                if cookies_mode == "file"
                else " Unggah file video langsung lewat UI atau tambahkan file cookies.txt di Pengaturan → Cookies YouTube."
            )
            return "IP server diblokir YouTube (verifikasi anti-bot)." + extra
        extra = (
            " Pastikan file cookies.txt masih baru (ekspor ulang saat login YouTube)."
            if cookies_mode == "file"
            else " Buka Pengaturan → Cookies YouTube (unggah cookies.txt atau pilih browser Firefox), lalu klik Coba lagi. "
                 "Alternatif: matikan VPN/WARP atau unduh video manual lalu pilih file."
        )
        return "YouTube meminta verifikasi login untuk mengunduh dari jaringan ini." + extra
    if "sign in to confirm your age" in low or "login required" in low:
        return (
            "Video ini memerlukan akun YouTube yang login (batas usia / khusus anggota). "
            "Atur Cookies YouTube di Pengaturan lalu klik Coba lagi."
        )
    return f"Download gagal: {msg[:400]}"


def build_format(resolution: str, language: str | None = None) -> str:
    """Bangun selector format yt-dlp yang mengutamakan audio asli (non-dubbing)."""
    max_h = RES_HEIGHT.get(resolution, 1080)
    v = f"bv*[height<={max_h}]"
    fmt_parts = []
    if language in ("id", "en"):
        fmt_parts.append(f"{v}+ba[language^={language}][format_note*=original]")
        fmt_parts.append(f"{v}+ba[language^={language}][format_note!*=?dubbed]")
    fmt_parts.extend([
        f"{v}+ba[format_note*=original]",
        f"{v}+ba[format_note!*=?dubbed]",
        f"{v}+ba",
        f"b[height<={max_h}]",
        "bv*+ba",
        "b",
    ])
    return "/".join(fmt_parts)


def _read_proxy_url() -> str:
    try:
        import db
        return str(db.get_settings().get("proxy_url") or "").strip()
    except Exception:  # noqa: BLE001
        return ""


def _build_ytdlp_opts(work: Path, fmt: str, proxy_url: str, cookies_mode: str, cookies_browser: str,
                      cookies_file: Path | None, hook) -> dict:
    opts = {
        "format": fmt, "merge_output_format": "mp4", "outtmpl": str(work / "source.%(ext)s"),
        "ffmpeg_location": str(BIN), "noplaylist": True, "quiet": True, "no_warnings": True,
        "noprogress": True, "progress_hooks": [hook], "socket_timeout": 30, "retries": 3, "overwrites": True,
    }
    if proxy_url:
        opts["proxy"] = proxy_url
    legacy_cookies = work.parent.parent / "cookies.txt"
    if cookies_mode == "file" and cookies_file and cookies_file.is_file():
        opts["cookiefile"] = str(cookies_file)
    elif cookies_mode == "browser" and cookies_browser in COOKIES_BROWSERS:
        opts["cookiesfrombrowser"] = (cookies_browser,)
    elif legacy_cookies.is_file():
        opts["cookiefile"] = str(legacy_cookies)
    return opts


def _extract_heatmap(info: dict) -> list[dict]:
    heatmap = []
    for h in (info.get("heatmap") or []):
        try:
            s_, e_, v_ = float(h["start_time"]), float(h["end_time"]), float(h["value"])
            if e_ > s_:
                heatmap.append({"s": round(s_, 2), "e": round(e_, 2), "v": round(max(0.0, min(1.0, v_)), 3)})
        except (KeyError, TypeError, ValueError):
            continue
    return heatmap


def _download_with_fallbacks(url: str, work: Path, fmt: str, opts: dict, proxy_url: str,
                             cookies_mode: str, cookies_browser: str, cookies_file: Path | None, job, emit):
    import fetch_fallback
    import yt_dlp
    try:
        with yt_dlp.YoutubeDL(opts) as ydl:
            info = ydl.extract_info(url, download=True)
            return info, Path(ydl.prepare_filename(info)).with_suffix(".mp4")
    except Cancelled:
        raise
    except Exception as primary_err:  # noqa: BLE001
        if job.cancelled.is_set():
            raise Cancelled() from None
        emit("progress", stage="fetch", pct=15.0, detail="Mencoba rotasi client YouTube (cadangan)…")
        res = fetch_fallback.try_client_rotation(url, opts, job)
        if res is None:
            emit("progress", stage="fetch", pct=20.0, detail="Mencoba mesin cadangan yt-dlp.exe…")
            res = fetch_fallback.try_backup_binary(
                url, work, fmt, cookies_mode=cookies_mode, cookies_browser=cookies_browser,
                cookies_file=cookies_file, proxy_url=proxy_url, job=job,
            )
        if res is not None:
            return res
        raise RuntimeError(_friendly_download_error(str(primary_err), cookies_mode, cookies_browser)) from None


def download(url: str, work: Path, resolution: str, job, emit, language: str | None = None,
             cookies_mode: str = "off", cookies_browser: str = "firefox", cookies_file: Path | None = None) -> dict:
    def hook(d):
        if job.cancelled.is_set():
            raise Cancelled()
        if d.get("status") == "downloading":
            total = d.get("total_bytes") or d.get("total_bytes_estimate") or 0
            if total:
                got = d.get("downloaded_bytes", 0)
                emit("progress", stage="fetch", pct=round(got * 100 / total, 1),
                     detail=f"Mengunduh video · {got / 1e6:.0f} dari {total / 1e6:.0f} MB")

    fmt = build_format(resolution, language)
    proxy_url = _read_proxy_url()
    opts = _build_ytdlp_opts(work, fmt, proxy_url, cookies_mode, cookies_browser, cookies_file, hook)
    info, path = _download_with_fallbacks(url, work, fmt, opts, proxy_url, cookies_mode, cookies_browser, cookies_file, job, emit)
    if not path.exists():
        cands = sorted(work.glob("source.*"), key=lambda p: p.stat().st_size, reverse=True)
        if not cands:
            raise RuntimeError("Download selesai tapi file video tidak ditemukan")
        path = cands[0]
    return {"path": path, "title": info.get("title") or "video", "heatmap": _extract_heatmap(info)}
