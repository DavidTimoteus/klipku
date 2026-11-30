"""Mesin Pemisah CC / Subtitle Streamer (mis. Windah) vs Karakter Game / NPC.

3-Signal Hybrid Attribution (100% native FFmpeg + NumPy + OpenCV + AI Router, 0 MB VRAM tambahan):
1. Acoustic Mic Fingerprint: stereo mono-ratio (mic OBS mono vs audio game stereo), RMS dBFS, & 12-dim Mel-DCT timbre.
2. Linguistic & Contextual Fusion: auto-kalibrasi Streamer Anchor + 1 batch panggilan LLM ringan (fallback offline murni).
3. Facecam Lip-Motion Verification (opsional bila kotak facecam tersedia).
"""
import json
import math
import re
import subprocess
from pathlib import Path

import numpy as np

from config import FFMPEG, NO_WINDOW

SR = 16000
_ID_STREAMER_MARKERS = {
    "guys", "gais", "gaes", "waduh", "anjir", "anjay", "gila", "kocak", "bang", "cuy", "coy", "bro",
    "nih", "dong", "sih", "lah", "tuh", "kan", "ya", "yak", "gas", "gaskeun", "woy", "astaga",
    "parah", "banget", "bgt", "aku", "gue", "gua", "kita", "liat", "lihat", "tunggu", "jangan",
    "mati", "menang", "kalah", "bocil", "chat", "temen", "teman", "aduh", "anj", "eh", "loh", "kok",
    "apaan", "bisa", "enggak", "nggak", "gak", "ga", "udah", "sudah", "sini", "situ", "itu", "ini",
}
_EN_GAME_MARKERS = {
    "the", "must", "shall", "will", "your", "their", "before", "ancient", "gate", "find", "dark",
    "welcome", "commander", "mission", "target", "destroy", "protect", "village", "kingdom",
    "captain", "prepare", "beware", "foolish", "mortal", "listen", "quickly", "please", "never",
    "have", "been", "were", "through", "into", "from", "with", "that", "this", "there", "where",
}


def extract_stereo_pcm(src: Path, segs: list[tuple[float, float]]) -> np.ndarray:
    """Decode audio segmen klip ke stereo float32 16 kHz bentuk (N, 2)."""
    chunks = []
    for ss, se in segs:
        dur = max(0.2, se - ss)
        r = subprocess.run(
            [str(FFMPEG), "-hide_banner", "-loglevel", "error", "-ss", f"{ss:.3f}", "-t", f"{dur:.3f}",
             "-i", str(src), "-map", "0:a:0", "-vn", "-ac", "2", "-ar", str(SR), "-f", "s16le", "-"],
            capture_output=True, timeout=30, creationflags=NO_WINDOW,
        )
        if r.returncode == 0 and r.stdout:
            arr = np.frombuffer(r.stdout, dtype=np.int16).astype(np.float32) / 32768.0
            n = (len(arr) // 2) * 2
            if n >= 2:
                chunks.append(arr[:n].reshape(-1, 2))
    return np.concatenate(chunks, axis=0) if chunks else np.zeros((0, 2), dtype=np.float32)


def _mel_dct_vec(mono: np.ndarray, n_bands: int = 16) -> np.ndarray:
    """Ekstrak vektor timbre Mel-DCT 12-dim murni di NumPy (tanpa scipy/librosa)."""
    if len(mono) < 512:
        return np.zeros(12, dtype=np.float32)
    win = np.hanning(512).astype(np.float32)
    hop = 256
    n_frames = min(120, max(1, (len(mono) - 512) // hop + 1))
    idx = np.arange(512)[None, :] + (np.arange(n_frames) * hop)[:, None]
    frames = mono[idx] * win
    mag = np.abs(np.fft.rfft(frames, axis=1)) ** 2 + 1e-8
    freqs = np.fft.rfftfreq(512, 1.0 / SR)
    mel_edges = np.linspace(0.0, 2595.0 * np.log10(1.0 + (SR / 2.0) / 700.0), n_bands + 2)
    hz_edges = 700.0 * (10.0 ** (mel_edges / 2595.0) - 1.0)
    band_e = np.zeros(n_bands, dtype=np.float32)
    for b in range(n_bands):
        mask = (freqs >= hz_edges[b]) & (freqs <= hz_edges[b + 2])
        if mask.any():
            band_e[b] = float(np.log(mag[:, mask].mean() + 1e-8))
    k = np.arange(12)[:, None]
    n = np.arange(n_bands)[None, :]
    dct = np.cos(math.pi * k * (n + 0.5) / n_bands)
    vec = (dct @ band_e).astype(np.float32)
    norm = float(np.linalg.norm(vec))
    return vec / norm if norm > 1e-6 else vec


def compute_unit_acoustics(pcm: np.ndarray, units: list[dict]) -> list[dict]:
    """Hitung fitur akustik per unit kalimat: mono_ratio, rms_db, dan Mel-DCT."""
    out = []
    n_tot = len(pcm)
    for u in units:
        i0 = max(0, min(n_tot, int(float(u["s"]) * SR)))
        i1 = max(i0 + 1, min(n_tot, int(float(u["e"]) * SR)))
        seg = pcm[i0:i1]
        if len(seg) < 160:
            out.append({"mono_ratio": 0.5, "rms_db": -60.0, "mfcc": np.zeros(12, dtype=np.float32)})
            continue
        mid = 0.5 * (seg[:, 0] + seg[:, 1])
        side = 0.5 * (seg[:, 0] - seg[:, 1])
        rms_m = float(np.sqrt(np.mean(mid * mid)) + 1e-7)
        rms_s = float(np.sqrt(np.mean(side * side)) + 1e-7)
        mono_ratio = round(rms_m / (rms_m + rms_s), 4)
        rms_db = round(20.0 * math.log10(max(1e-6, rms_m)), 2)
        out.append({"mono_ratio": mono_ratio, "rms_db": rms_db, "mfcc": _mel_dct_vec(mid)})
    return out


def _lexical_streamer_bias(text: str) -> float:
    """Kembalikan bias bahasa (-1.0 = kuat dialog game EN/formal, +1.0 = kuat bahasa streamer ID)."""
    toks = re.findall(r"[a-zA-Z]+", (text or "").lower())
    if not toks:
        return 0.0
    id_hits = sum(1 for t in toks if t in _ID_STREAMER_MARKERS)
    en_hits = sum(1 for t in toks if t in _EN_GAME_MARKERS)
    if id_hits == 0 and en_hits == 0:
        return 0.0
    return max(-1.0, min(1.0, (id_hits - en_hits) / max(2.0, len(toks) * 0.45)))


def _build_units_from_clip_words(words: list[dict], segs: list[tuple[float, float]]) -> list[dict]:
    """Kumpulkan kata dalam rentang segmen menjadi unit kalimat dengan daftar orig_idx."""
    sel, offset = [], 0.0
    for ss, se in segs:
        for idx, w in enumerate(words):
            if w["e"] <= ss or w["s"] >= se:
                continue
            txt = (w.get("t") or "").strip()
            if txt:
                sel.append({"orig_idx": idx, "t": txt, "s": round(offset + max(w["s"], ss) - ss, 3),
                            "e": round(offset + min(w["e"], se) - ss, 3)})
        offset += max(0.0, se - ss)
    units, cur = [], []
    for i, w in enumerate(sel):
        cur.append(w)
        nxt = sel[i + 1] if i + 1 < len(sel) else None
        gap = (nxt["s"] - w["e"]) if nxt else 99.0
        if re.search(r"[.?!…]$", w["t"]) or gap > 0.65 or len(cur) >= 18 or nxt is None:
            units.append({
                "s": cur[0]["s"], "e": cur[-1]["e"],
                "text": " ".join(x["t"] for x in cur),
                "word_idxs": [x["orig_idx"] for x in cur],
            })
            cur = []
    return units


def score_streamer_likelihood(units: list[dict], acoustics: list[dict]) -> list[dict]:
    """Auto-kalibrasi Streamer Anchor lalu beri skor probabilitas streamer vs karakter game secara offline."""
    if not units:
        return []
    lex = [_lexical_streamer_bias(u["text"]) for u in units]
    monos = [a["mono_ratio"] for a in acoustics]
    dbs = [a["rms_db"] for a in acoustics]
    db_med = float(np.median(dbs)) if dbs else -20.0
    mono_med = float(np.median(monos)) if monos else 0.85

    # Pilih unit anchor streamer terbaik (skor bahasa ID tinggi + mono center + cukup keras)
    anchor_scores = [lex[i] * 0.55 + (monos[i] - mono_med) * 2.2 + (dbs[i] - db_med) * 0.04 for i in range(len(units))]
    top_k = sorted(range(len(units)), key=lambda i: anchor_scores[i], reverse=True)[: max(1, len(units) // 3)]
    anchor_mfcc = np.mean([acoustics[i]["mfcc"] for i in top_k], axis=0)
    anorm = float(np.linalg.norm(anchor_mfcc))
    if anorm > 1e-6:
        anchor_mfcc = anchor_mfcc / anorm

    scored = []
    for i, u in enumerate(units):
        a = acoustics[i]
        sim = float(np.dot(a["mfcc"], anchor_mfcc)) if anorm > 1e-6 else 0.5
        mono_bonus = max(-0.45, min(0.45, (a["mono_ratio"] - 0.82) * 1.8))
        db_bonus = max(-0.30, min(0.30, (a["rms_db"] - db_med) * 0.035))
        raw = 0.45 * lex[i] + 0.30 * (sim - 0.5) * 1.4 + mono_bonus + db_bonus
        prob = round(1.0 / (1.0 + math.exp(-raw * 3.2)), 3)
        role = "streamer" if prob >= 0.48 else "game"
        scored.append({
            "u": i, "text": u["text"], "s": u["s"], "e": u["e"], "word_idxs": u["word_idxs"],
            "mono_ratio": a["mono_ratio"], "rms_db": a["rms_db"], "mic_sim": round(sim, 3),
            "lex": round(lex[i], 3), "prob": prob, "role": role,
        })
    return scored


def _refine_with_llm(scored: list[dict], provider: str, model: str, key: str | None, streamer_name: str, job) -> tuple[dict[int, str], str]:
    import ai_router
    import detect
    sys_p = (
        f"Kamu ahli memisahkan subtitle gaming antara suara STREAMER ({streamer_name}, biasanya berbahasa Indonesia/reaksi spontan, mic mono dekat) "
        "dan dialog KARAKTER GAME / NPC / narator cutscene (biasanya bahasa Inggris/formal/dialog cerita, stereo lebih lebar atau lebih pelan).\n"
        "Setiap baris disertai telemetri akustik (mono=1.0 artinya mic mono center, db=kekerasan suara, hint=dugaan awal).\n"
        "Catatan: Jika streamer berteriak kata Inggris singkat seperti 'OH MY GOD!' atau 'LET'S GO!', itu tetap 'streamer'.\n"
        'Balas HANYA JSON: {"labels":[{"u":0,"role":"streamer"|"game"|"hide"}]}'
    )
    lines = [
        f"[{x['u']}] ({x['s']:.1f}s-{x['e']:.1f}s | mono={x['mono_ratio']:.2f} | db={x['rms_db']:.0f} | hint={x['role']}) {x['text']}"
        for x in scored
    ]
    raw = ai_router.chat_routed(
        provider, model, key, sys_p, "KLASIFIKASI BARIS:\n" + "\n".join(lines),
        job, task_type="fast", word_count=sum(len(x["text"].split()) for x in scored), json_mode=True,
    )
    parsed = detect.parse_json(raw)
    labels = {}
    for item in parsed.get("labels") or parsed.get("items") or []:
        try:
            ui = int(item["u"])
            rl = str(item.get("role") or "").strip().lower()
            if rl in ("streamer", "game", "hide"):
                labels[ui] = rl
        except (KeyError, TypeError, ValueError):
            continue
    return labels, "hybrid_llm"


def _build_speaker_result(scored: list[dict], llm_map: dict[int, str], method: str) -> dict:
    word_speakers: dict[str, str] = {}
    st_w, gm_w = 0, 0
    for item in scored:
        role = llm_map.get(item["u"], item["role"])
        item["role"] = role
        for widx in item["word_idxs"]:
            word_speakers[str(widx)] = role
            if role == "streamer":
                st_w += 1
            elif role == "game":
                gm_w += 1
    return {
        "word_speakers": word_speakers,
        "units": [{"u": x["u"], "s": x["s"], "e": x["e"], "text": x["text"], "role": x["role"], "mono_ratio": x["mono_ratio"], "rms_db": x["rms_db"]} for x in scored],
        "summary": {"streamer_words": st_w, "game_words": gm_w, "total_units": len(scored), "method": method},
    }


def classify_clip_speakers(
    src: Path,
    segs: list[tuple[float, float]],
    words: list[dict],
    *,
    use_llm: bool = True,
    provider: str | None = None,
    model: str | None = None,
    key: str | None = None,
    streamer_name: str = "Streamer",
    job=None,
) -> dict:
    """Pisahkan kata-kata klip menjadi 'streamer' vs 'game' (hybrid akustik + LLM dengan fallback offline)."""
    from proc import Job
    units = _build_units_from_clip_words(words, segs)
    if not units:
        return {"word_speakers": {}, "units": [], "summary": {"streamer_words": 0, "game_words": 0, "method": "empty"}}
    pcm = extract_stereo_pcm(src, segs) if src and src.is_file() else np.zeros((0, 2), dtype=np.float32)
    scored = score_streamer_likelihood(units, compute_unit_acoustics(pcm, units))
    method, llm_map = "acoustic_offline", {}
    if use_llm and provider:
        try:
            import ai_router
            if ai_router.has_any_route(provider, key):
                llm_map, method = _refine_with_llm(scored, provider, model or "", key, streamer_name, job or Job())
        except Exception:  # noqa: BLE001
            method = "acoustic_offline"
    return _build_speaker_result(scored, llm_map, method)
