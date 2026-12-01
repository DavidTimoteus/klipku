"""AI Router cerdas untuk Klipku:
1. Multi-key pool & rotasi instan (mis. banyak API key Gemini untuk fallback otomatis).
2. Cross-provider fallback berjenjang (Gemini -> 9Router -> OpenCode -> OpenRouter -> Groq -> Custom).
3. Pemilihan model otomatis berdasarkan kebutuhan sistem & jenis tugas (deteksi panjang, kompilasi, terjemahan, judul).
4. Health-probe cepat untuk gateway lokal agar failover tanpa hang.
"""
import hashlib
import threading
import time
from urllib.parse import urlparse

import httpx

import db
import keys
from config import DEFAULT_FALLBACK_ORDER, PROVIDERS

_state_lock = threading.Lock()
_key_cooldowns: dict[tuple[str, str], float] = {}
_provider_down: dict[str, float] = {}
_live_models: dict[str, tuple[float, list[str]]] = {}
_last_route: dict = {}

_LOCAL_HOSTS = {"127.0.0.1", "localhost", "::1"}
_SKIP_MODEL_SUBSTRS = (
    "embedding", "embed", "imagen", "veo", "aqa", "tts", "whisper", "audio",
    "lyria", "robotics", "computer-use", "live", "tuning", "image-generation",
    "deep-research", "playai-tts", "orpheus", "prompt-guard", "llama-guard", "safeguard",
)
_TIER_KEYWORDS = {
    "fast": ("big-pickle", "flash-lite", "flash", "mini", "nano", "haiku", "fast"),
    "long": ("gemini-2.5-flash", "gemini-2.5-pro", "gemini", "claude", "big-pickle", "gpt-4o"),
    "reasoning": ("gemini-2.5-pro", "gemini-2.5-flash", "claude", "gpt-5", "gpt-4o", "o3", "deepseek", "big-pickle"),
    "balanced": ("gemini-2.5-flash", "big-pickle", "gpt-4o", "claude"),
}
_JSON_MODE_ERRORS = ("json_validate_failed", "response_format", "failed_generation", "json_object")


def _key_fp(key: str) -> str:
    return hashlib.sha256((key or "").encode("utf-8")).hexdigest()[:12]


def is_local_url(url: str) -> bool:
    try:
        return (urlparse(url).hostname or "").lower() in _LOCAL_HOSTS
    except Exception:  # noqa: BLE001
        return False


def get_base_url(provider: str, settings: dict | None = None) -> str:
    st = settings if settings is not None else db.get_settings()
    raw = ((st.get("provider_bases") or {}).get(provider) or "").strip()
    return raw.rstrip("/") if raw else PROVIDERS[provider]["base"].rstrip("/")


def get_proxy_url(settings: dict | None = None) -> str | None:
    st = settings if settings is not None else db.get_settings()
    p = (st.get("proxy_url") or "").strip()
    return p or None


def _http_client(base: str, timeout: httpx.Timeout, settings: dict | None = None) -> httpx.Client:
    proxy = None if is_local_url(base) else get_proxy_url(settings)
    return httpx.Client(timeout=timeout, proxy=proxy)


def effective_providers(settings: dict | None = None) -> dict:
    """Salinan PROVIDERS dengan base URL efektif (termasuk custom override)."""
    st = settings if settings is not None else db.get_settings()
    return {pid: {**meta, "base": get_base_url(pid, st)} for pid, meta in PROVIDERS.items()}


def window_words_for(provider: str) -> int:
    return int((PROVIDERS.get(provider) or {}).get("window_words") or 1800)


def _mark_key_cooldown(provider: str, key: str, seconds: float):
    with _state_lock:
        _key_cooldowns[(provider, _key_fp(key))] = time.time() + seconds


def _key_cooldown_left(provider: str, key: str) -> float:
    with _state_lock:
        exp = _key_cooldowns.get((provider, _key_fp(key)), 0.0)
    return max(0.0, exp - time.time())


def _mark_provider_down(provider: str, seconds: float = 20.0):
    with _state_lock:
        _provider_down[provider] = time.time() + seconds


def _provider_is_down(provider: str) -> bool:
    with _state_lock:
        exp = _provider_down.get(provider, 0.0)
    return time.time() < exp


def reset_health():
    """Reset cache cooldown & status provider."""
    with _state_lock:
        _key_cooldowns.clear()
        _provider_down.clear()
        _live_models.clear()


def _filter_chat_models(ids: list[str]) -> list[str]:
    out, seen = [], set()
    for mid in ids:
        m = (mid or "").strip()
        if not m or m in seen or any(s in m.lower() for s in _SKIP_MODEL_SUBSTRS):
            continue
        seen.add(m)
        out.append(m)
    return out


def _extract_model_ids(provider: str, payload) -> list[str]:
    items = payload.get("data") if isinstance(payload, dict) else (payload if isinstance(payload, list) else [])
    raw_ids = []
    for it in items or []:
        mid = str(it.get("id") or "").strip() if isinstance(it, dict) else (it.strip() if isinstance(it, str) else "")
        if provider == "gemini" and mid.startswith("models/"):
            mid = mid[7:]
        if mid:
            raw_ids.append(mid)
    return _filter_chat_models(raw_ids)


def fetch_live_models(provider: str, key: str | None = None, settings: dict | None = None, force: bool = False) -> list[str]:
    """Ambil daftar model live dari endpoint /models dengan cache 120 detik."""
    now_ = time.time()
    if not force:
        with _state_lock:
            cached = _live_models.get(provider)
            if cached and now_ - cached[0] < 120.0:
                return list(cached[1])
    base = get_base_url(provider, settings)
    headers = {"Authorization": f"Bearer {key}"} if (key and key != "__local_no_key__") else {}
    timeout = httpx.Timeout(8.0, connect=2.5) if is_local_url(base) else httpx.Timeout(15.0, connect=8.0)
    try:
        r = httpx.get(base + "/models", headers=headers, timeout=timeout)
        if r.status_code != 200:
            return []
        models = _extract_model_ids(provider, r.json())
        with _state_lock:
            _live_models[provider] = (now_, models)
        return list(models)
    except Exception:  # noqa: BLE001
        return []


def determine_tier(task_type: str, word_count: int = 0) -> str:
    """Tentukan tier model otomatis berdasarkan jenis tugas & ukuran beban."""
    if task_type in ("translate", "title"):
        return "fast"
    if task_type == "compile":
        return "reasoning" if word_count < 6000 else "long"
    return "long" if word_count >= 4000 else "balanced"


def _pick_from_live(live: list[str], preferred: str, defaults: list[str], tier: str) -> str:
    if preferred in live:
        return preferred
    for kw in _TIER_KEYWORDS.get(tier, ()):
        match = next((m for m in live if kw in m.lower()), None)
        if match:
            return match
    return next((d for d in defaults if d in live), live[0])


def select_model(
    provider: str,
    requested_model: str | None,
    task_type: str = "detect",
    word_count: int = 0,
    auto_model: bool = True,
    is_fallback: bool = False,
    key: str | None = None,
    settings: dict | None = None,
) -> str:
    """Pilih model terbaik untuk provider & kebutuhan sistem saat ini."""
    meta = PROVIDERS[provider]
    defaults = list(meta.get("models") or ["default"])
    if not auto_model and not is_fallback and requested_model:
        return requested_model
    tier = determine_tier(task_type, word_count)
    preferred = (meta.get("tiers") or {}).get(tier) or defaults[0]
    if is_local_url(get_base_url(provider, settings)):
        live = fetch_live_models(provider, key=key, settings=settings)
        if live:
            return _pick_from_live(live, preferred, defaults, tier)
    return preferred


def get_fallback_chain(primary: str, settings: dict | None = None) -> list[str]:
    """Bangun urutan provider [primary, fallback1, ...] dengan penghormatan mode local_only."""
    st = settings if settings is not None else db.get_settings()
    local_only = bool(st.get("local_only", False))
    import hardware_profile as hp
    cloud = hp.is_cloud_cpu()
    default_order = [p for p in DEFAULT_FALLBACK_ORDER if not (cloud and p == "offline_ai")]
    chain = [primary] if (primary in PROVIDERS and not (cloud and primary == "offline_ai")) else []
    if st.get("fallback_enabled", True):
        order = list(st.get("fallback_order") or default_order) + default_order
        for p in order:
            if p in PROVIDERS and p not in chain and not (cloud and p == "offline_ai"):
                chain.append(p)
    if local_only:
        chain = [p for p in chain if is_local_url(get_base_url(p, st))]
    return chain


def last_route() -> dict:
    with _state_lock:
        return dict(_last_route)


def _record_route(prov: str, model: str, local: bool, fallback_used: bool):
    with _state_lock:
        _last_route.clear()
        _last_route.update({
            "provider": prov,
            "label": PROVIDERS[prov]["label"],
            "model": model,
            "local": local,
            "fallback_used": fallback_used,
            "at": round(time.time(), 2),
        })


def provider_keys(provider: str, explicit_key: str | None = None) -> list[str]:
    """Kembalikan daftar key kandidat untuk provider (atau token dummy jika key_optional)."""
    pool = keys.get_all(provider)
    if explicit_key:
        pool = list(dict.fromkeys(keys.parse_keys(explicit_key) + pool))
    if pool:
        return pool
    return ["__local_no_key__"] if PROVIDERS.get(provider, {}).get("key_optional") else []


def has_any_route(primary: str, explicit_key: str | None = None, settings: dict | None = None) -> bool:
    """Cek apakah ada minimal satu provider yang bisa dipakai (punya key atau key_optional)."""
    return any(provider_keys(p, explicit_key if p == primary else None) for p in get_fallback_chain(primary, settings))


def _err_message(r: httpx.Response) -> str:
    try:
        err = (r.json() or {}).get("error")
        if isinstance(err, dict) and err.get("message"):
            return str(err["message"])[:220]
        if isinstance(err, str):
            return err[:220]
    except Exception:  # noqa: BLE001
        pass
    return (r.text or "")[:220]


def _single_completion(base: str, provider: str, model: str, key: str, system: str, user: str,
                       json_mode: bool, timeout: httpx.Timeout) -> httpx.Response:
    body = {
        "model": model,
        "messages": [{"role": "system", "content": system}, {"role": "user", "content": user}],
        "temperature": 0.4,
    }
    if json_mode:
        body["response_format"] = {"type": "json_object"}
    if provider == "groq" and model.startswith("openai/gpt-oss"):
        body["reasoning_effort"] = "low"
    headers = {"Content-Type": "application/json"}
    if key and key != "__local_no_key__":
        headers["Authorization"] = f"Bearer {key}"
    if provider in ("openrouter", "openrouter_local"):
        headers["X-Title"] = "Klipku"
    proxy = None if is_local_url(base) else get_proxy_url()
    if proxy:
        with httpx.Client(timeout=timeout, proxy=proxy) as cl:
            return cl.post(base + "/chat/completions", json=body, headers=headers)
    return httpx.post(base + "/chat/completions", json=body, headers=headers, timeout=timeout)


def _classify_http_error(prov: str, key: str, key_tag: str, model: str, r: httpx.Response) -> tuple[str, bool]:
    """Klasifikasi ketat HTTP error (401 key invalid, 403 geo/policy, 404 model, 429 rate-limit)."""
    label = PROVIDERS[prov]["label"]
    msg = _err_message(r)
    low = msg.lower()
    if r.status_code == 429:
        try:
            wait = float(r.headers.get("retry-after", "60") or 60)
        except ValueError:
            wait = 60.0
        _mark_key_cooldown(prov, key, min(max(wait, 15.0), 180.0))
        return f"{label} ({key_tag}) kena limit HTTP 429 (cooldown {int(min(max(wait, 15.0), 180.0))}s)", True
    if r.status_code == 401:
        _mark_key_cooldown(prov, key, 3600.0)
        return f"{label} ({key_tag}) ditolak HTTP 401 (key tidak valid/kedaluwarsa)", True
    if r.status_code == 403:
        if any(tok in low for tok in ("region", "country", "location", "unsupported", "policy", "forbidden")):
            _mark_provider_down(prov, 300.0)
            return f"{label} diblokir wilayah/kebijakan HTTP 403: {msg}", False
        _mark_key_cooldown(prov, key, 600.0)
        return f"{label} ({key_tag}) ditolak HTTP 403: {msg}", True
    if r.status_code == 404:
        return f"{label} ({model}) HTTP 404 (model tidak ditemukan, key tetap aktif): {msg}", False
    return f"{label} ({model}) HTTP {r.status_code}: {msg}", False


def _try_key(base: str, local: bool, prov: str, model: str, key: str, key_tag: str,
             system: str, user: str, json_mode: bool, timeout: httpx.Timeout, job) -> tuple[str | None, str | None, bool]:
    """Coba 1 key dengan klasifikasi error ketat. Return (content, error_msg, rotated_hint)."""
    label = PROVIDERS[prov]["label"]
    use_json = json_mode
    for attempt in range(2):
        job.check()
        try:
            r = _single_completion(base, prov, model, key, system, user, use_json, timeout)
        except httpx.ConnectError:
            if local:
                _mark_provider_down(prov, 20.0)
            return None, f"{label}: tidak terhubung ({base})", False
        except httpx.HTTPError as e:
            return None, f"{label} ({key_tag}): {e.__class__.__name__}", False

        if r.status_code == 400 and use_json and any(t in r.text for t in _JSON_MODE_ERRORS):
            use_json = False
            continue
        if r.status_code == 404 and attempt == 0 and PROVIDERS[prov]["models"][0] != model:
            model = PROVIDERS[prov]["models"][0]
            continue
        if r.status_code >= 500 and attempt == 0:
            time.sleep(2.0)
            continue
        if r.status_code >= 400:
            err, rotate = _classify_http_error(prov, key, key_tag, model, r)
            return None, err, rotate
        try:
            content = (r.json()["choices"][0]["message"].get("content") or "").strip()
        except Exception as e:  # noqa: BLE001
            return None, f"{label}: respons tidak valid ({e})", False
        if content:
            return content, None, False
    return None, f"{label} ({model}): respons kosong", False


def _emit_log(emit, msg: str):
    if emit:
        try:
            emit("log", text=msg)
        except Exception:  # noqa: BLE001
            pass


def _prepare_provider(prov: str, local: bool) -> bool:
    if prov == "offline_ai":
        import offline_llm
        return offline_llm.ensure_running()
    return not (local and _provider_is_down(prov))


def chat_routed(
    provider: str,
    model: str,
    key: str | None,
    system: str,
    user: str,
    job,
    *,
    task_type: str = "detect",
    word_count: int = 0,
    json_mode: bool = True,
    emit=None,
) -> str:
    """Jalankan chat completion dengan rotasi multi-key, pemilihan model otomatis, dan fallback lintas provider."""
    st = db.get_settings()
    auto_model = bool(st.get("auto_model", True))
    errors: list[str] = []

    for pi, prov in enumerate(get_fallback_chain(provider, st)):
        job.check()
        base = get_base_url(prov, st)
        local = is_local_url(base)
        if not _prepare_provider(prov, local):
            continue
        klist = provider_keys(prov, key if prov == provider else None)
        if not klist:
            continue
        ordered = sorted(klist, key=lambda k: _key_cooldown_left(prov, k))
        timeout = httpx.Timeout(60.0, connect=3.5) if local else httpx.Timeout(45.0, connect=15.0)

        for ki, cand_key in enumerate(ordered):
            chosen = select_model(
                prov, model if pi == 0 else None,
                task_type=task_type, word_count=word_count,
                auto_model=auto_model, is_fallback=(pi > 0), key=cand_key, settings=st,
            )
            if pi > 0 and ki == 0:
                _emit_log(emit, f"Fallback AI -> {PROVIDERS[prov]['label']} ({chosen})")
            tag = f"key #{ki + 1}/{len(ordered)}" if len(ordered) > 1 else "key utama"
            content, err, rotate = _try_key(base, local, prov, chosen, cand_key, tag, system, user, json_mode, timeout, job)
            if content:
                _record_route(prov, chosen, local, pi > 0)
                return content
            if err:
                errors.append(err)
                if rotate and ki + 1 < len(ordered):
                    _emit_log(emit, f"{err} -> rotasi ke key #{ki + 2}/{len(ordered)}")
            if _provider_is_down(prov):
                break

    summary = "; ".join(errors[-4:]) if errors else "Tidak ada provider/API key yang tersedia."
    raise RuntimeError(f"Semua jalur AI gagal: {summary}. Cek API key atau nyalakan gateway lokal di Pengaturan.")


def _probe_single_key(base: str, idx: int, k: str, timeout: httpx.Timeout) -> dict:
    t0 = time.time()
    try:
        r = httpx.get(base + "/models", headers={"Authorization": f"Bearer {k}"}, timeout=timeout)
        return {"index": idx, "masked": keys.mask_key(k), "ok": r.status_code == 200, "status": r.status_code, "ms": round((time.time() - t0) * 1000)}
    except httpx.HTTPError as e:
        return {"index": idx, "masked": keys.mask_key(k), "ok": False, "status": 0, "error": e.__class__.__name__}


def _probe_local_gateway(base: str, timeout: httpx.Timeout) -> dict:
    t0 = time.time()
    try:
        r = httpx.get(base + "/models", timeout=timeout)
        ms = round((time.time() - t0) * 1000)
        ok = r.status_code == 200
        msg = f"Gateway lokal aktif ({ms} ms)" if ok else f"Gateway menolak (HTTP {r.status_code})"
        return {"ok": ok, "message": msg, "valid": int(ok), "total": 1, "results": []}
    except httpx.HTTPError as e:
        return {"ok": False, "message": f"Gateway offline ({base}): {e.__class__.__name__}", "valid": 0, "total": 1, "results": []}


def test_provider(provider: str, settings: dict | None = None) -> dict:
    """Uji semua API key di pool provider (atau koneksi gateway lokal jika key_optional)."""
    if provider not in PROVIDERS:
        return {"ok": False, "message": "Provider tidak dikenal", "results": []}
    base = get_base_url(provider, settings)
    timeout = httpx.Timeout(8.0, connect=3.0) if is_local_url(base) else httpx.Timeout(15.0, connect=10.0)
    klist = keys.get_all(provider)
    if not klist:
        if PROVIDERS[provider].get("key_optional"):
            return _probe_local_gateway(base, timeout)
        return {"ok": False, "message": "Key belum diisi", "valid": 0, "total": 0, "results": []}

    results = [_probe_single_key(base, idx, k, timeout) for idx, k in enumerate(klist)]
    valid = sum(1 for x in results if x["ok"])
    if valid == len(klist):
        msg = f"Semua {valid} key valid" if len(klist) > 1 else "Key valid"
    elif valid > 0:
        msg = f"{valid} dari {len(klist)} key valid (sisanya otomatis dilewati)"
    else:
        msg = f"Semua {len(klist)} key ditolak / gagal terhubung"
    return {"ok": valid > 0, "message": msg, "valid": valid, "total": len(klist), "results": results}


class _OneShotJob:
    def check(self) -> None:
        return None


def quick_json_chat(system: str, prompt: str, task_type: str = "title") -> str | None:
    """Helper singkat untuk panggilan JSON satu-shot (mis. AI Thumbnail Director)."""
    st = db.get_settings()
    prov = st.get("provider") or "gemini"
    if not has_any_route(prov, keys.get(prov), st):
        return None
    return chat_routed(
        prov, st.get("model") or "", keys.get(prov), system, prompt, _OneShotJob(),
        task_type=task_type, json_mode=True,
    )
