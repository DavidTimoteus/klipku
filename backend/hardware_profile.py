"""Deteksi perangkat keras dan profil eksekusi (desktop-gpu / desktop-cpu / cloud-cpu).

Modul leaf (hanya stdlib Python) agar dapat diimpor aman di awal startup
sebelum NumPy / OpenCV / ONNX Runtime ter-import tanpa risiko circular import.

Mendukung:
- Kuota CPU cgroup v2 (cpu.max) & cgroup v1 (cfs_quota_us) + KLIPKU_CPU_LIMIT
- Kuota RAM cgroup v2 (memory.max / memory.high / memory.current) & cgroup v1
- Pemilihan profil permanen berbasis RAM total (bukan MemAvailable sesaat)
- Pembacaan ram_available_mb dinamis pada setiap panggilan current()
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
_CGROUP_UNLIMITED_BYTES = 1 << 60

_CACHED_CUDA: bool | None = None
_STATIC_PROFILE: dict | None = None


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


def _cgroup_cpu_info(cgroup_root: Path | None = None) -> tuple[float | None, str]:
    root = cgroup_root or Path("/sys/fs/cgroup")
    if os.name == "nt" and cgroup_root is None:
        return None, "host"
    v2 = root / "cpu.max"
    try:
        if v2.is_file():
            q = parse_cgroup_v2_cpu_max(v2.read_text(encoding="utf-8", errors="ignore"))
            if q is not None:
                return q, "cgroup-v2"
    except OSError:
        pass
    try:
        q_p = root / "cpu" / "cpu.cfs_quota_us"
        p_p = root / "cpu" / "cpu.cfs_period_us"
        if q_p.is_file() and p_p.is_file():
            quota = int(q_p.read_text().strip())
            period = int(p_p.read_text().strip())
            if quota > 0 and period > 0:
                return round(quota / period, 3), "cgroup-v1"
    except (OSError, ValueError):
        pass
    return None, "host"


def visible_cpus() -> int:
    try:
        return max(1, len(os.sched_getaffinity(0)))
    except (AttributeError, OSError):
        return max(1, int(os.cpu_count() or 1))


def effective_cpu_info(cgroup_root: Path | None = None) -> tuple[float, int, str]:
    """Kembalikan (effective_cpus, visible_cpus, source)."""
    vis = visible_cpus()
    env = (os.environ.get("KLIPKU_CPU_LIMIT") or "").strip()
    if env:
        try:
            return round(max(0.5, float(env)), 3), vis, "env"
        except ValueError:
            pass
    quota, src = _cgroup_cpu_info(cgroup_root)
    if quota is not None:
        return round(min(float(vis), quota), 3), vis, src
    return round(float(vis), 3), vis, "host"


def effective_cpus() -> float:
    return effective_cpu_info()[0]


def parse_proc_meminfo_mb(text: str, field: str = "MemAvailable:") -> int:
    """Parse baris /proc/meminfo (MemAvailable: atau MemTotal:) dalam satuan MB."""
    for line in (text or "").splitlines():
        if line.startswith(field):
            parts = line.split()
            if len(parts) >= 2 and parts[1].isdigit():
                return int(parts[1]) // 1024
    return 0


def parse_proc_meminfo_available_mb(text: str) -> int:
    return parse_proc_meminfo_mb(text, "MemAvailable:")


def _read_cgroup_int(path: Path) -> int | None:
    try:
        raw = path.read_text(encoding="utf-8", errors="ignore").strip()
        if not raw or raw == "max":
            return None
        val = int(raw)
        if val <= 0 or val >= _CGROUP_UNLIMITED_BYTES:
            return None
        return val
    except (OSError, ValueError):
        return None


def read_cgroup_ram_mb(cgroup_root: Path | None = None) -> dict | None:
    """Baca batas & pemakaian RAM cgroup v2 (memory.max/high/current) atau v1 (limit/usage)."""
    root = cgroup_root or Path("/sys/fs/cgroup")
    if os.name == "nt" and cgroup_root is None:
        return None
    # cgroup v2
    cur_v2 = _read_cgroup_int(root / "memory.current")
    max_v2 = _read_cgroup_int(root / "memory.max")
    high_v2 = _read_cgroup_int(root / "memory.high")
    limits = [v for v in (max_v2, high_v2) if v is not None]
    if limits and cur_v2 is not None:
        lim_bytes = min(limits)
        avail_mb = max(0, (lim_bytes - cur_v2) // (1024 * 1024))
        return {
            "source": "cgroup-v2",
            "limit_mb": lim_bytes // (1024 * 1024),
            "current_mb": cur_v2 // (1024 * 1024),
            "available_mb": avail_mb,
        }
    # cgroup v1 fallback
    lim_v1 = _read_cgroup_int(root / "memory" / "memory.limit_in_bytes")
    cur_v1 = _read_cgroup_int(root / "memory" / "memory.usage_in_bytes")
    if lim_v1 is not None and cur_v1 is not None:
        avail_mb = max(0, (lim_v1 - cur_v1) // (1024 * 1024))
        return {
            "source": "cgroup-v1",
            "limit_mb": lim_v1 // (1024 * 1024),
            "current_mb": cur_v1 // (1024 * 1024),
            "available_mb": avail_mb,
        }
    return None


def _windows_ram_mb() -> tuple[int, int]:
    """Kembalikan (available_mb, total_mb) di Windows via GlobalMemoryStatusEx."""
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
            return int(st.ullAvailPhys // (1024 * 1024)), int(st.ullTotalPhys // (1024 * 1024))
    except Exception:  # noqa: BLE001
        pass
    return 0, 0


def _host_ram_mb(meminfo_path: Path | None = None) -> tuple[int, int, str]:
    if os.name == "nt" and meminfo_path is None:
        avail, tot = _windows_ram_mb()
        return avail, tot, "windows-api"
    p = meminfo_path or Path("/proc/meminfo")
    try:
        txt = p.read_text(encoding="utf-8", errors="ignore")
        return parse_proc_meminfo_mb(txt, "MemAvailable:"), parse_proc_meminfo_mb(txt, "MemTotal:"), "proc-meminfo"
    except OSError:
        return 0, 0, "unknown"


def ram_snapshot(cgroup_root: Path | None = None, meminfo_path: Path | None = None) -> dict:
    """Snapshot RAM dinamis yang sadar cgroup container (min(host_avail, cgroup_avail))."""
    sim = (os.environ.get("KLIPKU_SIMULATE_RAM_MB") or "").strip()
    if sim:
        try:
            val = max(0, int(sim))
            return {
                "available_mb": val,
                "total_mb": val,
                "source": "env-sim",
                "cgroup_limit_mb": None,
                "cgroup_current_mb": None,
            }
        except ValueError:
            pass
    host_avail, host_total, src = _host_ram_mb(meminfo_path)
    cg = read_cgroup_ram_mb(cgroup_root)
    if cg is not None:
        avail = min(host_avail, cg["available_mb"]) if host_avail > 0 else cg["available_mb"]
        tot = min(host_total, cg["limit_mb"]) if host_total > 0 else cg["limit_mb"]
        return {
            "available_mb": avail,
            "total_mb": tot,
            "source": cg["source"],
            "cgroup_limit_mb": cg["limit_mb"],
            "cgroup_current_mb": cg["current_mb"],
        }
    return {
        "available_mb": host_avail,
        "total_mb": host_total,
        "source": src,
        "cgroup_limit_mb": None,
        "cgroup_current_mb": None,
    }


def available_ram_mb(cgroup_root: Path | None = None, meminfo_path: Path | None = None) -> int:
    return int(ram_snapshot(cgroup_root=cgroup_root, meminfo_path=meminfo_path)["available_mb"])


def total_ram_mb(cgroup_root: Path | None = None, meminfo_path: Path | None = None) -> int:
    return int(ram_snapshot(cgroup_root=cgroup_root, meminfo_path=meminfo_path)["total_mb"])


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
            "tracking_refine_cuts": False,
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
            "tracking_refine_cuts": True,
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
        "tracking_refine_cuts": True,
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


def detect(force_profile: str | None = None, *, cgroup_root: Path | None = None, meminfo_path: Path | None = None) -> dict:
    """Deteksi hardware saat ini. Penentuan profil memakai RAM total (bukan MemAvailable sesaat)."""
    forced = (force_profile if force_profile is not None else os.environ.get("KLIPKU_PROFILE", "")).strip().lower()
    cpus, vis_cpus, cpu_src = effective_cpu_info(cgroup_root)
    ram_info = ram_snapshot(cgroup_root=cgroup_root, meminfo_path=meminfo_path)
    ram_total = int(ram_info["total_mb"])
    gpu = has_cuda()
    reasons: list[str] = []

    if forced in VALID_PROFILES:
        name = forced
        reasons.append(f"Dipaksa via KLIPKU_PROFILE={forced}")
    elif gpu:
        name = "desktop-gpu"
        reasons.append("GPU NVIDIA CUDA terdeteksi")
    elif cpus <= 2.0 or (0 < ram_total < 6144):
        name = "cloud-cpu"
        if cpus <= 2.0:
            reasons.append(f"Kuota CPU efektif rendah ({cpus:g} core via {cpu_src})")
        if 0 < ram_total < 6144:
            reasons.append(f"RAM total terbatas ({ram_total} MB via {ram_info['source']})")
    else:
        name = "desktop-cpu"
        reasons.append(f"Tanpa GPU CUDA ({cpus:g} core, RAM total {ram_total} MB)")

    if name == "cloud-cpu":
        threads = max(1, min(int(round(cpus)) or 1, 2))
    else:
        threads = max(1, min(int(round(cpus)) or 1, 8))

    return {
        "name": name,
        "label": _profile_label(name),
        "cpus": cpus,
        "visible_cpus": vis_cpus,
        "cpu_source": cpu_src,
        "threads": threads,
        "ram_total_mb": ram_total,
        "ram_available_mb": int(ram_info["available_mb"]),
        "ram_source": ram_info["source"],
        "ram_cgroup_limit_mb": ram_info["cgroup_limit_mb"],
        "ram_cgroup_current_mb": ram_info["cgroup_current_mb"],
        "gpu": gpu,
        "forced": forced in VALID_PROFILES,
        "reasons": reasons,
        "defaults": _profile_defaults(name, threads),
        "disabled_features": _profile_disabled_features(name),
    }


def current() -> dict:
    """Kembalikan profil aktif dengan metrik RAM tersedia selalu diperbarui dinamis."""
    global _STATIC_PROFILE
    if _STATIC_PROFILE is None:
        _STATIC_PROFILE = detect()
    ram_info = ram_snapshot()
    return {
        **_STATIC_PROFILE,
        "ram_available_mb": int(ram_info["available_mb"]),
        "ram_source": ram_info["source"],
        "ram_cgroup_limit_mb": ram_info["cgroup_limit_mb"],
        "ram_cgroup_current_mb": ram_info["cgroup_current_mb"],
    }


def refresh(force_profile: str | None = None) -> dict:
    """Hitung ulang profil aktif (dipakai saat env berubah atau di unit test)."""
    global _STATIC_PROFILE, _CACHED_CUDA
    _CACHED_CUDA = None
    _STATIC_PROFILE = detect(force_profile=force_profile)
    return current()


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
