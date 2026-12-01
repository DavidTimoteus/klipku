"""Benchmark runner untuk profil Cloud CPU Hemat (B1-B5 + perbandingan 1 vs 2 thread).

Menghasilkan laporan Markdown terukur (waktu eksekusi + peak RSS) untuk mengganti
estimasi awal pada VM Ubuntu 24.04 CPU-only.

Penggunaan:
    KLIPKU_PROFILE=cloud-cpu python scripts/benchmark_cloud_cpu.py \
        --skip-1080p --compare-threads --out docs/benchmarks/ubuntu-cloud-cpu.md
"""
from __future__ import annotations

import argparse
import os
from pathlib import Path
import platform
import subprocess
import sys
from tempfile import TemporaryDirectory
import time

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "backend"))

import hardware_profile as hp  # noqa: E402
from config import FFMPEG  # noqa: E402
from proc import Job  # noqa: E402


def _peak_rss_mb() -> float:
    try:
        import resource
        self_kb = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
        child_kb = resource.getrusage(resource.RUSAGE_CHILDREN).ru_maxrss
        return round(max(self_kb, child_kb) / 1024.0, 1)
    except Exception:  # noqa: BLE001
        return 0.0


def _make_sample_video(out_path: Path, dur_s: float = 12.0) -> None:
    subprocess.run(
        [
            str(FFMPEG), "-hide_banner", "-loglevel", "error", "-y",
            "-f", "lavfi", "-i", f"testsrc2=size=1280x720:rate=30:duration={dur_s}",
            "-f", "lavfi", "-i", f"sine=frequency=440:duration={dur_s}",
            "-c:v", "libx264", "-preset", "ultrafast", "-pix_fmt", "yuv420p",
            "-c:a", "aac", "-b:a", "96k", str(out_path),
        ],
        check=True,
    )


def _bench_whisper(audio_src: Path, dur_s: float) -> dict:
    import whisper_local
    if not whisper_local.installed("small"):
        return {"skipped": "Model whisper-small belum terpasang"}
    t0 = time.perf_counter()
    try:
        res = whisper_local.transcribe_offline(
            audio_src, dur_s, "small", "en", Job(), lambda *a, **kw: None, prefer_gpu=False,
        )
        elapsed = round(time.perf_counter() - t0, 2)
        whisper_local.unload_model()
        return {"elapsed_s": elapsed, "detail": f"{len(res.get('words') or [])} kata", "peak_rss_mb": _peak_rss_mb()}
    except Exception as exc:  # noqa: BLE001
        return {"skipped": str(exc)[:140]}


def _bench_render(src: Path, work: Path, resolution: str, engine: str, dur_s: float, tag: str = "") -> dict:
    import render
    clip = {
        "id": f"bench-{resolution}-{engine}{tag}",
        "start_s": 0.0,
        "end_s": dur_s,
        "format": "face916",
        "resolution": resolution,
        "subtitle_on": 1,
        "subtitle_engine": engine,
        "subtitle_theme": "kacaunk",
        "subtitle_motion": "kacaunk_duo_alt",
        "gaming_split": 0.40,
        "caption_style_id": "builtin-tegas-kuning",
    }
    words = [{"t": f"kata{i}", "s": i * 0.5, "e": i * 0.5 + 0.45} for i in range(int(dur_s * 2))]
    out_mp4 = work / f"out_{resolution}_{engine}{tag}.mp4"
    t0 = time.perf_counter()
    render.render_clip(src, 1280, 720, clip, words, out_mp4, work, Job(), source_dur=dur_s)
    elapsed = round(time.perf_counter() - t0, 2)
    size_mb = round(out_mp4.stat().st_size / (1024 * 1024), 2) if out_mp4.exists() else 0.0
    return {"elapsed_s": elapsed, "size_mb": size_mb, "peak_rss_mb": _peak_rss_mb()}


def _bench_tracking(src: Path, dur_s: float, force_profile: str) -> dict:
    import tracking
    hp.refresh(force_profile=force_profile)
    fps, width = tracking.effective_tracking_params()
    t0 = time.perf_counter()
    res = tracking.analyze(src, 0.0, dur_s, 1280, 720, Job(), src_fps=30.0)
    elapsed = round(time.perf_counter() - t0, 2)
    return {
        "profile": force_profile,
        "fps": fps,
        "width": width,
        "samples": res.get("samples", 0),
        "refine_skipped": res.get("refine_skipped", 0),
        "elapsed_s": elapsed,
        "peak_rss_mb": _peak_rss_mb(),
    }


def _bench_cutout() -> dict:
    from PIL import Image
    import thumbnail_cutout
    if not thumbnail_cutout.cutout_available():
        return {"skipped": "Model silueta.onnx belum terpasang"}
    img = Image.new("RGB", (720, 1280), (40, 80, 140))
    t0 = time.perf_counter()
    thumbnail_cutout.extract_subject_mask(img)
    elapsed = round(time.perf_counter() - t0, 2)
    thumbnail_cutout.unload_session()
    return {"elapsed_s": elapsed, "peak_rss_mb": _peak_rss_mb()}


def _bench_threads_1_vs_2(src: Path, work: Path, dur_s: float) -> list[str]:
    rows = []
    old_lim = os.environ.get("KLIPKU_CPU_LIMIT")
    try:
        for lim, lbl in (("1.0", "1 thread"), ("1.5", "2 thread")):
            os.environ["KLIPKU_CPU_LIMIT"] = lim
            hp.refresh(force_profile="cloud-cpu")
            res = _bench_render(src, work, "720p", "ass_v2", dur_s, tag=f"_t{hp.thread_limit()}")
            rows.append(f"| T-{hp.thread_limit()} | Render 720p `ass_v2` ({lbl}) | {res['elapsed_s']} | {res['size_mb']} MB | {res['peak_rss_mb']} |")
    finally:
        if old_lim is None:
            os.environ.pop("KLIPKU_CPU_LIMIT", None)
        else:
            os.environ["KLIPKU_CPU_LIMIT"] = old_lim
        hp.refresh(force_profile="cloud-cpu")
    return rows


def run_benchmarks(dur_s: float, *, with_whisper: bool = False, skip_1080p: bool = False, compare_threads: bool = False) -> str:
    os.environ.setdefault("KLIPKU_PROFILE", "cloud-cpu")
    prof = hp.refresh(force_profile=os.environ.get("KLIPKU_PROFILE"))
    hp.apply_thread_env(force=True)
    hp.apply_cv2_threads()

    with TemporaryDirectory(prefix="klipku-bench-") as td:
        work = Path(td)
        src = work / "sample.mp4"
        _make_sample_video(src, dur_s=dur_s)
        b1 = _bench_whisper(src, dur_s) if with_whisper else {"skipped": "Gunakan --with-whisper (butuh RAM >= 1.700 MB)"}
        b2 = _bench_render(src, work, "720p", "ass_v2", dur_s)
        b3 = {"skipped": "Dilewati (--skip-1080p)"} if skip_1080p else _bench_render(src, work, "1080p", "gloss_v2", min(dur_s, 8.0))
        b4_cloud = _bench_tracking(src, dur_s, "cloud-cpu")
        b4_desk = _bench_tracking(src, dur_s, "desktop-gpu")
        hp.refresh(force_profile=prof["name"])
        b5 = _bench_cutout()
        thread_rows = _bench_threads_1_vs_2(src, work, dur_s) if compare_threads else []

    lines = [
        "# Benchmark Klipku Pro — Profil Cloud CPU Hemat",
        "",
        f"- **Tanggal:** {time.strftime('%Y-%m-%d %H:%M:%S')}",
        f"- **Platform:** `{platform.platform()}`",
        f"- **Profil:** `{prof['name']}` (`cpus={prof['cpus']}`, `visible={prof['visible_cpus']}`, `src={prof['cpu_source']}`, `threads={prof['threads']}`, `ram_available_mb={prof['ram_available_mb']}` via `{prof['ram_source']}`)",
        f"- **Durasi sampel uji:** `{dur_s}s`",
        "",
        "| Tes | Deskripsi | Waktu (dtk) | Output / Detail | Peak RSS (MB) |",
        "|---|---|---:|---|---:|",
        f"| B1 | Whisper `small` int8 (RAM-guarded) | {b1.get('elapsed_s', '-')} | {b1.get('skipped') or b1.get('detail', 'OK')} | {b1.get('peak_rss_mb', '-')} |",
        f"| B2 | Render 720p x264 veryfast + `ass_v2` | {b2['elapsed_s']} | {b2['size_mb']} MB | {b2['peak_rss_mb']} |",
        f"| B3 | Render 1080p + `gloss_v2` ({min(dur_s, 8.0)}s) | {b3.get('elapsed_s', '-')} | {b3.get('skipped') or (str(b3['size_mb']) + ' MB')} | {b3.get('peak_rss_mb', '-')} |",
        f"| B4a | Tracking `cloud-cpu` ({b4_cloud['fps']} fps, {b4_cloud['width']} px) | {b4_cloud['elapsed_s']} | {b4_cloud['samples']} samples (refine_skip={b4_cloud['refine_skipped']}) | {b4_cloud['peak_rss_mb']} |",
        f"| B4b | Tracking `desktop-gpu` ({b4_desk['fps']} fps, {b4_desk['width']} px) | {b4_desk['elapsed_s']} | {b4_desk['samples']} samples | {b4_desk['peak_rss_mb']} |",
        f"| B5 | Thumbnail cutout ONNX (`silueta.onnx`) | {b5.get('elapsed_s', '-')} | {b5.get('skipped', 'OK + unloaded')} | {b5.get('peak_rss_mb', '-')} |",
        *thread_rows,
        "",
    ]
    return "\n".join(lines)


def main():
    ap = argparse.ArgumentParser(description="Benchmark Klipku profil cloud-cpu (B1-B5 + 1 vs 2 thread)")
    ap.add_argument("--dur", type=float, default=12.0, help="Durasi klip sampel dalam detik (default: 12)")
    ap.add_argument("--with-whisper", action="store_true", help="Aktifkan tes B1 Whisper small int8 (butuh RAM >= 1700 MB)")
    ap.add_argument("--skip-1080p", action="store_true", help="Lewati B3 1080p gloss_v2 (aman untuk VM 3 GB)")
    ap.add_argument("--compare-threads", action="store_true", help="Bandingkan render 720p 1 thread vs 2 thread")
    ap.add_argument("--out", type=str, default="", help="Path opsional file output Markdown")
    args = ap.parse_args()
    report = run_benchmarks(
        args.dur,
        with_whisper=args.with_whisper,
        skip_1080p=args.skip_1080p,
        compare_threads=args.compare_threads,
    )
    print(report)
    if args.out:
        out_p = Path(args.out)
        out_p.parent.mkdir(parents=True, exist_ok=True)
        out_p.write_text(report, encoding="utf-8")
        print(f"Disimpan ke {out_p}")


if __name__ == "__main__":
    main()
