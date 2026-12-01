"""Modul murni 4-Layer Hard Exclusion (Zero-Repeat) untuk fitur 'Cari Momen Lain (AI)'.

Layer 1: Hard Pre-LLM Transcript Elision (teks klip lama dilipat -> LLM tidak bisa membacanya)
Layer 2: Exclude-Aware boundary clamping (fit_duration berhenti sebelum rentang terlarang)
Layer 3: Strict deterministic post-filter (tolak irisan >= 5% atau >= 2.0 detik)
Layer 4: Cross-session video identity matching (video YouTube / file sumber sama di History)
"""
import hashlib
import json
import re
from pathlib import Path
from urllib.parse import parse_qs, urlparse

_YT_ID_RE = re.compile(r"^[A-Za-z0-9_-]{11}$")
_FP_CHUNK = 1024 * 1024  # 1 MiB awal + 1 MiB akhir


def local_file_fingerprint(source_path: str | None) -> str | None:
    """Sidik jari cepat file lokal (ukuran + SHA-256 1 MiB awal & akhir) kebal rename/pindah folder."""
    raw = (source_path or "").strip()
    if not raw:
        return None
    p = Path(raw)
    try:
        if not p.is_file():
            return None
        size = p.stat().st_size
        h = hashlib.sha256()
        h.update(str(size).encode("ascii"))
        with open(p, "rb") as f:
            h.update(f.read(_FP_CHUNK))
            if size > _FP_CHUNK:
                f.seek(max(0, size - _FP_CHUNK))
                h.update(f.read(_FP_CHUNK))
        return f"fp:{size}:{h.hexdigest()[:24]}"
    except OSError:
        return None


def fmt_mmss(sec: float) -> str:
    s = max(0, int(round(sec)))
    return f"{s // 60}:{s % 60:02d}"


def _extract_youtube_id(raw_u: str) -> str | None:
    try:
        pu = urlparse(raw_u)
        host = (pu.hostname or "").lower().lstrip("www.")
        if host == "youtu.be":
            cand = pu.path.strip("/").split("/")[0]
            return cand if _YT_ID_RE.match(cand) else None
        if not host.endswith("youtube.com"):
            return None
        q = parse_qs(pu.query).get("v", [""])[0]
        if _YT_ID_RE.match(q):
            return q
        parts = [p for p in pu.path.split("/") if p]
        if len(parts) >= 2 and parts[0] in ("shorts", "live", "embed") and _YT_ID_RE.match(parts[1]):
            return parts[1]
    except Exception:  # noqa: BLE001
        return None
    return None


def normalize_video_key(source_url: str | None, source_path: str | None) -> tuple[str | None, str | None]:
    """Kembalikan (canonical_url_key, canonical_path_key) untuk pencocokan video sama lintas sesi."""
    ukey = None
    raw_u = (source_url or "").strip()
    if raw_u:
        vid = _extract_youtube_id(raw_u)
        ukey = f"yt:{vid}" if vid else raw_u.rstrip("/").lower()
    pkey = None
    raw_p = (source_path or "").strip()
    if raw_p:
        try:
            pkey = str(Path(raw_p).resolve()).lower()
        except OSError:
            pkey = raw_p.lower()
    return ukey, pkey


def merge_intervals(intervals: list[tuple[float, float]], gap: float = 0.4) -> list[tuple[float, float]]:
    clean = sorted((max(0.0, float(s)), max(0.0, float(e))) for s, e in intervals if float(e) > float(s))
    if not clean:
        return []
    merged = [clean[0]]
    for s, e in clean[1:]:
        ps, pe = merged[-1]
        if s <= pe + gap:
            merged[-1] = (ps, max(pe, e))
        else:
            merged.append((s, e))
    return merged


def _clip_raw_intervals(clip: dict) -> list[tuple[float, float]]:
    raw_segs = clip.get("segments")
    if isinstance(raw_segs, str):
        try:
            raw_segs = json.loads(raw_segs or "[]")
        except ValueError:
            raw_segs = []
    out: list[tuple[float, float]] = []
    if isinstance(raw_segs, list) and raw_segs:
        for seg in raw_segs:
            if isinstance(seg, dict) and seg.get("s") is not None and seg.get("e") is not None:
                s, e = float(seg["s"]), float(seg["e"])
                if e > s:
                    out.append((s, e))
    else:
        s, e = float(clip.get("start_s") or 0.0), float(clip.get("end_s") or 0.0)
        if e > s:
            out.append((s, e))
    if clip.get("hook_clip_on") and clip.get("peak_s") is not None:
        pk = max(0.0, float(clip["peak_s"]))
        out.append((pk, pk + 5.0))
    return out


def extract_excluded_ranges(clips: list[dict], pad_s: float = 0.5) -> list[tuple[float, float]]:
    """Ekstrak interval terlarang dari daftar klip (kompilasi = segmen individual, bukan full span)."""
    raw: list[tuple[float, float]] = []
    for c in clips or ():
        if c.get("status") == "cancelled":
            continue
        for s, e in _clip_raw_intervals(c):
            raw.append((max(0.0, s - pad_s), e + pad_s))
    return merge_intervals(raw)


def coverage_stats(excluded: list[tuple[float, float]], total_dur: float, clip_count: int, other_clips: int = 0) -> dict:
    dur = max(0.0, float(total_dur or 0.0))
    covered = sum(max(0.0, min(dur, e) - max(0.0, s)) for s, e in (excluded or ())) if dur > 0 else 0.0
    pct = round(min(100.0, (covered / dur) * 100.0), 1) if dur > 0 else 0.0
    return {
        "clip_count": int(clip_count),
        "other_session_clips": int(other_clips),
        "covered_s": round(covered, 1),
        "covered_pct": pct,
        "free_s": round(max(0.0, dur - covered), 1),
    }


def overlap_metrics(s1: float, e1: float, s2: float, e2: float) -> tuple[float, float]:
    """Kembalikan (detik_irisan, rasio_irisan_terhadap_klip_terpendek)."""
    ov = max(0.0, min(e1, e2) - max(s1, s2))
    if ov <= 0.0:
        return 0.0, 0.0
    shortest = max(0.1, min(max(0.1, e1 - s1), max(0.1, e2 - s2)))
    return ov, ov / shortest


def is_blocked(
    start_s: float,
    end_s: float,
    excluded: list[tuple[float, float]] | None,
    *,
    max_ratio: float = 0.05,
    max_overlap_s: float = 2.0,
) -> bool:
    """Layer 3: Tolak mutlak jika irisan >= max_ratio (5%) ATAU >= max_overlap_s (2.0 detik)."""
    for xs, xe in excluded or ():
        ov_s, ratio = overlap_metrics(start_s, end_s, xs, xe)
        if ov_s >= max_overlap_s or ratio >= max_ratio:
            return True
    return False


def unit_is_blocked(unit: dict, excluded: list[tuple[float, float]] | None) -> bool:
    if not excluded:
        return False
    us, ue = float(unit["s"]), float(unit["e"])
    mid = (us + ue) * 0.5
    for xs, xe in excluded:
        if xs <= mid <= xe:
            return True
        ov_s, ratio = overlap_metrics(us, ue, xs, xe)
        if ratio >= 0.35 or ov_s >= 1.2:
            return True
    return False


def build_masked_transcript_lines(
    idxs: list[int],
    units: list[dict],
    excluded: list[tuple[float, float]] | None,
    fmt_line_fn,
) -> tuple[str, int]:
    """Layer 1: Lipat unit terblokir menjadi marker [TERKUNCI] sehingga LLM tidak bisa membaca teksnya."""
    lines: list[str] = []
    free_count = 0
    blk_start: float | None = None
    blk_end: float = 0.0

    def _flush_blocked():
        nonlocal blk_start
        if blk_start is not None:
            lines.append(f"--- [TERKUNCI: {fmt_mmss(blk_start)}-{fmt_mmss(blk_end)} sudah pernah diklip, DILARANG DIPILIH] ---")
            blk_start = None

    for i in idxs:
        u = units[i]
        if unit_is_blocked(u, excluded):
            if blk_start is None:
                blk_start = float(u["s"])
            blk_end = float(u["e"])
        else:
            _flush_blocked()
            lines.append(fmt_line_fn(i))
            free_count += 1
    _flush_blocked()
    return "\n".join(lines), free_count


def window_has_free_span(idxs: list[int], units: list[dict], excluded: list[tuple[float, float]] | None, min_span_s: float) -> bool:
    if not excluded:
        return bool(idxs)
    cur_start: float | None = None
    cur_end: float = 0.0
    for i in idxs:
        u = units[i]
        if unit_is_blocked(u, excluded):
            cur_start = None
            continue
        if cur_start is None:
            cur_start = float(u["s"])
        cur_end = float(u["e"])
        if (cur_end - cur_start) >= min_span_s:
            return True
    return False


def _trim_blocked_bounds(units: list[dict], a: int, b: int, excluded: list[tuple[float, float]]) -> tuple[int, int] | None:
    while a <= b and unit_is_blocked(units[a], excluded):
        a += 1
    while b >= a and unit_is_blocked(units[b], excluded):
        b -= 1
    if a > b or any(unit_is_blocked(units[k], excluded) for k in range(a, b + 1)):
        return None
    return a, b


def _clip_ts_against_excluded(start: float, end: float, excluded: list[tuple[float, float]]) -> tuple[float, float]:
    for xs, xe in excluded:
        if start < xe and end > xs:
            if start >= xs:
                start = min(end, xe)
            elif end <= xe:
                end = max(start, xs)
    return start, end


def clamp_unit_range(
    units: list[dict],
    a: int,
    b: int,
    lo: float,
    hi: float,
    total_dur: float,
    excluded: list[tuple[float, float]] | None,
) -> tuple[int, int, float, float] | None:
    """Layer 2: Rapikan rentang [a..b] agar masuk lo..hi TANPA melebar masuk ke rentang terlarang."""
    n = len(units)
    if n == 0:
        return None
    a, b = max(0, min(a, n - 1)), max(0, min(b, n - 1))
    if b < a:
        a, b = b, a
    if excluded:
        trimmed = _trim_blocked_bounds(units, a, b, excluded)
        if trimmed is None:
            return None
        a, b = trimmed
    while b > a and units[b]["e"] - units[a]["s"] > hi:
        b -= 1
    while units[b]["e"] - units[a]["s"] < lo and b + 1 < n and units[b + 1]["e"] - units[a]["s"] <= hi:
        if excluded and unit_is_blocked(units[b + 1], excluded):
            break
        b += 1
    start, end = max(0.0, units[a]["s"] - 0.15), min(total_dur, units[b]["e"] + 0.35)
    if excluded:
        start, end = _clip_ts_against_excluded(start, end, excluded)
    return (a, b, start, end) if (end - start >= lo * 0.6) else None


def filter_fresh_candidates(
    cands: list[dict],
    excluded: list[tuple[float, float]] | None,
    clip_count: int,
    *,
    max_ratio: float = 0.05,
    max_overlap_s: float = 2.0,
) -> list[dict]:
    """Layer 3: Pilih kandidat skor tertinggi yang 100% bebas irisan terhadap excluded & sesama terpilih."""
    ordered = sorted(cands, key=lambda c: c["score_total"], reverse=True)
    chosen: list[dict] = []
    for c in ordered:
        if excluded and is_blocked(c["start_s"], c["end_s"], excluded, max_ratio=max_ratio, max_overlap_s=max_overlap_s):
            continue
        if all(c["end_s"] <= o["start_s"] or c["start_s"] >= o["end_s"] for o in chosen):
            chosen.append(c)
        if len(chosen) >= clip_count:
            break
    return chosen


def bridge_crosses_excluded(e_prev: float, s_next: float, excluded: list[tuple[float, float]] | None) -> bool:
    if not excluded or s_next <= e_prev:
        return False
    return any(xs < s_next and xe > e_prev for xs, xe in excluded)
