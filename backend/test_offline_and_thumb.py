"""Live end-to-end test untuk Offline GPU LLM (Qwen3-4B CUDA) & Auto-Thumbnail Studio Pro."""
import io
import json
import sys
from pathlib import Path
from tempfile import TemporaryDirectory

from PIL import Image

sys.path.insert(0, str(Path(__file__).resolve().parent))

import ai_router
import db
import detect
import offline_llm
import thumbnail
from config import FFMPEG
from proc import Job


def test_thumbnail_studio():
    with TemporaryDirectory(prefix="klipku-thumb-test-") as td:
        work = Path(td)
        src = work / "src.mp4"
        Job().run([
            FFMPEG, "-hide_banner", "-loglevel", "error", "-y",
            "-f", "lavfi", "-i", "testsrc2=size=1280x720:rate=24:duration=3",
            "-c:v", "libx264", "-preset", "ultrafast", "-pix_fmt", "yuv420p", src,
        ])
        clip = {"id": "th1", "start_s": 0.0, "end_s": 3.0, "peak_s": 1.2, "hook_title": "RAHASIA *CUAN* 2026"}
        out_916 = work / "thumb_916.png"
        b916 = thumbnail.generate_thumbnail(
            src, clip, out_916, template="viral_bold", ratio="916",
            theme_id="kacaunk", badge="VIRAL", highlight_color="#FFE100", auto_frame=True,
        )
        im916 = Image.open(io.BytesIO(b916))
        assert im916.size == (1080, 1920), f"expected 1080x1920, got {im916.size}"
        assert out_916.stat().st_size > 20000

        out_169 = work / "thumb_169.png"
        b169 = thumbnail.generate_thumbnail(
            src, clip, out_169, template="cinematic_blur", ratio="169",
            theme_id="neon-biru", title="CARA *CEPAT* BIKIN KLIP", badge="NEW", highlight_color="#45E0FF",
        )
        im169 = Image.open(io.BytesIO(b169))
        assert im169.size == (1280, 720), f"expected 1280x720, got {im169.size}"
        assert out_169.stat().st_size > 20000
        print(f"THUMB_OK 9:16={out_916.stat().st_size}B 16:9={out_169.stat().st_size}B")


def test_offline_gpu_llm():
    db.init()
    st = offline_llm.status()
    print("OFFLINE_STATUS_PRE=", st)
    assert st["installed"] is True, f"offline AI not installed: {st}"
    try:
        raw = ai_router.chat_routed(
            "offline_ai", "qwen3-4b-local", None,
            'Reply ONLY valid JSON: {"ok": true, "msg": "halo"}',
            "Test koneksi offline GPU.", Job(), task_type="title", json_mode=True,
        )
        data = detect.parse_json(raw)
        assert data.get("ok") is True, f"unexpected json: {data}"
        print("OFFLINE_GPU_LLM_LIVE_OK=", data)
    finally:
        offline_llm.stop()
    assert offline_llm.is_healthy() is False, "llama-server should be stopped!"


if __name__ == "__main__":
    test_thumbnail_studio()
    print("PASS: test_thumbnail_studio")
    test_offline_gpu_llm()
    print("PASS: test_offline_gpu_llm")
    print("ALL_OFFLINE_AND_THUMB_PASSED=True")
