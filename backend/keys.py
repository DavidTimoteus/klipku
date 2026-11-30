"""API key disimpan di Keychain (macOS) / Credential Manager (Windows) via keyring,
tidak pernah di DB atau file teks.

Mendukung multi-key pool per provider (mis. banyak API key Gemini untuk rotasi/fallback)
dengan auto-chunking agar tidak pernah terbentur batas 2560 byte Windows Credential Manager.
"""
import os
import re

import keyring

from config import WEB

SERVICE = "Klipku"
_CHUNK_PREFIX = "__klipku_chunks__:"
_CHUNK_SIZE = 900  # 900 char UTF-16LE = 1800 bytes, aman jauh di bawah batas 2560 bytes Windows CredWrite
_web_keys: dict[str, list[str]] = {}


def parse_keys(raw) -> list[str]:
    """Pecah input string/list menjadi daftar key unik yang bersih (pisah newline/koma/titik koma)."""
    if raw is None:
        return []
    if isinstance(raw, (list, tuple)):
        parts = []
        for item in raw:
            parts.extend(parse_keys(str(item)))
        raw_items = parts
    else:
        raw_items = []
        for line in str(raw).splitlines():
            line = line.strip()
            if not line or line.startswith("#"):
                continue
            for piece in re.split(r"[,;]+", line):
                piece = piece.strip()
                if piece:
                    raw_items.append(piece)
    seen: set[str] = set()
    out: list[str] = []
    for k in raw_items:
        if k not in seen:
            seen.add(k)
            out.append(k)
    return out


def _delete_slot(slot: str):
    try:
        keyring.delete_password(SERVICE, slot)
    except Exception:  # noqa: BLE001
        pass


def _clear_chunks(provider: str, max_chunks: int = 32):
    for i in range(max_chunks):
        slot = f"{provider}__c{i}"
        try:
            if keyring.get_password(SERVICE, slot) is None:
                if i > 0:
                    break
                continue
            keyring.delete_password(SERVICE, slot)
        except Exception:  # noqa: BLE001
            break


def _read_keyring_raw(provider: str) -> str:
    try:
        val = keyring.get_password(SERVICE, provider)
    except Exception:  # noqa: BLE001
        return ""
    if not val:
        return ""
    if val.startswith(_CHUNK_PREFIX):
        try:
            n = int(val[len(_CHUNK_PREFIX):].strip())
        except ValueError:
            return ""
        chunks = []
        for i in range(max(0, min(n, 64))):
            try:
                part = keyring.get_password(SERVICE, f"{provider}__c{i}") or ""
            except Exception:  # noqa: BLE001
                part = ""
            chunks.append(part)
        return "".join(chunks)
    return val


def _write_keyring_raw(provider: str, payload: str):
    if not payload:
        _clear_chunks(provider)
        _delete_slot(provider)
        return
    if len(payload) <= _CHUNK_SIZE:
        _clear_chunks(provider)
        keyring.set_password(SERVICE, provider, payload)
        return
    # Pecah jadi beberapa slot kecil (berdasarkan jumlah karakter UTF-16) agar aman di Windows CredWrite
    chunks = [payload[i:i + _CHUNK_SIZE] for i in range(0, len(payload), _CHUNK_SIZE)]
    _clear_chunks(provider)
    for i, part in enumerate(chunks):
        keyring.set_password(SERVICE, f"{provider}__c{i}", part)
    keyring.set_password(SERVICE, provider, f"{_CHUNK_PREFIX}{len(chunks)}")


def get_all(provider: str) -> list[str]:
    """Kembalikan seluruh daftar API key untuk provider."""
    if WEB:
        if provider in _web_keys and _web_keys[provider]:
            return list(_web_keys[provider])
        env_multi = os.environ.get(f"KLIPKU_{provider.upper()}_API_KEYS", "")
        env_single = os.environ.get(f"KLIPKU_{provider.upper()}_API_KEY", "")
        return parse_keys(f"{env_single}\n{env_multi}")
    return parse_keys(_read_keyring_raw(provider))


def get(provider: str) -> str | None:
    """Kembalikan API key pertama (kompatibel penuh dengan pemanggil lama & selftest)."""
    lst = get_all(provider)
    return lst[0] if lst else None


def set_(provider: str, key):
    """Simpan 1 atau banyak API key untuk provider (kosong = hapus semua)."""
    lst = parse_keys(key)
    if WEB:
        if lst:
            _web_keys[provider] = lst
        else:
            _web_keys.pop(provider, None)
        return
    _write_keyring_raw(provider, "\n".join(lst))


def add(provider: str, new_keys) -> list[str]:
    """Tambahkan 1 atau banyak API key baru ke pool tanpa menghapus yang sudah ada."""
    merged = parse_keys(get_all(provider) + parse_keys(new_keys))
    set_(provider, merged)
    return merged


def remove_at(provider: str, index: int) -> list[str]:
    """Hapus 1 key berdasarkan indeksnya di pool."""
    lst = get_all(provider)
    if 0 <= index < len(lst):
        lst.pop(index)
        set_(provider, lst)
    return lst


def mask_key(k: str) -> str:
    k = (k or "").strip()
    if len(k) <= 10:
        return "*" * max(4, len(k))
    return f"{k[:6]}…{k[-4:]}"


def count(provider: str) -> int:
    return len(get_all(provider))


def status(providers) -> dict:
    return {p: bool(get_all(p)) for p in providers}


def pool_info(providers) -> dict:
    out = {}
    for p, meta in providers.items():
        lst = get_all(p)
        out[p] = {
            "count": len(lst),
            "masked": [mask_key(k) for k in lst],
            "key_optional": bool(meta.get("key_optional")),
        }
    return out
