"""Path dan konstanta bersama. Semua nilai datang dari env yang di-set Electron."""
import json
import os
from pathlib import Path

EXE = ".exe" if os.name == "nt" else ""
ENGINE = Path(os.environ.get("KLIPKU_ENGINE", Path(__file__).resolve().parent.parent))
DATA = Path(os.environ.get("KLIPKU_DATA", Path.home() / ".klipku"))
DEFAULT_OUTPUT = Path(os.environ.get("KLIPKU_OUTPUT", Path.home() / "Videos" / "Klipku"))
TOKEN = os.environ.get("KLIPKU_TOKEN", "")
WEB = os.environ.get("KLIPKU_WEB") == "1"


def _load_version_meta() -> dict:
    fallback = {
        "version": "5.0.0-preview.1",
        "channel": "engineering-preview",
        "upstream_repo": "creative273/klipku",
        "fork_repo": "DavidTimoteus/klipku",
        "license_status": "upstream-unlicensed-personal-preview",
    }
    for cand in (
        Path(__file__).resolve().parent.parent / "version.json",
        ENGINE / "version.json",
        ENGINE.parent / "version.json",
    ):
        if cand.is_file():
            try:
                data = json.loads(cand.read_text(encoding="utf-8"))
                if isinstance(data, dict) and data.get("version"):
                    return {**fallback, **data}
            except Exception:  # noqa: BLE001
                pass
    return fallback


VERSION_META = _load_version_meta()
APP_VERSION = str(VERSION_META["version"])
UPSTREAM_REPO = str(VERSION_META["upstream_repo"])
FORK_REPO = str(VERSION_META["fork_repo"])
LICENSE_STATUS = str(VERSION_META["license_status"])
MODELS_DIR = Path(os.environ.get("KLIPKU_MODELS_DIR", DATA / "models"))
LEGACY_MODELS_DIR = Path(os.environ.get("KLIPKU_OFFLINE_MODELS", "X:/KlipkuModels"))

BIN = ENGINE / "bin"
FFMPEG = BIN / f"ffmpeg{EXE}"
FFPROBE = BIN / f"ffprobe{EXE}"
DENO = BIN / f"deno{EXE}"
YUNET = ENGINE / "models" / "face_detection_yunet_2023mar.onnx"
FONTS = ENGINE / "fonts"
THEMES = ENGINE / "themes"
DB_PATH = DATA / "klipku.db"
COOKIES_FILE = DATA / "cookies.txt"
SCHEMA = Path(__file__).resolve().parent / "schema.sql"

NO_WINDOW = 0x08000000 if os.name == "nt" else 0  # CREATE_NO_WINDOW

# yt-dlp mencari deno & ffmpeg di PATH: taruh folder bin app paling depan.
os.environ["PATH"] = str(BIN) + os.pathsep + os.environ.get("PATH", "")

# Provider AI: semuanya punya endpoint kompatibel OpenAI (chat completions).
# Mendukung multi-key pool, gateway lokal (9Router, OpenCode, OpenRouter Unlimited), dan custom endpoint.
PROVIDERS = {
    "gemini": {
        "label": "Gemini",
        "base": "https://generativelanguage.googleapis.com/v1beta/openai",
        "models": ["gemini-3.1-flash-lite", "gemini-flash-lite-latest", "gemini-3-flash-preview", "gemini-3.1-flash-lite-preview"],
        "key_url": "https://aistudio.google.com/apikey",
        "key_optional": False,
        "multi_key": True,
        "window_words": 18000,
        "tiers": {
            "fast": "gemini-3.1-flash-lite",
            "balanced": "gemini-3.1-flash-lite",
            "long": "gemini-flash-lite-latest",
            "reasoning": "gemini-3-flash-preview",
        },
    },
    "offline_ai": {
        "label": "Offline AI (Qwen3-4B GPU)",
        "base": "http://127.0.0.1:20268/v1",
        "models": ["qwen3-4b-local"],
        "key_url": "",
        "key_optional": True,
        "multi_key": False,
        "window_words": 3200,
        "tiers": {
            "fast": "qwen3-4b-local",
            "balanced": "qwen3-4b-local",
            "long": "qwen3-4b-local",
            "reasoning": "qwen3-4b-local",
        },
    },
    "9router": {
        "label": "9Router (Lokal)",
        "base": "http://127.0.0.1:20128/v1",
        "models": ["auto", "gemini-2.5-flash", "big-pickle", "gpt-4o-mini"],
        "key_url": "http://127.0.0.1:20128",
        "key_optional": True,
        "multi_key": True,
        "window_words": 6000,
        "tiers": {
            "fast": "big-pickle",
            "balanced": "auto",
            "long": "gemini-2.5-flash",
            "reasoning": "auto",
        },
    },
    "opencode": {
        "label": "OpenCode Unlimited",
        "base": "http://127.0.0.1:20261/v1",
        "models": ["big-pickle", "gpt-5-nano", "minimax-m2.5-free"],
        "key_url": "http://127.0.0.1:20261",
        "key_optional": True,
        "multi_key": True,
        "window_words": 6000,
        "tiers": {
            "fast": "big-pickle",
            "balanced": "big-pickle",
            "long": "big-pickle",
            "reasoning": "big-pickle",
        },
    },
    "openrouter_local": {
        "label": "OpenRouter Unlimited (Lokal)",
        "base": "http://127.0.0.1:20263/v1",
        "models": ["openrouter/free"],
        "key_url": "http://127.0.0.1:20263",
        "key_optional": True,
        "multi_key": True,
        "window_words": 4000,
        "tiers": {
            "fast": "openrouter/free",
            "balanced": "openrouter/free",
            "long": "openrouter/free",
            "reasoning": "openrouter/free",
        },
    },
    "openrouter": {
        "label": "OpenRouter",
        "base": "https://openrouter.ai/api/v1",
        "models": ["openrouter/free", "google/gemini-2.5-flash:free", "meta-llama/llama-3.3-70b-instruct:free"],
        "key_url": "https://openrouter.ai/keys",
        "key_optional": False,
        "multi_key": True,
        "window_words": 3200,
        "tiers": {
            "fast": "openrouter/free",
            "balanced": "openrouter/free",
            "long": "google/gemini-2.5-flash:free",
            "reasoning": "openrouter/free",
        },
    },
    "groq": {
        "label": "Groq",
        "base": "https://api.groq.com/openai/v1",
        "models": ["openai/gpt-oss-120b", "llama-3.3-70b-versatile", "openai/gpt-oss-20b"],
        "key_url": "https://console.groq.com/keys",
        "key_optional": False,
        "multi_key": True,
        "window_words": 1800,
        "tiers": {
            "fast": "llama-3.3-70b-versatile",
            "balanced": "openai/gpt-oss-120b",
            "long": "llama-3.3-70b-versatile",
            "reasoning": "openai/gpt-oss-120b",
        },
    },
    "custom": {
        "label": "Custom OpenAI-Compatible",
        "base": "http://127.0.0.1:11434/v1",
        "models": ["default"],
        "key_url": "",
        "key_optional": True,
        "multi_key": True,
        "window_words": 4000,
        "tiers": {
            "fast": "default",
            "balanced": "default",
            "long": "default",
            "reasoning": "default",
        },
    },
}

DEFAULT_FALLBACK_ORDER = [
    "gemini",
    "openrouter",
    "offline_ai",
    "9router",
    "opencode",
    "openrouter_local",
    "groq",
    "custom",
]


def effective_fallback_order() -> list[str]:
    """Urutan fallback provider sesuai profil hardware aktif (kecualikan offline_ai di cloud-cpu)."""
    import hardware_profile as hp
    if hp.is_cloud_cpu():
        return [p for p in DEFAULT_FALLBACK_ORDER if p != "offline_ai"]
    return list(DEFAULT_FALLBACK_ORDER)

GROQ_STT_MODEL = "whisper-large-v3-turbo"
GITHUB_REPO = FORK_REPO
SHELL_VERSION = os.environ.get("KLIPKU_SHELL_VERSION", APP_VERSION).strip()
