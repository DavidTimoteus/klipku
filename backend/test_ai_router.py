"""Unit test menyeluruh untuk ai_router.py & multi-key pool keys.py."""
import sys
from pathlib import Path
from unittest.mock import patch

import httpx

sys.path.insert(0, str(Path(__file__).resolve().parent))

import ai_router
import db
import keys
from proc import Job


class _FakeResp:
    def __init__(self, status_code: int, payload: dict | None = None, text: str = "", headers: dict | None = None):
        self.status_code = status_code
        self._payload = payload or {}
        self.text = text or str(self._payload)
        self.headers = headers or {}

    def json(self):
        return self._payload


def test_multi_key_chunking_and_pool():
    slot = "selftest_pool_chunk"
    try:
        big_pool = [f"AIzaSyTestKeyNumber{i:04d}XXXXXXXXXXXXXXXXXXXX" for i in range(70)]
        raw = "\n".join(big_pool) + "\n" + big_pool[0]  # includes duplicate
        keys.set_(slot, raw)
        got = keys.get_all(slot)
        assert len(got) == 70, f"expected 70 keys, got {len(got)}"
        assert got[0] == big_pool[0] and got[-1] == big_pool[-1]
        assert keys.get(slot) == big_pool[0]

        added = keys.add(slot, "AIzaSyExtraKey001, AIzaSyExtraKey002")
        assert len(added) == 72
        keys.remove_at(slot, 0)
        assert len(keys.get_all(slot)) == 71
    finally:
        keys.set_(slot, "")
    assert keys.get_all(slot) == []


def test_auto_model_selection():
    assert ai_router.select_model("gemini", "gemini-2.0-flash", task_type="detect", word_count=8000, auto_model=True) == "gemini-flash-lite-latest"
    assert ai_router.select_model("gemini", "gemini-2.0-flash", task_type="compile", word_count=2000, auto_model=True) == "gemini-3-flash-preview"
    assert ai_router.select_model("gemini", "gemini-2.5-pro", task_type="translate", word_count=200, auto_model=True) == "gemini-3.1-flash-lite"
    assert ai_router.select_model("gemini", "gemini-2.5-pro", task_type="title", word_count=100, auto_model=True) == "gemini-3.1-flash-lite"
    assert ai_router.select_model("gemini", "gemini-2.0-flash", task_type="title", word_count=100, auto_model=False) == "gemini-2.0-flash"


def test_multi_key_rotation_and_cross_provider_fallback():
    db.init()
    ai_router.reset_health()
    calls = []
    logs = []

    def fake_post(url, json=None, headers=None, timeout=None):
        auth = (headers or {}).get("Authorization", "")
        calls.append((url, json.get("model"), auth))
        # Gemini key 1 -> 429, key 2 -> 401, key 3 -> 200
        if "generativelanguage" in url:
            if "KEY1" in auth:
                return _FakeResp(429, {"error": {"message": "rate limit"}}, headers={"retry-after": "30"})
            if "KEY2" in auth:
                return _FakeResp(401, {"error": {"message": "invalid key"}})
            if "KEY3" in auth:
                return _FakeResp(200, {"choices": [{"message": {"content": '{"clips": []}'}}]})
        # OpenCode local fallback -> 200
        if "127.0.0.1:20261" in url:
            return _FakeResp(200, {"choices": [{"message": {"content": '{"ok": "opencode_fallback"}'}}]})
        raise httpx.ConnectError("offline")

    def fake_get(url, headers=None, timeout=None):
        if "127.0.0.1:20261" in url:
            return _FakeResp(200, {"data": [{"id": "big-pickle"}]})
        raise httpx.ConnectError("offline")

    with patch.object(keys, "get_all", side_effect=lambda p: ["KEY1", "KEY2", "KEY3"] if p == "gemini" else []), \
         patch.object(httpx, "post", side_effect=fake_post), \
         patch.object(httpx, "get", side_effect=fake_get):
        out = ai_router.chat_routed(
            "gemini", "gemini-2.5-flash", None, "sys", "usr", Job(),
            task_type="detect", word_count=5000, emit=lambda kind, **kw: logs.append(kw.get("text", "")),
        )
        assert out == '{"clips": []}'
        assert len(calls) == 3  # KEY1 (429) -> KEY2 (401) -> KEY3 (200)
        assert any("rotasi" in m.lower() for m in logs)

    # Now test cross-provider fallback when ALL Gemini keys fail -> falls back to OpenCode!
    ai_router.reset_health()
    calls.clear()
    logs.clear()
    with patch.object(keys, "get_all", side_effect=lambda p: ["KEY1", "KEY2"] if p == "gemini" else []), \
         patch.object(httpx, "post", side_effect=fake_post), \
         patch.object(httpx, "get", side_effect=fake_get):
        out2 = ai_router.chat_routed(
            "gemini", "gemini-2.5-flash", None, "sys", "usr", Job(),
            task_type="title", word_count=50, emit=lambda kind, **kw: logs.append(kw.get("text", "")),
        )
        assert "opencode_fallback" in out2
        assert any("127.0.0.1:20261" in c[0] and c[1] == "big-pickle" for c in calls)
        assert any("Fallback AI -> OpenCode" in m for m in logs)


if __name__ == "__main__":
    test_multi_key_chunking_and_pool()
    print("PASS: test_multi_key_chunking_and_pool")
    test_auto_model_selection()
    print("PASS: test_auto_model_selection")
    test_multi_key_rotation_and_cross_provider_fallback()
    print("PASS: test_multi_key_rotation_and_cross_provider_fallback")
    print("ALL_AI_ROUTER_TESTS_PASSED=True")
