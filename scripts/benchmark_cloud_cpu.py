"""Benchmark runner untuk profil Cloud CPU Hemat (B1-B5) di VM Ubuntu CPU-only.

Menghasilkan laporan Markdown terukur (waktu eksekusi + peak RSS) untuk mengganti
estimasi awal di dokumen audit VM Ubuntu 24.04.

Penggunaan:
    KLIPKU_PROFILE=cloud-cpu python scripts/benchmark_cloud_cpu.py \
        --out docs/benchmarks/ubuntu-cloud-cpu.md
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


def _make_sample_video(out_path: Path, dur_s: float = 15.0) -> None:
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


def _bench_render(src: Path, work: Path, resolution: str, engine: str, dur_s: float) -> dict:
    import render
    clip = {
        "id": f"bench-{resolution}-{engine}",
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
    out_mp4 = work / f"out_{resolution}_{engine}.mp4"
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


def run_benchmarks(dur_s: float) -> str:
    os.environ.setdefault("KLIPKU_PROFILE", "cloud-cpu")
    prof = hp.refresh(force_profile=os.environ.get("KLIPKU_PROFILE"))
    hp.apply_thread_env(force=True)
    hp.apply_cv2_threads()

    with TemporaryDirectory(prefix="klipku-bench-") as td:
        work = Path(td)
        src = work / "sample.mp4"
        _make_sample_video(src, dur_s=dur_s)
        b2 = _bench_render(src, work, "720p", "ass_v2", dur_s)
        b3 = _bench_render(src, work, "1080p", "gloss_v2", min(dur_s, 8.0))
        b4_cloud = _bench_tracking(src, dur_s, "cloud-cpu")
        b4_desk = _bench_tracking(src, dur_s, "desktop-gpu")
        hp.refresh(force_profile=prof["name"])
        b5 = _bench_cutout()

    lines = [
        "# Benchmark Klipku Pro — Profil Cloud CPU Hemat",
        "",
        f"- **Tanggal:** {time.strftime('%Y-%m-%d %H:%M:%S')}",
        f"- **Platform:** `{platform.platform()}`",
        f"- **Profil:** `{prof['name']}` (`cpus={prof['cpus']}`, `threads={prof['threads']}`, `ram_available_mb={prof['ram_available_mb']}`)",
        f"- **Durasi sampel uji:** `{dur_s}s`",
        "",
        "| Tes | Deskripsi | Waktu (dtk) | Output / Detail | Peak RSS (MB) |",
        "|---|---|---:|---|---:|",
        f"| B2 | Render 720p x264 veryfast + `ass_v2` | {b2['elapsed_s']} | {b2['size_mb']} MB | {b2['peak_rss_mb']} |",
        f"| B3 | Render 1080p + `gloss_v2` ({min(dur_s, 8.0)}s) | {b3['elapsed_s']} | {b3['size_mb']} MB | {b3['peak_rss_mb']} |",
        f"| B4a | Tracking `cloud-cpu` ({b4_cloud['fps']} fps, {b4_cloud['width']} px) | {b4_cloud['elapsed_s']} | {b4_cloud['samples']} samples | {b4_cloud['peak_rss_mb']} |",
        f"| B4b | Tracking `desktop-gpu` ({b4_desk['fps']} fps, {b4_desk['width']} px) | {b4_desk['elapsed_s']} | {b4_desk['samples']} samples | {b4_desk['peak_rss_mb']} |",
        f"| B5 | Thumbnail cutout ONNX (`silueta.onnx`) | {b5.get('elapsed_s', '-')} | {b5.get('skipped', 'OK + unloaded')} | {b5.get('peak_rss_mb', '-')} |",
        "",
    ]
    return "\n".join(lines)


def main():
    ap = argparse.ArgumentParser(description="Benchmark Klipku profil cloud-cpu (B2-B5)")
    ap.add_argument("--dur", type=float, default=12.0, help="Durasi klip sampel dalam detik (default: 12)")
    ap.add_argument("--out", type=str, default="", help="Path opsional file output Markdown")
    args = ap.parse_args()
    report = run_benchmarks(args.dur)
    print(report)
    if args.out:
        out_p = Path(args.out)
        out_p.parent.mkdir(parents=True, exist_ok=True)
        out_p.write_text(report, encoding="utf-8")
        print(f"Disimpan ke {out_p}")


if __name__ == "__main__":
    main()
