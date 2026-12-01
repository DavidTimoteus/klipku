"""Menjalankan executable bundel (ffmpeg/ffprobe) tanpa shell, bisa dibatalkan (process-tree safe)."""
from fractions import Fraction
import json
import os
import re
import shutil
import signal
import subprocess
import threading
import time

import hardware_profile as hp
from config import FFPROBE, NO_WINDOW


def _maybe_nice_cmd(str_args: list[str]) -> list[str]:
    """Pada POSIX + cloud-cpu, jalankan ffmpeg dengan prioritas nice -n 10 agar UI responsif."""
    if os.name == "nt" or not str_args:
        return str_args
    nice_lvl = int(hp.defaults().get("ffmpeg_nice", 0))
    if nice_lvl <= 0:
        return str_args
    exe_name = os.path.basename(str_args[0]).lower()
    if exe_name == "ffmpeg" and shutil.which("nice"):
        return ["nice", "-n", str(nice_lvl), *str_args]
    return str_args


def kill_process_tree(proc: subprocess.Popen | None):
    """Hentikan proses beserta seluruh child process di Windows/POSIX (zero orphan)."""
    if proc is None or proc.poll() is not None:
        return
    if os.name == "nt":
        try:
            subprocess.run(
                ["taskkill", "/PID", str(proc.pid), "/T", "/F"],
                capture_output=True, timeout=8, creationflags=NO_WINDOW,
            )
            return
        except Exception:  # noqa: BLE001
            pass
    else:
        try:
            os.killpg(os.getpgid(proc.pid), signal.SIGKILL)
            return
        except Exception:  # noqa: BLE001
            pass
    try:
        proc.kill()
    except Exception:  # noqa: BLE001
        pass


class Cancelled(Exception):
    pass


class Job:
    """Penanda pembatalan per sesi + proses anak yang sedang jalan."""

    def __init__(self):
        self.cancelled = threading.Event()
        self._proc = None
        self._lock = threading.Lock()

    def check(self):
        if self.cancelled.is_set():
            raise Cancelled()

    def cancel(self):
        self.cancelled.set()
        with self._lock:
            if self._proc and self._proc.poll() is None:
                kill_process_tree(self._proc)

    def spawn(self, args, *, cwd=None, stderr=subprocess.STDOUT):
        with self._lock:
            self.check()
            extra = {"start_new_session": True} if os.name != "nt" else {}
            cmd = _maybe_nice_cmd([str(a) for a in args])
            self._proc = subprocess.Popen(
                cmd,
                stdout=subprocess.PIPE,
                stderr=stderr,
                stdin=subprocess.DEVNULL,
                cwd=cwd,
                creationflags=NO_WINDOW,
                **extra,
            )
            return self._proc

    def run(self, args, timeout=None, cwd=None, on_progress=None, total_s=None) -> str:
        """Jalankan dan baca progres FFmpeg dari out_time_us bila tersedia."""
        p = self.spawn(args, cwd=cwd)
        progress_mode = "-progress" in [str(a) for a in args]
        tail = []
        deadline = time.time() + timeout if timeout else None
        killer = None
        if deadline:
            killer = threading.Timer(timeout, lambda: kill_process_tree(p))
            killer.start()
        try:
            for raw in p.stdout:
                line = raw.decode("utf-8", errors="replace").rstrip()
                if progress_mode and on_progress and total_s and line.startswith(("out_time_us=", "out_time_ms=")):
                    try:
                        us = int(line.split("=", 1)[1])
                        on_progress(max(0.0, min(1.0, us / 1e6 / total_s)))
                    except ValueError:
                        pass
                    continue
                if progress_mode and re.match(r"^[a-z_0-9]+=", line):
                    continue  # baris -progress lain (frame=, speed=, progress=)
                tail.append(line)
                if len(tail) > 60:
                    del tail[:20]
            p.wait()
        finally:
            p.stdout.close()
            if killer:
                killer.cancel()
        if deadline and time.time() > deadline and p.returncode != 0:
            raise RuntimeError(f"timeout {timeout}s: {args[0]}")
        self.check()
        text = "\n".join(tail)
        if p.returncode != 0:
            raise RuntimeError(text.strip().splitlines()[-1] if text.strip() else f"exit {p.returncode}")
        return text


def display_size(stream):
    """Square-pixel raster after FFmpeg applies the stream display rotation."""
    width, height = int(stream["width"]), int(stream["height"])
    try:
        sar = Fraction(stream.get("sample_aspect_ratio", "1:1").replace(":", "/"))
    except (ValueError, ZeroDivisionError):
        sar = 1
    if sar <= 0:
        sar = 1
    width = max(2, 2 * round(width * sar / 2))
    height = max(2, 2 * round(height / 2))
    angle = next((item["rotation"] for item in stream.get("side_data_list", [])
                  if "rotation" in item), stream.get("tags", {}).get("rotate", 0))
    if abs(float(angle)) % 180 == 90:
        return height, width
    return width, height


def probe(path) -> dict:
    p = subprocess.run(
        [str(FFPROBE), "-v", "error", "-show_entries",
         "format=duration:stream=index,codec_type,width,height,sample_aspect_ratio,r_frame_rate,channels:"
         "stream_tags=language,rotate:stream_side_data=rotation",
         "-of", "json", str(path)],
        capture_output=True, creationflags=NO_WINDOW,
    )
    if p.returncode != 0:
        raise RuntimeError("ffprobe gagal membaca video: " + p.stderr.decode("utf-8", "replace")[-300:])
    info = json.loads(p.stdout)
    v = next((s for s in info["streams"] if s["codec_type"] == "video"), None)
    audios = [s for s in info["streams"] if s["codec_type"] == "audio"]
    if v is None:
        raise RuntimeError("File tidak punya stream video")
    if not audios:
        raise RuntimeError("File tidak punya audio, tidak bisa ditranskrip")
    num, den = (v.get("r_frame_rate") or "30/1").split("/")
    width, height = display_size(v)
    return {
        "duration": float(info["format"]["duration"]),
        "width": width,
        "height": height,
        "fps": float(num) / float(den or 1),
        "audio_indexes": [a["index"] for a in audios],
    }
