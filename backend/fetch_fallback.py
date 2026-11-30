"""Mesin Downloader Cadangan Multi-Lapis (yt-dlp client rotation + standalone yt-dlp.exe).

Lapis 1: yt-dlp Python default (+ proxy_url + cookies)
Lapis 2: Rotasi YouTube player_client (android_vr -> tv -> ios -> mweb -> web_embedded)
Lapis 3: Binary standalone yt-dlp.exe independen di %APPDATA%/Klipku/bin/yt-dlp.exe
"""
import subprocess
from pathlib import Path

from config import BIN, DATA, EXE, NO_WINDOW
from proc import Cancelled

BACKUP_BIN = DATA / "bin" / f"yt-dlp{EXE}"
BACKUP_URL = "https://github.com/yt-dlp/yt-dlp/releases/latest/download/yt-dlp.exe" if EXE else "https://github.com/yt-dlp/yt-dlp/releases/latest/download/yt-dlp"
CLIENT_PROFILES = (
    ("android_vr",),
    ("tv",),
    ("ios",),
    ("mweb",),
    ("web_embedded",),
)


def _bin_version(path: Path) -> str | None:
    if not path.is_file():
        return None
    try:
        r = subprocess.run([str(path), "--version"], capture_output=True, text=True, timeout=10, creationflags=NO_WINDOW)
        return r.stdout.strip().splitlines()[0] if r.returncode == 0 and r.stdout.strip() else None
    except Exception:  # noqa: BLE001
        return None


def backup_status() -> dict:
    py_ver = None
    try:
        import yt_dlp.version as v
        py_ver = v.__version__
    except Exception:  # noqa: BLE001
        pass
    bin_ver = _bin_version(BACKUP_BIN)
    return {
        "python_version": py_ver,
        "backup_installed": bool(bin_ver),
        "backup_version": bin_ver,
        "backup_path": str(BACKUP_BIN),
        "client_rotation": [c[0] for c in CLIENT_PROFILES],
    }


def install_backup_binary() -> dict:
    """Unduh binary standalone yt-dlp.exe resmi dari GitHub Releases ke folder data lokal."""
    import httpx
    BACKUP_BIN.parent.mkdir(parents=True, exist_ok=True)
    tmp = BACKUP_BIN.with_suffix(".part")
    try:
        with httpx.stream("GET", BACKUP_URL, follow_redirects=True, timeout=120.0) as resp:
            resp.raise_for_status()
            with open(tmp, "wb") as f:
                for chunk in resp.iter_bytes(chunk_size=131072):
                    if chunk:
                        f.write(chunk)
        ver = _bin_version(tmp)
        if not ver:
            raise RuntimeError("Binary yt-dlp cadangan gagal diverifikasi (--version).")
        tmp.replace(BACKUP_BIN)
        return {"ok": True, **backup_status()}
    except Exception:
        tmp.unlink(missing_ok=True)
        raise


def try_client_rotation(url: str, base_opts: dict, job) -> tuple[dict, Path] | None:
    """Lapis 2: coba rotasi player_client YouTube via yt-dlp Python."""
    import yt_dlp
    for clients in CLIENT_PROFILES:
        if job.cancelled.is_set():
            raise Cancelled()
        opts = {**base_opts, "extractor_args": {"youtube": {"player_client": list(clients)}}}
        try:
            with yt_dlp.YoutubeDL(opts) as ydl:
                info = ydl.extract_info(url, download=True)
                return info, Path(ydl.prepare_filename(info)).with_suffix(".mp4")
        except Cancelled:
            raise
        except Exception:  # noqa: BLE001
            if job.cancelled.is_set():
                raise Cancelled() from None
            continue
    return None


def _build_backup_cmd(url: str, work: Path, fmt: str, cookies_mode: str, cookies_browser: str,
                      cookies_file: Path | None, proxy_url: str) -> list[str]:
    cmd = [
        str(BACKUP_BIN), "--no-playlist", "--merge-output-format", "mp4",
        "--ffmpeg-location", str(BIN), "-f", fmt, "-o", str(work / "source.%(ext)s"),
        "--extractor-args", "youtube:player_client=android_vr,tv,web",
        "--print", "after_move:%(title)s", "--no-warnings",
    ]
    if proxy_url:
        cmd.extend(["--proxy", proxy_url])
    if cookies_mode == "file" and cookies_file and cookies_file.is_file():
        cmd.extend(["--cookies", str(cookies_file)])
    elif cookies_mode == "browser" and cookies_browser:
        cmd.extend(["--cookies-from-browser", cookies_browser])
    cmd.append(url)
    return cmd


def try_backup_binary(
    url: str, work: Path, fmt: str, *, cookies_mode: str = "off", cookies_browser: str = "firefox",
    cookies_file: Path | None = None, proxy_url: str = "", job=None,
) -> tuple[dict, Path] | None:
    """Lapis 3: jalankan binary standalone yt-dlp.exe cadangan jika terpasang."""
    if not BACKUP_BIN.is_file():
        return None
    if job and job.cancelled.is_set():
        raise Cancelled()
    cmd = _build_backup_cmd(url, work, fmt, cookies_mode, cookies_browser, cookies_file, proxy_url)
    r = subprocess.run(cmd, capture_output=True, text=True, timeout=600, creationflags=NO_WINDOW)
    if job and job.cancelled.is_set():
        raise Cancelled()
    if r.returncode != 0:
        return None
    cands = sorted(work.glob("source.*"), key=lambda p: p.stat().st_size, reverse=True)
    if not cands:
        return None
    title = (r.stdout.strip().splitlines()[-1] if r.stdout.strip() else "video")[:120]
    return {"title": title, "heatmap": []}, cands[0]
