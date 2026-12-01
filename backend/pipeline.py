"""Antrian kerja + pipeline fetch -> transcribe -> detect -> render.

Satu worker thread: satu pekerjaan jalan pada satu waktu supaya laptop tetap ringan.
Progres dikirim sebagai event (dibaca UI lewat SSE).
"""
import json
import queue
import shutil
import threading
import time
import traceback
from datetime import datetime
from pathlib import Path

import db
import keys
from config import COOKIES_FILE, DATA, DEFAULT_OUTPUT
from detect import detect, ensure_ai_route
from fetch import download, safe_name
from proc import Cancelled, Job, probe
from render import clip_segments, render_clip
import styles
from tracking import analyze
from transcribe import transcribe_online

_q: "queue.Queue[tuple]" = queue.Queue()
_jobs: dict[str, Job] = {}
_events: dict[str, list] = {}
_cond = threading.Condition()
_jobs_lock = threading.Lock()


# ---------- event ----------

def emit(session_id, kind, **data):
    with _cond:
        lst = _events.setdefault(session_id, [])
        lst.append({"seq": len(lst), "kind": kind, "ts": time.time(), **data})
        if len(lst) > 2000:
            del lst[:500]
            for i, e in enumerate(lst):
                e["seq"] = i
        _cond.notify_all()


_last_prog = {}


def progress(session_id, stage, pct, detail=None, force=False):
    """Kirim progres maksimal 4x per detik per sesi (kecuali force)."""
    now_ = time.time()
    if not force and now_ - _last_prog.get(session_id, 0) < 0.25:
        return
    _last_prog[session_id] = now_
    emit(session_id, "progress", stage=stage, pct=round(max(0.0, min(100.0, pct)), 1), detail=detail)


def events_since(session_id, seq, timeout=15.0):
    with _cond:
        lst = _events.get(session_id, [])
        if len(lst) <= seq:
            _cond.wait(timeout)
            lst = _events.get(session_id, [])
        return lst[seq:]


def log_line(session_id, text):
    emit(session_id, "log", text=text)
    s = db.one("SELECT output_dir FROM sessions WHERE id=?", (session_id,))
    if s:
        try:
            p = work_dir(session_id, s["output_dir"])
            p.mkdir(parents=True, exist_ok=True)
            with open(p / "pipeline.log", "a", encoding="utf-8") as f:
                f.write(f"{datetime.now():%H:%M:%S} {text}\n")
        except OSError:
            pass


# ---------- path ----------

def output_root() -> Path:
    d = db.get_settings().get("output_dir")
    return Path(d) if d else DEFAULT_OUTPUT


def work_dir(session_id, output_dir) -> Path:
    return Path(output_dir) / ".work" / session_id


def result_dir(session) -> Path:
    # tanggal lokal laptop (created_at disimpan UTC)
    created = datetime.fromisoformat(session["created_at"].replace("Z", "+00:00")).astimezone().strftime("%Y-%m-%d")
    return Path(session["output_dir"]) / f"{created} {safe_name(session['title'] or 'video', 50)} ({session['id'][:4]})"


# ---------- API dipanggil server ----------

def _ensure_output_dir(requested: str | None, st: dict) -> Path:
    """Pastikan folder hasil bisa ditulis; jika folder default diblokir (mis. Controlled Folder Access), fallback ke DATA/output."""
    custom = bool(requested or st.get("output_dir"))
    target = Path(requested or st.get("output_dir") or DEFAULT_OUTPUT)

    def _try_dir(p: Path):
        p.mkdir(parents=True, exist_ok=True)
        probe_f = p / ".klipku-write-test"
        probe_f.write_text("ok", encoding="utf-8")
        probe_f.unlink(missing_ok=True)

    try:
        _try_dir(target)
        return target
    except OSError as e:
        if not custom:
            fallback = DATA / "output"
            try:
                _try_dir(fallback)
                return fallback
            except OSError:
                pass
        raise ValueError(
            f"Folder hasil tidak bisa ditulis ({target}): {e}. Buka Pengaturan → Folder hasil → Ganti ke folder lain."
        ) from None


def create_session(params: dict) -> dict:
    st = db.get_settings()
    sid = db.new_id()
    out = _ensure_output_dir(params.get("output_dir"), st)
    src_type = "url" if params.get("url") else "file"
    provider = params.get("provider") or st.get("provider") or "groq"
    model = params.get("model") or st.get("model") or "openai/gpt-oss-120b"
    tmode = params.get("transcribe_mode") or st.get("transcribe_mode") or "online"
    if tmode not in ("offline", "online"):
        tmode = "online"
    clip_count = max(1, min(10, int(params.get("clip_count") or st.get("clip_count") or 5)))
    clip_dur = params.get("clip_duration") or st.get("clip_duration") or "30-60"
    if clip_dur not in ("30", "60", "90", "30-60", "60-90"):
        clip_dur = "30-60"
    db.exec_(
        "INSERT INTO sessions(id, source_type, source_url, source_path, title, provider, model, transcribe_mode, "
        "clip_count, clip_duration, stage, output_dir, language, created_at, updated_at) "
        "VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
        (
            sid, src_type, params.get("url"), params.get("file_path"),
            Path(params["file_path"]).stem if src_type == "file" else None,
            provider, model, tmode, clip_count, clip_dur, "queued", str(out),
            params.get("language"), db.now(), db.now(),
        ),
    )
    sub_lang = (params.get("subtitle_lang") or "").strip().lower()
    if sub_lang not in ("", "id", "en", "ms", "ja", "ko"):
        sub_lang = ""
    opts = {
        "format": params.get("format") or "face916",
        "resolution": params.get("resolution") or st.get("resolution") or "1080p",
        "subtitle_on": 1 if params.get("subtitle_on", True) else 0,
        "subtitle_lang": sub_lang,
        "gaming_split": float(params.get("gaming_split") or 0.40),
        "caption_style_id": params.get("caption_style_id") or st.get("caption_style_id") or styles.DEFAULT_ID,
        "subtitle_engine": params.get("subtitle_engine") or st.get("subtitle_engine") or "gloss_v2",
        "subtitle_theme": params.get("subtitle_theme") or st.get("subtitle_theme") or "kacaunk",
        "subtitle_motion": params.get("subtitle_motion") or st.get("subtitle_motion") or "kacaunk_duo_alt",
        "title_overlay": 1 if params.get("title_overlay") else 0,
        "hook_clip_on": 1 if params.get("hook_clip_on") else 0,
        "prompt": (params.get("prompt") or "").strip()[:300],
        "compile_mode": 1 if params.get("compile_mode") else 0,
        "manual_clips": params.get("manual_clips") or [],
        "gaming_crop": params.get("gaming_crop") or {},
        "speaker_sub_mode": params.get("speaker_sub_mode") or st.get("speaker_sub_mode") or "off",
    }
    db.update("sessions", sid, {"opts": json.dumps(opts)})
    _jobs[sid] = Job()
    _q.put(("pipeline", sid, opts))
    emit(sid, "stage", stage="queued")
    return db.one("SELECT * FROM sessions WHERE id=?", (sid,))


def retry(session_id):
    """Ulangi pipeline sesi yang gagal/dibatalkan dengan pilihan yang sama."""
    s = db.one("SELECT * FROM sessions WHERE id=?", (session_id,))
    opts = json.loads(s.get("opts") or "{}")
    st = db.get_settings()
    opts = {"format": "face916", "resolution": st["resolution"], "subtitle_on": 1, "subtitle_lang": "",
            "gaming_split": 0.40,
            "caption_style_id": st.get("caption_style_id") or styles.DEFAULT_ID, "title_overlay": 0,
            "hook_clip_on": 0, "prompt": "", "compile_mode": 0, **opts}
    # pakai pengaturan terbaru: biasanya user baru memperbaiki key/mode/provider sebelum Coba lagi
    with _jobs_lock:
        if session_id in _jobs:
            raise SessionBusy("Sesi ini masih dalam proses, tunggu hingga selesai.")
        db.update("sessions", session_id, {"stage": "queued", "error": None,
                                           "transcribe_mode": st["transcribe_mode"],
                                           "provider": st["provider"], "model": st["model"]})
        _jobs[session_id] = Job()
        emit(session_id, "stage", stage="queued")
        _q.put(("pipeline", session_id, opts))


class SessionBusy(RuntimeError):
    pass


def parse_timestamp_s(val) -> float:
    """Parse detik float/int atau string MM:SS / HH:MM:SS menjadi detik float."""
    if isinstance(val, (int, float)):
        return max(0.0, float(val))
    s = str(val or "").strip()
    if not s:
        raise ValueError("Timestamp kosong")
    if ":" not in s:
        return max(0.0, float(s.replace(",", ".")))
    parts = [float(p.strip()) for p in s.split(":")]
    if len(parts) == 2:
        return max(0.0, parts[0] * 60.0 + parts[1])
    if len(parts) == 3:
        return max(0.0, parts[0] * 3600.0 + parts[1] * 60.0 + parts[2])
    raise ValueError(f"Format timestamp tidak valid: {val}")


def _normalize_manual_clips(raw_list: list, duration_s: float) -> list[dict]:
    out = []
    for idx, item in enumerate(raw_list or [], 1):
        if not isinstance(item, dict):
            continue
        s = min(duration_s, parse_timestamp_s(item.get("start_s", 0)))
        e = min(duration_s, parse_timestamp_s(item.get("end_s", 0)))
        if e - s < 1.5:
            continue
        title = (str(item.get("title") or "").strip() or f"Klip Manual #{idx}")[:100]
        out.append({
            "start_s": round(s, 3), "end_s": round(e, 3),
            "score_total": 100, "score_hook": 100, "score_flow": 100, "score_value": 100,
            "heat_score": 0, "reason": "Dipilih manual berdasarkan timestamp user.",
            "hook_title": title, "peak_s": round(s + (e - s) * 0.45, 3), "segments": [],
        })
    return out


def _build_manual_insert_tuple(cid: str, session_id: str, next_rank: int, s0: float, e0: float,
                               hook: str, fmt: str | None, opts: dict, st: dict) -> tuple:
    now_ts = db.now()
    return (
        cid, session_id, next_rank, round(s0, 3), round(e0, 3), 100, 100, 100, 100, 0,
        "Klip manual timestamp user.", hook, fmt or opts.get("format") or "face916",
        opts.get("subtitle_on", 1), opts.get("gaming_split", 0.40),
        opts.get("resolution") or st.get("resolution") or "1080p", "pending",
        opts.get("caption_style_id") or st.get("caption_style_id") or styles.DEFAULT_ID,
        opts.get("subtitle_engine") or st.get("subtitle_engine") or "gloss_v2",
        opts.get("subtitle_theme") or st.get("subtitle_theme") or "kacaunk",
        opts.get("subtitle_motion") or st.get("subtitle_motion") or "kacaunk_duo_alt",
        json.dumps(opts.get("gaming_crop") or {}), opts.get("title_overlay", 0), 0,
        round(s0 + (e0 - s0) * 0.45, 3), "[]", now_ts, now_ts,
    )


def add_manual_clip(session_id: str, start_s: float, end_s: float, title: str = "",
                    fmt: str | None = None, render_now: bool = True) -> dict:
    """Tambah 1 klip manual berdasarkan timestamp pada sesi yang sudah ada."""
    s = db.one("SELECT * FROM sessions WHERE id=?", (session_id,))
    if not s:
        raise ValueError("Sesi tidak ditemukan")
    dur = float(s.get("duration_s") or 0.0)
    s0 = max(0.0, float(start_s))
    e0 = min(dur, float(end_s)) if dur > 0 else float(end_s)
    if e0 - s0 < 1.5:
        raise ValueError("Durasi klip manual minimal 1.5 detik (pastikan Waktu Akhir > Awal).")
    st, opts = db.get_settings(), json.loads(s.get("opts") or "{}")
    rank_row = db.one("SELECT COALESCE(MAX(rank), 0) AS mx FROM clips WHERE session_id=?", (session_id,))
    next_rank = int((rank_row or {}).get("mx") or 0) + 1
    cid = db.new_id()
    hook = (title or "").strip()[:100] or f"Klip Manual #{next_rank}"
    row_tuple = _build_manual_insert_tuple(cid, session_id, next_rank, s0, e0, hook, fmt, opts, st)
    db.exec_(
        "INSERT INTO clips(id, session_id, rank, start_s, end_s, score_total, score_hook, score_flow, score_value, "
        "heat_score, reason, hook_title, format, subtitle_on, gaming_split, resolution, status, caption_style_id, "
        "subtitle_engine, subtitle_theme, subtitle_motion, gaming_crop, title_overlay, hook_clip_on, peak_s, segments, created_at, updated_at) "
        "VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
        row_tuple,
    )
    emit(session_id, "clips")
    if render_now:
        render_again(session_id, [cid])
    return db.one("SELECT * FROM clips WHERE id=?", (cid,))


def _same_source_session(row_s: dict, ukey: str | None, pkey: str | None, fp_key: str | None) -> bool:
    import moment_filter
    ok_u, ok_p = moment_filter.normalize_video_key(row_s.get("source_url"), row_s.get("source_path"))
    if (ukey and ok_u == ukey) or (pkey and ok_p == pkey):
        return True
    return bool(fp_key and not ok_u and moment_filter.local_file_fingerprint(row_s.get("source_path")) == fp_key)


def collect_session_excluded_clips(session_id: str, include_other_sessions: bool = True) -> tuple[list[dict], int]:
    """Kumpulkan semua klip sesi ini (termasuk soft-deleted) + klip dari sesi lain dengan video sumber sama."""
    import moment_filter
    s = db.one("SELECT id, source_url, source_path FROM sessions WHERE id=?", (session_id,))
    if not s:
        return [], 0
    # Sengaja TIDAK memfilter deleted_at IS NULL agar klip soft-deleted tetap terkunci anti-duplikat!
    own = db.all_("SELECT * FROM clips WHERE session_id=? AND status != 'cancelled'", (session_id,))
    other_clips: list[dict] = []
    if include_other_sessions:
        ukey, pkey = moment_filter.normalize_video_key(s.get("source_url"), s.get("source_path"))
        fp_key = None if ukey else moment_filter.local_file_fingerprint(s.get("source_path"))
        if ukey or pkey or fp_key:
            for row_s in db.all_("SELECT id, source_url, source_path FROM sessions WHERE id != ?", (session_id,)):
                if _same_source_session(row_s, ukey, pkey, fp_key):
                    other_clips.extend(db.all_("SELECT * FROM clips WHERE session_id=? AND status != 'cancelled'", (row_s["id"],)))
    return own + other_clips, len(other_clips)


def soft_delete_clip(clip_id: str) -> dict:
    """Soft-delete klip dari tampilan galeri (record & timestamp tetap dikunci untuk anti-duplikat AI)."""
    c = db.one("SELECT id, session_id, output_path, thumb_path, deleted_at FROM clips WHERE id=?", (clip_id,))
    if not c:
        raise ValueError("Klip tidak ditemukan.")
    sid = c["session_id"]
    with _jobs_lock:
        if sid in _jobs:
            raise SessionBusy("Sesi masih dalam proses, tunggu selesai sebelum menghapus klip.")
    if not c.get("deleted_at"):
        db.update("clips", clip_id, {"deleted_at": db.now()})
    for fp in (c.get("output_path"), c.get("thumb_path")):
        if fp:
            try:
                Path(fp).unlink(missing_ok=True)
            except OSError:
                pass
            if fp.endswith(".mp4"):
                try:
                    Path(fp).with_name(Path(fp).stem + "_thumbnail.png").unlink(missing_ok=True)
                except OSError:
                    pass
    emit(sid, "clips")
    row_cnt = db.one("SELECT COUNT(*) AS n FROM clips WHERE session_id=? AND deleted_at IS NOT NULL", (sid,))
    return {"ok": True, "soft_deleted": True, "clip_id": clip_id, "soft_deleted_count": int((row_cnt or {}).get("n") or 0)}


def _unlink_file_bytes(p: Path, keep_res: Path | None) -> int:
    try:
        if keep_res and p.resolve() == keep_res:
            return 0
        sz = p.stat().st_size
        p.unlink(missing_ok=True)
        return sz
    except OSError:
        return 0


def _unlink_tree_bytes(target: Path, keep_file: Path | None = None) -> int:
    if not target.exists():
        return 0
    keep_res = keep_file.resolve() if (keep_file and keep_file.exists()) else None
    if target.is_file():
        return _unlink_file_bytes(target, keep_res)
    freed = 0
    for p in sorted(target.rglob("*"), reverse=True):
        if p.is_file():
            freed += _unlink_file_bytes(p, keep_res)
        elif p.is_dir():
            try:
                p.rmdir()
            except OSError:
                pass
    try:
        if not any(target.iterdir()):
            target.rmdir()
    except OSError:
        pass
    return freed


def clear_session_temp(session_id: str, include_source: bool = False) -> dict:
    """Hard delete permanen semua klip sesi (aktif + soft-deleted) & bersihkan file temp render."""
    s = db.one("SELECT * FROM sessions WHERE id=?", (session_id,))
    if not s:
        raise ValueError("Sesi tidak ditemukan.")
    with _jobs_lock:
        if session_id in _jobs:
            raise SessionBusy("Sesi masih dalam proses, tunggu selesai sebelum Clear Temp.")
    all_clips = db.all_("SELECT id, output_path, thumb_path, deleted_at FROM clips WHERE session_id=?", (session_id,))
    soft_n = sum(1 for c in all_clips if c.get("deleted_at"))
    total_n = len(all_clips)
    freed = 0
    for c in all_clips:
        for fp in (c.get("output_path"), c.get("thumb_path")):
            if fp:
                freed += _unlink_tree_bytes(Path(fp))
    freed += _unlink_tree_bytes(result_dir(s))
    src_p = Path(s["source_path"]) if s.get("source_path") else None
    keep_p = None if include_source else src_p
    freed += _unlink_tree_bytes(work_dir(session_id, s["output_dir"]), keep_file=keep_p)
    db.exec_("DELETE FROM clips WHERE session_id=?", (session_id,))
    if include_source:
        if src_p:
            freed += _unlink_tree_bytes(src_p)
        db.exec_("DELETE FROM transcripts WHERE session_id=?", (session_id,))
        db.update("sessions", session_id, {"source_path": None})
    emit(session_id, "clips")
    return {
        "ok": True,
        "deleted_clips": total_n,
        "deleted_soft": soft_n,
        "freed_bytes": freed,
        "include_source": bool(include_source),
    }


def redetect_readiness(session_id: str) -> dict:
    """Pre-flight check sinkron: pastikan source.mp4 & transkrip ada sebelum Cari Momen Lain."""
    import moment_filter
    s = db.one("SELECT * FROM sessions WHERE id=?", (session_id,))
    if not s:
        return {"can_redetect": False, "redetect_reason": "Sesi tidak ditemukan.", "excluded_stats": {}}
    tr = db.one("SELECT words FROM transcripts WHERE session_id=?", (session_id,))
    has_words = False
    if tr and tr.get("words"):
        try:
            has_words = bool(json.loads(tr["words"]))
        except ValueError:
            has_words = False
    src = Path(s.get("source_path") or "")
    all_clips, other_n = collect_session_excluded_clips(session_id, include_other_sessions=True)
    own_n = len(all_clips) - other_n
    excluded = moment_filter.extract_excluded_ranges(all_clips)
    stats = moment_filter.coverage_stats(excluded, float(s.get("duration_s") or 0.0), own_n, other_n)
    if not has_words:
        return {"can_redetect": False, "redetect_reason": "Transkrip sesi belum tersedia.", "excluded_stats": stats}
    if not src.is_file():
        return {"can_redetect": False, "redetect_reason": "File video sumber sudah dihapus/dipindahkan.", "excluded_stats": stats}
    return {"can_redetect": True, "redetect_reason": None, "excluded_stats": stats}


def redetect_moments(session_id: str, params: dict) -> dict:
    """Antrekan pencarian momen AI baru tanpa download/transkrip ulang (append-only)."""
    rd = redetect_readiness(session_id)
    if not rd["can_redetect"]:
        raise ValueError(rd["redetect_reason"] or "Sesi tidak siap untuk analisis ulang.")
    st = db.get_settings()
    prov = st.get("provider") or "gemini"
    ensure_ai_route(prov, keys.get(prov), st)
    with _jobs_lock:
        if session_id in _jobs:
            raise SessionBusy("Sesi ini masih dalam proses, tunggu hingga selesai.")
        db.update("sessions", session_id, {"stage": "queued", "error": None})
        _jobs[session_id] = Job()
        emit(session_id, "stage", stage="queued")
        _q.put(("redetect", session_id, dict(params)))
    return {"ok": True, "queued": True, "excluded_stats": rd["excluded_stats"]}


def render_again(session_id, clip_ids=None):
    with _jobs_lock:
        if session_id in _jobs:
            raise SessionBusy("Sesi ini masih dalam proses, tunggu hingga selesai.")
        db.update("sessions", session_id, {"stage": "queued", "error": None})
        _jobs[session_id] = Job()
        _q.put(("render", session_id, {"clip_ids": clip_ids}))


def cancel(session_id):
    job = _jobs.get(session_id)
    if job:
        job.cancel()


def queue_variant(vid, attempt):
    _q.put(("variant", vid, {"attempt": attempt}))


def start_worker():
    threading.Thread(target=_worker, name="klipku-worker", daemon=True).start()


# ---------- worker ----------

def _worker():
    while True:
        kind, sid, opts = _q.get()
        if kind == "variant":
            import variants
            try:
                variants.run(sid, opts["attempt"])
            except Exception:
                traceback.print_exc()
            finally:
                _q.task_done()
            continue
        job = _jobs.get(sid) or Job()
        had_clips = bool(db.one("SELECT 1 FROM clips WHERE session_id=?", (sid,))) if kind == "redetect" else False
        try:
            if kind == "pipeline":
                _run_pipeline(sid, opts, job)
            elif kind == "redetect":
                _run_redetect(sid, opts, job)
            else:
                _run_render(sid, opts.get("clip_ids"), job)
        except Cancelled:
            if kind == "redetect" and had_clips:
                db.update("sessions", sid, {"stage": "done", "error": None})
                emit(sid, "stage", stage="done", failed=0)
                log_line(sid, "Cari momen lain dibatalkan. Klip lama tetap aman.")
            else:
                db.update("sessions", sid, {"stage": "cancelled", "error": None})
                db.exec_("UPDATE clips SET status='cancelled' WHERE session_id=? AND status IN ('pending','tracking','rendering')", (sid,))
                emit(sid, "stage", stage="cancelled")
                log_line(sid, "Dibatalkan.")
        except Exception as e:  # noqa: BLE001
            msg = str(e) or e.__class__.__name__
            if kind == "redetect" and had_clips:
                # Non-destructive rollback: jangan ubah stage ke 'error' agar tombol 'Coba lagi' tidak menghapus klip lama!
                db.update("sessions", sid, {"stage": "done", "error": f"Cari momen baru gagal: {msg}"})
                emit(sid, "stage", stage="done", error=f"Cari momen baru gagal: {msg}")
                log_line(sid, f"REDETECT GAGAL (klip lama tetap utuh): {msg}")
            else:
                db.update("sessions", sid, {"stage": "error", "error": msg})
                emit(sid, "stage", stage="error", error=msg)
                log_line(sid, "ERROR " + msg + "\n" + traceback.format_exc()[-1500:])
        finally:
            with _jobs_lock:
                if _jobs.get(sid) is job:
                    _jobs.pop(sid)
            _q.task_done()


def _stage(sid, stage):
    db.update("sessions", sid, {"stage": stage})
    emit(sid, "stage", stage=stage)
    log_line(sid, f"== {stage}")


def _ytdlp_cookies_opts(st: dict) -> dict:
    mode = st.get("cookies_mode") or "off"
    if mode == "file" and COOKIES_FILE.is_file():
        return {"cookiefile": str(COOKIES_FILE)}
    if mode == "browser":
        return {"cookiesfrombrowser": (st.get("cookies_browser") or "firefox",)}
    return {}


def _transcribe_smart(s: dict, src: Path, duration: float, work: Path, job, ev, sid: str) -> dict:
    import transcribe_fast
    st = db.get_settings()
    ck = transcribe_fast.cache_key(s["source_type"], s.get("source_url"), src, s.get("language"))
    cached = transcribe_fast.load_cache(ck)
    if cached:
        log_line(sid, f"Transkrip dari cache ({cached.get('engine')}): {len(cached['words'])} kata — instan!")
        return cached
    if s["source_type"] == "url" and s.get("source_url") and st.get("yt_vtt_fast", True):
        vtt_tr = transcribe_fast.fetch_youtube_vtt(s["source_url"], work, s.get("language"), _ytdlp_cookies_opts(st), job, ev)
        if vtt_tr:
            transcribe_fast.save_cache(ck, vtt_tr)
            return vtt_tr
    if s["transcribe_mode"] == "offline":
        from whisper_local import transcribe_offline
        tr = transcribe_offline(src, duration, st.get("whisper_model") or "turbo", s["language"], job, ev,
                                prefer_gpu=bool(st.get("whisper_gpu", True)))
    else:
        tr = transcribe_online(src, duration, work, keys.get("groq"), s["language"], job, ev)
    transcribe_fast.save_cache(ck, tr)
    return tr


def _insert_pipeline_clips(sid: str, found: list[dict], opts: dict) -> None:
    db.exec_("DELETE FROM clips WHERE session_id=?", (sid,))
    gc_json = json.dumps(opts.get("gaming_crop") or {})
    sc_tr = opts.get("scene_transition") or "cut"
    sc_trs = float(opts.get("scene_transition_s") or 0.35)
    for rank, c in enumerate(found, 1):
        db.exec_(
            "INSERT INTO clips(id, session_id, rank, start_s, end_s, score_total, score_hook, score_flow, score_value, "
            "heat_score, reason, hook_title, format, subtitle_on, gaming_split, resolution, status, caption_style_id, "
            "subtitle_engine, subtitle_theme, subtitle_motion, gaming_crop, title_overlay, hook_clip_on, peak_s, segments, "
            "speaker_sub_mode, scene_transition, scene_transition_s, created_at, updated_at) "
            "VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
            (db.new_id(), sid, rank, c["start_s"], c["end_s"], c["score_total"], c["score_hook"], c["score_flow"],
             c["score_value"], c.get("heat_score", 0), c["reason"], c["hook_title"], opts["format"],
             opts["subtitle_on"], opts["gaming_split"], opts["resolution"], "pending", opts["caption_style_id"],
             opts.get("subtitle_engine"), opts.get("subtitle_theme"), opts.get("subtitle_motion"), gc_json,
             opts["title_overlay"], opts.get("hook_clip_on", 0), c.get("peak_s"),
             json.dumps(c.get("segments") or [], ensure_ascii=False), opts.get("speaker_sub_mode") or "off",
             sc_tr, sc_trs, db.now(), db.now()),
        )


def _translate_pipeline_clips(sid: str, s: dict, words: list[dict], duration: float, sub_lang: str, job: Job) -> None:
    from translate import TARGET_LANGUAGES, translate_clip_words
    if sub_lang not in TARGET_LANGUAGES:
        return
    clip_rows = db.all_("SELECT * FROM clips WHERE session_id=? ORDER BY rank", (sid,))
    log_line(sid, f"Menerjemahkan subtitle ke {TARGET_LANGUAGES[sub_lang]} ({len(clip_rows)} klip)")
    for ci, crow in enumerate(clip_rows):
        job.check()
        progress(sid, "detect", round(90 + (ci / max(1, len(clip_rows))) * 10, 1),
                 f"Menerjemahkan subtitle klip {ci + 1} dari {len(clip_rows)}", force=True)
        try:
            segs = clip_segments(crow, duration)
            res_tr = translate_clip_words(
                words, segs, sub_lang, s["provider"], s["model"], keys.get(s["provider"]), job, hook_title=crow["hook_title"],
            )
            upd = {}
            if res_tr["overrides"]:
                upd["caption_overrides"] = json.dumps(res_tr["overrides"], ensure_ascii=False)
            if res_tr.get("hook_title"):
                upd["hook_title"] = res_tr["hook_title"]
            if upd:
                db.update("clips", crow["id"], upd)
        except Cancelled:
            raise
        except Exception as e:  # noqa: BLE001
            log_line(sid, f"Klip {crow['rank']}: terjemahan subtitle dilewati ({e}), pakai teks asli.")


def _fetch_pipeline_source(sid: str, s: dict, work: Path, opts: dict, job: Job, ev) -> tuple[Path, str, list]:
    if s["source_type"] != "url":
        src = Path(s["source_path"])
        if not src.exists():
            raise RuntimeError(f"File tidak ditemukan: {src}")
        return src, s["title"], []
    st_cur = db.get_settings()
    ck_mode = st_cur.get("cookies_mode") or "off"
    ck_browser = st_cur.get("cookies_browser") or "firefox"
    if ck_mode == "file" and COOKIES_FILE.is_file():
        log_line(sid, "Cookies YouTube: file cookies.txt")
    elif ck_mode == "browser":
        log_line(sid, f"Cookies YouTube: browser {ck_browser}")
    got = download(
        s["source_url"], work, opts["resolution"], job, ev, language=s.get("language"),
        cookies_mode=ck_mode, cookies_browser=ck_browser, cookies_file=COOKIES_FILE,
    )
    return got["path"], got["title"], got.get("heatmap") or []


def _detect_pipeline_moments(sid: str, s: dict, tr: dict, duration: float, heatmap: list, opts: dict, job: Job, ev) -> list[dict]:
    manual_raw = opts.get("manual_clips") or []
    if manual_raw:
        found = _normalize_manual_clips(manual_raw, duration)
        if not found:
            raise RuntimeError("Rentang timestamp klip manual tidak valid atau di luar durasi video.")
        log_line(sid, f"Mode Klip Manual: {len(found)} klip dari timestamp user (bypass AI detect)")
        return found
    prompt = (opts.get("prompt") or "").strip()[:500]
    compile_mode = bool(opts.get("compile_mode"))
    clip_style = opts.get("clip_style") or ("compile" if compile_mode else "single")
    if prompt or compile_mode or clip_style != "single":
        mode_lbl = "Mode kompilasi (1 klip)" if (compile_mode or clip_style == "compile") else ("Smart Jump-Cut" if clip_style == "jump_cut" else "Fokus momen")
        log_line(sid, mode_lbl + (f": {prompt}" if prompt else ""))
    return detect(tr, duration, s["clip_count"], s["clip_duration"], s["provider"], s["model"],
                  keys.get(s["provider"]), job, ev, heatmap=heatmap, prompt=prompt, compile_mode=compile_mode, clip_style=clip_style)


def _run_pipeline(sid, opts, job: Job):
    s = db.one("SELECT * FROM sessions WHERE id=?", (sid,))
    work = work_dir(sid, s["output_dir"])
    work.mkdir(parents=True, exist_ok=True)
    def ev(kind, **d):
        if kind == "progress":
            progress(sid, d["stage"], d.get("pct", 0), d.get("detail") or STAGE_DETAIL.get(d["stage"]))
        else:
            emit(sid, kind, **d)

    _stage(sid, "fetch")
    src, title, heatmap = _fetch_pipeline_source(sid, s, work, opts, job, ev)
    info = probe(src)
    db.update("sessions", sid, {
        "source_path": str(src), "title": title, "duration_s": info["duration"],
        "width": info["width"], "height": info["height"], "fps": info["fps"], "heatmap": json.dumps(heatmap),
    })
    log_line(sid, f"Video: {title} | {info['width']}x{info['height']} | {info['duration']:.0f} detik"
                  + (f" | Heatmap YouTube: {len(heatmap)} segmen" if heatmap else ""))

    _stage(sid, "transcribe")
    tr = _transcribe_smart(s, src, info["duration"], work, job, ev, sid)
    db.exec_("INSERT OR REPLACE INTO transcripts(session_id, engine, words, segments, created_at) VALUES(?,?,?,?,?)",
             (sid, tr["engine"], json.dumps(tr["words"]), json.dumps(tr["segments"]), db.now()))
    if tr.get("language") and not s["language"]:
        db.update("sessions", sid, {"language": tr["language"]})
    log_line(sid, f"Transkrip: {len(tr['words'])} kata ({tr['engine']})")

    _stage(sid, "detect")
    found = _detect_pipeline_moments(sid, s, tr, info["duration"], heatmap, opts, job, ev)
    _insert_pipeline_clips(sid, found, opts)
    log_line(sid, f"Momen ditemukan: {len(found)}")
    sub_lang = (opts.get("subtitle_lang") or "").strip().lower()
    if sub_lang and opts.get("subtitle_on"):
        _translate_pipeline_clips(sid, s, tr["words"], info["duration"], sub_lang, job)
    emit(sid, "clips")
    _run_render(sid, None, job, info)


def _insert_redetected_clips(sid: str, found: list[dict], opts: dict, st: dict, tr_rev: int) -> list[str]:
    gc_json = json.dumps(opts.get("gaming_crop") or {})
    new_ids: list[str] = []
    with db.conn() as conn:
        conn.execute("BEGIN IMMEDIATE")
        mx = conn.execute("SELECT COALESCE(MAX(rank), 0) FROM clips WHERE session_id=?", (sid,)).fetchone()[0]
        next_rank = int(mx or 0) + 1
        now_ts = db.now()
        for c in found:
            cid = db.new_id()
            new_ids.append(cid)
            conn.execute(
                "INSERT INTO clips(id, session_id, rank, start_s, end_s, score_total, score_hook, score_flow, score_value, "
                "heat_score, reason, hook_title, format, subtitle_on, gaming_split, resolution, status, caption_style_id, "
                "subtitle_engine, subtitle_theme, subtitle_motion, gaming_crop, title_overlay, hook_clip_on, peak_s, segments, "
                "transcript_rev, speaker_sub_mode, scene_transition, scene_transition_s, created_at, updated_at) "
                "VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                (cid, sid, next_rank, c["start_s"], c["end_s"], c["score_total"], c["score_hook"], c["score_flow"],
                 c["score_value"], c.get("heat_score", 0), c["reason"], c["hook_title"], opts["format"],
                 opts["subtitle_on"], opts["gaming_split"], opts["resolution"], "pending", opts["caption_style_id"],
                 opts.get("subtitle_engine"), opts.get("subtitle_theme"), opts.get("subtitle_motion"), gc_json,
                 opts["title_overlay"], opts.get("hook_clip_on", 0), c.get("peak_s"),
                 json.dumps(c.get("segments") or [], ensure_ascii=False), tr_rev, opts.get("speaker_sub_mode") or "off",
                 opts.get("scene_transition") or "cut", float(opts.get("scene_transition_s") or 0.35), now_ts, now_ts),
            )
            next_rank += 1
    return new_ids


def _build_redetect_opts(s: dict, params: dict, st: dict) -> dict:
    base_opts = json.loads(s.get("opts") or "{}")
    return {
        **base_opts,
        "format": params.get("format") or base_opts.get("format") or "face916",
        "resolution": base_opts.get("resolution") or st.get("resolution") or "1080p",
        "subtitle_on": base_opts.get("subtitle_on", 1),
        "gaming_split": float(base_opts.get("gaming_split") or 0.40),
        "caption_style_id": st.get("caption_style_id") or base_opts.get("caption_style_id") or styles.DEFAULT_ID,
        "subtitle_engine": st.get("subtitle_engine") or "gloss_v2",
        "subtitle_theme": st.get("subtitle_theme") or "kacaunk",
        "subtitle_motion": st.get("subtitle_motion") or "kacaunk_duo_alt",
        "title_overlay": base_opts.get("title_overlay", 0),
        "hook_clip_on": base_opts.get("hook_clip_on", 0),
        "speaker_sub_mode": params.get("speaker_sub_mode") or base_opts.get("speaker_sub_mode") or st.get("speaker_sub_mode") or "off",
        "scene_transition": params.get("scene_transition") or base_opts.get("scene_transition") or "cut",
        "scene_transition_s": float(params.get("scene_transition_s") or base_opts.get("scene_transition_s") or 0.35),
    }


def _translate_redetected_clips(sid: str, new_ids: list[str], words: list[dict], duration: float, sub_lang: str, prov: str, model: str, job: Job):
    from translate import TARGET_LANGUAGES, translate_clip_words
    if sub_lang not in TARGET_LANGUAGES:
        return
    for cid in new_ids:
        job.check()
        crow = db.one("SELECT * FROM clips WHERE id=?", (cid,))
        try:
            res_tr = translate_clip_words(words, clip_segments(crow, duration), sub_lang, prov, model, keys.get(prov), job, hook_title=crow["hook_title"])
            upd = {}
            if res_tr["overrides"]:
                upd["caption_overrides"] = json.dumps(res_tr["overrides"], ensure_ascii=False)
            if res_tr.get("hook_title"):
                upd["hook_title"] = res_tr["hook_title"]
            if upd:
                db.update("clips", cid, upd)
        except Cancelled:
            raise
        except Exception as exc:  # noqa: BLE001
            log_line(sid, f"Terjemahan klip baru dilewati: {exc}")


def _resolve_redetect_exclusions(sid: str, duration: float, params: dict) -> list[tuple[float, float]] | None:
    if not params.get("exclude_existing", True):
        return None
    import moment_filter
    exc_clips, other_n = collect_session_excluded_clips(
        sid, include_other_sessions=bool(params.get("exclude_other_sessions", True))
    )
    exclude_ranges = moment_filter.extract_excluded_ranges(exc_clips)
    st_cov = moment_filter.coverage_stats(exclude_ranges, duration, len(exc_clips) - other_n, other_n)
    log_line(sid, f"Anti-Duplikat aktif: {st_cov['clip_count']} klip sesi ini + {other_n} klip sesi lain terkunci ({st_cov['covered_pct']}% video).")
    return exclude_ranges


def _run_redetect(sid: str, params: dict, job: Job):
    """Analisis ulang transkrip sesi yang sudah ada (0 download, 0 transkrip ulang, 4-layer anti-duplikat)."""
    s = db.one("SELECT * FROM sessions WHERE id=?", (sid,))
    tr_row = db.one("SELECT words, segments, rev FROM transcripts WHERE session_id=?", (sid,))
    if not s or not tr_row:
        raise RuntimeError("Data sesi atau transkrip tidak ditemukan.")
    tr = {"words": json.loads(tr_row["words"] or "[]"), "segments": json.loads(tr_row["segments"] or "[]")}
    duration, st = float(s.get("duration_s") or 0.0), db.get_settings()
    opts = _build_redetect_opts(s, params, st)

    def ev(kind, **d):
        if kind == "progress":
            progress(sid, d["stage"], d.get("pct", 0), d.get("detail") or STAGE_DETAIL.get(d["stage"]))
        else:
            emit(sid, kind, **d)

    _stage(sid, "detect")
    exclude_ranges = _resolve_redetect_exclusions(sid, duration, params)
    prov, model = st.get("provider") or s["provider"], st.get("model") or s["model"]
    found = detect(
        tr, duration, int(params.get("clip_count") or 3), str(params.get("clip_duration") or "30-60"),
        prov, model, keys.get(prov), job, ev, heatmap=json.loads(s.get("heatmap") or "[]"),
        prompt=(params.get("prompt") or "").strip()[:500], compile_mode=bool(params.get("compile_mode", False)),
        exclude_ranges=exclude_ranges, clip_style=str(params.get("clip_style") or "single"),
    )
    new_ids = _insert_redetected_clips(sid, found, opts, st, int(tr_row.get("rev") or 1))
    log_line(sid, f"Cari momen baru selesai: +{len(new_ids)} klip segar ditambahkan (klip lama tetap utuh).")
    sub_lang = (params.get("subtitle_lang") or "").strip().lower()
    if sub_lang and opts.get("subtitle_on"):
        _translate_redetected_clips(sid, new_ids, tr["words"], duration, sub_lang, prov, model, job)
    emit(sid, "clips")
    if params.get("render_now", True):
        _run_render(sid, new_ids, job)
        return
    db.update("sessions", sid, {"stage": "done", "error": None})
    emit(sid, "stage", stage="done", failed=0)
    log_line(sid, f"Mode Fast AI Scout: {len(new_ids)} klip baru siap ditinjau & dirender satuan.")


def _run_render(sid, clip_ids, job: Job, info=None):
    s = db.one("SELECT * FROM sessions WHERE id=?", (sid,))
    tr = db.one("SELECT words FROM transcripts WHERE session_id=?", (sid,))
    if not tr:
        raise RuntimeError("Transkrip sesi ini tidak ada")
    words = json.loads(tr["words"])
    clips = db.all_("SELECT * FROM clips WHERE session_id=? ORDER BY rank", (sid,))
    if clip_ids:
        clips = [c for c in clips if c["id"] in clip_ids]
    _stage(sid, "render")
    src = Path(s["source_path"])
    if not src.exists():
        raise RuntimeError(f"Video sumber sudah tidak ada: {src}")
    # Older sessions stored coded dimensions. Rebuild tracks made from stretched frames.
    info = info or probe(src)
    if (s["width"], s["height"]) != (info["width"], info["height"]):
        with db.conn() as conn:
            conn.execute("DELETE FROM crop_tracks WHERE clip_id IN (SELECT id FROM clips WHERE session_id=?)", (sid,))
            conn.execute("UPDATE sessions SET width=?, height=?, updated_at=? WHERE id=?",
                         (info["width"], info["height"], db.now(), sid))
        s.update(width=info["width"], height=info["height"])
    work = work_dir(sid, s["output_dir"])
    work.mkdir(parents=True, exist_ok=True)
    res = result_dir(s)
    res.mkdir(parents=True, exist_ok=True)
    for i, c in enumerate(clips):
        job.check()
        db.update("clips", c["id"], {"status": "rendering", "error": None})
        emit(sid, "clip", id=c["id"], status="rendering")
        n = len(clips)
        label = f"Klip {i + 1} dari {n}"
        manual_gaming = c["format"] == "gaming916" and json.loads(c.get("gaming_crop") or "{}").get("mode") == "manual"
        use_track = bool(c["face_tracking"]) and c["format"] in TRACKED and not manual_gaming
        track_row = db.one("SELECT path FROM crop_tracks WHERE clip_id=?", (c["id"],)) if use_track else None
        needs_track = use_track and read_tracking_cache(
            track_row["path"] if track_row else None, c["format"], clip_segments(c, s.get("duration_s"))
        ) is None
        split = 0.35 if needs_track else 0.0

        def track_prog(frac, i=i, n=n, label=label, split=split):
            progress(sid, "render", (i + frac * split) * 100 / n, f"{label} · mencari wajah")

        def enc_prog(frac, i=i, n=n, label=label, split=split):
            progress(sid, "render", (i + split + frac * (1 - split)) * 100 / n, f"{label} · render")

        progress(sid, "render", i * 100 / n, f"{label} · {'mencari wajah' if needs_track else 'render'}", force=True)
        out = res / f"{c['rank']:02d} - {safe_name(c['hook_title'], 60)}.mp4"
        old = c.get("output_path")
        try:
            t0 = time.time()
            analysis = None
            if use_track:
                analysis = _analysis(sid, s, c, src, job, track_prog)
                db.update("clips", c["id"], {"status": "rendering"})
                emit(sid, "clip", id=c["id"], status="rendering")
            thumb = render_clip(src, s["width"], s["height"], c, words, out, work, job,
                                style=styles.get(c["caption_style_id"]), analysis=analysis,
                                watermark=watermark_settings(), on_progress=enc_prog,
                                source_dur=s.get("duration_s"))
            if old and old != str(out) and Path(old).exists():
                Path(old).unlink(missing_ok=True)
            db.update("clips", c["id"], {"status": "done", "output_path": str(out), "thumb_path": str(thumb)})
            emit(sid, "clip", id=c["id"], status="done")
            log_line(sid, f"Klip {c['rank']} selesai ({time.time() - t0:.0f} dtk): {out.name}")
        except Cancelled:
            raise
        except Exception as e:  # noqa: BLE001  satu klip gagal tidak membatalkan yang lain
            db.update("clips", c["id"], {"status": "failed", "error": str(e)[-500:]})
            emit(sid, "clip", id=c["id"], status="failed", error=str(e)[-300:])
            log_line(sid, f"Klip {c['rank']} gagal: {e}")
    progress(sid, "render", 100, f"{len(clips)} klip selesai", force=True)
    counts = db.one("SELECT COUNT(*) AS total, SUM(status='failed') AS failed "
                    "FROM clips WHERE session_id=?", (sid,))
    failed, total = counts["failed"] or 0, counts["total"]
    if failed and failed == total:
        db.update("sessions", sid, {"stage": "error", "error": f"Semua {failed} klip gagal dirender"})
        emit(sid, "stage", stage="error", error=f"Semua {failed} klip gagal dirender")
        log_line(sid, f"ERROR: semua {failed} klip gagal.")
    elif failed:
        db.update("sessions", sid, {"stage": "done", "error": f"{failed} dari {total} klip gagal"})
        emit(sid, "stage", stage="done", failed=failed)
        log_line(sid, f"Selesai dengan {failed} dari {total} klip gagal.")
    else:
        db.update("sessions", sid, {"stage": "done", "error": None})
        emit(sid, "stage", stage="done", failed=0)
        log_line(sid, "Selesai.")


TRACKED = {"face916", "square", "gaming916"}
STAGE_DETAIL = {"fetch": "Mengunduh video", "transcribe": "Mengubah suara jadi teks", "detect": "AI membaca transkrip"}
WATERMARK_IMG = DATA / "watermark.png"
MAX_WATERMARK_SLOTS = 3


def watermark_slot_path(slot: int = 1) -> Path:
    idx = max(1, min(MAX_WATERMARK_SLOTS, int(slot or 1)))
    return WATERMARK_IMG if idx == 1 else (DATA / f"watermark_{idx}.png")


def normalize_watermark_slots(wm: dict) -> list[dict]:
    """Pastikan selalu ada 3 slot watermark independen, kompatibel 100% dengan pengaturan lama."""
    raw = wm.get("slots")
    defaults = [
        {"id": 1, "enabled": True, "x": float(wm.get("x", 0.94)), "y": float(wm.get("y", 0.04)),
         "size": float(wm.get("size", 0.18)), "opacity": float(wm.get("opacity", 0.85))},
        {"id": 2, "enabled": True, "x": 0.06, "y": 0.04, "size": 0.18, "opacity": 0.85},
        {"id": 3, "enabled": True, "x": 0.50, "y": 0.92, "size": 0.22, "opacity": 0.85},
    ]
    by_id = {int(s.get("id", i + 1)): s for i, s in enumerate(raw or []) if isinstance(s, dict)}
    out = []
    for d in defaults:
        sid = d["id"]
        src = by_id.get(sid) or {}
        p = watermark_slot_path(sid)
        out.append({
            "id": sid,
            "enabled": bool(src.get("enabled", d["enabled"])),
            "x": round(max(0.0, min(1.0, float(src.get("x", d["x"])))), 4),
            "y": round(max(0.0, min(1.0, float(src.get("y", d["y"])))), 4),
            "size": round(max(0.05, min(1.50, float(src.get("size", d["size"])))), 4),
            "opacity": round(max(0.05, min(1.0, float(src.get("opacity", d["opacity"])))), 3),
            "has_image": p.is_file(),
            "image": str(p) if p.is_file() else "",
        })
    return out


def watermark_settings():
    wm = dict(db.get_settings().get("watermark") or {})
    wm["image"] = str(WATERMARK_IMG)
    wm["slots"] = normalize_watermark_slots(wm)
    return wm


def read_tracking_cache(raw, fmt, segments):
    if not raw:
        return None
    try:
        analysis = json.loads(raw)
    except (ValueError, TypeError):
        return None
    if not isinstance(analysis, dict):
        return None
    if fmt == "gaming916" and len(segments) > 1:
        cameras = analysis.get("facecams")
        if (not isinstance(cameras, list) or len(cameras) != len(segments)
                or any(not isinstance(camera, dict) or not {"s", "e", "facecam"} <= camera.keys()
                       for camera in cameras)):
            return None
    return analysis


def _analysis(sid, s, c, src, job, on_progress=None):
    """Ambil analisis wajah dari cache, atau hitung (status klip: tracking)."""
    timeline = clip_segments(c, s.get("duration_s"))
    with db.conn() as conn:
        conn.execute("BEGIN")
        current = db.one("SELECT * FROM clips WHERE id=?", (c["id"],))
        row = db.one("SELECT path FROM crop_tracks WHERE clip_id=?", (c["id"],))
        if row and current and clip_segments(current, s.get("duration_s")) == timeline:
            cached = read_tracking_cache(row["path"], c["format"], timeline)
            if cached is not None:
                return cached
    db.update("clips", c["id"], {"status": "tracking"})
    emit(sid, "clip", id=c["id"], status="tracking")
    t0 = time.time()
    a = compute_analysis(sid, s, c, src, job, on_progress)
    if a is None:
        return None
    with db.conn() as conn:
        conn.execute("BEGIN IMMEDIATE")
        current = db.one("SELECT * FROM clips WHERE id=?", (c["id"],))
        if current and clip_segments(current, s.get("duration_s")) == timeline:
            conn.execute(
                "INSERT OR REPLACE INTO crop_tracks(clip_id, mode, path, shots, created_at) VALUES(?,?,?,?,?)",
                (c["id"], "auto", json.dumps(a), json.dumps([sh["s"] for sh in a["shots"]]), db.now()))
    n2 = sum(1 for sh in a["shots"] if len(sh["tracks"]) >= 2)
    log_line(sid, f"Klip {c['rank']}: {len(a['shots'])} shot, {n2} shot 2 orang, "
                  f"facecam {'ketemu' if a.get('facecam') else 'tidak ketemu'} ({time.time() - t0:.0f} dtk)")
    return a


def _best_facecam(candidates: list[dict | None]) -> dict | None:
    valid = [c for c in candidates if isinstance(c, dict) and c.get("cx") is not None]
    if not valid:
        return None
    return max(valid, key=lambda c: (1 if c.get("rect") else 0, float(c.get("presence") or 0.0)))


def _session_fallback_facecam(sid: str) -> dict | None:
    rows = db.all_(
        "SELECT t.path FROM crop_tracks t JOIN clips c ON c.id=t.clip_id WHERE c.session_id=?",
        (sid,),
    )
    cands = []
    for r in rows:
        try:
            a = json.loads(r["path"] or "{}")
            if isinstance(a, dict) and a.get("facecam"):
                cands.append(a["facecam"])
        except (ValueError, TypeError):
            continue
    return _best_facecam(cands)


def analyze_segments(src, width, height, fps, segs, job, on_progress=None, fallback_facecam=None):
    """Analyze faces and shots across clip segments; backfill hook facecam from consensus."""
    if len(segs) == 1:
        ss, se = segs[0]
        res = analyze(src, ss, se - ss, width, height, job, fps or 30.0, on_progress)
        if not res.get("facecam") and fallback_facecam:
            res["facecam"] = dict(fallback_facecam)
        return res
    tot = sum(max(0.1, se - ss) for ss, se in segs)
    shots, samples = [], 0
    facecams = []
    offset = 0.0
    for ss, se in segs:
        d = max(0.1, se - ss)
        sub_cb = (lambda frac, off=offset, d=d: on_progress((off + frac * d) / tot)) if on_progress else None
        part = analyze(src, ss, d, width, height, job, fps or 30.0, sub_cb)
        for sh in part["shots"]:
            shots.append({**sh, "s": round(sh["s"] + offset, 4), "e": round(sh["e"] + offset, 4)})
        facecams.append({"s": offset, "e": offset + d, "facecam": part.get("facecam")})
        samples += part.get("samples", 0)
        offset += d
    fc = _best_facecam([f.get("facecam") for f in facecams] + [fallback_facecam])
    if fc:
        for f in facecams:
            if not f.get("facecam"):
                f["facecam"] = dict(fc)
    return {"shots": shots, "facecam": fc, "facecams": facecams, "samples": samples}


def compute_analysis(sid, s, c, src, job, on_progress=None):
    segs = clip_segments(c, s.get("duration_s"))
    fb_fc = _session_fallback_facecam(sid) if c.get("format") == "gaming916" else None
    try:
        return analyze_segments(src, s["width"], s["height"], s["fps"] or 30.0, segs, job, on_progress, fallback_facecam=fb_fc)
    except Cancelled:
        raise
    except Exception as e:  # noqa: BLE001  tracking gagal: render tetap jalan dengan crop tengah
        log_line(sid, f"Klip {c['rank']}: deteksi wajah gagal ({e}), pakai crop tengah.")
        return None


def cleanup_work(session_id):
    s = db.one("SELECT output_dir FROM sessions WHERE id=?", (session_id,))
    if s:
        shutil.rmtree(work_dir(session_id, s["output_dir"]), ignore_errors=True)
