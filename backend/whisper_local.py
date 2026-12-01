"""Transkrip offline dengan faster-whisper — Auto-GPU CUDA (RTX 3050 int8_float16 + BatchedInference)
dengan fallback mulus ke CPU int8 jika GPU tidak tersedia.

Pada profil cloud-cpu: hanya model 'small' int8, tanpa BatchedInferencePipeline
(menekan RAM puncak dari ~3,6 GB ke ~1,5 GB), thread dikunci, + auto-unload saat idle.
Model disimpan di KLIPKU_DATA/models/whisper-<nama> (di container: /data/models).
"""
import ctypes
import gc
import hashlib
import os
import shutil
import subprocess
import threading
import time
from pathlib import Path

import httpx
import numpy as np

import hardware_profile as hp
import model_manager
import resource_manager
from config import DATA, FFMPEG, MODELS_DIR, NO_WINDOW

MODELS = {
    "small": {"repo": "Systran/faster-whisper-small", "label": "Small (cepat, ~480 MB)"},
    "turbo": {"repo": "mobiuslabsgmbh/faster-whisper-large-v3-turbo", "label": "Large v3 Turbo (akurat, ~1,6 GB)"},
}
WANT = ("config.json", "preprocessor_config.json", "model.bin", "tokenizer.json", "vocabulary.txt", "vocabulary.json")
ROOT = MODELS_DIR

_dl = {}
_dl_lock = threading.Lock()
_model = {"key": None, "obj": None, "device": "cpu", "compute": "int8", "last_used": 0.0}
_model_lock = threading.Lock()
_cuda_registered = False
_reaper_started = False


def model_disabled_reason(name: str) -> str | None:
    """Alasan jika model Whisper dinonaktifkan pada profil hardware aktif."""
    if name == "turbo" and hp.is_cloud_cpu():
        return hp.current().get("disabled_features", {}).get(
            "whisper_turbo",
            "Profil Cloud CPU Hemat: Whisper Large v3 Turbo dinonaktifkan.",
        )
    return None


def unload_model() -> bool:
    """Lepaskan model Whisper dari RAM secara eksplisit untuk membebaskan memori."""
    with _model_lock:
        had = _model["obj"] is not None
        _model["key"], _model["obj"], _model["last_used"] = None, None, 0.0
    if had:
        gc.collect()
    return had


def _idle_reaper():
    while True:
        time.sleep(20)
        idle_s = int(hp.defaults().get("whisper_idle_s", 0))
        if idle_s <= 0:
            continue
        should_unload = False
        with _model_lock:
            if _model["obj"] is not None and _model["last_used"] > 0 and (time.time() - _model["last_used"]) > idle_s:
                _model["key"], _model["obj"], _model["last_used"] = None, None, 0.0
                should_unload = True
        if should_unload:
            gc.collect()


def _start_reaper_once():
    global _reaper_started
    if not _reaper_started:
        _reaper_started = True
        threading.Thread(target=_idle_reaper, name="klipku-whisper-reaper", daemon=True).start()


def model_dir(name) -> Path:
    return ROOT / f"whisper-{name}"


def installed(name) -> bool:
    d = model_dir(name)
    return (d / "model.bin").exists() and (d / "config.json").exists() and (d / ".complete").exists()


def _register_cuda_dlls():
    global _cuda_registered
    if _cuda_registered or os.name != "nt":
        return
    _cuda_registered = True
    dirs = []
    cuda_override = os.environ.get("KLIPKU_CUDA_LIBS", "").strip()
    cuda_roots = [Path(cuda_override)] if cuda_override else []
    cuda_roots.extend(r / "cuda-libs" for r in model_manager.search_roots())
    for cr in cuda_roots:
        if (cr / "nvidia").exists():
            dirs.extend(p for p in (cr / "nvidia").glob("*/bin") if p.is_dir())
    llama_dir = model_manager.resolve_model_dir("llama-bin")
    if llama_dir:
        dirs.append(llama_dir)
    for d in dirs:
        try:
            os.add_dll_directory(str(d))
            os.environ["PATH"] = str(d) + os.pathsep + os.environ.get("PATH", "")
        except OSError:
            pass


def cuda_available() -> bool:
    """Cek apakah GPU CUDA + cuBLAS + cuDNN siap dipakai faster-whisper."""
    _register_cuda_dlls()
    try:
        import ctranslate2
        if ctranslate2.get_cuda_device_count() < 1:
            return False
        ctypes.WinDLL("cublas64_12.dll")
        ctypes.WinDLL("cudnn_ops64_9.dll")
        return True
    except Exception:  # noqa: BLE001
        return False


def status():
    out = {}
    for name, m in MODELS.items():
        st = dict(_dl.get(name, {}))
        reason = model_disabled_reason(name)
        out[name] = {
            "label": m["label"],
            "installed": installed(name),
            "downloading": bool(st) and not st.get("done") and not st.get("error"),
            "pct": st.get("pct", 0),
            "error": st.get("error"),
            "disabled": reason is not None,
            "disabled_reason": reason,
        }
    return out


def start_download(name):
    if name not in MODELS:
        raise ValueError("model tidak dikenal")
    reason = model_disabled_reason(name)
    if reason:
        raise ValueError(reason)
    with _dl_lock:
        cur = _dl.get(name)
        if cur and not cur.get("done") and not cur.get("error"):
            return
        _dl[name] = {"pct": 0, "bytes": 0, "total": 0}
    threading.Thread(target=_download, args=(name,), daemon=True).start()


def _expected_file_sha256(model_name: str, rfilename: str, api_entry: dict) -> str | None:
    """Ambil SHA-256 terverifikasi dari assets.lock.json (prioritas) atau metadata LFS Hugging Face."""
    if rfilename == "model.bin":
        locked = model_manager.load_assets_lock().get(f"whisper_{model_name}_model_bin") or {}
        if locked.get("sha256"):
            return str(locked["sha256"]).strip().lower()
    lfs_sha = (api_entry.get("lfs") or {}).get("sha256")
    return str(lfs_sha).strip().lower() if lfs_sha else None


def _download_single_file(repo: str, tmp: Path, f: dict, name: str, st: dict):
    url = f"https://huggingface.co/{repo}/resolve/main/{f['rfilename']}"
    hasher = hashlib.sha256()
    with httpx.stream("GET", url, follow_redirects=True, timeout=httpx.Timeout(60, connect=20)) as r:
        r.raise_for_status()
        with open(tmp / f["rfilename"], "wb") as out:
            for chunk in r.iter_bytes(1 << 20):
                out.write(chunk)
                hasher.update(chunk)
                st["bytes"] += len(chunk)
                if st["total"]:
                    st["pct"] = round(st["bytes"] * 100 / st["total"], 1)
    if f.get("size") and (tmp / f["rfilename"]).stat().st_size != f["size"]:
        raise RuntimeError(f"Ukuran {f['rfilename']} tidak cocok, unduhan terputus. Coba lagi.")
    expected_sha = _expected_file_sha256(name, f["rfilename"], f)
    if expected_sha and hasher.hexdigest().lower() != expected_sha:
        raise RuntimeError(f"Checksum SHA-256 {f['rfilename']} tidak cocok (file korup/dimodifikasi).")


def _download(name):
    repo = MODELS[name]["repo"]
    dest = model_dir(name)
    tmp = dest.with_name(dest.name + ".part")
    st = _dl[name]
    try:
        shutil.rmtree(tmp, ignore_errors=True)
        tmp.mkdir(parents=True, exist_ok=True)
        meta = httpx.get(f"https://huggingface.co/api/models/{repo}", params={"blobs": "true"}, timeout=30,
                         follow_redirects=True)
        meta.raise_for_status()
        files = [s for s in meta.json().get("siblings", []) if s["rfilename"] in WANT]
        if not any(f["rfilename"] == "model.bin" for f in files):
            raise RuntimeError("model.bin tidak ada di repo model")
        st["total"] = sum(f.get("size") or 0 for f in files)
        for f in files:
            _download_single_file(repo, tmp, f, name, st)
        (tmp / ".complete").write_text(time.strftime("%Y-%m-%d"))
        shutil.rmtree(dest, ignore_errors=True)
        os.replace(tmp, dest)
        st["pct"] = 100
        st["done"] = True
    except Exception as e:  # noqa: BLE001
        st["error"] = f"Unduh model gagal: {e}"[:300]
        shutil.rmtree(tmp, ignore_errors=True)


def delete(name):
    with _model_lock:
        if _model["key"] and _model["key"][0] == name:
            _model["key"], _model["obj"] = None, None
    shutil.rmtree(model_dir(name), ignore_errors=True)
    _dl.pop(name, None)


def _load_whisper(name: str, device: str, compute: str):
    from faster_whisper import WhisperModel
    if device == "cuda":
        return WhisperModel(str(model_dir(name)), device="cuda", compute_type=compute)
    threads = hp.thread_limit() if hp.is_cloud_cpu() else max(2, (os.cpu_count() or 4) - 1)
    return WhisperModel(
        str(model_dir(name)), device="cpu", compute_type="int8", cpu_threads=threads, num_workers=1,
    )


def _get_model(name: str, prefer_gpu: bool = True):
    want_gpu = prefer_gpu and (not hp.is_cloud_cpu()) and cuda_available()
    target = (name, "cuda" if want_gpu else "cpu")
    with _model_lock:
        if _model["key"] == target and _model["obj"] is not None:
            _model["last_used"] = time.time()
            return _model["obj"], _model["device"], _model["compute"]
        _model["obj"] = None
        if want_gpu:
            try:
                obj = _load_whisper(name, "cuda", "int8_float16")
                _model.update({"key": target, "obj": obj, "device": "cuda", "compute": "int8_float16", "last_used": time.time()})
                return obj, "cuda", "int8_float16"
            except Exception:  # noqa: BLE001
                pass
        obj = _load_whisper(name, "cpu", "int8")
        _model.update({"key": (name, "cpu"), "obj": obj, "device": "cpu", "compute": "int8", "last_used": time.time()})
        _start_reaper_once()
        return obj, "cpu", "int8"


def load_audio(src, job) -> np.ndarray:
    """Decode audio track pertama ke float32 mono 16 kHz lewat ffmpeg bundel."""
    p = subprocess.run(
        [str(FFMPEG), "-hide_banner", "-loglevel", "error", "-i", str(src), "-map", "0:a:0", "-vn",
         "-ac", "1", "-ar", "16000", "-f", "s16le", "-"],
        capture_output=True, creationflags=NO_WINDOW,
    )
    job.check()
    if p.returncode != 0:
        raise RuntimeError("Gagal membaca audio: " + p.stderr.decode("utf-8", "replace")[-300:])
    return np.frombuffer(p.stdout, np.int16).astype(np.float32) / 32768.0


def _run_transcribe_iter(model, audio, language, device: str):
    lang = language if language in ("id", "en") else None
    use_batched = bool(hp.defaults().get("whisper_batched", True)) and not hp.is_cloud_cpu()
    if not use_batched:
        return model.transcribe(
            audio,
            language=lang,
            word_timestamps=True,
            vad_filter=True,
            beam_size=1,
            condition_on_previous_text=False,
        )
    from faster_whisper import BatchedInferencePipeline
    batch_sz = 8 if device == "cuda" else 4
    pipe = BatchedInferencePipeline(model=model)
    return pipe.transcribe(
        audio,
        batch_size=batch_sz,
        language=lang,
        word_timestamps=True,
        vad_filter=True,
        beam_size=1,
        condition_on_previous_text=False,
    )


def _collect_segments(segs, duration: float, device: str, job, emit) -> tuple[list[dict], list[dict]]:
    words, segments = [], []
    last = 0.0
    tag = "GPU CUDA" if device == "cuda" else "CPU"
    for sg in segs:
        job.check()
        txt = (sg.text or "").strip()
        if txt:
            segments.append({"s": round(sg.start, 3), "e": round(sg.end, 3), "text": txt})
        for w in sg.words or []:
            t = (w.word or "").strip()
            if t:
                words.append({"t": t, "s": round(w.start, 3), "e": round(w.end, 3)})
        if sg.end - last > 2 and duration:
            last = sg.end
            emit("progress", stage="transcribe", pct=round(min(99, sg.end * 100 / duration), 1),
                 detail=f"Transkrip {tag} · {int(sg.end // 60)}:{int(sg.end % 60):02d} dari "
                        f"{int(duration // 60)}:{int(duration % 60):02d}")
    return words, segments


def transcribe_offline(src, duration, name, language, job, emit, prefer_gpu: bool = True) -> dict:
    reason = model_disabled_reason(name)
    if reason:
        if installed("small"):
            emit("log", text=f"{reason} Otomatis beralih ke model 'small'.")
            name = "small"
        else:
            raise RuntimeError(reason)
    if not installed(name):
        raise RuntimeError(f"Model offline '{MODELS[name]['label']}' belum diunduh. Buka Pengaturan > Transkrip.")
    cloud = hp.is_cloud_cpu()
    if cloud:
        resource_manager.require_ram(1700, f"Whisper {name} int8")
    emit("log", text="Memuat model transkrip offline...")
    timeout_s = 3600.0 if cloud else 300.0
    with resource_manager.acquire_heavy(f"whisper:{name}", prefer_slot="gpu_compute", evict_llm=prefer_gpu, timeout_s=timeout_s):
        model, device, compute = _get_model(name, prefer_gpu=(prefer_gpu and not cloud))
        audio = load_audio(src, job)
        mode_tag = "sequential" if cloud else "batched"
        emit("log", text=f"Transkrip offline ({name}) berjalan di {'GPU CUDA' if device == 'cuda' else 'CPU'} ({compute}, {mode_tag})")
        try:
            segs, info = _run_transcribe_iter(model, audio, language, device)
            words, segments = _collect_segments(segs, duration, device, job, emit)
        except Exception as exc:  # noqa: BLE001
            if device != "cuda":
                raise
            emit("log", text=f"GPU CUDA fallback ke CPU ({exc.__class__.__name__})")
            model, device, compute = _get_model(name, prefer_gpu=False)
            segs, info = _run_transcribe_iter(model, audio, language, device)
            words, segments = _collect_segments(segs, duration, device, job, emit)
        with _model_lock:
            _model["last_used"] = time.time()
    if not words:
        raise RuntimeError("Transkrip kosong: tidak ada ucapan yang terdeteksi di video ini.")
    return {"engine": f"faster-whisper:{name}:{device}", "words": words, "segments": segments, "language": info.language}
