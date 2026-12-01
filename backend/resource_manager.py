"""ResourceManager: Lease lock untuk mencegah kontensi VRAM/GPU, CPU berat, dan RAM.

Menjamin beban GPU berat (Whisper CUDA, Qwen3-4B llama-server, NVENC encode),
beban CPU berat pada profil cloud-cpu (Whisper CPU, libx264, tracking, cutout),
serta unduhan paralel tidak saling bertabrakan atau memicu OOM killer.
"""
from contextlib import contextmanager
from pathlib import Path
import shutil
import threading
import time

import hardware_profile as hp

SLOTS = {
    "gpu_compute": 1,  # Eksklusif: Whisper GPU / NVENC / Offline LLM
    "cpu_heavy": 1,    # Eksklusif: 1 pekerjaan CPU berat pada satu waktu (cloud-cpu)
    "onnx_cutout": 1,  # Eksklusif: sesi onnxruntime CPU
    "download": 2,     # Maks 2 unduhan paralel (1 pada cloud-cpu)
}

_lock = threading.Lock()
_cond = threading.Condition(_lock)
_active: dict[str, list[dict]] = {k: [] for k in SLOTS}


def slot_capacity(slot: str) -> int:
    if slot not in SLOTS:
        raise ValueError(f"Slot resource tidak dikenal: {slot}")
    if slot == "download":
        return int(hp.defaults().get("download_concurrency", SLOTS["download"]))
    return SLOTS[slot]


def require_ram(min_mb: int, purpose: str) -> int:
    """Gagal cepat dengan pesan jelas jika RAM tersedia (host & cgroup) kurang dari kebutuhan."""
    have = hp.available_ram_mb()
    if have > 0 and have < min_mb:
        raise RuntimeError(
            f"RAM tersedia {have} MB, {purpose} butuh sekitar {min_mb} MB. "
            "Tutup aplikasi lain, tambahkan swap, atau pakai transkrip online (YouTube VTT / Groq)."
        )
    return have


def require_disk_space(path: Path | str, min_free_mb: int, purpose: str) -> int:
    """Gagal cepat sebelum upload/render jika ruang disk tersisa kurang dari batas aman."""
    target = Path(path)
    probe = target if target.exists() else target.parent
    while not probe.exists() and probe != probe.parent:
        probe = probe.parent
    try:
        free_mb = int(shutil.disk_usage(probe).free // (1024 * 1024))
    except OSError:
        return 0
    if free_mb < min_free_mb:
        raise RuntimeError(
            f"Ruang disk tersisa {free_mb} MB di {probe}, {purpose} butuh minimal {min_free_mb} MB bebas. "
            "Hapus klip lama (Clear Temp) atau kosongkan disk terlebih dahulu."
        )
    return free_mb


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
    cap = slot_capacity(slot)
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


@contextmanager
def acquire_heavy(owner: str, *, prefer_slot: str = "gpu_compute", evict_llm: bool = False, timeout_s: float = 300.0):
    """Ambil slot berat sesuai profil aktif: 'cpu_heavy' pada cloud-cpu, atau prefer_slot pada desktop."""
    slot = "cpu_heavy" if hp.defaults().get("use_cpu_heavy_slot") else prefer_slot
    with acquire(slot, owner, evict_llm=(evict_llm and slot == "gpu_compute"), timeout_s=timeout_s) as lease:
        yield lease


def snapshot() -> dict:
    """Laporan real-time penggunaan resource untuk telemetry API & UI."""
    now_ = time.time()
    with _lock:
        return {
            slot: {
                "capacity": slot_capacity(slot),
                "in_use": len(_active[slot]),
                "holders": [
                    {"owner": x["owner"], "elapsed_s": round(now_ - x["since"], 1)}
                    for x in _active[slot]
                ],
            }
            for slot in SLOTS
        }
