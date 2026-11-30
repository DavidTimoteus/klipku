"""Percepatan transkrip Klipku:
1. Cache transkrip lokal per video (ulang prompt/durasi = 0 detik instan).
2. YouTube VTT <c> Fast-Track (tarik subtitle timestamp per kata dari YouTube dalam ~2-5 detik;
   fallback mulus ke Whisper GPU CUDA jika video tidak punya subtitle VTT).
"""
import hashlib
import json
import re
from pathlib import Path

from config import DATA

CACHE_DIR = DATA / "transcript_cache"
_TS_RE = re.compile(r"(\d{2}):(\d{2}):(\d{2})[.,](\d{3})")
_CUE_TIME_RE = re.compile(r"(\d{2}:\d{2}:\d{2}[.,]\d{3})\s*-->\s*(\d{2}:\d{2}:\d{2}[.,]\d{3})")
_INLINE_TAG_RE = re.compile(r"<(\d{2}:\d{2}:\d{2}[.,]\d{3})><c>(.*?)</c>")
_HTML_TAG_RE = re.compile(r"<[^>]+>")


def _to_seconds(ts: str) -> float:
    m = _TS_RE.match(ts.strip())
    if not m:
        return 0.0
    h, mn, s, ms = (int(x) for x in m.groups())
    return round(h * 3600 + mn * 60 + s + ms / 1000.0, 3)


def cache_key(source_type: str, source_url: str | None, src_path: Path, language: str | None) -> str:
    lang = (language or "auto").strip().lower()
    if source_type == "url" and source_url:
        raw = f"url|{source_url.strip()}|{lang}"
    else:
        st = src_path.stat()
        raw = f"file|{src_path.name}|{st.st_size}|{st.st_mtime_ns}|{lang}"
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()[:24]


def load_cache(key: str) -> dict | None:
    fp = CACHE_DIR / f"{key}.json"
    if not fp.is_file():
        return None
    try:
        data = json.loads(fp.read_text(encoding="utf-8"))
        if isinstance(data, dict) and data.get("words"):
            return data
    except Exception:  # noqa: BLE001
        pass
    return None


def save_cache(key: str, tr: dict):
    try:
        CACHE_DIR.mkdir(parents=True, exist_ok=True)
        (CACHE_DIR / f"{key}.json").write_text(json.dumps(tr, ensure_ascii=False), encoding="utf-8")
    except Exception:  # noqa: BLE001
        pass


def _parse_cue_words(body: str, cue_s: float, cue_e: float) -> list[dict]:
    """Ekstrak kata bertimestamp dari satu cue VTT (mendukung tag <c> YouTube maupun cue polos)."""
    dur = max(0.08, cue_e - cue_s)
    if "<c>" in body:
        # Bagian sebelum timestamp inline pertama memakai cue_s
        first_m = _INLINE_TAG_RE.search(body)
        prefix = _HTML_TAG_RE.sub("", body[: first_m.start()]).strip() if first_m else ""
        events: list[tuple[float, str]] = []
        if prefix:
            events.append((cue_s, prefix))
        for m in _INLINE_TAG_RE.finditer(body):
            txt = _HTML_TAG_RE.sub("", m.group(2)).strip()
            if txt:
                events.append((_to_seconds(m.group(1)), txt))
        out = []
        for i, (ts, chunk) in enumerate(events):
            nxt_t = events[i + 1][0] if i + 1 < len(events) else cue_e
            tokens = [x for x in chunk.split() if x]
            step = max(0.04, (max(ts + 0.05, nxt_t) - ts) / max(1, len(tokens)))
            for j, tok in enumerate(tokens):
                ws = round(ts + j * step, 3)
                out.append({"t": tok, "s": ws, "e": round(min(cue_e, ws + step), 3)})
        return out

    plain = _HTML_TAG_RE.sub("", body).strip()
    tokens = [x for x in plain.split() if x]
    if not tokens:
        return []
    step = max(0.04, dur / len(tokens))
    return [
        {"t": tok, "s": round(cue_s + i * step, 3), "e": round(min(cue_e, cue_s + (i + 1) * step), 3)}
        for i, tok in enumerate(tokens)
    ]


def _dedupe_cue_body(payload_lines: list[str], last_clean: str) -> tuple[str | None, str]:
    raw_body = " ".join(payload_lines)
    clean_all = re.sub(r"\s+", " ", _HTML_TAG_RE.sub("", raw_body)).strip()
    if not clean_all or clean_all == last_clean:
        return None, last_clean
    if last_clean and clean_all.startswith(last_clean) and len(payload_lines) > 1:
        raw_body = payload_lines[-1]
        clean_all = re.sub(r"\s+", " ", _HTML_TAG_RE.sub("", raw_body)).strip()
        if not clean_all or clean_all == last_clean:
            return None, last_clean
    return raw_body, clean_all


def parse_vtt(vtt_text: str) -> tuple[list[dict], list[dict]]:
    """Parse teks WebVTT YouTube (hapus duplikasi rolling line otomatis) -> (words, segments)."""
    words: list[dict] = []
    segments: list[dict] = []
    last_clean = ""

    for blk in re.split(r"\r?\n\r?\n+", vtt_text or ""):
        lines = [ln.strip() for ln in blk.splitlines() if ln.strip()]
        tm_idx = next((i for i, ln in enumerate(lines) if _CUE_TIME_RE.search(ln)), None)
        if tm_idx is None or tm_idx + 1 >= len(lines):
            continue
        m = _CUE_TIME_RE.search(lines[tm_idx])
        cue_s, cue_e = _to_seconds(m.group(1)), _to_seconds(m.group(2))
        if cue_e <= cue_s + 0.02:
            continue
        raw_body, clean_all = _dedupe_cue_body(lines[tm_idx + 1 :], last_clean)
        if not raw_body:
            continue
        last_clean = clean_all
        cue_words = _parse_cue_words(raw_body, cue_s, cue_e)
        if cue_words and (not words or cue_words[0]["s"] >= words[-1]["s"]):
            words.extend(cue_words)
            segments.append({"s": cue_words[0]["s"], "e": cue_words[-1]["e"], "text": clean_all})
    return words, segments


def is_youtube_url(url: str | None) -> bool:
    u = (url or "").lower()
    return "youtube.com/" in u or "youtu.be/" in u


def _pick_vtt_file(vtt_dir: Path, preferred_langs: list[str]) -> tuple[Path | None, str | None]:
    files = list(vtt_dir.glob("*.vtt"))
    if not files:
        return None, None
    for lang in preferred_langs:
        hit = next((f for f in files if f".{lang}." in f.name.lower() or f.name.lower().endswith(f".{lang}.vtt")), None)
        if hit:
            return hit, lang
    first = files[0]
    parts = first.stem.split(".")
    return first, (parts[-1] if len(parts) > 1 else None)


def fetch_youtube_vtt(url: str, work: Path, language: str | None, cookies_opts: dict | None, job, emit) -> dict | None:
    """Tarik subtitle VTT <c> langsung dari YouTube dalam ~2-5 detik (0 detik Whisper)."""
    if not is_youtube_url(url):
        return None
    import yt_dlp

    vtt_dir = work / "vtt_sub"
    vtt_dir.mkdir(parents=True, exist_ok=True)
    langs = [x for x in (language, "id", "en") if x]
    langs = list(dict.fromkeys(langs))

    ydl_opts = {
        "skip_download": True,
        "writesubtitles": True,
        "writeautomaticsub": True,
        "subtitlesformat": "vtt",
        "subtitleslangs": langs,
        "outtmpl": str(vtt_dir / "sub.%(ext)s"),
        "quiet": True,
        "no_warnings": True,
        "socket_timeout": 15,
        **(cookies_opts or {}),
    }
    try:
        emit("progress", stage="transcribe", pct=15, detail="Mengecek subtitle cepat YouTube (VTT)...")
        with yt_dlp.YoutubeDL(ydl_opts) as ydl:
            ydl.extract_info(url, download=True)
        job.check()
        vtt_file, det_lang = _pick_vtt_file(vtt_dir, langs)
        if not vtt_file:
            return None
        words, segments = parse_vtt(vtt_file.read_text(encoding="utf-8", errors="ignore"))
        if len(words) < 25:
            return None
        emit("progress", stage="transcribe", pct=100, detail=f"Subtitle YouTube VTT dimuat ({len(words)} kata)")
        emit("log", text=f"Transkrip Fast-Track YouTube VTT ({det_lang or 'auto'}): {len(words)} kata — selesai instan!")
        return {"engine": "youtube:vtt", "words": words, "segments": segments, "language": det_lang or language}
    except Exception:  # noqa: BLE001
        return None
