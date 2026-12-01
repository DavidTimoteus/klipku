"""Manajer Path & Unduhan Model Portabel (%APPDATA%\\Klipku\\models + env KLIPKU_MODELS_DIR).

Menghilangkan hardcode path mesin lokal (X:\\KlipkuModels) sambil tetap mendeteksi
instalasi lokal lama sebagai fallback sekunder bila direktori tersebut ada di disk.
"""
import hashlib
import json
import secrets
import threading
from pathlib import Path

from config import LEGACY_MODELS_DIR, MODELS_DIR, YUNET

_LOCK_FILE = Path(__file__).resolve().parent.parent / "assets.lock.json"


def load_assets_lock() -> dict:
    """Baca kamus assets dari assets.lock.json (untuk verifikasi SHA-256 model & font)."""
    try:
        if _LOCK_FILE.is_file():
            return (json.loads(_LOCK_FILE.read_text(encoding="utf-8")) or {}).get("assets") or {}
    except (OSError, ValueError):
        pass
    return {}


_ASSET_LOCK = load_assets_lock()
SILUETA_URL = (_ASSET_LOCK.get("silueta_onnx") or {}).get(
    "url", "https://github.com/danielgatis/rembg/releases/download/v0.0.0/silueta.onnx"
)
SILUETA_SHA256 = (_ASSET_LOCK.get("silueta_onnx") or {}).get(
    "sha256", "75da6c8d2f8096ec743d071951be73b4a8bc7b3e51d9a6625d63644f90ffeedb"
)
YUNET_SHA256 = (_ASSET_LOCK.get("yunet_face_onnx") or {}).get(
    "sha256", "8f2383e4dd3cfbb4553ea8718107fc0423210dc964f9f4280604804ed2552fa4"
)
SILUETA_MIN_BYTES = 20 * 1024 * 1024
SILUETA_MAX_BYTES = 80 * 1024 * 1024

_dl_lock = threading.Lock()
_states: dict[str, dict] = {}


def search_roots() -> list[Path]:
    """Urutan pencarian model: path portabel dulu, baru fallback legacy lokal jika ada."""
    roots = [MODELS_DIR]
    if LEGACY_MODELS_DIR and LEGACY_MODELS_DIR != MODELS_DIR and LEGACY_MODELS_DIR.exists():
        roots.append(LEGACY_MODELS_DIR)
    return roots


def resolve_model_file(*rel_candidates: str) -> Path | None:
    for root in search_roots():
        for rel in rel_candidates:
            p = root / rel
            if p.is_file():
                return p
    return None


def resolve_model_dir(*rel_candidates: str) -> Path | None:
    for root in search_roots():
        for rel in rel_candidates:
            p = root / rel
            if p.is_dir():
                return p
    return None


def list_gguf_models() -> list[Path]:
    found: dict[str, Path] = {}
    for root in search_roots():
        for sub in (root / "llm", root):
            if not sub.is_dir():
                continue
            for f in sorted(sub.glob("*.gguf")):
                found.setdefault(f.name.lower(), f)
    return list(found.values())


def _set_state(key: str, state: str, *, pct: int = 0, error: str | None = None, path: str | None = None):
    with _dl_lock:
        _states[key] = {"state": state, "pct": pct, "error": error, "path": path}


def _get_state(key: str, ready_path: Path | None) -> dict:
    with _dl_lock:
        st = dict(_states.get(key) or {})
    if st.get("state") in ("downloading", "verifying"):
        return st
    if ready_path and ready_path.is_file():
        return {"state": "ready", "pct": 100, "error": None, "path": str(ready_path)}
    if st.get("state") == "failed":
        return st
    return {"state": "not_installed", "pct": 0, "error": None, "path": None}


def verify_file_sha256(path: Path, expected_sha256: str | None) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(131072), b""):
            h.update(chunk)
    actual = h.hexdigest().lower()
    if expected_sha256:
        exp = expected_sha256.strip().lower()
        if len(exp) != 64 or not secrets.compare_digest(actual, exp):
            raise RuntimeError(f"Checksum SHA-256 tidak cocok (diharapkan {exp[:12]}..., didapat {actual[:12]}...).")
    return actual


def _download_silueta_bytes(url: str, tmp: Path) -> int:
    import httpx
    total = 0
    with httpx.stream("GET", url, follow_redirects=True, timeout=120.0) as r:
        r.raise_for_status()
        content_len = int(r.headers.get("content-length") or 0)
        with open(tmp, "wb") as f:
            for chunk in r.iter_bytes(chunk_size=131072):
                if not chunk:
                    continue
                total += len(chunk)
                if total > SILUETA_MAX_BYTES:
                    raise RuntimeError("Ukuran silueta.onnx melebihi batas aman 80 MB.")
                f.write(chunk)
                if content_len > 0:
                    _set_state("silueta_onnx", "downloading", pct=min(95, int(total * 95 / content_len)))
    return total


def install_silueta_sync(url: str = SILUETA_URL, expected_sha256: str | None = SILUETA_SHA256) -> dict:
    """Unduh & verifikasi SHA-256 model silueta.onnx ke folder portabel %APPDATA%\\Klipku\\models\\rembg."""
    dest = MODELS_DIR / "rembg" / "silueta.onnx"
    dest.parent.mkdir(parents=True, exist_ok=True)
    tmp = dest.with_suffix(".onnx.part")
    _set_state("silueta_onnx", "downloading", pct=1)
    try:
        total = _download_silueta_bytes(url, tmp)
        if total < SILUETA_MIN_BYTES and not expected_sha256:
            raise RuntimeError("File silueta.onnx terlalu kecil / terpotong.")
        _set_state("silueta_onnx", "verifying", pct=98)
        digest = verify_file_sha256(tmp, expected_sha256)
        tmp.replace(dest)
        _set_state("silueta_onnx", "ready", pct=100, path=str(dest))
        return {"ok": True, "state": "ready", "path": str(dest), "sha256": digest}
    except Exception as exc:
        tmp.unlink(missing_ok=True)
        _set_state("silueta_onnx", "failed", pct=0, error=str(exc))
        raise


def start_install_silueta() -> dict:
    cur = _get_state("silueta_onnx", resolve_model_file("rembg/silueta.onnx", "rembg/u2netp.onnx"))
    if cur["state"] in ("downloading", "verifying"):
        return cur
    threading.Thread(target=lambda: _safe_bg_install(), name="klipku-dl-silueta", daemon=True).start()
    return {"state": "downloading", "pct": 1, "error": None, "path": None}


def _safe_bg_install():
    try:
        install_silueta_sync()
    except Exception:  # noqa: BLE001
        pass


def catalog_status() -> dict:
    silueta = resolve_model_file("rembg/silueta.onnx", "rembg/u2netp.onnx")
    llama_bin = resolve_model_file("llama-bin/llama-server.exe", "llama-bin/llama-server")
    ggufs = list_gguf_models()
    return {
        "models_dir": str(MODELS_DIR),
        "search_roots": [str(p) for p in search_roots()],
        "silueta_onnx": _get_state("silueta_onnx", silueta),
        "yunet_face": {
            "state": "ready" if YUNET.is_file() else "not_installed",
            "path": str(YUNET) if YUNET.is_file() else None,
        },
        "offline_llm": {
            "state": "ready" if (llama_bin and ggufs) else "not_installed",
            "binary_path": str(llama_bin) if llama_bin else None,
            "models": [f.name for f in ggufs],
        },
    }
