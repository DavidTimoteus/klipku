"""ResourceManager: Lease lock untuk mencegah kontensi VRAM 6 GB & RAM 12 GB.

Menjamin beban GPU berat (Whisper CUDA, Qwen3-4B llama-server, NVENC encode)
dan ONNX cutout tidak saling bertabrakan / OOM secara bersamaan.
"""
from contextlib import contextmanager
import threading
import time

SLOTS = {
    "gpu_compute": 1,  # Eksklusif: Whisper GPU / NVENC / Offline LLM
    "onnx_cutout": 1,  # Eksklusif: sesi onnxruntime CPU
    "download": 2,     # Maks 2 unduhan paralel
}

_lock = threading.Lock()
_cond = threading.Condition(_lock)
_active: dict[str, list[dict]] = {k: [] for k in SLOTS}


def _evict_offline_llm_if_needed(slot: str, owner: str, evict_llm: bool):
    if not (evict_llm and slot == "gpu_compute" and not owner.startswith("offline_llm")):
        return
    try:
        import offline_llm
        if offline_llm.is_healthy():
            offline_llm.stop()
    except Exception:  # noqa: BLE001
        pass


@contextmanager
def acquire(slot: str, owner: str, *, evict_llm: bool = False, timeout_s: float = 300.0):
    """Ambil lease slot resource secara thread-safe dengan timeout jelas."""
    if slot not in SLOTS:
        raise ValueError(f"Slot resource tidak dikenal: {slot}")
    cap = SLOTS[slot]
    entry = {"owner": owner, "since": time.time(), "thread": threading.current_thread().name}
    deadline = time.time() + max(0.5, float(timeout_s))
    with _cond:
        while len(_active[slot]) >= cap:
            rem = deadline - time.time()
            if rem <= 0:
                holders = ", ".join(x["owner"] for x in _active[slot])
                raise TimeoutError(f"Resource '{slot}' sedang sibuk ({holders}); timeout setelah {timeout_s:.1f}s.")
            _cond.wait(timeout=min(0.5, rem))
        _active[slot].append(entry)
    try:
        _evict_offline_llm_if_needed(slot, owner, evict_llm)
        yield entry
    finally:
        with _cond:
            if entry in _active[slot]:
                _active[slot].remove(entry)
            _cond.notify_all()


def snapshot() -> dict:
    """Laporan real-time penggunaan resource untuk telemetry API & UI."""
    now_ = time.time()
    with _lock:
        return {
            slot: {
                "capacity": cap,
                "in_use": len(_active[slot]),
                "holders": [
                    {"owner": x["owner"], "elapsed_s": round(now_ - x["since"], 1)}
                    for x in _active[slot]
                ],
            }
            for slot, cap in SLOTS.items()
        }
