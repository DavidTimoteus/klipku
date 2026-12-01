"""Tahap deteksi momen: LLM membaca transkrip bernomor, memilih klip, memberi skor + judul hook.

Transkrip dipecah per jendela (~1800 kata) supaya muat di limit token per menit tier gratis.
Hasil semua jendela digabung, dibuang yang tumpang tindih, diambil N teratas.
"""
import json
import math
import re
import time

import httpx

import ai_router
import moment_filter
from config import PROVIDERS
from proc import Cancelled

DURATIONS = {"30": (20, 40), "60": (45, 75), "90": (70, 105), "30-60": (25, 65), "60-90": (55, 95)}
WINDOW_WORDS = 1800
PROVIDER_WINDOW_WORDS = {
    "gemini": 18000,     # konteks 1M token: video 1-2 jam cukup 1-2 request (hemat kuota & konteks utuh)
    "groq": 1800,        # jaga batas TPM tier gratis Groq
    "openrouter": 2400,  # aman untuk beragam model gratis di OpenRouter
}

SYSTEM = """Kamu editor video pendek (TikTok, Reels, Shorts) yang sangat paham apa yang bikin orang berhenti scroll.
Tugasmu: dari transkrip bernomor, pilih momen yang paling layak jadi klip berdiri sendiri.

Aturan memilih:
- Klip harus utuh: punya awal yang langsung menarik dan akhir yang tuntas (bukan terpotong di tengah kalimat atau ide).
- Kalimat pertama klip harus kuat sebagai hook: pernyataan berani, pertanyaan, angka, konflik, atau cerita yang langsung mulai.
- Jika ada tanda [MOST REPLAYED XX%], prioritaskan momen yang mencakup bagian ramai tersebut beserta setup/konteks beberapa detik sebelumnya supaya ceritanya utuh.
- Jangan pilih bagian sponsor, iklan, ajakan subscribe, salam pembuka, atau penutup.
- Klip tidak boleh saling tumpang tindih.

Skor 0-100:
- hook: seberapa kuat 3 detik pertama menahan penonton
- flow: seberapa utuh dan enak alurnya dari awal sampai akhir
- value: seberapa berguna, lucu, mengejutkan, atau emosional isinya

peak: nomor baris di dalam klip yang paling klimaks, paling heboh/lucu, atau paling viral (akan dipakai untuk potongan teaser 5 detik di awal).
Judul hook: bahasa yang sama dengan transkrip, maksimal 60 karakter, gaya AIDA (menarik perhatian dan bikin penasaran), tanpa hashtag, tanpa emoji, tanpa clickbait palsu.

Balas HANYA JSON dengan bentuk:
{"clips":[{"start":<nomor baris awal>,"end":<nomor baris akhir>,"peak":<nomor baris klimaks>,"hook":<0-100>,"flow":<0-100>,"value":<0-100>,"title":"...","reason":"<1 kalimat alasan>"}]}"""


def _heat_max(heatmap, s, e):
    """Nilai heatmap maksimum (0..1) yang beririsan dengan rentang [s, e]."""
    best = 0.0
    for h in heatmap or ():
        if h["e"] > s and h["s"] < e and h["v"] > best:
            best = h["v"]
    return best


def _heatmap_peak_s(heatmap, s, e, hook_dur=5.0):
    """Detik awal momen paling ramai (heatmap >= 0.55) di dalam [s, e], atau None."""
    best_v, best_mid = 0.0, None
    # utamakan puncak setelah 3 detik pertama supaya teaser benar-benar menampilkan klimaks
    pref_s = s + min(3.0, max(0.0, (e - s) * 0.2))
    for h in heatmap or ():
        if h["e"] <= s or h["s"] >= e:
            continue
        mid = (max(h["s"], s) + min(h["e"], e)) / 2.0
        bonus = 0.04 if mid >= pref_s else 0.0
        if h["v"] + bonus > best_v:
            best_v = h["v"] + bonus
            best_mid = mid
    if best_mid is None or best_v < 0.55:
        return None
    hi = max(s, e - hook_dur)
    return round(max(s, min(hi, best_mid - hook_dur * 0.45)), 3)


def build_units(words):
    """Gabungkan kata jadi kalimat. Putus di tanda baca akhir, jeda > 0.8 dtk, atau 30 kata."""
    units, cur = [], []
    for i, w in enumerate(words):
        cur.append(i)
        nxt = words[i + 1] if i + 1 < len(words) else None
        end_punct = re.search(r"[.?!…]$", w["t"])
        gap = (nxt["s"] - w["e"]) if nxt else 99
        if end_punct or gap > 0.8 or len(cur) >= 30 or nxt is None:
            units.append({
                "w0": cur[0], "w1": cur[-1],
                "s": words[cur[0]]["s"], "e": words[cur[-1]]["e"],
                "text": " ".join(words[j]["t"] for j in cur),
            })
            cur = []
    return units


def fmt_time(s):
    return f"{int(s // 60)}:{int(s % 60):02d}"


def windows(units, limit=WINDOW_WORDS):
    out, cur, n = [], [], 0
    for i, u in enumerate(units):
        cur.append(i)
        n += len(u["text"].split())
        if n >= limit:
            out.append(cur)
            cur, n = [], 0
    if cur:
        out.append(cur)
    return out


def _extract_json_values(text: str) -> list:
    dec = json.JSONDecoder()
    vals, pos, n = [], 0, len(text)
    while pos < n:
        m = re.search(r"[\{\[]", text[pos:])
        if not m:
            break
        start = pos + m.start()
        try:
            obj, end = dec.raw_decode(text, start)
            vals.append(obj)
            pos = end
        except json.JSONDecodeError:
            pos = start + 1
    return vals


def parse_json(text):
    cleaned = re.sub(r"<think>.*?</think>", "", text or "", flags=re.S).strip()
    cleaned = re.sub(r"```(?:json)?|```", "", cleaned, flags=re.I).strip()
    cleaned = re.sub(r",\s*([}\]])", r"\1", cleaned)
    vals = _extract_json_values(cleaned)
    if not vals:
        raise ValueError("tidak ada JSON valid dalam respons AI")
    # 1. Prioritaskan dict yang memiliki key skema Klipku (clips / snippets / titles / items)
    for v in vals:
        if isinstance(v, dict) and any(k in v for k in ("clips", "snippets", "titles", "items")):
            return v
    # 2. Jika LLM membalas beberapa objek klip terpisah {start,end}\n{start,end} -> gabungkan
    clip_objs = [v for v in vals if isinstance(v, dict) and "start" in v and "end" in v]
    if clip_objs:
        return {"clips": clip_objs}
    # 3. Jika LLM membalas array JSON langsung [...] -> bungkus sebagai {"clips": [...]}
    if isinstance(vals[0], list):
        return {"clips": vals[0]}
    if isinstance(vals[0], dict):
        return vals[0]
    raise ValueError("format JSON tidak dikenali")


def _chat_json(provider, model, key, system, user, job, *, task_type="detect", word_count=0, emit=None) -> dict:
    """Panggil AI dan parse JSON dengan auto-retry (json_mode=False) + fallback jika JSON cacat."""
    raw = chat(provider, model, key, system, user, job, json_mode=True, task_type=task_type, word_count=word_count, emit=emit)
    try:
        return parse_json(raw)
    except ValueError:
        raw2 = chat(provider, model, key, system, user, job, json_mode=False, task_type=task_type, word_count=word_count, emit=emit)
        return parse_json(raw2)


class AuthError(RuntimeError):
    """Key ditolak: tidak ada gunanya mencoba bagian transkrip berikutnya."""


def _err_message(r):
    try:
        return r.json()["error"]["message"]
    except Exception:  # noqa: BLE001
        return r.text[:200]


def chat(provider, model, key, system, user, job, json_mode=True, *, task_type="detect", word_count=0, emit=None):
    return ai_router.chat_routed(
        provider, model, key, system, user, job,
        task_type=task_type, word_count=word_count, json_mode=json_mode, emit=emit,
    )


def fit_duration(units, a, b, lo, hi, total_dur):
    """Rapikan rentang unit [a..b] agar durasi masuk lo..hi detik, tetap di batas kalimat."""
    a, b = max(0, min(a, len(units) - 1)), max(0, min(b, len(units) - 1))
    if b < a:
        a, b = b, a
    while b > a and units[b]["e"] - units[a]["s"] > hi:
        b -= 1
    while units[b]["e"] - units[a]["s"] < lo and b + 1 < len(units) and units[b + 1]["e"] - units[a]["s"] <= hi:
        b += 1
    start = max(0.0, units[a]["s"] - 0.15)
    end = min(total_dur, units[b]["e"] + 0.35)
    return a, b, start, end


COMPILE_SYSTEM = """Kamu editor video kompilasi pendek (TikTok, Reels, Shorts).
Tugasmu: dari transkrip bernomor, kumpulkan SEMUA potongan singkat (2-14 detik per potongan) yang cocok dengan permintaan pengguna untuk digabung menjadi 1 video kompilasi.

Aturan memilih potongan:
- Fokus PENUH pada permintaan pengguna. Ambil potongan-potongan yang benar-benar relevan, lucu, atau kuat.
- Jika pengguna meminta bahasa tertentu di video campur bahasa (misalnya bahasa Indonesia di livestream berbahasa Inggris), tetap deteksi kata/frasa bahasa Indonesia meski transkrip mengejanya agak fonetik atau tercampur bahasa Inggris.
- Setiap potongan harus utuh di batas ucapan (jangan terpotong di tengah kata) dan idealnya 2-14 detik.
- Potongan tidak boleh saling tumpang tindih.
- Jika tidak ada bagian yang cocok di jendela ini, balas {"snippets":[]}.

Balas HANYA JSON dengan bentuk:
{"title":"<judul kompilasi max 60 karakter, bahasa sama dengan transkrip, tanpa hashtag/emoji>","snippets":[{"start":<nomor baris awal>,"end":<nomor baris akhir>,"score":<0-100>,"note":"<ringkasan singkat 3-7 kata>"}]}"""

COMPILE_TARGETS = {"30": 35.0, "60": 65.0, "90": 90.0, "30-60": 55.0, "60-90": 85.0}


def _detect_compile(units, wins, total_dur, clip_duration, provider, model, key, job, emit, heatmap, prompt,
                    exclude_ranges=None, max_overlap_ratio=0.05, max_overlap_s=2.0):
    target_dur = COMPILE_TARGETS.get(clip_duration, 55.0)
    max_snips = 20 if target_dur >= 75.0 else 14
    per_win = max(5, math.ceil((max_snips + 2) / max(1, len(wins))) + 2)
    focus = prompt or "Momen paling heboh, lucu, dan paling sering diputar ulang di video ini"
    cands, titles, failed = [], [], []
    for wi, idxs in enumerate(wins):
        if exclude_ranges and not moment_filter.window_has_free_span(idxs, units, exclude_ranges, 1.5):
            continue

        def fmt_line(i):
            u = units[i]
            hv = _heat_max(heatmap, u["s"], u["e"]) if heatmap else 0.0
            tag = f" [MOST REPLAYED {round(hv * 100)}%]" if hv >= 0.65 else ""
            return f"[{i}] ({fmt_time(u['s'])}){tag} {u['text']}"

        lines, free_n = moment_filter.build_masked_transcript_lines(idxs, units, exclude_ranges, fmt_line)
        if free_n == 0:
            continue
        user = (
            f"PERMINTAAN PENGGUNA: {focus}\n"
            f"Pilih maksimal {per_win} potongan singkat terbaik (2-14 detik tiap potongan) dari bagian ini yang cocok dengan permintaan di atas.\n"
            f"Abaikan baris [TERKUNCI]. Nomor baris valid: {idxs[0]} sampai {idxs[-1]}.\n\nTRANSKRIP:\n{lines}"
        )
        emit("progress", stage="detect", pct=round(wi * 100 / len(wins), 1),
             detail=f"AI mencari potongan kompilasi bagian {wi + 1} dari {len(wins)}" if len(wins) > 1
             else "AI mencari potongan kompilasi")
        try:
            data = _chat_json(provider, model, key, COMPILE_SYSTEM, user, job,
                              task_type="compile", word_count=sum(len(units[i]["text"].split()) for i in idxs), emit=emit)
        except (AuthError, Cancelled):
            raise
        except Exception as e:  # noqa: BLE001
            failed.append(str(e))
            emit("log", text=f"Bagian {wi + 1} dari {len(wins)} dilewati: {e}")
            continue
        t = (data.get("title") or "").strip()[:80]
        if t:
            titles.append(t)
        for sp in data.get("snippets") or data.get("clips") or []:
            try:
                a, b = int(sp["start"]), int(sp["end"])
            except (KeyError, TypeError, ValueError):
                continue
            if a < idxs[0] or a > idxs[-1]:
                continue
            b = max(a, min(b, idxs[-1]))
            while b > a and units[b]["e"] - units[a]["s"] > 15.0:
                b -= 1
            s = max(0.0, units[a]["s"] - 0.20)
            e = min(total_dur, units[b]["e"] + 0.35)
            if e - s < 1.2:
                e = min(total_dur, s + 2.0)
            if e - s < 0.8 or (exclude_ranges and moment_filter.is_blocked(s, e, exclude_ranges, max_ratio=max_overlap_ratio, max_overlap_s=max_overlap_s)):
                continue
            raw_score = sp.get("score")
            if raw_score is None:
                raw_score = round((int(sp.get("hook", 70) or 70) + int(sp.get("value", 70) or 70)) / 2)
            score = max(0, min(100, int(raw_score or 70)))
            heat = _heat_max(heatmap, s, e) if heatmap else 0.0
            blended = min(100, round(score * 0.85 + heat * 100 * 0.15)) if heat >= 0.60 else score
            note = (sp.get("note") or sp.get("reason") or units[a]["text"])[:70].strip()
            cands.append({"s": round(s, 3), "e": round(e, 3), "score": blended, "heat": heat, "note": note})

    emit("progress", stage="detect", pct=100)
    if not cands:
        if failed and len(failed) == len(wins):
            raise RuntimeError(f"Semua bagian transkrip gagal dibaca AI. Error terakhir: {failed[-1]} "
                               "Coba lagi, atau ganti model/provider di Pengaturan.")
        raise RuntimeError("AI tidak menemukan potongan baru yang cocok dengan permintaanmu. Coba ubah deskripsi momennya.")

    cands.sort(key=lambda x: x["score"], reverse=True)
    picked, acc_dur, max_dur = [], 0.0, target_dur * 1.15
    for c in cands:
        if any(not (c["e"] <= o["s"] or c["s"] >= o["e"]) for o in picked):
            continue
        d = c["e"] - c["s"]
        if picked and acc_dur >= target_dur and acc_dur + d > max_dur:
            continue
        picked.append(c)
        acc_dur += d
        if len(picked) >= max_snips or acc_dur >= target_dur:
            break

    picked.sort(key=lambda x: x["s"])
    merged = []
    for p in picked:
        can_merge = (
            merged
            and p["s"] - merged[-1]["e"] < 1.2
            and (p["e"] - merged[-1]["s"]) <= 18.0
            and not moment_filter.bridge_crosses_excluded(merged[-1]["e"], p["s"], exclude_ranges)
        )
        if can_merge:
            merged[-1]["e"] = p["e"]
            merged[-1]["score"] = max(merged[-1]["score"], p["score"])
            merged[-1]["heat"] = max(merged[-1]["heat"], p["heat"])
        else:
            merged.append(dict(p))

    best = max(merged, key=lambda x: (x["score"], x["heat"]))
    avg_sc = max(50, min(100, round(sum(x["score"] for x in merged) / len(merged))))
    max_heat = max(x["heat"] for x in merged)
    sum_dur = sum(x["e"] - x["s"] for x in merged)
    segs = [{"s": x["s"], "e": x["e"], "note": x["note"]} for x in merged]
    title = titles[0] if titles else (f"Kompilasi: {prompt[:48]}" if prompt else "Kompilasi momen terbaik")
    reason = f"Kompilasi {len(segs)} potongan ({round(sum_dur)} dtk)" + (f" · {prompt}" if prompt else "")
    if failed:
        emit("log", text=f"{len(failed)} dari {len(wins)} bagian transkrip dilewati karena error AI.")
    return [{
        "start_s": segs[0]["s"],
        "end_s": max(segs[-1]["e"], segs[0]["s"] + 1.0),
        "peak_s": best["s"],
        "heat_score": round(max_heat * 100),
        "score_hook": avg_sc,
        "score_flow": avg_sc,
        "score_value": avg_sc,
        "score_total": avg_sc,
        "hook_title": title[:80],
        "reason": reason[:300],
        "segments": segs,
    }]


def _build_sys_prompt(prompt: str, exclude_ranges) -> str:
    sp = SYSTEM
    if prompt:
        sp += (
            f"\n\nFOKUS UTAMA DARI PENGGUNA: {prompt}\n"
            "Prioritaskan dan HANYA pilih momen yang relevan dengan fokus pengguna di atas. "
            "Jika pengguna meminta bahasa tertentu di video campur bahasa, tetap kenali kata yang dieja fonetik."
        )
    if exclude_ranges:
        sp += (
            "\n\nATURAN KERAS ANTI-DUPLIKAT: Bagian bertanda [TERKUNCI: ...] sudah pernah diklip. "
            "JANGAN PERNAH memilih atau melintasi bagian [TERKUNCI]. Pilih HANYA momen baru dari baris bernomor yang terlihat."
        )
    return sp


def _score_candidate(c: dict, units, idxs, lo: float, hi: float, total_dur: float, heatmap, exclude_ranges) -> dict | None:
    try:
        a, b = int(c["start"]), int(c["end"])
    except (KeyError, TypeError, ValueError):
        return None
    if a < idxs[0] or a > idxs[-1]:
        return None
    b = max(a, min(b, idxs[-1]))
    clamped = moment_filter.clamp_unit_range(units, a, b, lo, hi, total_dur, exclude_ranges)
    if clamped is None:
        return None
    a, b, start, end = clamped
    sc = {k: max(0, min(100, int(c.get(k, 50) or 50))) for k in ("hook", "flow", "value")}
    base_total = sc["hook"] * 0.4 + sc["flow"] * 0.3 + sc["value"] * 0.3
    heat = _heat_max(heatmap, start, end) if heatmap else 0.0
    total = min(100, round(base_total * 0.80 + heat * 100 * 0.20)) if heat >= 0.60 else round(base_total)
    peak_s = _heatmap_peak_s(heatmap, start, end) if heatmap else None
    if peak_s is None:
        try:
            pk_idx = int(c["peak"])
            if a <= pk_idx <= b:
                peak_s = round(max(start, min(max(start, end - 5.0), units[pk_idx]["s"])), 3)
        except (KeyError, TypeError, ValueError):
            pass
    if peak_s is None:
        peak_s = round(max(start, min(max(start, end - 5.0), start + (end - start) * 0.62)), 3)
    return {
        "start_s": round(start, 3), "end_s": round(end, 3),
        "peak_s": peak_s, "heat_score": round(heat * 100),
        "score_hook": sc["hook"], "score_flow": sc["flow"], "score_value": sc["value"],
        "score_total": total,
        "hook_title": (c.get("title") or units[a]["text"])[:80].strip(),
        "reason": (c.get("reason") or "")[:300],
        "segments": [],
    }


JUMPCUT_SYSTEM = """Kamu editor klip pendek profesional (gaya TikTok/Reels Smart Jump-Cut).
Tugasmu: dari transkrip bernomor [id] (mm:ss), buat beberapa klip pendek viral di mana SETIAP klip tersusun dari 2 sampai 5 potongan scene singkat terbaik yang boleh LONCAT melewati bagian sepi/garing (mis. scene 1 di [12..14], lalu loncat ke scene 2 di [20..23]), dan boleh menaruh scene klimaks/punchline di urutan pertama!
Abaikan total baris bertanda [TERKUNCI].
Balas HANYA JSON valid:
{"clips":[{"segments":[{"start":12,"end":14,"note":"hook"},{"start":20,"end":23,"note":"reaksi"}],"hook":90,"flow":88,"value":92,"title":"Judul singkat maks 60 huruf","reason":"Alasan 1 kalimat"}]}"""


def _collect_jumpcut_segments(segs_in: list, units: list[dict], lo_idx: int, hi_idx: int, total_dur: float,
                              exclude_ranges, max_ratio: float, max_ov_s: float) -> list[dict]:
    segs: list[dict] = []
    for sp in segs_in[:8]:
        try:
            a, b = int(sp["start"]), int(sp["end"])
        except (KeyError, TypeError, ValueError):
            continue
        if a < lo_idx or a > hi_idx:
            continue
        b = max(a, min(b, hi_idx))
        s = max(0.0, units[a]["s"] - 0.15)
        e = min(total_dur, units[b]["e"] + 0.25)
        e = min(total_dur, s + 2.0) if (e - s < 1.2) else e
        if e - s < 0.8:
            continue
        if exclude_ranges and moment_filter.is_blocked(s, e, exclude_ranges, max_ratio=max_ratio, max_overlap_s=max_ov_s):
            continue
        segs.append({"s": round(s, 3), "e": round(e, 3), "note": (sp.get("note") or units[a]["text"])[:60].strip()})
    return segs


def _parse_jumpcut_clip(raw_c: dict, units: list[dict], idxs: list[int], total_dur: float,
                        heatmap, exclude_ranges, max_ratio: float, max_ov_s: float) -> dict | None:
    segs_in = raw_c.get("segments")
    if not isinstance(segs_in, list) or not segs_in:
        return None
    segs = _collect_jumpcut_segments(segs_in, units, idxs[0], idxs[-1], total_dur, exclude_ranges, max_ratio, max_ov_s)
    if not segs:
        return None
    hook = max(0, min(100, int(raw_c.get("hook", 75) or 75)))
    flow = max(0, min(100, int(raw_c.get("flow", 75) or 75)))
    val = max(0, min(100, int(raw_c.get("value", 75) or 75)))
    heat = max((_heat_max(heatmap, x["s"], x["e"]) for x in segs), default=0.0) if heatmap else 0.0
    base_tot = round(hook * 0.4 + flow * 0.25 + val * 0.35)
    total = min(100, round(base_tot * 0.85 + heat * 100 * 0.15)) if heat >= 0.60 else base_tot
    return {
        "start_s": min(x["s"] for x in segs),
        "end_s": max(x["e"] for x in segs),
        "peak_s": segs[0]["s"],
        "heat_score": round(heat * 100),
        "score_hook": hook, "score_flow": flow, "score_value": val, "score_total": total,
        "hook_title": (raw_c.get("title") or segs[0]["note"])[:80].strip(),
        "reason": (raw_c.get("reason") or "Smart Jump-Cut multi-scene")[:300],
        "segments": segs,
    }


def _jumpcut_window_candidates(idxs, units, total_dur, per_win, lo, hi, provider, model, key, job, emit,
                               heatmap, prompt, exclude_ranges, max_overlap_ratio, max_overlap_s) -> list[dict]:
    lines, free_n = moment_filter.build_masked_transcript_lines(
        idxs, units, exclude_ranges, lambda i: f"[{i}] ({fmt_time(units[i]['s'])}) {units[i]['text']}",
    )
    if free_n == 0:
        return []
    focus = f"FOKUS MOMEN YANG DIMINTA: {prompt}\n" if prompt else ""
    user = (f"{focus}Buat maksimal {per_win} klip Smart Jump-Cut (total durasi tiap klip {lo}-{hi} detik, "
            f"tiap klip 2-5 potongan scene yang boleh loncat membuang jeda). "
            f"Nomor baris valid: {idxs[0]} sampai {idxs[-1]}.\n\nTRANSKRIP:\n{lines}")
    data = _chat_json(provider, model, key, JUMPCUT_SYSTEM, user, job, task_type="compile", emit=emit)
    out = []
    for c in data.get("clips") or []:
        item = _parse_jumpcut_clip(c, units, idxs, total_dur, heatmap, exclude_ranges, max_overlap_ratio, max_overlap_s)
        if item is not None:
            out.append(item)
    return out


def _detect_jump_cut(units, wins, total_dur, clip_count, clip_duration, provider, model, key, job, emit, heatmap,
                     prompt, exclude_ranges=None, max_overlap_ratio=0.05, max_overlap_s=2.0):
    lo, hi = DURATIONS.get(clip_duration, DURATIONS["30-60"])
    per_win = max(2, math.ceil(clip_count * 1.8 / max(1, len(wins))) + 1)
    cands = []
    for wi, idxs in enumerate(wins):
        if exclude_ranges and not moment_filter.window_has_free_span(idxs, units, exclude_ranges, 4.0):
            continue
        emit("progress", stage="detect", pct=round(wi * 100 / len(wins), 1), detail="AI merangkai potongan Smart Jump-Cut")
        try:
            cands.extend(_jumpcut_window_candidates(
                idxs, units, total_dur, per_win, lo, hi, provider, model, key, job, emit,
                heatmap, prompt, exclude_ranges, max_overlap_ratio, max_overlap_s,
            ))
        except (AuthError, Cancelled):
            raise
        except Exception:  # noqa: BLE001
            continue
    emit("progress", stage="detect", pct=100)
    chosen = moment_filter.filter_fresh_candidates(cands, exclude_ranges, clip_count, max_ratio=max_overlap_ratio, max_overlap_s=max_overlap_s)
    if not chosen:
        raise RuntimeError("AI tidak menemukan rangkaian Smart Jump-Cut baru. Coba ubah deskripsi momen atau mode potongan.")
    return chosen


def _detect_single_window(idxs, units, lo, hi, per_win, total_dur, heatmap, prompt, exclude_ranges,
                          sys_prompt, provider, model, key, total_words, job, emit) -> list[dict]:
    def fmt_line(i):
        u = units[i]
        hv = _heat_max(heatmap, u["s"], u["e"]) if heatmap else 0.0
        tag = f" [MOST REPLAYED {round(hv * 100)}%]" if hv >= 0.65 else ""
        return f"[{i}] ({fmt_time(u['s'])}){tag} {u['text']}"

    lines, free_n = moment_filter.build_masked_transcript_lines(idxs, units, exclude_ranges, fmt_line)
    if free_n == 0:
        return []
    focus_line = f"FOKUS MOMEN YANG DIMINTA: {prompt}\n" if prompt else ""
    user = (f"{focus_line}Durasi tiap klip harus {lo}-{hi} detik. Pilih maksimal {per_win} klip terbaik dari bagian ini.\n"
            f"Nomor baris valid: {idxs[0]} sampai {idxs[-1]}.\n\nTRANSKRIP:\n{lines}")
    data = _chat_json(provider, model, key, sys_prompt, user, job, task_type="detect", word_count=total_words, emit=emit)
    out = []
    for c in data.get("clips", []):
        item = _score_candidate(c, units, idxs, lo, hi, total_dur, heatmap, exclude_ranges)
        if item is not None:
            out.append(item)
    return out


def _raise_empty_detect(failed: list[str], total_wins: int, exclude_ranges, total_dur: float) -> None:
    if failed and len(failed) == total_wins:
        raise RuntimeError(f"Semua bagian transkrip gagal dibaca AI. Error terakhir: {failed[-1]} Coba lagi, atau ganti model/provider di Pengaturan.")
    if exclude_ranges:
        cov = moment_filter.coverage_stats(exclude_ranges, total_dur, len(exclude_ranges), 0)
        raise RuntimeError(f"Tidak ada momen baru yang memenuhi batas overlap ({cov['covered_pct']}% video sudah terlindungi). Ubah topik, perpendek durasi, atau matikan filter anti-duplikat.")
    raise RuntimeError("AI tidak menemukan momen yang cocok. Coba durasi klip lain, deskripsi lain, atau model lain.")


def _run_single_detect(units, wins, total_dur, clip_count, clip_duration, provider, model, key,
                       total_words, job, emit, heatmap, prompt, exclude_ranges, max_overlap_ratio, max_overlap_s):
    lo, hi = DURATIONS.get(clip_duration, DURATIONS["30-60"])
    per_win = max(2, math.ceil(clip_count * (2.2 if exclude_ranges else 1.5) / max(1, len(wins))) + 1)
    sys_prompt = _build_sys_prompt(prompt, exclude_ranges)
    cands, failed = [], []
    for wi, idxs in enumerate(wins):
        if exclude_ranges and not moment_filter.window_has_free_span(idxs, units, exclude_ranges, lo * 0.65):
            emit("log", text=f"Bagian {wi + 1}/{len(wins)} dilewati (semua momen sudah pernah diklip).")
            continue
        emit("progress", stage="detect", pct=round(wi * 100 / len(wins), 1),
             detail=f"AI membaca transkrip bagian {wi + 1} dari {len(wins)}" if len(wins) > 1 else None)
        try:
            cands.extend(_detect_single_window(
                idxs, units, lo, hi, per_win, total_dur, heatmap, prompt, exclude_ranges,
                sys_prompt, provider, model, key, total_words, job, emit,
            ))
        except (AuthError, Cancelled):
            raise
        except Exception as e:  # noqa: BLE001
            failed.append(str(e))
            emit("log", text=f"Bagian {wi + 1} dari {len(wins)} dilewati: {e}")
    emit("progress", stage="detect", pct=100)
    chosen = moment_filter.filter_fresh_candidates(cands, exclude_ranges, clip_count, max_ratio=max_overlap_ratio, max_overlap_s=max_overlap_s)
    if not chosen:
        _raise_empty_detect(failed, len(wins), exclude_ranges, total_dur)
    if failed:
        emit("log", text=f"{len(failed)} dari {len(wins)} bagian transkrip dilewati karena error AI.")
    return chosen


def detect(transcript, total_dur, clip_count, clip_duration, provider, model, key, job, emit,
           heatmap=None, prompt=None, compile_mode=False, exclude_ranges=None,
           max_overlap_ratio=0.05, max_overlap_s=2.0, clip_style: str = "single"):
    ensure_ai_route(provider, key)
    units = build_units(transcript["words"])
    total_words = len(transcript.get("words") or [])
    win_limit = ai_router.window_words_for(provider)
    wins = windows(units, limit=win_limit)
    emit("log", text=f"AI {PROVIDERS[provider]['label']} ({model}): {len(wins)} bagian transkrip (maks {win_limit} kata/bagian)")
    prompt = (prompt or "").strip()[:500]
    if compile_mode or clip_style == "compile":
        return _detect_compile(units, wins, total_dur, clip_duration, provider, model, key, job, emit, heatmap, prompt,
                               exclude_ranges=exclude_ranges, max_overlap_ratio=max_overlap_ratio, max_overlap_s=max_overlap_s)
    if clip_style == "jump_cut":
        return _detect_jump_cut(units, wins, total_dur, clip_count, clip_duration, provider, model, key, job, emit, heatmap, prompt,
                                exclude_ranges=exclude_ranges, max_overlap_ratio=max_overlap_ratio, max_overlap_s=max_overlap_s)
    return _run_single_detect(units, wins, total_dur, clip_count, clip_duration, provider, model, key,
                              total_words, job, emit, heatmap, prompt, exclude_ranges, max_overlap_ratio, max_overlap_s)


TITLE_SYSTEM = """Kamu copywriter video pendek. Buat judul hook untuk klip dari transkripnya.
Aturan: bahasa yang sama dengan transkrip, maksimal 60 karakter, bikin penasaran tapi jujur sesuai isi,
tanpa hashtag, tanpa emoji. Variasikan gayanya: pertanyaan, pernyataan berani, dan angka/manfaat.
Balas HANYA JSON: {"titles": ["...", "...", "..."]}"""


def ensure_ai_route(provider: str, key: str | None, settings: dict | None = None) -> None:
    if not ai_router.has_any_route(provider, key, settings):
        label = PROVIDERS.get(provider, {}).get("label", provider)
        raise RuntimeError(f"API key {label} belum diisi dan tidak ada jalur fallback aktif. Buka Pengaturan.")


def regenerate_titles(text, current, provider, model, key, job, hint=None):
    ensure_ai_route(provider, key)
    user = f"Judul sekarang: {current}\n"
    if hint:
        user += f"Arahan tambahan: {hint}\n"
    user += f"\nTRANSKRIP KLIP:\n{text[:6000]}"
    raw = chat(provider, model, key, TITLE_SYSTEM, user, job, task_type="title", word_count=len(text.split()))
    try:
        titles = [str(t).strip()[:80] for t in parse_json(raw).get("titles", []) if str(t).strip()]
    except Exception:  # noqa: BLE001
        titles = []
    if not titles:
        raise RuntimeError("AI tidak mengembalikan judul. Coba lagi.")
    return titles[:3]
