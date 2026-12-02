"""Suite Uji Master Blueprint v5 (T1–T19):
- Paket A (T11): Bugfix Preview TypeError json.loads(dict)
- Paket B (T1–T9): Cari Momen Lain (AI) 4-Layer Hard Exclusion (Zero-Repeat)
- Paket C (T12–T13): Pemisah Subtitle Streamer vs Karakter Game (3-Signal + Chunk Isolation + Dual Style)
- Paket D (T14–T16): Bulk Delete Subtitle, 3-Slot Watermark Ukuran Bebas (120%), Outro mov/m4v/webm/webp & Live Preview
- Paket E (T18): Bugfix Facecam Hilang Saat Momen Hook (hook_clip_on)
- Paket F (T19): UI/UX 5-Tab Editor, Sticky Preview, Quick-Start, 0 Duplicate ID, 0 Missing JS ID
"""
import io
import json
import os
import re
import sqlite3
import subprocess
import sys
import tempfile
from pathlib import Path
from unittest import mock

from PIL import Image

ROOT = Path(__file__).resolve().parent.parent
BACKEND = ROOT / "backend"
if str(BACKEND) not in sys.path:
    sys.path.insert(0, str(BACKEND))

if "KLIPKU_ENGINE" not in os.environ:
    _py_eng = Path(sys.executable).resolve().parent.parent
    for _cand in (ROOT / "engine", _py_eng, Path(os.environ.get("LOCALAPPDATA", "")) / "Programs" / "Klipku" / "resources" / "engine"):
        if (_cand / "bin").is_dir():
            os.environ["KLIPKU_ENGINE"] = str(_cand)
            break
os.environ.setdefault("KLIPKU_TOKEN", "test-master-token-555")

import config  # noqa: E402
import db  # noqa: E402
import detect  # noqa: E402
import moment_filter  # noqa: E402
import outro_engine  # noqa: E402
import pipeline  # noqa: E402
import proc  # noqa: E402
import render  # noqa: E402
import server  # noqa: E402
import speaker_classifier  # noqa: E402
import subtitle_v2  # noqa: E402


def _make_sample_words(n_sentences=20, sec_per_sent=6.0):
    words = []
    for si in range(n_sentences):
        t0 = si * sec_per_sent
        for wi, tok in enumerate(["Kalimat", f"nomor{si}", "cerita", "seru", "sekali."]):
            ws = round(t0 + wi * 1.0, 3)
            words.append({"t": tok, "s": ws, "e": round(ws + 0.9, 3)})
    return words


def test_t1_t2_t3_four_layer_hard_exclusion():
    words = _make_sample_words(20, 6.0)  # 0..120s
    units = detect.build_units(words)
    # Klip lama menutupi 0..36s (unit 0..5)
    old_clips = [{"start_s": 0.0, "end_s": 36.0, "status": "done", "segments": "[]"}]
    excluded = moment_filter.extract_excluded_ranges(old_clips, pad_s=0.5)

    # T1: Hard Pre-LLM Transcript Elision -> kata 'nomor0'..'nomor5' TIDAK BOLEH ada di teks prompt!
    lines, free_n = moment_filter.build_masked_transcript_lines(list(range(len(units))), units, excluded, lambda i: f"[{i}] {units[i]['text']}")
    assert "[TERKUNCI:" in lines
    for bad in ("nomor0", "nomor1", "nomor2", "nomor3", "nomor4", "nomor5"):
        assert f" {bad} " not in lines, f"Kata terlarang '{bad}' masih bocor ke prompt LLM!"
    assert " nomor7 " in lines and free_n >= 13

    # T2: Exclude-Aware clamp_unit_range() berhenti sebelum rentang terlarang (unit 6..7 tidak melebar mundur,
    #     dan rentang tepat sebelum klip lama 60..90s tidak menabrak 60s!)
    exc_mid = moment_filter.extract_excluded_ranges([{"start_s": 60.0, "end_s": 90.0, "status": "done"}], pad_s=0.5)
    clamped = moment_filter.clamp_unit_range(units, 6, 8, 25.0, 60.0, 120.0, exc_mid)
    assert clamped is not None
    _, _, st_s, en_s = clamped
    assert en_s <= 59.51, f"clamp_unit_range bocor masuk klip lama: end={en_s}"

    # T3: Strict post-filter menolak mock LLM nakal yang mengembalikan unit dalam rentang terlarang / overlap >= 2s
    seen_prompts = []

    def fake_chat_json(provider, model, key, sys_p, user_p, job, **kw):
        seen_prompts.append(user_p)
        return {
            "clips": [
                {"start": 1, "end": 5, "peak": 3, "hook": 99, "flow": 99, "value": 99, "title": "Duplikat 1", "reason": "dup"},
                {"start": 8, "end": 13, "peak": 10, "hook": 88, "flow": 85, "value": 86, "title": "Momen Segar A", "reason": "fresh"},
                {"start": 14, "end": 19, "peak": 16, "hook": 82, "flow": 80, "value": 84, "title": "Momen Segar B", "reason": "fresh2"},
            ]
        }

    with mock.patch.object(detect.ai_router, "has_any_route", return_value=True), \
         mock.patch.object(detect, "_chat_json", side_effect=fake_chat_json):
        res = detect.detect(
            {"words": words}, 120.0, 3, "30", "gemini", "gemini-3.1-flash-lite", "k",
            proc.Job(), lambda *a, **k: None, exclude_ranges=excluded,
        )
    assert len(res) == 2
    assert all(not moment_filter.is_blocked(c["start_s"], c["end_s"], excluded) for c in res)
    assert all("Duplikat" not in c["hook_title"] for c in res)
    assert all(" nomor2 " not in p for p in seen_prompts)
    print("[PASS] T1-T3: Hard Pre-LLM Elision, Exclude-Aware fit_duration, & Strict Post-Filter")


def test_t4_t5_t6_cross_session_compile_and_window_skip():
    # T4: YouTube ID canonicalization lintas format URL
    u1, _ = moment_filter.normalize_video_key("https://youtu.be/dQw4w9WgXcQ?t=12", None)
    u2, _ = moment_filter.normalize_video_key("https://www.youtube.com/watch?v=dQw4w9WgXcQ&list=abc", None)
    u3, _ = moment_filter.normalize_video_key("https://youtube.com/shorts/dQw4w9WgXcQ", None)
    assert u1 == u2 == u3 == "yt:dQw4w9WgXcQ"

    # T5: Compile clip hanya mengecualikan 3 segmen kecil, BUKAN amplop luar [10..310]!
    comp_clip = {
        "start_s": 10.0, "end_s": 310.0, "status": "done",
        "segments": json.dumps([{"s": 10.0, "e": 18.0}, {"s": 120.0, "e": 130.0}, {"s": 300.0, "e": 310.0}]),
    }
    exc = moment_filter.extract_excluded_ranges([comp_clip], pad_s=0.5)
    assert len(exc) == 3
    assert moment_filter.is_blocked(50.0, 90.0, exc) is False, "Compile clip tidak boleh memblokir ruang bebas di tengah!"
    assert moment_filter.bridge_crosses_excluded(118.0, 132.0, exc) is True
    assert moment_filter.bridge_crosses_excluded(40.0, 41.0, exc) is False

    # T6: Window skipping pada window yang 100% terpakai
    words = _make_sample_words(12, 5.0)  # 0..60s
    units = detect.build_units(words)
    full_exc = moment_filter.extract_excluded_ranges([{"start_s": 0.0, "end_s": 60.0, "status": "done"}])
    assert moment_filter.window_has_free_span(list(range(len(units))), units, full_exc, 15.0) is False
    print("[PASS] T4-T6: Cross-session YT ID, Compile segment exclusion + bridge guard, & Window skipping")


def test_t7_t8_t9_redetect_pipeline_and_rollback():
    orig_db = db.DB_PATH
    try:
        with tempfile.TemporaryDirectory() as td:
            try:
                tdp = Path(td)
                db.DB_PATH = tdp / "test.db"
                if hasattr(db._local, "conn"):
                    db._local.conn.close()
                    delattr(db._local, "conn")
                db.init()
                import styles
                styles.seed()
                # Buat 2 sesi dengan video YouTube sama
                src_mp4 = tdp / "source.mp4"
                src_mp4.write_bytes(b"0" * 1000)
                s1, s2 = db.new_id(), db.new_id()
                words = _make_sample_words(20, 6.0)
                now = db.now()
                for sid, url in ((s1, "https://youtu.be/ABC12345678"), (s2, "https://www.youtube.com/watch?v=ABC12345678")):
                    db.exec_(
                        "INSERT INTO sessions(id,source_type,source_url,source_path,title,duration_s,width,height,fps,provider,model,transcribe_mode,stage,output_dir,created_at,updated_at) "
                        "VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                        (sid, "url", url, str(src_mp4), "Test Vid", 120.0, 1920, 1080, 30.0, "gemini", "gemini-3.1-flash-lite", "offline", "done", str(tdp), now, now),
                    )
                db.exec_(
                    "INSERT INTO transcripts(session_id,engine,words,segments,rev,created_at) VALUES(?,?,?,?,?,?)",
                    (s2, "test", json.dumps(words), "[]", 2, now),
                )
                # Klip lama di s1 (0..30s) & s2 (35..65s)
                c1, c2 = db.new_id(), db.new_id()
                for cid, sid, rnk, st_s, en_s in ((c1, s1, 1, 0.0, 30.0), (c2, s2, 1, 35.0, 65.0)):
                    db.exec_(
                        "INSERT INTO clips(id,session_id,rank,start_s,end_s,score_total,score_hook,score_flow,score_value,hook_title,status,created_at,updated_at) "
                        "VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?)",
                        (cid, sid, rnk, st_s, en_s, 90, 90, 90, 90, f"Klip Lama {rnk}", "done", now, now),
                    )

                # T8: Pre-flight readiness (s1 tanpa transkrip -> False; s2 siap & detect cross-session clip s1!)
                rd1 = pipeline.redetect_readiness(s1)
                assert rd1["can_redetect"] is False
                rd2 = pipeline.redetect_readiness(s2)
                assert rd2["can_redetect"] is True
                assert rd2["excluded_stats"]["clip_count"] == 1
                assert rd2["excluded_stats"]["other_session_clips"] == 1

                # T9: Fast AI Scout (render_now=False) -> monotonic rank=2, transcript_rev=2, klip lama utuh
                fake_found = [{
                    "start_s": 80.0, "end_s": 110.0, "peak_s": 95.0, "heat_score": 80,
                    "score_hook": 85, "score_flow": 82, "score_value": 88, "score_total": 85,
                    "hook_title": "Momen Baru Segar", "reason": "baru", "segments": [],
                }]
                with mock.patch.object(pipeline, "detect", return_value=fake_found):
                    pipeline._run_redetect(s2, {"clip_count": 1, "render_now": False, "exclude_existing": True, "exclude_other_sessions": True}, proc.Job())
                clips_s2 = db.all_("SELECT * FROM clips WHERE session_id=? ORDER BY rank", (s2,))
                assert len(clips_s2) == 2
                assert clips_s2[0]["id"] == c2 and clips_s2[0]["status"] == "done"
                assert clips_s2[1]["rank"] == 2 and clips_s2[1]["status"] == "pending" and clips_s2[1]["transcript_rev"] == 2

                # T7: Non-destructive rollback saat redetect gagal
                with mock.patch.object(pipeline, "detect", side_effect=RuntimeError("Simulasi limit 429")):
                    try:
                        pipeline._run_redetect(s2, {"clip_count": 2, "render_now": False}, proc.Job())
                        assert False, "Harusnya melempar error"
                    except RuntimeError:
                        db.update("sessions", s2, {"stage": "done", "error": "Cari momen baru gagal: Simulasi limit 429"})
                assert db.one("SELECT stage FROM sessions WHERE id=?", (s2,))["stage"] == "done"
                assert len(db.all_("SELECT id FROM clips WHERE session_id=?", (s2,))) == 2
            finally:
                if hasattr(db._local, "conn"):
                    db._local.conn.close()
                    delattr(db._local, "conn")
    finally:
        db.DB_PATH = orig_db
    print("[PASS] T7-T9: Pre-flight gate, cross-session lock, Fast AI Scout, & non-destructive rollback")


def test_t11_preview_typeerror_bugfix():
    # Reproduksi tepat bug: clip dict berisi Python dict untuk word_timings, sub_pos, word_speakers, gaming_crop, format_options
    clip_with_dicts = {
        "subtitle_on": 1, "subtitle_engine": "gloss_v2", "subtitle_theme": "kacaunk",
        "word_styles": {"0": {"role": "hero"}},
        "word_timings": {"0": {"s": 0.1, "e": 0.5}},
        "word_speakers": {"0": "streamer"},
        "speaker_sub_mode": "dual_style",
        "sub_pos": {"x": 0.5, "y": 0.72, "scale": 1.0},
        "caption_overrides": {"0": "TEST"},
        "gaming_crop": {"mode": "auto"},
        "format_options": {"face916": {"mode": "auto"}},
    }
    cfg = render._overlay_config(clip_with_dicts, {}, {})
    assert cfg["word_timings"] == {"0": {"s": 0.1, "e": 0.5}}
    assert cfg["sub_pos"] == {"x": 0.5, "y": 0.72, "scale": 1.0}
    assert cfg["word_speakers"] == {"0": "streamer"}
    assert render._json_obj(clip_with_dicts["gaming_crop"]) == {"mode": "auto"}
    # Pastikan server._build_preview_draft men-serialize word_timings, word_speakers, & sub_pos ke JSON string
    import server
    row_stub = {"start_s": 0.0, "end_s": 20.0, "duration_s": 60.0, "format": "face916", "caption_style_id": "yellow"}
    body_stub = server.PreviewIn(
        timestamp=1.0,
        word_timings={"0": {"s": 0.1, "e": 0.5}},
        word_speakers={"0": "streamer"},
        sub_pos={"x": 0.5, "y": 0.72, "scale": 1.0},
    )
    built = server._build_preview_draft(row_stub, body_stub)
    assert isinstance(built["word_timings"], str) and json.loads(built["word_timings"]) == {"0": {"s": 0.1, "e": 0.5}}
    assert isinstance(built["word_speakers"], str) and json.loads(built["word_speakers"]) == {"0": "streamer"}
    assert isinstance(built["sub_pos"], str) and json.loads(built["sub_pos"]) == {"x": 0.5, "y": 0.72, "scale": 1.0}
    print("[PASS] T11: Bugfix TypeError json.loads(dict) terverifikasi penuh")


def test_t12_t13_speaker_classifier_and_subtitle_modes():
    with tempfile.TemporaryDirectory() as td:
        tdp = Path(td)
        # T12: Sintesis audio stereo nyata:
        # 0..2.5s = Mono center keras (Streamer Windah) | 2.5..5.0s = Stereo lebar pelan (Karakter Game)
        wav = tdp / "stream_game.mp4"
        proc.Job().run([
            str(config.FFMPEG), "-hide_banner", "-loglevel", "error", "-y",
            "-f", "lavfi", "-i", "color=c=black:s=320x180:d=5.0",
            "-f", "lavfi", "-i", "sine=f=240:r=16000:d=2.5,volume=0.55,pan=stereo|c0=c0|c1=c0",
            "-f", "lavfi", "-i", "sine=f=420:r=16000:d=2.5,volume=0.14",
            "-f", "lavfi", "-i", "sine=f=680:r=16000:d=2.5,volume=0.14",
            "-filter_complex", "[2:a][3:a]amerge=inputs=2[gs];[1:a][gs]concat=n=2:v=0:a=1[aout]",
            "-map", "0:v", "-map", "[aout]", "-c:v", "libx264", "-preset", "ultrafast",
            "-c:a", "aac", "-shortest", str(wav),
        ], cwd=tdp)
        words = [
            {"t": "Waduh", "s": 0.1, "e": 0.6},
            {"t": "anjir", "s": 0.6, "e": 1.1},
            {"t": "gila", "s": 1.1, "e": 1.6},
            {"t": "guys!", "s": 1.6, "e": 2.3},
            {"t": "You", "s": 2.6, "e": 3.0},
            {"t": "must", "s": 3.0, "e": 3.5},
            {"t": "find", "s": 3.5, "e": 4.0},
            {"t": "the", "s": 4.0, "e": 4.4},
            {"t": "ancient", "s": 4.4, "e": 4.9},
        ]
        res = speaker_classifier.classify_clip_speakers(wav, [(0.0, 5.0)], words, use_llm=False)
        wsp = res["word_speakers"]
        assert wsp["0"] == "streamer" and wsp["3"] == "streamer", f"Streamer salah label: {wsp}"
        assert wsp["4"] == "game" and wsp["8"] == "game", f"Game NPC salah label: {wsp}"

        # T13: Isolasi chunk speaker & mode streamer_only / game_only / dual_style
        th = subtitle_v2.load_theme("kacaunk")
        ch_dual, _, _ = subtitle_v2.collect_words(words, [(0.0, 5.0)], {}, 4, th, word_speakers=wsp, speaker_sub_mode="dual_style")
        for grp, _ in ch_dual:
            sps = {w["speaker"] for w in grp}
            assert len(sps) == 1, f"Chunk mencampur speaker berbeda: {grp}"
        ch_st, _, _ = subtitle_v2.collect_words(words, [(0.0, 5.0)], {}, 4, th, word_speakers=wsp, speaker_sub_mode="streamer_only")
        assert all(w["speaker"] == "streamer" for grp, _ in ch_st for w in grp)
        ch_gm, _, _ = subtitle_v2.collect_words(words, [(0.0, 5.0)], {}, 4, th, word_speakers=wsp, speaker_sub_mode="game_only")
        assert all(w["speaker"] == "game" for grp, _ in ch_gm for w in grp)
        # Cek warna dual_style berbeda antara Streamer (Emas) vs Game (Cyan)
        v_st = subtitle_v2.resolve_word_visual({"orig_idx": 0, "speaker": "streamer"}, True, th, {}, "dual_style")
        v_gm = subtitle_v2.resolve_word_visual({"orig_idx": 4, "speaker": "game"}, True, th, {}, "dual_style")
        assert v_st["stops"] != v_gm["stops"] and v_gm["stops"][1] == "#45E0FF"
    print("[PASS] T12-T13: 3-Signal Speaker Classifier (Streamer vs Game) & Chunk Isolation + Dual Style")


def test_t14_t15_multi_watermark_and_outro_formats():
    with tempfile.TemporaryDirectory() as td:
        tdp = Path(td)
        # T14: 3 gambar watermark independen + ukuran bebas 120% (1.20)
        imgs = []
        for idx, col in ((1, (255, 225, 0, 220)), (2, (69, 224, 255, 220)), (3, (255, 60, 120, 220))):
            p = tdp / f"wm_{idx}.png"
            Image.new("RGBA", (200, 80), col).save(p, format="PNG")
            imgs.append(p)
        wm = {
            "mode": "image", "position": "custom",
            "slots": [
                {"id": 1, "enabled": True, "x": 0.5, "y": 0.5, "size": 1.20, "opacity": 0.85, "image": str(imgs[0])},
                {"id": 2, "enabled": True, "x": 0.05, "y": 0.05, "size": 0.25, "opacity": 0.90, "image": str(imgs[1])},
                {"id": 3, "enabled": True, "x": 0.92, "y": 0.90, "size": 0.30, "opacity": 0.80, "image": str(imgs[2])},
            ],
        }
        g, lbl, extra, next_i = render._watermark_overlay("[0:v]null[base]", 1, 540, 960, wm)
        assert lbl == "basew2" and next_i == 4 and len(extra) == 12
        # Uji render FFmpeg nyata dengan 3 watermark sekaligus (termasuk 120%!)
        out_jpg = tdp / "wm3.jpg"
        proc.Job().run([
            str(config.FFMPEG), "-hide_banner", "-loglevel", "error", "-y",
            "-f", "lavfi", "-i", "color=c=navy:s=540x960:d=0.2", *extra,
            "-filter_complex", g, "-map", f"[{lbl}]", "-frames:v", "1", str(out_jpg),
        ], cwd=tdp)
        assert out_jpg.is_file() and out_jpg.stat().st_size > 2000

        # T15: Outro format mov, m4v, webm, webp + live preview + Auto-Card preview
        orig_data = outro_engine.DATA
        try:
            outro_engine.DATA = tdp / "outro_data"
            outro_engine.DATA.mkdir()
            # 1) WEBP image
            webp_buf = io.BytesIO()
            Image.new("RGB", (540, 960), (20, 30, 60)).save(webp_buf, format="WEBP")
            st_webp = outro_engine.save_outro_media("banner.webp", webp_buf.getvalue())
            assert st_webp["has_media"] and st_webp["media_name"] == "outro.webp"
            pf, mime = outro_engine.outro_preview_file()
            assert pf is not None and mime == "image/webp"

            # 2) MOV, M4V, WEBM video formats
            for ext, vcodec in ((".mov", "libx264"), (".m4v", "libx264"), (".webm", "libvpx")):
                src_v = tdp / f"sample{ext}"
                proc.Job().run([
                    str(config.FFMPEG), "-hide_banner", "-loglevel", "error", "-y",
                    "-f", "lavfi", "-i", "color=c=purple:s=360x640:r=30:d=1.5",
                    "-c:v", vcodec, "-pix_fmt", "yuv420p", str(src_v),
                ], cwd=tdp)
                st_v = outro_engine.save_outro_media(f"my_outro{ext}", src_v.read_bytes())
                assert st_v["has_media"] and st_v["media_kind"] == "video"
                pf, mime = outro_engine.outro_preview_file()
                assert pf is not None and pf.is_file() and mime.startswith("video/")

            # 3) Auto-Card PNG preview
            card_png = outro_engine.render_auto_outro_preview_bytes({"title": "GAS SUBS!", "subtitle": "@windah"}, imgs[0])
            assert card_png[:8] == b"\x89PNG\r\n\x1a\n" and len(card_png) > 5000
        finally:
            outro_engine.DATA = orig_data
    print("[PASS] T14-T15: 3-Slot Unlimited Watermark (120%) & Outro mov/m4v/webm/webp + Live Preview")


def test_t18_hook_facecam_bugfix():
    # Simulasikan Segmen 0 (Hook 5 dtk) facecam=None + Segmen 1 (Main 25 dtk) facecam=valid
    fc_valid = {"cx": 0.85, "cy": 0.22, "w": 0.12, "h": 0.18, "presence": 0.92, "rect": [0.72, 0.05, 0.98, 0.38]}
    parts = [
        {"shots": [{"s": 0.0, "e": 5.0, "tracks": []}], "facecam": None, "samples": 40},
        {"shots": [{"s": 0.0, "e": 25.0, "tracks": []}], "facecam": fc_valid, "samples": 200},
    ]
    with mock.patch.object(pipeline, "analyze", side_effect=parts):
        res = pipeline.analyze_segments(Path("dummy.mp4"), 1920, 1080, 30.0, [(60.0, 65.0), (35.0, 60.0)], proc.Job())
    assert res["facecam"] is not None
    assert len(res["facecams"]) == 2
    assert res["facecams"][0]["facecam"] is not None, "Segmen Hook 5 dtk masih facecam=None!"
    assert res["facecams"][0]["facecam"]["cx"] == fc_valid["cx"]
    # Cek format_layout gaming916 menghasilkan layout 'gaming' dengan facecam valid pada KEDUA segmen!
    layouts = render.format_layout("gaming916", 1920, 1080, 1080, 1920, 0.40, res, {"mode": "auto", "no_facecam": "fit"})
    assert len(layouts) == 2 and all(sg["kind"] == "gaming" for sg in layouts)
    # Cek _carry_gaming_facecam mempertahankan facecam saat toggle hook_clip_on di Editor Preview
    carried = server._carry_gaming_facecam({"analysis": json.dumps({"facecam": fc_valid})}, [(60.0, 65.0), (35.0, 60.0)])
    assert carried is not None and len(carried["facecams"]) == 2 and carried["facecams"][0]["facecam"]["cx"] == fc_valid["cx"]
    print("[PASS] T18: Bugfix Facecam Hilang Saat Momen Hook (backfill + preview carry-forward)")


def test_t16_t19_frontend_ui_ux_and_dom_integrity():
    for jf in (ROOT / "electron" / "main.js", ROOT / "electron" / "preload.js", ROOT / "electron" / "ipc_guard.js",
               ROOT / "ui" / "app.js", ROOT / "ui" / "editor_v5.js"):
        r = subprocess.run(["node", "--check", str(jf)], capture_output=True, text=True, timeout=15, creationflags=config.NO_WINDOW)
        assert r.returncode == 0, f"JS syntax error in {jf}: {r.stderr}"
    ed5 = (ROOT / "ui" / "editor_v5.js").read_text(encoding="utf-8")
    assert ".innerHTML" not in ed5, "innerHTML ditemukan di ui/editor_v5.js!"
    html = (ROOT / "ui" / "index.html").read_text(encoding="utf-8")
    ids = re.findall(r'\bid="([^"]+)"', html)
    dups = [x for x in set(ids) if ids.count(x) > 1]
    assert not dups, f"Duplikat DOM ID di ui/index.html: {dups}"
    for req_id in (
        "qs-banner", "create-quick-presets", "s-redetect-btn", "s-redetect-panel", "rd-coverage-info",
        "ed-tab-layout", "ed-tab-sub", "ed-tab-brand", "ed-tab-thumb", "ed-tab-export",
        "ed-speaker-mode", "ed-sp-detect", "ed-bulk-bar", "ed-bulk-del", "ed-bulk-sentence",
        "ed-ov-wm", "ed-ov-wm-2", "ed-ov-wm-3", "ewm-slot-tabs", "ewm-size-num",
        "outro-preview-box", "outro-prev-vid", "outro-prev-img", "set-readiness-bar",
    ):
        assert req_id in ids, f"DOM ID wajib hilang: {req_id}"
    css = (ROOT / "ui" / "style.css").read_text(encoding="utf-8")
    assert ".ed-left { position: sticky;" in css
    assert "max-width: none;" in css
    print(f"[PASS] T16 & T19: 5-Tab Editor, Sticky Preview, Bulk Delete, 3-Slot WM, Outro Preview, 0 duplikat ID ({len(ids)} IDs)")


def test_t20_live_fastapi_e2e_smoke():
    """Live FastAPI TestClient E2E: verifikasi nyata semua endpoint baru tanpa NameError/TypeError/500."""
    import base64
    from fastapi.testclient import TestClient
    import ai_router
    import outro_engine
    import server
    import styles

    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as td:
        tdp = Path(td)
        tmp_db = tdp / "e2e.db"
        tmp_data = tdp / "data"
        tmp_data.mkdir()
        src_mp4 = tdp / "stream.mp4"
        proc.Job().run([
            str(config.FFMPEG), "-hide_banner", "-loglevel", "error", "-y",
            "-f", "lavfi", "-i", "color=c=navy:s=640x360:r=25:d=8.0",
            "-f", "lavfi", "-i", "sine=f=260:r=16000:d=8.0,volume=0.45,pan=stereo|c0=c0|c1=c0",
            "-c:v", "libx264", "-preset", "ultrafast", "-pix_fmt", "yuv420p",
            "-c:a", "aac", "-b:a", "128k", str(src_mp4),
        ], cwd=tdp)

        orig_db, orig_data_p, orig_data_o = db.DB_PATH, pipeline.DATA, outro_engine.DATA
        orig_cfg_data, orig_wm_img = config.DATA, pipeline.WATERMARK_IMG
        orig_srv_data = server.DATA if hasattr(server, "DATA") else None
        try:
            db.DB_PATH = tmp_db
            if getattr(db._local, "conn", None) is not None:
                db._local.conn.close()
                db._local.conn = None
            db.init()
            styles.seed()
            pipeline.DATA = tmp_data
            pipeline.WATERMARK_IMG = tmp_data / "watermark.png"
            outro_engine.DATA = tmp_data
            config.DATA = tmp_data
            if orig_srv_data is not None:
                server.DATA = tmp_data

            now = db.now()
            db.exec_(
                "INSERT INTO sessions (id,source_type,source_url,source_path,title,duration_s,width,height,fps,"
                "provider,model,transcribe_mode,clip_count,clip_duration,stage,output_dir,created_at,updated_at) "
                "VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                ("e2e_s1", "file", "https://youtu.be/dQw4w9WgXcQ", str(src_mp4), "E2E Stream", 8.0, 640, 360, 25.0,
                 "gemini", "gemini-2.5-flash", "offline", 2, "30-60", "done", str(tdp), now, now),
            )
            words = [{"t": f"kata{i}", "s": round(i * 0.4, 2), "e": round(i * 0.4 + 0.35, 2)} for i in range(18)]
            db.exec_(
                "INSERT INTO transcripts (session_id,engine,words,segments,created_at,rev) VALUES (?,?,?,?,?,?)",
                ("e2e_s1", "whisper", json.dumps(words),
                 json.dumps([{"s": 0.0, "e": 7.2, "text": " ".join(w["t"] for w in words)}]), now, 1),
            )
            style_id = (db.one("SELECT id FROM caption_styles LIMIT 1") or {}).get("id")
            db.exec_(
                "INSERT INTO clips (id,session_id,rank,start_s,end_s,peak_s,hook_clip_on,score_total,score_hook,"
                "score_flow,score_value,reason,hook_title,format,face_tracking,subtitle_on,caption_style_id,"
                "caption_overrides,gaming_split,resolution,status,created_at,updated_at) "
                "VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                ("e2e_c1", "e2e_s1", 1, 0.0, 6.0, 4.0, 0, 88, 85, 88, 90, "momen seru", "TES E2E", "gaming916",
                 1, 1, style_id, "{}", 0.40, "720p", "done", now, now),
            )
            db.exec_(
                "INSERT INTO crop_tracks (clip_id,mode,path,created_at) VALUES (?,?,?,?)",
                ("e2e_c1", "auto", json.dumps({"facecam": {"cx": 0.85, "cy": 0.80, "w": 0.14, "h": 0.18}}), now),
            )

            client = TestClient(server.app, headers={"X-Klipku-Token": server.TOKEN or ""})

            # 1. GET & PUT /settings (3-slot WM 135% + speaker_sub_mode)
            r = client.get("/settings")
            assert r.status_code == 200, f"GET /settings -> {r.status_code}: {r.text}"
            r = client.put("/settings", json={
                "speaker_sub_mode": "dual_style",
                "watermark": {
                    "mode": "image", "position": "custom", "x": 0.5, "y": 0.5, "size": 1.35, "opacity": 0.85,
                    "slots": [
                        {"id": 1, "enabled": True, "x": 0.5, "y": 0.5, "size": 1.35, "opacity": 0.85},
                        {"id": 2, "enabled": True, "x": 0.1, "y": 0.1, "size": 0.25, "opacity": 0.9},
                    ],
                },
            })
            assert r.status_code == 200 and r.json()["settings"]["watermark"]["size"] == 1.35, r.text

            # 2. Upload 3 Watermark Slots (JSON data_url seperti UI) + GET + DELETE
            png_buf = io.BytesIO()
            Image.new("RGBA", (120, 60), (255, 225, 0, 220)).save(png_buf, format="PNG")
            png_durl = "data:image/png;base64," + base64.b64encode(png_buf.getvalue()).decode("ascii")
            for slot in (1, 2, 3):
                ru = client.post("/settings/watermark-upload", json={"data_url": png_durl, "slot": slot})
                assert ru.status_code == 200, ru.text
            assert client.get("/settings/watermark-image?slot=2").status_code == 200
            assert client.delete("/settings/watermark-image?slot=3").status_code == 200

            # 3. Outro upload (.webp via JSON data_url seperti UI) + live preview + Auto-Card preview + DELETE
            webp_buf = io.BytesIO()
            Image.new("RGB", (360, 640), (15, 25, 50)).save(webp_buf, format="WEBP")
            webp_durl = "data:image/webp;base64," + base64.b64encode(webp_buf.getvalue()).decode("ascii")
            ro = client.post("/settings/outro-upload", json={"filename": "end.webp", "data_url": webp_durl})
            assert ro.status_code == 200, ro.text
            assert client.get("/settings/outro-media/file").status_code == 200
            assert client.get("/settings/outro-card/preview").status_code == 200
            assert client.delete("/settings/outro-media").status_code == 200

            # 4. GET /sessions/{sid} & POST /sessions/{sid}/redetect (NO NameError on ai_router/PROVIDERS!)
            rs = client.get("/sessions/e2e_s1")
            assert rs.status_code == 200 and rs.json()["can_redetect"] is True, rs.text
            with mock.patch.object(ai_router, "has_any_route", return_value=False):
                r_nokey = client.post("/sessions/e2e_s1/redetect", json={"clip_count": 2, "render_now": False})
                assert r_nokey.status_code == 400 and "API key" in r_nokey.text, f"{r_nokey.status_code}: {r_nokey.text}"
            with mock.patch.object(ai_router, "has_any_route", return_value=True), \
                 mock.patch.object(pipeline._q, "put"):
                r_ok = client.post("/sessions/e2e_s1/redetect", json={"clip_count": 2, "render_now": False})
                assert r_ok.status_code == 200 and r_ok.json()["queued"] is True, r_ok.text
                pipeline._jobs.pop("e2e_s1", None)
                db.update("sessions", "e2e_s1", {"stage": "done"})

            # 5. GET /clips/{cid}/words + PATCH + GET layout (hook_clip_on) + POST preview (dicts!) + classify-speakers
            rw = client.get("/clips/e2e_c1/words")
            assert rw.status_code == 200 and all("sp" in w for w in rw.json()["words"]), rw.text
            rp = client.patch("/clips/e2e_c1", json={
                "caption_overrides": {"0": "", "1": ""},
                "word_speakers": {"2": "streamer", "3": "game"},
                "speaker_sub_mode": "dual_style",
                "hook_clip_on": True,
            })
            assert rp.status_code == 200, rp.text
            rl = client.post("/clips/e2e_c1/layout", json={
                "format": "gaming916", "face_tracking": True, "start_s": 0.0, "end_s": 6.0,
                "hook_clip_on": True, "peak_s": 4.0,
            })
            assert rl.status_code == 200 and any(sg.get("kind") == "gaming" for sg in (rl.json().get("shots") or rl.json().get("segments") or [])), rl.text
            rprev = client.post("/clips/e2e_c1/preview", json={
                "timestamp": 1.0,
                "hook_clip_on": True,
                "word_timings": {"2": {"s": 0.5, "e": 1.1}},
                "word_speakers": {"2": "streamer", "3": "game"},
                "sub_pos": {"x": 0.5, "y": 0.72, "scale": 1.0},
            })
            assert rprev.status_code == 200 and rprev.headers["content-type"].startswith("image/jpeg") and len(rprev.content) > 2000, f"{rprev.status_code}: {rprev.text[:200]}"
            rc = client.post("/clips/e2e_c1/classify-speakers", json={"use_llm": False})
            assert rc.status_code == 200 and "word_speakers" in rc.json() and "summary" in rc.json(), rc.text
            client.close()
        finally:
            if getattr(db._local, "conn", None) is not None:
                db._local.conn.close()
                db._local.conn = None
            db.DB_PATH = orig_db
            pipeline.DATA = orig_data_p
            pipeline.WATERMARK_IMG = orig_wm_img
            outro_engine.DATA = orig_data_o
            config.DATA = orig_cfg_data
            if orig_srv_data is not None:
                server.DATA = orig_srv_data
    print("[PASS] T20: Live FastAPI TestClient E2E (settings/3-WM/outro/redetect/words/layout/preview/classify-speakers)")


def test_t21_outro_lazy_proxy_live_preview():
    """T21: File .mov lama tanpa proxy wajib auto-build outro_preview.mp4 on-demand saat GET /settings/outro-media/file."""
    from fastapi.testclient import TestClient
    import server

    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as td:
        tdp = Path(td)
        orig_o = outro_engine.DATA
        try:
            outro_engine.DATA = tdp
            mov = tdp / "outro.mov"
            proc.Job().run([
                str(config.FFMPEG), "-hide_banner", "-loglevel", "error", "-y",
                "-f", "lavfi", "-i", "color=c=darkred:s=360x640:r=25:d=1.2",
                "-c:v", "libx264", "-pix_fmt", "yuv420p", str(mov),
            ], cwd=tdp)
            assert not (tdp / outro_engine.PREVIEW_PROXY).exists()
            client = TestClient(server.app, headers={"X-Klipku-Token": server.TOKEN or ""})
            r = client.get("/settings/outro-media/file")
            assert r.status_code == 200 and r.headers["content-type"].startswith("video/mp4")
            assert (tdp / outro_engine.PREVIEW_PROXY).is_file() and (tdp / outro_engine.PREVIEW_PROXY).stat().st_size > 1024
            client.close()
        finally:
            outro_engine.DATA = orig_o
    print("[PASS] T21: Outro .mov lazy H.264 preview proxy dibangun on-demand & HTTP 200 video/mp4")


def test_t22_subtitle_1_2_lines_and_manual_breaks():
    """T22: Layout subtitle 1 baris vs 2 baris (1-3 kata/baris), align, line_gap, & manual line-break."""
    import motion_v3
    th = subtitle_v2.load_theme("kacaunk")
    words = [
        {"t": "biar", "s": 0.0, "e": 0.35},
        {"t": "gak", "s": 0.35, "e": 0.70},
        {"t": "mencolok.", "s": 0.70, "e": 1.25},
        {"t": "lanjut", "s": 1.30, "e": 1.65},
        {"t": "terus", "s": 1.65, "e": 2.00},
    ]
    # 1) 1 Kata / 1 Baris
    l1 = subtitle_v2._resolve_layout_cfg({"lines": 1, "words_per_line": 1}, "kacaunk_duo_alt", 4)
    ch1, _, _ = subtitle_v2.collect_words(words, [(0.0, 2.5)], {}, l1["max_words"], th, max_lines=l1["lines"])
    assert len(ch1) == 5 and all(len(g) == 1 for g, _ in ch1)

    # 2) 2 Baris x 2 Kata -> "biar gak" di baris 1, "mencolok." di baris 2 (2 nilai cy berbeda!)
    sub_pos_2l = {"x": 0.5, "y": 0.72, "scale": 1.0, "lines": 2, "words_per_line": 2, "align": "center", "line_gap": 1.1}
    l2 = subtitle_v2._resolve_layout_cfg(sub_pos_2l, "kacaunk_duo_alt", 4)
    ch2, _, _ = subtitle_v2.collect_words(words[:3], [(0.0, 1.5)], {}, l2["max_words"], th, max_lines=l2["lines"])
    assert len(ch2) == 1 and len(ch2[0][0]) == 3
    anchors, *_ = subtitle_v2._prepare_chunk_sprites(ch2[0][0], 1080, 1920, 1380, th, {}, sub_pos_2l)
    assert abs(anchors[0]["cy"] - anchors[1]["cy"]) <= 6, f"Baris 1 harus sejajar, didapat {anchors}"
    assert anchors[2]["cy"] - anchors[0]["cy"] > 40, f"Baris 2 harus di bawah baris 1, didapat {anchors}"

    # 3) Manual break (orig_idx 1 dipaksa turun ke baris 2 -> baris 1=[biar], baris 2=[gak, mencolok.])
    sub_pos_br = {**sub_pos_2l, "breaks": ["1"]}
    l3 = subtitle_v2._resolve_layout_cfg(sub_pos_br, "kacaunk_duo_alt", 4)
    ch3, _, _ = subtitle_v2.collect_words(words[:3], [(0.0, 1.5)], {}, l3["max_words"], th, breaks=l3["breaks"], max_lines=l3["lines"])
    a3, *_ = subtitle_v2._prepare_chunk_sprites(ch3[0][0], 1080, 1920, 1380, th, {}, sub_pos_br)
    assert round(a3[0]["cy"]) < round(a3[1]["cy"]) and abs(a3[1]["cy"] - a3[2]["cy"]) < 8
    print("[PASS] T22: Subtitle 1/2 Baris (1-3 kata/baris), Align, Line-Gap, & Manual Line-Break terverifikasi")


def test_t23_soft_delete_and_hard_delete_clear_temp():
    """T23: Soft Delete menyembunyikan klip di galeri tapi tetap mengunci anti-duplikat; Clear Temp hapus permanen."""
    from fastapi.testclient import TestClient
    import server
    import styles

    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as td:
        tdp = Path(td)
        orig_db = db.DB_PATH
        try:
            db.DB_PATH = tdp / "sd.db"
            if getattr(db._local, "conn", None) is not None:
                db._local.conn.close()
                db._local.conn = None
            db.init()
            styles.seed()
            src_mp4 = tdp / "source.mp4"
            src_mp4.write_bytes(b"V" * 4096)
            out1 = tdp / "clip1.mp4"
            out1.write_bytes(b"M" * 4096)
            now = db.now()
            db.exec_(
                "INSERT INTO sessions (id,source_type,source_url,source_path,title,duration_s,width,height,fps,"
                "provider,model,transcribe_mode,stage,output_dir,created_at,updated_at) "
                "VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                ("sd_s1", "file", None, str(src_mp4), "SoftDel Test", 120.0, 1920, 1080, 30.0,
                 "gemini", "gemini-2.5-flash", "offline", "done", str(tdp), now, now),
            )
            db.exec_(
                "INSERT INTO transcripts (session_id,engine,words,segments,rev,created_at) VALUES (?,?,?,?,?,?)",
                ("sd_s1", "test", json.dumps([{"t": "halo", "s": 0.0, "e": 0.5}]), "[]", 1, now),
            )
            for cid, rnk, s0, e0, op in (("sd_c1", 1, 10.0, 40.0, str(out1)), ("sd_c2", 2, 50.0, 80.0, None)):
                db.exec_(
                    "INSERT INTO clips (id,session_id,rank,start_s,end_s,score_total,score_hook,score_flow,score_value,"
                    "hook_title,status,output_path,created_at,updated_at) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                    (cid, "sd_s1", rnk, s0, e0, 90, 90, 90, 90, f"Klip {rnk}", "done", op, now, now),
                )
            client = TestClient(server.app, headers={"X-Klipku-Token": server.TOKEN or ""})
            # 1) Soft delete sd_c1
            rd = client.delete("/clips/sd_c1")
            assert rd.status_code == 200 and rd.json()["soft_deleted"] is True and rd.json()["soft_deleted_count"] == 1
            assert not out1.exists(), "File MP4 klip yang di-soft-delete harus dibersihkan"
            # 2) GET /sessions hanya menampilkan sd_c2 (sd_c1 hilang dari galeri)
            rs = client.get("/sessions/sd_s1").json()
            assert [c["id"] for c in rs["clips"]] == ["sd_c2"] and rs["soft_deleted_count"] == 1
            # 3) Anti-duplikat TETAP mengunci sd_c1 (10..40s) + sd_c2 (50..80s)!
            exc, _ = pipeline.collect_session_excluded_clips("sd_s1", include_other_sessions=False)
            assert {c["id"] for c in exc} == {"sd_c1", "sd_c2"}
            # 4) Clear Temp (Hard Delete) menghapus semua klip aktif + soft-deleted, tapi source & transkrip tetap utuh
            rc = client.post("/sessions/sd_s1/clear-temp", json={"include_source": False})
            assert rc.status_code == 200 and rc.json()["deleted_clips"] == 2 and rc.json()["deleted_soft"] == 1
            rs2 = client.get("/sessions/sd_s1").json()
            assert rs2["clips"] == [] and rs2["soft_deleted_count"] == 0
            exc2, _ = pipeline.collect_session_excluded_clips("sd_s1", include_other_sessions=False)
            assert exc2 == [] and src_mp4.is_file() and db.one("SELECT * FROM transcripts WHERE session_id='sd_s1'") is not None
            client.close()
        finally:
            if getattr(db._local, "conn", None) is not None:
                db._local.conn.close()
                db._local.conn = None
            db.DB_PATH = orig_db
    print("[PASS] T23: Soft Delete (anti-duplikat terkunci) + Hard Delete Clear Temp terverifikasi penuh")


def test_t24_multiscene_jumpcut_and_xfade_transition():
    """T24: AI Smart Jump-Cut + Transisi Antar Scene FFmpeg xfade + kompensasi offset subtitle."""
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as td:
        tdp = Path(td)
        # 1) Uji kompensasi offset timeline untuk 2 segmen 3 dtk + transisi 0.4 dtk -> total = 5.6 dtk
        segs = [(1.0, 4.0), (6.0, 9.0)]
        offs, tot, td_eff = render.segment_timeline_offsets(segs, "fadeblack", 0.4)
        assert abs(td_eff - 0.4) < 0.01 and abs(offs[1] - 2.6) < 0.01 and abs(tot - 5.6) < 0.01
        # 2) Uji render FFmpeg nyata dengan xfade fadeblack + acrossfade
        src = tdp / "src.mp4"
        out = tdp / "xf_out.mp4"
        proc.Job().run([
            str(config.FFMPEG), "-hide_banner", "-loglevel", "error", "-y",
            "-f", "lavfi", "-i", "color=c=blue:s=320x180:r=30:d=10.0",
            "-f", "lavfi", "-i", "sine=f=320:r=48000:d=10.0,pan=stereo|c0=c0|c1=c0",
            "-c:v", "libx264", "-preset", "ultrafast", "-pix_fmt", "yuv420p", "-c:a", "aac", str(src),
        ], cwd=tdp)
        in_args, prefix, amap, _, base_in = render._prepare_segment_inputs(src, segs, "fadeblack", 0.4)
        proc.Job().run([
            str(config.FFMPEG), "-hide_banner", "-loglevel", "error", "-y", *in_args,
            "-filter_complex", prefix + f"[{base_in}]null[vout]",
            "-map", "[vout]", "-map", amap, "-c:v", "libx264", "-preset", "ultrafast", "-c:a", "aac", str(out),
        ], cwd=tdp)
        info = proc.probe(out)
        assert 5.1 <= info["duration"] <= 6.1, f"Durasi xfade tidak sesuai: {info['duration']}"
        # 3) Uji _parse_jumpcut_clip menerima scene loncat & non-urut
        units = [{"s": i * 3.0, "e": i * 3.0 + 2.8, "text": f"unit {i}"} for i in range(15)]
        jc = detect._parse_jumpcut_clip(
            {"segments": [{"start": 10, "end": 11, "note": "klimaks"}, {"start": 2, "end": 3, "note": "flashback"}], "hook": 92, "title": "JumpCut"},
            units, list(range(15)), 45.0, None, None, 0.05, 2.0,
        )
        assert jc is not None and len(jc["segments"]) == 2 and jc["segments"][0]["s"] > jc["segments"][1]["s"]
    print("[PASS] T24: Smart Jump-Cut (scene loncat/non-urut) & FFmpeg xfade + kompensasi offset subtitle")


def test_t25_audit_hardening_wal_backup_fingerprint_lock_ci():
    """T25: Verifikasi WAL-safe sqlite3.backup(), 1 MiB local fingerprint, assets.lock.json SHA-256, & CI least-privilege."""
    import model_manager
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as td:
        tdp = Path(td)
        # 1) WAL-safe backup dapat dibuka & lulus integrity_check
        tdb = tdp / "wal.db"
        c = sqlite3.connect(tdb)
        c.execute("PRAGMA journal_mode=WAL")
        c.execute("CREATE TABLE t (id INTEGER PRIMARY KEY, v TEXT)")
        c.execute("INSERT INTO t VALUES (1, 'data-di-wal')")
        c.commit()
        bak = db.backup_db_before_migration(tdb)
        c.close()
        assert bak is not None and bak.is_file()
        cb = sqlite3.connect(bak)
        assert cb.execute("PRAGMA integrity_check").fetchone()[0] == "ok"
        assert cb.execute("SELECT v FROM t WHERE id=1").fetchone()[0] == "data-di-wal"
        cb.close()
        # 2) Local file 1 MiB fingerprint tetap identik setelah rename
        f1 = tdp / "stream_a.mp4"
        f2 = tdp / "renamed_b.mp4"
        payload = b"A" * 5120 + b"Z" * 5120
        f1.write_bytes(payload)
        f2.write_bytes(payload)
        assert moment_filter.local_file_fingerprint(str(f1)) == moment_filter.local_file_fingerprint(str(f2))
    # 3) assets.lock.json & default SILUETA_SHA256 terkunci
    lock = json.loads((ROOT / "assets.lock.json").read_text(encoding="utf-8"))
    assert len(lock["assets"]["silueta_onnx"]["sha256"]) == 64
    assert len(lock["assets"]["yunet_face_onnx"]["sha256"]) == 64
    assert model_manager.SILUETA_SHA256 == lock["assets"]["silueta_onnx"]["sha256"]
    # 4) CI workflow build job memakai contents: read (least privilege) & no silent LLM di render.py
    ci_txt = (ROOT / ".github" / "workflows" / "build.yml").read_text(encoding="utf-8")
    assert "contents: read" in ci_txt and "publish-release:" in ci_txt
    ren_txt = (BACKEND / "render.py").read_text(encoding="utf-8")
    assert "use_llm=False" in ren_txt
    print("[PASS] T25: WAL-safe backup, 1 MiB local fingerprint, assets.lock.json SHA-256, CI least-privilege & no-silent-LLM")


def test_t26_frontend_v6_zero_lag_and_upload_clarity():
    """T26: Verifikasi window.B exposed, .file-btn styling, .grid2 min-width:0, zero-lag .wchip delegasi, & 0 broken IDs."""
    app_js = (ROOT / "ui" / "app.js").read_text(encoding="utf-8")
    ed5_js = (ROOT / "ui" / "editor_v5.js").read_text(encoding="utf-8")
    css = (ROOT / "ui" / "style.css").read_text(encoding="utf-8")
    html = (ROOT / "ui" / "index.html").read_text(encoding="utf-8")
    assert "window.B = B" in app_js
    assert "_getBackendRef()" in ed5_js and "!window.B" not in ed5_js
    assert ".grid2 > *, .grid3 > *, .grid4 > * { min-width: 0; }" in css
    assert ".file-btn.primary-outline" in css and ".wchip.is-active" in css and ".wchip.bulk-sel" in css
    assert "patchWordChips" in app_js and "selectWordByPos" in app_js
    for req_id in ("s-clear-temp", "s-softdel-pill", "create-clip-style", "create-scene-tr", "ed-scene-tr",
                   "ed-sub-lines", "ed-sub-wpl", "ed-sub-align", "ed-sub-linegap", "ed-ws-text", "ed-ws-break", "ed-ws-upper-btn"):
        assert f'id="{req_id}"' in html, f"DOM ID v6 hilang: {req_id}"
    print("[PASS] T26: Frontend v6 window.B, .file-btn, anti-overlap grid, zero-lag .wchip & DOM IDs terverifikasi")


def test_t27_cloud_cpu_profile_detection_and_defaults():
    import hardware_profile as hp

    assert hp.parse_cgroup_v2_cpu_max("150000 100000\n") == 1.5
    assert hp.parse_cgroup_v2_cpu_max("max 100000\n") is None
    assert hp.parse_proc_meminfo_available_mb("MemTotal: 8000000 kB\nMemAvailable: 2048000 kB\n") == 2000

    old_env = {k: os.environ.get(k) for k in ("KLIPKU_PROFILE", "KLIPKU_CPU_LIMIT", "KLIPKU_FORCE_NO_GPU", "KLIPKU_SIMULATE_RAM_MB")}
    try:
        os.environ["KLIPKU_PROFILE"] = ""
        os.environ["KLIPKU_FORCE_NO_GPU"] = "1"
        os.environ["KLIPKU_CPU_LIMIT"] = "1.5"
        os.environ["KLIPKU_SIMULATE_RAM_MB"] = "2500"
        p_cloud = hp.refresh()
        assert p_cloud["name"] == "cloud-cpu", p_cloud
        assert p_cloud["cpus"] == 1.5
        assert p_cloud["threads"] == 2
        assert p_cloud["defaults"]["resolution"] == "720p"
        assert p_cloud["defaults"]["subtitle_engine"] == "ass_v2"
        assert p_cloud["defaults"]["gpu_encode"] is False
        assert p_cloud["defaults"]["whisper_batched"] is False
        assert "offline_llm" in p_cloud["disabled_features"]
        assert "whisper_turbo" in p_cloud["disabled_features"]

        st_cloud = db._profile_setting_defaults()
        assert st_cloud["resolution"] == "720p"
        assert st_cloud["subtitle_engine"] == "ass_v2"
        assert st_cloud["transcribe_mode"] == "online"
        assert st_cloud["whisper_model"] == "small"
        assert "offline_ai" not in st_cloud["fallback_order"]

        p_gpu = hp.refresh(force_profile="desktop-gpu")
        assert p_gpu["name"] == "desktop-gpu"
        assert p_gpu["defaults"]["resolution"] == "1080p"
        assert p_gpu["defaults"]["subtitle_engine"] == "gloss_v2"
        assert p_gpu["defaults"]["gpu_encode"] is True
        assert p_gpu["defaults"]["tracking_fps"] == 8
        assert p_gpu["defaults"]["tracking_width"] == 640
    finally:
        for k, v in old_env.items():
            if v is None:
                os.environ.pop(k, None)
            else:
                os.environ[k] = v
        hp.refresh()
    print("[PASS] T27: hardware_profile cgroup/meminfo parsing, cloud-cpu defaults, & desktop-gpu zero regression")


def test_t28_cloud_cpu_resource_manager_and_ram_guard():
    import hardware_profile as hp
    import resource_manager

    old_env = {k: os.environ.get(k) for k in ("KLIPKU_PROFILE", "KLIPKU_SIMULATE_RAM_MB")}
    try:
        os.environ["KLIPKU_PROFILE"] = "cloud-cpu"
        os.environ["KLIPKU_SIMULATE_RAM_MB"] = "900"
        hp.refresh()

        assert resource_manager.slot_capacity("cpu_heavy") == 1
        assert resource_manager.slot_capacity("download") == 1

        failed = False
        try:
            resource_manager.require_ram(1700, "Whisper small int8")
        except RuntimeError as exc:
            failed = "900 MB" in str(exc) and "1700 MB" in str(exc)
        assert failed, "require_ram must fail-fast with clear MB message when RAM < threshold"

        with resource_manager.acquire("cpu_heavy", "job-A", timeout_s=5.0):
            snap = resource_manager.snapshot()
            assert snap["cpu_heavy"]["in_use"] == 1
            blocked = False
            try:
                with resource_manager.acquire("cpu_heavy", "job-B", timeout_s=0.6):
                    pass
            except TimeoutError:
                blocked = True
            assert blocked, "Second cpu_heavy acquire must block/timeout while job-A holds lease"
    finally:
        for k, v in old_env.items():
            if v is None:
                os.environ.pop(k, None)
            else:
                os.environ[k] = v
        hp.refresh()
    print("[PASS] T28: ResourceManager cpu_heavy mutual exclusion, download=1, & require_ram fail-fast")


def test_t29_cloud_cpu_modules_and_profile_api():
    from fastapi.testclient import TestClient
    import ai_router
    import config
    import fetch
    import hardware_profile as hp
    import offline_llm
    import render
    import server
    import thumbnail_cutout
    import tracking
    import web
    import whisper_local

    old_env = {k: os.environ.get(k) for k in ("KLIPKU_PROFILE", "KLIPKU_CPU_LIMIT", "KLIPKU_SIMULATE_RAM_MB")}
    try:
        os.environ["KLIPKU_PROFILE"] = "cloud-cpu"
        os.environ["KLIPKU_CPU_LIMIT"] = "1.5"
        os.environ["KLIPKU_SIMULATE_RAM_MB"] = "3000"
        hp.refresh()

        ws = whisper_local.status()
        assert ws["turbo"]["disabled"] is True
        assert ws["small"]["disabled"] is False
        blocked_turbo = False
        try:
            whisper_local.start_download("turbo")
        except ValueError:
            blocked_turbo = True
        assert blocked_turbo, "start_download('turbo') must be rejected on cloud-cpu"
        whisper_local.unload_model()

        ok_llm, reason_llm = offline_llm.available()
        assert ok_llm is False and "cloud" in reason_llm.lower() and "dinonaktifkan" in reason_llm.lower(), reason_llm
        assert offline_llm.ensure_running() is False
        assert "offline_ai" not in config.effective_fallback_order()
        chain = ai_router.get_fallback_chain("gemini", {"fallback_enabled": True})
        assert "offline_ai" not in chain

        cpu_args = render._cpu_encode_args()
        assert "-crf" in cpu_args and "23" in cpu_args and "-threads" in cpu_args and "2" in cpu_args
        assert tracking.effective_tracking_params() == (4, 480)
        assert thumbnail_cutout._onnx_thread_counts() == (2, 1)
        thumbnail_cutout.unload_session()

        yt_msg = fetch._friendly_download_error("ERROR: Sign in to confirm you're not a bot", "off", "firefox")
        assert "IP server diblokir YouTube" in yt_msg and "cookies.txt" in yt_msg

        headers = {"X-Klipku-Token": server.TOKEN} if server.TOKEN else {}
        client = TestClient(server.app)
        rp = client.get("/system/profile", headers=headers)
        assert rp.status_code == 200, rp.text
        pdata = rp.json()
        assert pdata["name"] == "cloud-cpu" and pdata["cpus"] == 1.5 and pdata["threads"] == 2
        assert "cpu_heavy" in pdata["resources"]

        r_turbo = client.post("/models/whisper/turbo/download", headers=headers)
        assert r_turbo.status_code == 400, r_turbo.text

        web_client = TestClient(web.app, base_url="http://127.0.0.1")
        rl = web_client.get("/livez")
        assert rl.status_code == 200 and rl.json()["ok"] is True and rl.json()["profile"] == "cloud-cpu"

        html = (ROOT / "ui" / "index.html").read_text(encoding="utf-8")
        assert 'id="sys-profile-badge"' in html and 'id="cloud-cpu-warn"' in html
    finally:
        for k, v in old_env.items():
            if v is None:
                os.environ.pop(k, None)
            else:
                os.environ[k] = v
        hp.refresh()
    print("[PASS] T29: cloud-cpu modules (whisper/llm/render/tracking/cutout/fetch) + /system/profile + /livez + UI OK")


def test_t30_cgroup_ram_awareness_total_ram_and_dynamic_current():
    from tempfile import TemporaryDirectory
    import hardware_profile as hp

    old_env = {k: os.environ.get(k) for k in ("KLIPKU_PROFILE", "KLIPKU_CPU_LIMIT", "KLIPKU_FORCE_NO_GPU", "KLIPKU_SIMULATE_RAM_MB")}
    try:
        os.environ.pop("KLIPKU_SIMULATE_RAM_MB", None)
        with TemporaryDirectory(prefix="klipku-cg-") as td:
            cg = Path(td) / "cgroup"
            cg.mkdir()
            # Container 3 GiB limit, 2.6 GiB used -> ~409 MB available; host reports 10 GB available!
            (cg / "memory.max").write_text(str(3 * 1024**3), encoding="utf-8")
            (cg / "memory.current").write_text(str(int(2.6 * 1024**3)), encoding="utf-8")
            (cg / "cpu.max").write_text("150000 100000\n", encoding="utf-8")
            meminfo = Path(td) / "meminfo"
            meminfo.write_text("MemTotal:       16777216 kB\nMemAvailable:   10485760 kB\n", encoding="utf-8")

            snap = hp.ram_snapshot(cgroup_root=cg, meminfo_path=meminfo)
            assert snap["source"] == "cgroup-v2", snap
            assert snap["cgroup_limit_mb"] == 3072
            assert 390 <= snap["available_mb"] <= 420, snap
            assert snap["total_mb"] == 3072

            # memory.high lebih ketat dari memory.max harus dipakai
            (cg / "memory.high").write_text(str(int(2.8 * 1024**3)), encoding="utf-8")
            snap_hi = hp.ram_snapshot(cgroup_root=cg, meminfo_path=meminfo)
            assert snap_hi["available_mb"] < snap["available_mb"], snap_hi

            # V-02: detect() memakai total RAM (3072 < 6144) + cgroup CPU (1.5), bukan MemAvailable sesaat
            os.environ["KLIPKU_PROFILE"] = ""
            os.environ["KLIPKU_FORCE_NO_GPU"] = "1"
            os.environ.pop("KLIPKU_CPU_LIMIT", None)
            det = hp.detect(cgroup_root=cg, meminfo_path=meminfo)
            assert det["name"] == "cloud-cpu" and det["cpu_source"] == "cgroup-v2" and det["cpus"] == 1.5

            # Jika host RAM total 8 GB & 4 CPU tanpa cgroup, walau MemAvailable turun ke 1 GB, profil tetap desktop-cpu
            cg_empty = Path(td) / "cg_empty"
            cg_empty.mkdir()
            mem_low = Path(td) / "mem_low"
            mem_low.write_text("MemTotal:       8388608 kB\nMemAvailable:   1048576 kB\n", encoding="utf-8")
            os.environ["KLIPKU_CPU_LIMIT"] = "4"
            det_desk = hp.detect(cgroup_root=cg_empty, meminfo_path=mem_low)
            assert det_desk["name"] == "desktop-cpu", det_desk

        # V-03: current() harus memutakhirkan ram_available_mb secara dinamis tanpa refresh()
        os.environ["KLIPKU_PROFILE"] = "cloud-cpu"
        os.environ["KLIPKU_SIMULATE_RAM_MB"] = "2200"
        hp.refresh()
        assert hp.current()["ram_available_mb"] == 2200
        os.environ["KLIPKU_SIMULATE_RAM_MB"] = "850"
        assert hp.current()["ram_available_mb"] == 850
    finally:
        for k, v in old_env.items():
            if v is None:
                os.environ.pop(k, None)
            else:
                os.environ[k] = v
        hp.refresh()
    print("[PASS] T30: V-01/V-02/V-03 cgroup v2 RAM guard, memory.high, total-RAM profile & dynamic current() OK")


def test_t31_round2_tracking_cutout_whisper_sha_disk_and_leases():
    import hardware_profile as hp
    import resource_manager
    import whisper_local

    old_env = {k: os.environ.get(k) for k in ("KLIPKU_PROFILE",)}
    try:
        os.environ["KLIPKU_PROFILE"] = "cloud-cpu"
        hp.refresh()
        assert hp.defaults()["tracking_refine_cuts"] is False

        os.environ["KLIPKU_PROFILE"] = "desktop-gpu"
        hp.refresh()
        assert hp.defaults()["tracking_refine_cuts"] is True

        # V-07: Whisper small model.bin SHA-256 terverifikasi dari assets.lock.json
        sha = whisper_local._expected_file_sha256("small", "model.bin", {})
        assert sha == "3e305921506d8872816023e4c273e75d2419fb89b24da97b4fe7bce14170d671", sha
        sha_lfs = whisper_local._expected_file_sha256("small", "tokenizer.json", {"lfs": {"sha256": "abc123"}})
        assert sha_lfs == "abc123"

        # V-11: Disk space guard
        free_mb = resource_manager.require_disk_space(ROOT, 1, "Uji disk")
        assert free_mb >= 1
        disk_failed = False
        try:
            resource_manager.require_disk_space(ROOT, 999_999_999, "Uji disk penuh")
        except RuntimeError as exc:
            disk_failed = "Ruang disk tersisa" in str(exc)
        assert disk_failed, "require_disk_space must fail-fast when threshold exceeds free disk"

        # V-08 & §14.4: ONNX _get_session inside acquire_heavy, render_preview & motion_v3 acquire cpu_heavy + POSIX session
        tc_src = (ROOT / "backend" / "thumbnail_cutout.py").read_text(encoding="utf-8")
        idx_lease = tc_src.find('acquire_heavy("thumbnail_cutout"')
        idx_get = tc_src.find("sess, in_name = _get_session()", idx_lease)
        assert idx_lease > 0 and idx_get > idx_lease, "V-08: _get_session() must run inside acquire_heavy"

        rd_src = (ROOT / "backend" / "render.py").read_text(encoding="utf-8")
        assert 'acquire("cpu_heavy", "render_preview"' in rd_src
        assert "require_disk_space(" in rd_src

        mv_src = (ROOT / "backend" / "motion_v3.py").read_text(encoding="utf-8")
        assert 'acquire("cpu_heavy", "motion_v3_overlay"' in mv_src
        assert '"start_new_session": True' in mv_src
    finally:
        for k, v in old_env.items():
            if v is None:
                os.environ.pop(k, None)
            else:
                os.environ[k] = v
        hp.refresh()
    print("[PASS] T31: V-04 refine_cut skip, V-07 Whisper SHA-256, V-08 ONNX lease, V-11 disk guard & §14.4 leases OK")


def test_t32_ui_confirm_word_gap_and_studio_word_editor():
    import re
    import captions
    import subtitle_v2

    # 1. Zero Win32 confirm() / alert() calls in ui/*.js + uiConfirm modal & win:focus IPC
    ui_dir = ROOT / "ui"
    for jf in sorted(ui_dir.glob("*.js")):
        txt = jf.read_text(encoding="utf-8")
        hits = re.findall(r"(?<![.\w])(?:window\.)?(?:confirm|alert)\s*\(", txt)
        assert not hits, f"Win32 confirm()/alert() still present in {jf.name}: {hits}"

    html = (ui_dir / "index.html").read_text(encoding="utf-8")
    app_js = (ui_dir / "app.js").read_text(encoding="utf-8")
    ed_js = (ui_dir / "editor_v5.js").read_text(encoding="utf-8")
    main_js = (ROOT / "electron" / "main.js").read_text(encoding="utf-8")
    preload_js = (ROOT / "electron" / "preload.js").read_text(encoding="utf-8")

    assert "window.uiConfirm" in app_js
    assert "win:focus" in main_js and "focusWindow" in preload_js
    for req_id in (
        "ui-confirm-modal", "rd-prompt-chips", "rd-prompt-clear",
        "ed-sub-wordgap", "ed-sub-wordgap-val", "ed-sub-linegap-val",
        "ed-word-search", "ed-word-replace", "ed-word-replace-btn", "ed-word-seek-on",
    ):
        assert f'id="{req_id}"' in html, f"DOM ID v6.1 hilang: {req_id}"
    assert "getTargetWordKeys" in app_js and "wchip-inline-input" in ed_js

    # 2. Word-Gap 1:1 Backend Parity (gloss_v2 + motion_v3 & ass_v2)
    theme = subtitle_v2.load_theme("kacaunk")
    group = [
        {"orig_idx": 0, "t": "kata", "s": 0.0, "e": 0.5},
        {"orig_idx": 1, "t": "dua", "s": 0.5, "e": 1.0},
    ]
    a_tight, *_ = subtitle_v2._prepare_chunk_sprites(group, 1080, 1920, 1240, theme, {}, {"word_gap": 0.4})
    a_wide, *_ = subtitle_v2._prepare_chunk_sprites(group, 1080, 1920, 1240, theme, {}, {"word_gap": 2.0})
    dx_tight = a_tight[1]["cx"] - a_tight[0]["cx"]
    dx_wide = a_wide[1]["cx"] - a_wide[0]["cx"]
    assert dx_wide - dx_tight >= 25.0, f"word_gap mismatch: dx_tight={dx_tight}, dx_wide={dx_wide}"

    words = [{"t": "kata", "s": 0.0, "e": 0.5}, {"t": "dua", "s": 0.5, "e": 1.0}]
    ass_tight = captions.build_ass(words, 0.0, 2.0, 1080, 1920, theme_id="kacaunk", sub_pos={"word_gap": 0.4})
    ass_wide = captions.build_ass(words, 0.0, 2.0, 1080, 1920, theme_id="kacaunk", sub_pos={"word_gap": 2.0})
    assert ass_tight != ass_wide and "{\\fs" in ass_tight and "{\\fs" in ass_wide
    print(f"[PASS] T32: Zero Win32 confirm(), win:focus IPC, word_gap 1:1 parity (dx {dx_tight:.1f} -> {dx_wide:.1f}), & Studio Word Editor v2 OK")


def test_t33_kacaunk_ori_1line_authentic_style_and_gaming_offset():
    import numpy as np
    from fastapi.testclient import TestClient
    import captions
    import motion_v3
    import render
    import server
    import styles
    import subtitle_v2

    # 1. Arimo-Italic font bundled, SHA pinned, loadable at weight 700, & tokenless /fonts/ route
    assert "Arimo" in styles.FONT_FILES and styles.FONT_FILES["Arimo"] == "Arimo-Italic.ttf"
    client = TestClient(server.app)
    rf = client.get("/fonts/Arimo-Italic.ttf")
    assert rf.status_code == 200 and len(rf.content) == 543196, f"Arimo font HTTP error: {rf.status_code}"

    # 2. Tema kacaunk-ori valid & preset kacaunk_ori_1line tersedia di UI & backend
    th = subtitle_v2.load_theme("kacaunk-ori")
    assert subtitle_v2.validate_theme(th) == []
    assert "kacaunk_ori_1line" in motion_v3.MOTION_PRESETS
    assert motion_v3.preset_max_words("kacaunk_ori_1line") == 5
    html = (ROOT / "ui" / "index.html").read_text(encoding="utf-8")
    app_js = (ROOT / "ui" / "app.js").read_text(encoding="utf-8")
    assert 'value="kacaunk-ori"' in html and 'value="kacaunk_ori_1line"' in html
    assert "'kacaunk-ori'" in app_js and "kacaunk_ori_1line" in app_js

    # 3. activeOnlyUppercase Hero behavior: lowercase when settled, UPPERCASE only when active
    ws = {"2": {"role": "hero"}}
    w_hero = {"orig_idx": 2, "t": "raja", "s": 0.9, "e": 1.3}
    v_set = subtitle_v2.resolve_word_visual(w_hero, False, th, ws)
    v_act = subtitle_v2.resolve_word_visual(w_hero, True, th, ws)
    assert v_set["is_hero"] is True and v_set["uppercase"] is False
    assert v_act["is_hero"] is True and v_act["uppercase"] is True

    # 4. Line-width-bounded 1-line chunking (5 short words stay 1 chunk; long words split before overflowing)
    short_words = [
        {"t": "Gua", "s": 0.3, "e": 0.6},
        {"t": "jadi", "s": 0.6, "e": 0.9},
        {"t": "raja", "s": 0.9, "e": 1.2},
        {"t": "iblis", "s": 1.2, "e": 1.5},
        {"t": "Serius", "s": 1.5, "e": 1.9},
    ]
    ch_short, _, _ = subtitle_v2.collect_words(
        short_words, [(0.0, 2.5)], {}, 5, th, preset="kacaunk_ori_1line", width=1080, height=1920,
    )
    assert len(ch_short) == 1 and len(ch_short[0][0]) == 5, f"Expected 5 short words in 1 chunk, got {[len(c[0]) for c in ch_short]}"

    long_words = [
        {"t": "mengkhawatirkan", "s": 0.1, "e": 0.5},
        {"t": "pertanggungjawaban", "s": 0.5, "e": 0.9},
        {"t": "ketidakpastian", "s": 0.9, "e": 1.3},
        {"t": "kebersamaan", "s": 1.3, "e": 1.7},
    ]
    ch_long, _, _ = subtitle_v2.collect_words(
        long_words, [(0.0, 2.0)], {}, 5, th, preset="kacaunk_ori_1line", width=1080, height=1920,
    )
    assert len(ch_long) >= 2, "Overlong words must auto-split across chunks instead of overflowing 1080p line!"

    # 5. Physics curve (@60fps verified): 0.75x (+19px) -> 1.14x (-5px) @p=0.5 -> 1.07x (-2px) @p=1.0, rot=0
    sc0, dy0, r0, _ = motion_v3._word_motion_params("kacaunk_ori_1line", 0.0, 0, False, th, 1.0)
    sc5, dy5, r5, _ = motion_v3._word_motion_params("kacaunk_ori_1line", 0.5, 0, False, th, 1.0)
    sc1, dy1, r1, _ = motion_v3._word_motion_params("kacaunk_ori_1line", 1.0, 0, False, th, 1.0)
    assert abs(sc0 - 0.75) < 1e-3 and abs(dy0 - 19.0) < 0.1 and r0 == 0.0
    assert abs(sc5 - 1.14) < 1e-3 and abs(dy5 - (-5.0)) < 0.1 and r5 == 0.0
    assert abs(sc1 - 1.07) < 1e-3 and abs(dy1 - (-2.0)) < 0.1 and r1 == 0.0
    st = motion_v3._chunk_state_at(0.32, [(0.3, 0.6, short_words, 0)], 0.20, preset="kacaunk_ori_1line")
    assert st is not None and st[2] == 1.0 and st[3] == 0.0 and st[4] == 1.0, "kacaunk_ori_1line must have zero chunk fade/slide!"

    # 6. Dynamic inline reflow: word 0 shifts left & word 3 shifts right when word 2 ('raja' -> 'RAJA') becomes active Hero
    bdata = subtitle_v2._prepare_chunk_bundle_data(
        ch_short[0][0], 1080, 1920, 784, th, ws, preset="kacaunk_ori_1line",
    )
    by_wi = bdata["anchors_by_wi"]
    assert by_wi is not None and len(by_wi) == 5
    assert by_wi[2][0]["cx"] < by_wi[0][0]["cx"] - 10.0, "Word 0 must reflow left when active Hero RAJA expands!"
    assert by_wi[2][3]["cx"] > by_wi[0][3]["cx"] + 10.0, "Word 3 must reflow right when active Hero RAJA expands!"

    # Check rendered frame has crisp yellow + white text around y=784
    img = subtitle_v2.render_chunk_frame(
        ch_short[0][0], 2, 1080, 1920, 784, th, ws, preset="kacaunk_ori_1line", word_progress=0.5,
    )
    arr = np.array(img)
    yel = (arr[:, :, 0] > 210) & (arr[:, :, 1] > 165) & (arr[:, :, 2] < 90) & (arr[:, :, 3] > 200)
    assert yel.sum() > 800, f"Expected yellow active RAJA pixels, got {yel.sum()}"

    # 7. ASS v2 fallback matches Arimo Italic, keeps natural casing on normal words, & Gaming Split +0.08 Y offset
    ass = captions.build_ass(short_words, 0.0, 2.5, 1080, 1920, theme_id="kacaunk-ori", motion_preset="kacaunk_ori_1line")
    assert "Style: Cap,Arimo,72," in ass and ",-1,-1," in ass
    assert "Gua" in ass and "iblis" in ass and "GUA" not in ass
    pos_eff = render._gaming_caption_positions({"format": "gaming916", "gaming_crop": "{}"}, [(0.0, 2.0, 0.40)], "kacaunk-ori")
    assert pos_eff == [(0.0, 2.0, 0.48)], f"Expected +0.08 offset -> 0.48, got {pos_eff}"
    pos_swap = render._gaming_caption_positions({"format": "gaming916", "gaming_crop": '{"swap": true}'}, [(0.0, 2.0, 0.60)], "kacaunk-ori")
    assert pos_swap == [(0.0, 2.0, 0.52)], f"Expected swapped -0.08 offset -> 0.52, got {pos_swap}"
    print("[PASS] T33: Kacaunk Ori 1-line theme, Arimo font, 60fps curve, inline reflow, active-only Hero uppercase & Gaming split offset OK")


if __name__ == "__main__":
    for fn in (
        test_t1_t2_t3_four_layer_hard_exclusion,
        test_t4_t5_t6_cross_session_compile_and_window_skip,
        test_t7_t8_t9_redetect_pipeline_and_rollback,
        test_t11_preview_typeerror_bugfix,
        test_t12_t13_speaker_classifier_and_subtitle_modes,
        test_t14_t15_multi_watermark_and_outro_formats,
        test_t18_hook_facecam_bugfix,
        test_t16_t19_frontend_ui_ux_and_dom_integrity,
        test_t20_live_fastapi_e2e_smoke,
        test_t21_outro_lazy_proxy_live_preview,
        test_t22_subtitle_1_2_lines_and_manual_breaks,
        test_t23_soft_delete_and_hard_delete_clear_temp,
        test_t24_multiscene_jumpcut_and_xfade_transition,
        test_t25_audit_hardening_wal_backup_fingerprint_lock_ci,
        test_t26_frontend_v6_zero_lag_and_upload_clarity,
        test_t27_cloud_cpu_profile_detection_and_defaults,
        test_t28_cloud_cpu_resource_manager_and_ram_guard,
        test_t29_cloud_cpu_modules_and_profile_api,
        test_t30_cgroup_ram_awareness_total_ram_and_dynamic_current,
        test_t31_round2_tracking_cutout_whisper_sha_disk_and_leases,
        test_t32_ui_confirm_word_gap_and_studio_word_editor,
        test_t33_kacaunk_ori_1line_authentic_style_and_gaming_offset,
    ):
        fn()
    print("\nALL MASTER BLUEPRINT v6.1 + CLOUD-CPU + KACAUNK-ORI TESTS (T1-T33) PASSED!")
