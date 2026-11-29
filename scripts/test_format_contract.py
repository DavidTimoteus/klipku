"""Run with PYTHONPATH=backend python -m unittest discover -s scripts -p test_format_contract.py."""
import shutil
import subprocess
import unittest
from unittest.mock import patch

import numpy as np
from fastapi.testclient import TestClient

import config
import server
from render import format_layout, video_graph


class FormatContractTest(unittest.TestCase):
    def test_foreground_extents(self):
        ffmpeg = config.FFMPEG if config.FFMPEG.exists() else shutil.which("ffmpeg")
        self.assertTrue(ffmpeg)
        for sw, sh in [(360, 800), (360, 640), (640, 360)]:
            with self.subTest(width=sw, height=sh):
                frame = np.zeros((sh, sw, 3), dtype=np.uint8)
                for y in [0, sh - 36]:
                    for x in [0, sw - 36]:
                        frame[y:y + 36, x:x + 36] = (255, 255, 255)
                graph, _ = video_graph("blurbg916", sw, sh, 360, 640)
                result = subprocess.run([ffmpeg, "-loglevel", "error", "-f", "rawvideo",
                                         "-pix_fmt", "rgb24", "-s", f"{sw}x{sh}", "-i", "-",
                                         "-filter_complex", graph, "-map", "[base]", "-frames:v", "1",
                                         "-f", "rawvideo", "-pix_fmt", "rgb24", "-"],
                                        input=frame.tobytes(), capture_output=True, check=True)
                image = np.frombuffer(result.stdout, np.uint8).reshape(640, 360, 3)
                scale = min(360/sw, 640/sh)
                dx, dy = (360 - sw*scale)/2, (640 - sh*scale)/2
                for x in [12, sw - 12]:
                    for y in [12, sh - 12]:
                        self.assertGreater(image[int(dy + y*scale), int(dx + x*scale)].min(), 240)

    def test_gaming_preserves_gameplay_and_handles_missing_facecam_per_segment(self):
        analysis = {"facecams": [
            {"s": 0, "e": 1, "facecam": None},
            {"s": 1, "e": 2, "facecam": {"cx": 0.15, "cy": 0.2, "w": 0.1, "h": 0.1}},
        ]}
        options = {"gameplay_fit": True, "swap": True, "no_facecam": "fit"}
        shots = format_layout("gaming916", 640, 360, 720, 1280, analysis=analysis, gaming_crop=options)
        self.assertEqual(shots[0]["kind"], "fit-gameplay")
        self.assertIsNone(shots[1]["boxes"][0])
        graph, positions = video_graph("gaming916", 640, 360, 720, 1280, analysis=analysis, gaming_crop=options)
        self.assertEqual(positions, [(0, 1, None), (1, 2, 0.6)])
        ffmpeg = config.FFMPEG if config.FFMPEG.exists() else shutil.which("ffmpeg")
        subprocess.run([ffmpeg, "-v", "error", "-f", "lavfi", "-i", "testsrc2=size=640x360:rate=5:duration=2",
                        "-filter_complex", graph, "-map", "[base]", "-f", "null", "-"], check=True)

    def test_face_override_applies_to_only_the_matching_shot(self):
        face = {"cx": 0.2, "cy": 0.3, "w": 0.1, "h": 0.2}
        analysis = {"shots": [{"s": 0, "e": 1, "tracks": [face]},
                              {"s": 1, "e": 2, "tracks": [{**face, "cx": 0.8}]}]}
        before = format_layout("face916", 640, 360, 720, 1280, analysis=analysis)
        opts = {"shots": [{"s": 0, "e": 1, "x": 0.5, "y": 0.5, "zoom": 2}]}
        after = format_layout("face916", 640, 360, 720, 1280, analysis=analysis, framing=opts)
        self.assertNotEqual(before[0]["boxes"], after[0]["boxes"])
        self.assertEqual(before[1], after[1])

    def test_api_rejects_invalid_geometry_before_writing(self):
        client = TestClient(server.app)
        for path, method in [("/sessions", "post"), ("/clips/test", "patch"),
                             ("/sessions/test/gaming-crop", "put")]:
            for split in [0, 0.249, 0.601, 1]:
                with self.subTest(path=path, split=split):
                    r = getattr(client, method)(path, json={"gaming_split": split, "gaming_crop": {}},
                                                headers={"X-Klipku-Token": config.TOKEN})
                    self.assertEqual(r.status_code, 422)
        for path, method in [("/sessions", "post"), ("/clips/test", "patch"), ("/settings", "put")]:
            with self.subTest(path=path):
                r = getattr(client, method)(path, json={"resolution": "8k"},
                                            headers={"X-Klipku-Token": config.TOKEN})
                self.assertEqual(r.status_code, 422)

    def test_preview_uses_current_timeline(self):
        row = dict(width=640, height=360, resolution="720p", duration_s=50, start_s=5, end_s=15,
                   segments="[]", analysis='{"shots":[{"s":0,"e":10,"tracks":[]}]}')
        body = server.LayoutIn(format="face916", face_tracking=True, start_s=5, end_s=15)
        with patch("server.db.one", return_value=row):
            self.assertFalse(server.clip_layout("clip", body)["provisional"])
            body.start_s += 1
            self.assertTrue(server.clip_layout("clip", body)["provisional"])


if __name__ == "__main__":
    unittest.main()
