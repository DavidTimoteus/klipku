"""End-to-End test nyata untuk Sistem Subtitle Terpadu v2, GPU NVENC, Loudnorm, dan Auto-Beep."""
import json
import sys
from pathlib import Path
from tempfile import TemporaryDirectory

sys.path.insert(0, str(Path(__file__).resolve().parent))

import db
import render
import styles
import subtitle_v2
from config import FFMPEG
from proc import Job, probe


def test_themes_and_validator():
    themes = subtitle_v2.list_themes()
    ids = {t["id"] for t in themes}
    assert {"kacaunk", "neon-biru", "merah-gta", "mono-putih"}.issubset(ids), f"missing themes: {ids}"
    for th in themes:
        warns = subtitle_v2.validate_theme(th)
        assert warns == [], f"theme {th['id']} warnings: {warns}"


def test_hero_by_position_and_censor():
    th = subtitle_v2.load_theme("kacaunk")
    words = [
        {"orig_idx": 0, "t": "Ini", "s": 0.1, "e": 0.4},
        {"orig_idx": 1, "t": "gila", "s": 0.4, "e": 0.9},
        {"orig_idx": 2, "t": "anjir", "s": 0.9, "e": 1.4},
        {"orig_idx": 3, "t": "anjay", "s": 1.4, "e": 1.9},
        {"orig_idx": 4, "t": "gila", "s": 1.9, "e": 2.4},
    ]
    cleaned, beeps = subtitle_v2.apply_editorial(words, th, censor_enabled=True)
    assert cleaned[2]["t"] == "*nj*r", f"expected *nj*r, got {cleaned[2]['t']}"
    assert cleaned[3]["t"] == "anjay", "anjay must stay uncensored"
    assert len(beeps) == 1 and beeps[0] == (0.9, 1.4), f"unexpected beeps: {beeps}"

    ws = {
        "1": {"role": "hero"},
        "4": {},
        "0": {"role": "custom", "color": "#45E0FF"},
    }
    v1 = subtitle_v2.resolve_word_visual(cleaned[1], False, th, ws)
    v4 = subtitle_v2.resolve_word_visual(cleaned[4], False, th, ws)
    v0 = subtitle_v2.resolve_word_visual(cleaned[0], False, th, ws)
    assert v1["is_hero"] is True and v1["uppercase"] is True
    assert v4["is_hero"] is False, "hero must be BY POSITION, not text!"
    assert v0["stops"][1] == "#45E0FF"


def test_e2e_gpu_gloss_v2_and_preview():
    db.init()
    styles.seed()
    gpu = render.detect_gpu_encoder()
    print("GPU_ENCODER_DETECTED=", gpu[1] if gpu else "CPU_LIBX264")

    with TemporaryDirectory(prefix="klipku-e2e-v2-") as td:
        work = Path(td)
        src = work / "src.mp4"
        out = work / "out_gloss_v2.mp4"
        job = Job()
        # Generate 3s 1080x1920 synthetic video + audio
        job.run([
            FFMPEG, "-hide_banner", "-loglevel", "error", "-y",
            "-f", "lavfi", "-i", "testsrc2=size=1080x1920:rate=30:duration=3",
            "-f", "lavfi", "-i", "sine=frequency=440:duration=3",
            "-c:v", "libx264", "-preset", "ultrafast", "-pix_fmt", "yuv420p",
            "-c:a", "aac", "-shortest", src,
        ])
        words = [
            {"t": "Ini", "s": 0.2, "e": 0.6},
            {"t": "gila", "s": 0.6, "e": 1.1},
            {"t": "anjir", "s": 1.1, "e": 1.7},
            {"t": "anjay", "s": 1.7, "e": 2.3},
        ]
        clip = {
            "id": "e2e01",
            "format": "face916",
            "resolution": "720p",
            "start_s": 0.0,
            "end_s": 3.0,
            "subtitle_on": 1,
            "subtitle_engine": "gloss_v2",
            "subtitle_theme": "kacaunk",
            "word_styles": json.dumps({
                "0": {"role": "custom", "color": "#45E0FF"},
                "1": {"role": "hero"},
                "2": {"role": "danger"},
            }),
            "caption_overrides": "{}",
            "title_overlay": 0,
            "gaming_crop": "{}",
            "format_options": "{}",
            "segments": "[]",
            "hook_clip_on": 0,
        }
        thumb = render.render_clip(src, 1080, 1920, clip, words, out, work, job, style=styles.get(None), source_dur=3.0)
        assert out.is_file() and out.stat().st_size > 10000
        assert thumb.is_file() and thumb.stat().st_size > 1000
        info = probe(out)
        assert info["width"] == 720 and info["height"] == 1280 and info["duration"] >= 2.5

        prev_bytes = render.render_preview(src, 1080, 1920, clip, words, 0.8, work, job, styles.get(None), None, None, 3.0)
        assert len(prev_bytes) > 5000, "preview JPEG too small"
        print("E2E_RENDER_OUT_BYTES=", out.stat().st_size, "PREVIEW_BYTES=", len(prev_bytes))


if __name__ == "__main__":
    test_themes_and_validator()
    print("PASS: test_themes_and_validator")
    test_hero_by_position_and_censor()
    print("PASS: test_hero_by_position_and_censor")
    test_e2e_gpu_gloss_v2_and_preview()
    print("PASS: test_e2e_gpu_gloss_v2_and_preview")
    print("ALL_SUBTITLE_V2_E2E_PASSED=True")
