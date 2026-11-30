"""Mesin Downloader Cadangan Multi-Lapis (yt-dlp client rotation + standalone yt-dlp.exe).

Lapis 1: yt-dlp Python default (+ proxy_url + cookies)
Lapis 2: Rotasi YouTube player_client (android_vr -> tv -> ios -> mweb -> web_embedded)
Lapis 3: Binary standalone yt-dlp.exe independen di %APPDATA%/Klipku/bin/yt-dlp.exe
         dengan verifikasi kriptografis SHA-256 (SHA2-256SUMS dari tag rilis eksak)
         SEBELUM eksekusi atau penggantian atomik.
"""
import hashlib
import re
import subprocess
from pathlib import Path

from config import BIN, DATA, EXE, NO_WINDOW
from proc import Cancelled

BACKUP_BIN = DATA / "bin" / f"yt-dlp{EXE}"
BACKUP_ASSET = f"yt-dlp{EXE}"
RELEASES_API = "https://api.github.com/repos/yt-dlp/yt-dlp/releases/latest"
MAX_BIN_BYTES = 64 * 1024 * 1024  # 64 MB batas aman
CLIENT_PROFILES = (
    ("android_vr",),
    ("tv",),
    ("ios",),
    ("mweb",),
    ("web_embedded",),
)
_SHA256_RE = re.compile(r"^([0-9a-fA-F]{64})\s+\*?(.+?)\s*$")


def _bin_version(path: Path) -> str | None:
    if not path.is_file():
        return None
    try:
        r = subprocess.run([str(path), "--version"], capture_output=True, text=True, timeout=10, creationflags=NO_WINDOW)
        return r.stdout.strip().splitlines()[0] if r.returncode == 0 and r.stdout.strip() else None
    except Exception:  # noqa: BLE001
        return None


def parse_sha256sums(sums_text: str, asset_name: str) -> str | None:
    """Ambil digest SHA-256 hex untuk asset_name dari isi berkas SHA2-256SUMS resmi."""
    want = asset_name.strip().lower()
    for line in (sums_text or "").splitlines():
        m = _SHA256_RE.match(line.strip())
        if not m:
            continue
        fname = Path(m.group(2).strip()).name.lower()
        if fname == want:
            return m.group(1).lower()
    return None


def compute_sha256(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(131072), b""):
            h.update(chunk)
    return h.hexdigest().lower()


def verify_sha256_file(path: Path, expected_hex: str) -> bool:
    """Verifikasi digest SHA-256 berkas secara konstan-waktu."""
    import secrets
    exp = (expected_hex or "").strip().lower()
    if len(exp) != 64:
        return False
    actual = compute_sha256(path)
    return secrets.compare_digest(actual, exp)


def _resolve_release_assets() -> tuple[str, str, str]:
    """Resolve tag rilis eksak, URL binary, dan URL SHA2-256SUMS dari GitHub Releases API."""
    import httpx
    r = httpx.get(RELEASES_API, headers={"Accept": "application/vnd.github+json"}, follow_redirects=True, timeout=20.0)
    r.raise_for_status()
    data = r.json()
    tag = str(data.get("tag_name") or "").strip()
    assets = {str(a.get("name") or ""): str(a.get("browser_download_url") or "") for a in (data.get("assets") or [])}
    bin_url = assets.get(BACKUP_ASSET)
    sums_url = assets.get("SHA2-256SUMS")
    if not tag or not bin_url or not sums_url:
        raise RuntimeError("Metadata rilis yt-dlp (binary atau SHA2-256SUMS) tidak lengkap.")
    return tag, bin_url, sums_url


def _stream_download_verified(bin_url: str, expected_sha: str, tmp: Path) -> str:
    import httpx
    import secrets
    h = hashlib.sha256()
    total = 0
    with httpx.stream("GET", bin_url, follow_redirects=True, timeout=120.0) as resp:
        resp.raise_for_status()
        with open(tmp, "wb") as f:
            for chunk in resp.iter_bytes(chunk_size=131072):
                if not chunk:
                    continue
                total += len(chunk)
                if total > MAX_BIN_BYTES:
                    raise RuntimeError(f"Ukuran binary melebihi batas aman ({MAX_BIN_BYTES // (1024 * 1024)} MB).")
                f.write(chunk)
                h.update(chunk)
    actual = h.hexdigest().lower()
    if total == 0 or not secrets.compare_digest(actual, expected_sha.lower()):
        raise RuntimeError(f"Verifikasi SHA-256 gagal! Diharapkan {expected_sha[:12]}..., didapat {actual[:12]}...")
    return actual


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
        "sha256_verified": bool(bin_ver),
        "client_rotation": [c[0] for c in CLIENT_PROFILES],
    }


def install_backup_binary() -> dict:
    """Unduh binary standalone yt-dlp.exe dari tag rilis eksak, verifikasi SHA-256 DULU baru eksekusi."""
    import httpx
    BACKUP_BIN.parent.mkdir(parents=True, exist_ok=True)
    tmp = BACKUP_BIN.with_suffix(".part")
    try:
        tag, bin_url, sums_url = _resolve_release_assets()
        sums_resp = httpx.get(sums_url, follow_redirects=True, timeout=20.0)
        sums_resp.raise_for_status()
        expected_sha = parse_sha256sums(sums_resp.text, BACKUP_ASSET)
        if not expected_sha:
            raise RuntimeError(f"Checksum SHA-256 untuk {BACKUP_ASSET} tidak ditemukan di rilis {tag}.")
        actual_sha = _stream_download_verified(bin_url, expected_sha, tmp)
        # Baru boleh dijalankan SETELAH digest SHA-256 cocok 100%
        ver = _bin_version(tmp)
        if not ver:
            raise RuntimeError("Binary yt-dlp cadangan gagal diverifikasi (--version).")
        tmp.replace(BACKUP_BIN)
        return {"ok": True, "release_tag": tag, "sha256": actual_sha, **backup_status()}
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
    try:
        out = job.run(cmd, timeout=600, cwd=work) if job else subprocess.run(cmd, capture_output=True, text=True, timeout=600, creationflags=NO_WINDOW).stdout
        cand = next((p for p in sorted(work.glob("source.*")) if p.suffix.lower() in (".mp4", ".mkv", ".webm", ".mov")), None)
        if cand and cand.is_file():
            title = (out or "").strip().splitlines()[-1] if (out or "").strip() else cand.stem
            return {"title": title, "id": ""}, cand
    except Cancelled:
        raise
    except Exception:  # noqa: BLE001
        return None
    return None
