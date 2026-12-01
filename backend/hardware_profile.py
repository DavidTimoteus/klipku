"""Deteksi perangkat keras dan profil eksekusi (desktop-gpu / desktop-cpu / cloud-cpu).

Modul leaf (hanya stdlib Python) agar dapat diimpor aman di awal startup
sebelum NumPy / OpenCV / ONNX Runtime ter-import tanpa risiko circular import.
"""
from __future__ import annotations

import ctypes
import os
from pathlib import Path
import shutil

VALID_PROFILES = ("desktop-gpu", "desktop-cpu", "cloud-cpu")
THREAD_ENV_VARS = (
    "OMP_NUM_THREADS",
    "OPENBLAS_NUM_THREADS",
    "MKL_NUM_THREADS",
    "NUMEXPR_NUM_THREADS",
)

_CACHED_CUDA: bool | None = None
_PROFILE: dict | None = None


def parse_cgroup_v2_cpu_max(text: str) -> float | None:
    """Parse isi /sys/fs/cgroup/cpu.max (mis. '150000 100000' -> 1.5, 'max 100000' -> None)."""
    parts = (text or "").strip().split()
    if len(parts) < 2 or parts[0] == "max":
        return None
    try:
        quota = int(parts[0])
        period = int(parts[1])
        if quota > 0 and period > 0:
            return round(quota / period, 3)
    except ValueError:
        pass
    return None


def _cgroup_cpu_quota() -> float | None:
    if os.name == "nt":
        return None
    v2 = Path("/sys/fs/cgroup/cpu.max")
    try:
        if v2.is_file():
            q = parse_cgroup_v2_cpu_max(v2.read_text(encoding="utf-8", errors="ignore"))
            if q is not None:
                return q
    except OSError:
        pass
    # Fallback cgroup v1
    try:
        q_p = Path("/sys/fs/cgroup/cpu/cpu.cfs_quota_us")
        p_p = Path("/sys/fs/cgroup/cpu/cpu.cfs_period_us")
        if q_p.is_file() and p_p.is_file():
            quota = int(q_p.read_text().strip())
            period = int(p_p.read_text().strip())
            if quota > 0 and period > 0:
                return round(quota / period, 3)
    except (OSError, ValueError):
        pass
    return None


def effective_cpus() -> float:
    """Jumlah core efektif: KLIPKU_CPU_LIMIT > min(visible_cpus, cgroup_quota)."""
    env = (os.environ.get("KLIPKU_CPU_LIMIT") or "").strip()
    if env:
        try:
            return round(max(0.5, float(env)), 3)
        except ValueError:
            pass
    try:
        visible = float(len(os.sched_getaffinity(0)))
    except (AttributeError, OSError):
        visible = float(os.cpu_count() or 1)
    quota = _cgroup_cpu_quota()
    return round(min(visible, quota), 3) if quota is not None else round(visible, 3)


def parse_proc_meminfo_available_mb(text: str) -> int:
    """Parse MemAvailable dari /proc/meminfo dalam satuan MB."""
    for line in (text or "").splitlines():
        if line.startswith("MemAvailable:"):
            parts = line.split()
            if len(parts) >= 2 and parts[1].isdigit():
                return int(parts[1]) // 1024
    return 0


def _windows_available_ram_mb() -> int:
    class _MemStatusEx(ctypes.Structure):
        _fields_ = [
            ("dwLength", ctypes.c_ulong),
            ("dwMemoryLoad", ctypes.c_ulong),
            ("ullTotalPhys", ctypes.c_ulonglong),
            ("ullAvailPhys", ctypes.c_ulonglong),
            ("ullTotalPageFile", ctypes.c_ulonglong),
            ("ullAvailPageFile", ctypes.c_ulonglong),
            ("ullTotalVirtual", ctypes.c_ulonglong),
            ("ullAvailVirtual", ctypes.c_ulonglong),
            ("ullAvailExtendedVirtual", ctypes.c_ulonglong),
        ]

    try:
        st = _MemStatusEx()
        st.dwLength = ctypes.sizeof(_MemStatusEx)
        if ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(st)):
            return int(st.ullAvailPhys // (1024 * 1024))
    except Exception:  # noqa: BLE001
        pass
    return 0


def available_ram_mb() -> int:
    """RAM tersedia saat ini (MB). Mendukung override KLIPKU_SIMULATE_RAM_MB untuk uji otomatis."""
    sim = (os.environ.get("KLIPKU_SIMULATE_RAM_MB") or "").strip()
    if sim:
        try:
            return max(0, int(sim))
        except ValueError:
            pass
    if os.name == "nt":
        return _windows_available_ram_mb()
    try:
        return parse_proc_meminfo_available_mb(Path("/proc/meminfo").read_text(encoding="utf-8", errors="ignore"))
    except OSError:
        return 0


def has_cuda() -> bool:
    """Deteksi cepat ketersediaan GPU NVIDIA CUDA (tanpa mengimpor library berat)."""
    global _CACHED_CUDA
    if (os.environ.get("KLIPKU_FORCE_NO_GPU") or "").strip() == "1":
        return False
    if _CACHED_CUDA is not None:
        return _CACHED_CUDA
    found = Path("/dev/nvidia0").exists() or (shutil.which("nvidia-smi") is not None)
    _CACHED_CUDA = bool(found)
    return _CACHED_CUDA


def _profile_defaults(name: str, threads: int) -> dict:
    if name == "cloud-cpu":
        return {
            "resolution": "720p",
            "subtitle_engine": "ass_v2",
            "transcribe_mode": "online",
            "whisper_model": "small",
            "gpu_encode": False,
            "x264_preset": "veryfast",
            "x264_crf": 23,
            "x264_threads": threads,
            "tracking_fps": 4,
            "tracking_width": 480,
            "download_concurrency": 1,
            "use_cpu_heavy_slot": True,
            "whisper_batched": False,
            "whisper_idle_s": 180,
            "onnx_idle_s": 120,
            "ffmpeg_nice": 10,
        }
    if name == "desktop-cpu":
        return {
            "resolution": "1080p",
            "subtitle_engine": "gloss_v2",
            "transcribe_mode": "online",
            "whisper_model": "small",
            "gpu_encode": False,
            "x264_preset": "veryfast",
            "x264_crf": 20,
            "x264_threads": threads,
            "tracking_fps": 6,
            "tracking_width": 640,
            "download_concurrency": 2,
            "use_cpu_heavy_slot": False,
            "whisper_batched": True,
            "whisper_idle_s": 0,
            "onnx_idle_s": 0,
            "ffmpeg_nice": 0,
        }
    return {
        "resolution": "1080p",
        "subtitle_engine": "gloss_v2",
        "transcribe_mode": "online",
        "whisper_model": "small",
        "gpu_encode": True,
        "x264_preset": "veryfast",
        "x264_crf": 19,
        "x264_threads": 0,
        "tracking_fps": 8,
        "tracking_width": 640,
        "download_concurrency": 2,
        "use_cpu_heavy_slot": False,
        "whisper_batched": True,
        "whisper_idle_s": 0,
        "onnx_idle_s": 0,
        "ffmpeg_nice": 0,
    }


def _profile_disabled_features(name: str) -> dict:
    if name == "cloud-cpu":
        return {
            "offline_llm": "Profil Cloud CPU Hemat: LLM offline (Qwen3-4B) dinonaktifkan agar tidak OOM.",
            "whisper_turbo": "Profil Cloud CPU Hemat: Whisper Large v3 Turbo dinonaktifkan (gunakan VTT/Groq atau Whisper Small).",
            "nvenc": "Profil Cloud CPU Hemat: Tanpa GPU CUDA/NVENC; menggunakan libx264 veryfast.",
        }
    if name == "desktop-cpu":
        return {
            "nvenc": "Tidak ada GPU NVIDIA CUDA; menggunakan encoder CPU libx264.",
        }
    return {}


def _profile_label(name: str) -> str:
    return {
        "cloud-cpu": "Cloud CPU Hemat",
        "desktop-cpu": "Desktop CPU",
        "desktop-gpu": "Desktop GPU",
    }.get(name, name)


def detect(force_profile: str | None = None) -> dict:
    """Deteksi hardware saat ini dan kembalikan kamus profil lengkap."""
    forced = (force_profile if force_profile is not None else os.environ.get("KLIPKU_PROFILE", "")).strip().lower()
    cpus = effective_cpus()
    ram = available_ram_mb()
    gpu = has_cuda()
    reasons: list[str] = []

    if forced in VALID_PROFILES:
        name = forced
        reasons.append(f"Dipaksa via KLIPKU_PROFILE={forced}")
    elif gpu:
        name = "desktop-gpu"
        reasons.append("GPU NVIDIA CUDA terdeteksi")
    elif cpus <= 2.0 or (0 < ram < 4096):
        name = "cloud-cpu"
        if cpus <= 2.0:
            reasons.append(f"Kuota CPU efektif rendah ({cpus:g} core)")
        if 0 < ram < 4096:
            reasons.append(f"RAM tersedia rendah ({ram} MB)")
    else:
        name = "desktop-cpu"
        reasons.append(f"Tanpa GPU CUDA ({cpus:g} core, RAM tersedia {ram} MB)")

    if name == "cloud-cpu":
        threads = max(1, min(int(round(cpus)) or 1, 2))
    else:
        threads = max(1, min(int(round(cpus)) or 1, 8))

    return {
        "name": name,
        "label": _profile_label(name),
        "cpus": cpus,
        "threads": threads,
        "ram_available_mb": ram,
        "gpu": gpu,
        "forced": forced in VALID_PROFILES,
        "reasons": reasons,
        "defaults": _profile_defaults(name, threads),
        "disabled_features": _profile_disabled_features(name),
    }


def current() -> dict:
    """Kembalikan profil aktif (dengan RAM tersedia diperbarui dinamis bila diminta)."""
    global _PROFILE
    if _PROFILE is None:
        _PROFILE = detect()
    return _PROFILE


def refresh(force_profile: str | None = None) -> dict:
    """Hitung ulang profil aktif (dipakai saat env berubah atau di unit test)."""
    global _PROFILE, _CACHED_CUDA
    _CACHED_CUDA = None
    _PROFILE = detect(force_profile=force_profile)
    return _PROFILE


def is_cloud_cpu() -> bool:
    return current()["name"] == "cloud-cpu"


def thread_limit() -> int:
    return int(current()["threads"])


def defaults() -> dict:
    return current()["defaults"]


def apply_thread_env(force: bool = False) -> int:
    """Set env batas thread BLAS/OpenMP sebelum NumPy/OpenCV/ONNX diimpor."""
    t = thread_limit()
    if is_cloud_cpu() or force:
        for var in THREAD_ENV_VARS:
            if force:
                os.environ[var] = str(t)
            else:
                os.environ.setdefault(var, str(t))
    return t


def apply_cv2_threads() -> int:
    """Terapkan batas thread OpenCV jika sedang pada profil terbatas."""
    t = thread_limit()
    if not is_cloud_cpu():
        return t
    try:
        import cv2
        cv2.setNumThreads(t)
    except Exception:  # noqa: BLE001
        pass
    return t


PROFILE = current()
