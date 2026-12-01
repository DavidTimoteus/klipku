"""Manajer LLM Offline On-Demand (llama-server CUDA + GGUF portabel via model_manager).

Nyala otomatis saat dibutuhkan (primary maupun fallback) lalu auto-unload setelah idle
agar RAM 12 GB & VRAM 6 GB tetap lega saat Klipku tidak sedang memanggil AI.
"""
import atexit
import os
import subprocess
import threading
import time
from pathlib import Path

import httpx

import hardware_profile as hp
import model_manager
from config import MODELS_DIR, NO_WINDOW

PORT = int(os.environ.get("KLIPKU_OFFLINE_PORT", "20268"))
IDLE_SECONDS = 180

_lock = threading.Lock()
_proc: subprocess.Popen | None = None
_active_model: str | None = None
_last_used: float = 0.0
_reaper_started = False


def available() -> tuple[bool, str]:
    """Cek apakah LLM offline diizinkan oleh profil hardware aktif."""
    if hp.is_cloud_cpu():
        reason = hp.current().get("disabled_features", {}).get(
            "offline_llm",
            "Profil cloud-cpu: LLM offline dinonaktifkan.",
        )
        return False, reason
    return True, "ok"


def resolve_bin_path() -> Path | None:
    return model_manager.resolve_model_file("llama-bin/llama-server.exe", "llama-bin/llama-server")


def list_models() -> list[Path]:
    return model_manager.list_gguf_models()


def find_model(preferred: str | None = None) -> Path | None:
    ggufs = list_models()
    if not ggufs:
        return None
    if preferred:
        low = preferred.lower()
        hit = next((f for f in ggufs if low in f.name.lower()), None)
        if hit:
            return hit
    qwen = next((f for f in ggufs if "qwen3" in f.name.lower()), None)
    return qwen or ggufs[0]


def is_healthy() -> bool:
    try:
        r = httpx.get(f"http://127.0.0.1:{PORT}/health", timeout=1.5)
        return r.status_code == 200
    except Exception:  # noqa: BLE001
        return False


def _wait_ready(proc: subprocess.Popen, timeout_s: float = 45.0) -> bool:
    deadline = time.time() + timeout_s
    while time.time() < deadline:
        if proc.poll() is not None:
            return False
        if is_healthy():
            return True
        time.sleep(0.6)
    return False


def _spawn(bin_path: Path, gguf: Path, extra_flags: list[str]) -> subprocess.Popen:
    cmd = [
        str(bin_path), "-m", str(gguf),
        "--host", "127.0.0.1", "--port", str(PORT),
        "-ngl", "99", "-c", "8192", "--parallel", "1", "--no-webui",
        *extra_flags,
    ]
    extra = {"start_new_session": True} if os.name != "nt" else {}
    return subprocess.Popen(
        cmd, cwd=str(bin_path.parent),
        stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
        creationflags=NO_WINDOW,
        **extra,
    )


def _terminate_proc(p: subprocess.Popen | None):
    if p is None or p.poll() is not None:
        return
    try:
        p.terminate()
        p.wait(timeout=5)
    except Exception:  # noqa: BLE001
        import proc as proc_mod
        proc_mod.kill_process_tree(p)


def _idle_reaper():
    while True:
        time.sleep(20)
        with _lock:
            if _proc is not None and _proc.poll() is None and (time.time() - _last_used) > IDLE_SECONDS:
                _terminate_proc(_proc)
                _clear_proc_locked()


def _clear_proc_locked():
    global _proc, _active_model
    _proc = None
    _active_model = None


def _start_reaper_once():
    global _reaper_started
    if not _reaper_started:
        _reaper_started = True
        threading.Thread(target=_idle_reaper, name="klipku-offline-reaper", daemon=True).start()


def ensure_running(model_name: str | None = None) -> bool:
    """Pastikan llama-server aktif dan siap (HTTP 200 /health) secara sinkron."""
    global _proc, _active_model, _last_used
    ok, _ = available()
    if not ok:
        return False
    with _lock:
        _last_used = time.time()
        if is_healthy():
            return True
        bin_path = resolve_bin_path()
        gguf = find_model(model_name)
        if bin_path is None or gguf is None:
            return False
        _terminate_proc(_proc)
        _clear_proc_locked()
        for flags in (["--reasoning-budget", "0"], []):
            p = _spawn(bin_path, gguf, flags)
            if _wait_ready(p, 45.0):
                _proc = p
                _active_model = gguf.name
                _last_used = time.time()
                _start_reaper_once()
                return True
            _terminate_proc(p)
        return False


def stop():
    """Matikan llama-server secara bersih untuk membebaskan RAM & VRAM."""
    with _lock:
        _terminate_proc(_proc)
        _clear_proc_locked()


def status() -> dict:
    ok, reason = available()
    bin_path = resolve_bin_path()
    ggufs = list_models()
    return {
        "installed": ok and bin_path is not None and bool(ggufs),
        "binary_exists": bin_path is not None,
        "running": False if not ok else is_healthy(),
        "disabled": not ok,
        "disabled_reason": None if ok else reason,
        "port": PORT,
        "active_model": _active_model or (ggufs[0].name if ggufs else None),
        "models": [f.name for f in ggufs],
        "models_dir": str(MODELS_DIR),
    }


atexit.register(stop)
