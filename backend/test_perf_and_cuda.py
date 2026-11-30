"""Live benchmark & unit test: Whisper CUDA RTX 3050 + BatchedInference, YouTube VTT <c>, dan Cache."""
import subprocess
import sys
import time
from pathlib import Path
from tempfile import TemporaryDirectory

sys.path.insert(0, str(Path(__file__).resolve().parent))

import db
import transcribe_fast
import whisper_local
from proc import Job


def test_vtt_parser_and_cache():
    sample_vtt = """WEBVTT
Kind: captions
Language: id

00:00:00.500 --> 00:00:02.400
Halo<00:00:00.900><c> semuanya</c><00:00:01.400><c> hari</c><00:00:01.800><c> ini</c>

00:00:02.400 --> 00:00:04.500
Halo semuanya hari ini
kita<00:00:02.900><c> coba</c><00:00:03.500><c> sistem</c><00:00:04.000><c> cepat</c>
"""
    words, segs = transcribe_fast.parse_vtt(sample_vtt)
    texts = [w["t"] for w in words]
    assert texts == ["Halo", "semuanya", "hari", "ini", "kita", "coba", "sistem", "cepat"], f"got {texts}"
    assert len(segs) == 2

    ck = "selftest_cache_key_001"
    try:
        transcribe_fast.save_cache(ck, {"engine": "youtube:vtt", "words": words, "segments": segs, "language": "id"})
        loaded = transcribe_fast.load_cache(ck)
        assert loaded and len(loaded["words"]) == 8
    finally:
        (transcribe_fast.CACHE_DIR / f"{ck}.json").unlink(missing_ok=True)
    print("PASS: test_vtt_parser_and_cache")


def test_whisper_cuda_benchmark():
    db.init()
    cuda_ok = whisper_local.cuda_available()
    print("WHISPER_CUDA_AVAILABLE=", cuda_ok)
    assert cuda_ok is True, "CUDA must be available on RTX 3050!"

    with TemporaryDirectory(prefix="klipku-cuda-bench-") as td:
        wav = Path(td) / "speech.wav"
        # Generate real ~15s spoken audio using Windows SAPI so Whisper genuinely decodes speech on GPU!
        ps = (
            "Add-Type -AssemblyName System.Speech; "
            "$s = New-Object System.Speech.Synthesis.SpeechSynthesizer; "
            f"$s.SetOutputToWaveFile('{wav}'); "
            "$s.Speak('Welcome to Klipku Pro. Today we are testing high speed GPU transcription on NVIDIA RTX 3050 with batched inference and subtitle version two.'); "
            "$s.Dispose()"
        )
        subprocess.run(["powershell", "-NoProfile", "-Command", ps], check=True, capture_output=True)
        assert wav.is_file() and wav.stat().st_size > 10000

        logs = []
        t0 = time.time()
        tr = whisper_local.transcribe_offline(
            wav, 12.0, "turbo", "en", Job(),
            lambda k, **kw: logs.append(kw.get("text") or kw.get("detail") or ""),
            prefer_gpu=True,
        )
        elapsed = time.time() - t0
        print(f"CUDA_WHISPER_ENGINE={tr['engine']} WORDS={len(tr['words'])} ELAPSED_S={elapsed:.2f}")
        print("CUDA_SAMPLE_TEXT=", " ".join(w["t"] for w in tr["words"][:15]))
        assert ":cuda" in tr["engine"], f"expected cuda engine, got {tr['engine']}"
        assert len(tr["words"]) >= 10, f"too few words: {tr['words']}"
    print("PASS: test_whisper_cuda_benchmark")


if __name__ == "__main__":
    test_vtt_parser_and_cache()
    test_whisper_cuda_benchmark()
    print("ALL_PERF_AND_CUDA_PASSED=True")
