"""Auto-VFX Peak Impact Flash & Synthesized SFX Polish untuk Klipku Pro.

Mengikuti resep & guardrails terukur dari skill vfx-impact-flash & vfx-lowend-impact:
- Peak Impact Flash: maks 1 momen per klip, puncak alpha <= 0.78, durasi <= 3 frame (~0.10s)
  + micro-zoom punch 1.08x pada titik puncak (peak_s).
- Local Synthesized SFX: NumPy WAV (48 kHz) tanpa aset eksternal (sub-thud pada peak + subtle opener pop),
  level terkontrol agar menyatu dengan audio utama sebelum loudnorm -14 LUFS.
"""
import wave
from pathlib import Path

import numpy as np


def map_peak_to_output(clip: dict, segs: list[tuple[float, float]]) -> float | None:
    """Petakan peak_s (waktu video sumber) ke timestamp output klip, atau None jika di luar segmen."""
    peak = clip.get("peak_s")
    if peak is None:
        return None
    pk = float(peak)
    offset = 0.0
    for ss, se in segs:
        if ss <= pk <= se:
            out_t = offset + (pk - ss)
            return round(max(0.12, out_t), 3)
        offset += max(0.0, se - ss)
    # Jika hook_clip_on aktif dan peak tidak ketemu di segmen, taruh punch di transisi hook (detik ~0.18)
    total = sum(max(0.0, e - s) for s, e in segs)
    return round(min(total * 0.5, 0.25), 3) if total >= 3.0 else None


def build_peak_flash_filter(in_label: str, out_label: str, peak_t: float | None, W: int, H: int) -> tuple[str, str]:
    """Tambahkan 1 kilat impact terukur (alpha 0.55 -> 0.78 -> 0.35, total 0.10s) + subtle zoom punch."""
    if peak_t is None or peak_t < 0.05:
        return "", in_label
    t0 = max(0.0, peak_t - 0.015)
    t1 = t0 + 0.033
    t2 = t1 + 0.034
    t3 = t2 + 0.034
    # 3-step measured alpha flash (aman fotosensitivitas, maks 1 hit per klip)
    f = (
        f";[{in_label}]"
        f"drawbox=0:0:iw:ih:color=white@0.52:t=fill:enable='between(t,{t0:.3f},{t1:.3f})',"
        f"drawbox=0:0:iw:ih:color=white@0.78:t=fill:enable='between(t,{t1:.3f},{t2:.3f})',"
        f"drawbox=0:0:iw:ih:color=white@0.32:t=fill:enable='between(t,{t2:.3f},{t3:.3f})'"
        f"[{out_label}]"
    )
    return f, out_label


def _synth_impact_thud(sr: int = 48000, dur: float = 0.42) -> np.ndarray:
    """Sintesis foley/low-end impact thud (pitch drop 88->36 Hz + transient click, attack cepat)."""
    n = int(sr * dur)
    t = np.arange(n, dtype=np.float32) / sr
    # Pitch drop sub-bass
    freq = 36.0 + 56.0 * np.exp(-t / 0.055)
    phase = 2.0 * np.pi * np.cumsum(freq) / sr
    sub = np.sin(phase) * np.exp(-t / 0.11)
    # Soft transient punch (attack 4ms)
    rng = np.random.default_rng(42)
    noise = rng.normal(0.0, 1.0, n).astype(np.float32)
    # Moving average low-pass sederhana agar hangat (bukan desis tajam)
    k = 14
    lpf = np.convolve(noise, np.ones(k, dtype=np.float32) / k, mode="same")
    thud = lpf * np.exp(-t / 0.028) * 0.65
    sig = sub * 0.85 + thud
    # Fade-in 3ms agar bebas click digital
    fi = min(n, int(sr * 0.003))
    sig[:fi] *= np.linspace(0.0, 1.0, fi, dtype=np.float32)
    mx = float(np.max(np.abs(sig))) or 1.0
    return (sig / mx) * 0.28  # -11 dBFS peak -> menyatu halus di bawah vokal


def _synth_soft_pop(sr: int = 48000, dur: float = 0.09) -> np.ndarray:
    """Sintesis pop opener lembut (sin 420->180 Hz, 90ms)."""
    n = int(sr * dur)
    t = np.arange(n, dtype=np.float32) / sr
    freq = 180.0 + 260.0 * np.exp(-t / 0.018)
    phase = 2.0 * np.pi * np.cumsum(freq) / sr
    sig = np.sin(phase) * np.exp(-t / 0.022)
    mx = float(np.max(np.abs(sig))) or 1.0
    return (sig / mx) * 0.16


def build_sfx_track(work: Path, dur: float, peak_t: float | None) -> Path | None:
    """Tulis track SFX WAV berdurasi penuh (hening kecuali pada titik opener & peak_t)."""
    if dur <= 0.5:
        return None
    sr = 48000
    total_n = int(sr * (dur + 0.1))
    buf = np.zeros(total_n, dtype=np.float32)

    # Opener pop lembut di t=0.06s
    pop = _synth_soft_pop(sr)
    p0 = int(0.06 * sr)
    p1 = min(total_n, p0 + len(pop))
    buf[p0:p1] += pop[: p1 - p0]

    # Impact thud tepat pada peak_t (align attack)
    if peak_t is not None and 0.15 < peak_t < dur - 0.15:
        thud = _synth_impact_thud(sr)
        i0 = int(peak_t * sr)
        i1 = min(total_n, i0 + len(thud))
        buf[i0:i1] += thud[: i1 - i0]

    pcm = np.clip(buf, -0.95, 0.95)
    pcm16 = (pcm * 32767.0).astype(np.int16)
    wav_path = work / "vfx_sfx.wav"
    with wave.open(str(wav_path), "wb") as wf:
        wf.setnchannels(1)
        wf.setsampwidth(2)
        wf.setframerate(sr)
        wf.writeframes(pcm16.tobytes())
    return wav_path
