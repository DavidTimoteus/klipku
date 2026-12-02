"""Tahap render: satu pass ffmpeg = potong + crop/scale per format + caption ASS + encode.

M1: crop statis (tengah). Face tracking masuk di M2 dan akan mengganti posisi crop.
"""
import json
import os
import re
from pathlib import Path

import tracking
from captions import build_ass
from config import FFMPEG, FONTS

SIZES = {
    "916": {"720p": (720, 1280), "1080p": (1080, 1920), "2k": (1440, 2560), "4k": (2160, 3840)},
    "square": {"720p": (720, 720), "1080p": (1080, 1080), "2k": (1440, 1440), "4k": (2160, 2160)},
    "landscape": {"720p": (1280, 720), "1080p": (1920, 1080), "2k": (2560, 1440), "4k": (3840, 2160)},
}


def even(x):
    return int(round(x / 2)) * 2


def out_size(fmt, resolution):
    key = "square" if fmt == "square" else "landscape" if fmt == "landscape" else "916"
    return SIZES[key].get(resolution, SIZES[key]["1080p"])


def ff_path(p: Path) -> str:
    """Escape path untuk argumen filter ffmpeg (C:\\x -> C\\:/x, apostrof di-escape)."""
    s = str(Path(p).resolve()).replace("\\", "/")
    return s.replace(":", "\\:").replace("'", "\\'")


def rel_filter_path(target: Path, base: Path) -> str:
    """Path relatif berslash maju untuk filter ffmpeg. Lain drive: pakai ff_path absolut."""
    try:
        rel = os.path.relpath(target, base).replace("\\", "/")
    except ValueError:
        return "'" + ff_path(target) + "'"
    if re.search(r"[\s'\\:,;\[\]=]", rel):
        return "'" + ff_path(target) + "'"
    return rel


def center_crop(src_w, src_h, ratio):
    """Kotak crop terbesar dengan rasio w/h tertentu, di tengah sumber."""
    if src_w / src_h > ratio:
        h = src_h
        w = even(h * ratio)
    else:
        w = src_w
        h = even(w / ratio)
    return w, h, even((src_w - w) / 2), even((src_h - h) / 2)


def _crop(box, W, H):
    w, h, x, y = box
    return f"crop={w}:{h}:{x}:{y},scale={W}:{H}:flags=lanczos,setsar=1"


def _layout_filter(seg, W, H, tag):
    """Filter untuk satu segmen."""
    if seg["kind"] == "fit-gameplay":
        return _fit_filter(W, H)
    if seg["kind"] in ("dual", "gaming"):
        top = seg.get("top", H // 2 // 2 * 2)
        filters = [
            _crop(box, W, height) if box else _fit_filter(W, height)
            for box, height in zip(seg["boxes"], (top, H - top))
        ]
        return (f"split=2[{tag}a][{tag}b];[{tag}a]{filters[0]}[{tag}ta];"
                f"[{tag}b]{filters[1]}[{tag}tb];[{tag}ta][{tag}tb]vstack=inputs=2")
    return _crop(seg["boxes"][0], W, H)


def _fit_filter(w, h, y=0.5, color="#000000"):
    return (f"scale={w}:{h}:force_original_aspect_ratio=decrease:force_divisible_by=2:flags=lanczos,"
            f"pad={w}:{h}:(ow-iw)/2:(oh-ih)*{y}:color={color},setsar=1")


def segments_graph(segs, W, H):
    """Gabungkan segmen berlayout beda dalam satu filter_complex -> [base]."""
    if len(segs) == 1:
        return f"[0:v]{_layout_filter(segs[0], W, H, 'q0')}[base]"
    n = len(segs)
    parts = [f"[0:v]split={n}" + "".join(f"[i{k}]" for k in range(n))]
    for k, sg in enumerate(segs):
        end = "" if k == n - 1 else f":end={sg['e']:.4f}"
        parts.append(f"[i{k}]trim=start={sg['s']:.4f}{end},setpts=PTS-STARTPTS,{_layout_filter(sg, W, H, f'q{k}')}[s{k}]")
    parts.append("".join(f"[s{k}]" for k in range(n)) + f"concat=n={n}:v=1:a=0,setsar=1[base]")
    return ";".join(parts)


def gameplay_avoid_facecam(bx, bw, fc, src_w, max_shift=0.12):
    """Geser crop gameplay (bawah) supaya kotak facecam tidak ikut terpotong di pinggirnya.

    Hanya bergeser kalau cukup kecil (<= 12% lebar sumber); kalau facecam ada di tengah, biarkan.
    """
    if not fc:
        return bx
    if fc.get("rect"):
        x0, x1 = fc["rect"][0] * src_w, fc["rect"][2] * src_w
    else:  # tepi kotak tidak ketemu: perkirakan lebar webcam sekitar 3x lebar wajah
        x0, x1 = (fc["cx"] - fc["w"] * 1.5) * src_w, (fc["cx"] + fc["w"] * 1.5) * src_w
    left, right = bx, bx + bw
    if x1 <= left or x0 >= right:
        return bx  # tidak beririsan
    limit = src_w * max_shift
    if (x0 + x1) / 2 > (left + right) / 2:   # facecam di sisi kanan crop: geser ke kiri
        shift = right - x0
        nb = bx - shift
    else:                                     # facecam di sisi kiri crop: geser ke kanan
        shift = x1 - left
        nb = bx + shift
    if shift > limit or nb < 0 or nb + bw > src_w:
        return bx
    return even(nb)


def _manual_crop_box(rect, ratio, src_w, src_h):
    """Ubah kotak manual ternormalisasi [x,y,w,h] (0..1) jadi piksel (w,h,x,y) berasio tepat."""
    rx = max(0.0, min(1.0, float(rect[0]))) * src_w
    ry = max(0.0, min(1.0, float(rect[1]))) * src_h
    rw = max(0.05, min(1.0, float(rect[2]))) * src_w
    rh = max(0.05, min(1.0, float(rect[3]))) * src_h
    rw = min(rw, src_w - rx)
    rh = min(rh, src_h - ry)
    cx, cy = rx + rw / 2, ry + rh / 2
    if rw / max(rh, 1.0) > ratio:
        h = rh
        w = h * ratio
    else:
        w = rw
        h = w / ratio
    return tracking._fit(w, h, cx - w / 2, cy - h / 2, src_w, src_h)


def manual_fill(sw, sh, ratio, opts):
    w, h, _, _ = center_crop(sw, sh, ratio)
    zoom = opts.get("zoom", 1)
    w, h = max(2, w / zoom), max(2, h / zoom)
    return tracking._fit(w, h, (sw - w) * opts.get("x", 0.5), (sh - h) * opts.get("y", 0.5), sw, sh)


def format_layout(fmt, src_w, src_h, W, H, gaming_split=0.40, analysis=None, gaming_crop=None, framing=None):
    """Koordinat crop (w,h,x,y) dan tinggi panel dalam piksel output untuk editor dan FFmpeg."""
    opts = framing or {}
    mode = opts.get("mode", "auto")
    if fmt == "blurbg916" or mode == "fit" or (fmt == "landscape" and mode == "auto"):
        kind = "blur" if (opts.get("background") or ("blur" if fmt == "blurbg916" else "black")) == "blur" else "fit"
        color = opts.get("color")
        if opts.get("background") != "solid" or not isinstance(color, str) or not re.fullmatch(r"#[0-9A-Fa-f]{6}", color):
            color = "#000000"
        return [{"s": 0.0, "e": 0.0, "kind": kind, "y": opts.get("y", 0.5), "color": color,
                 "blur": opts.get("blur", 24), "dim": opts.get("dim", 0.08)}]
    if fmt != "gaming916" and mode == "fill":
        box = manual_fill(src_w, src_h, W / H, opts)
        return [{"s": 0.0, "e": 0.0, "kind": "single", "boxes": [box]}]
    if fmt in ("face916", "square"):
        if analysis and analysis.get("shots"):
            segs = tracking.layout_segments(analysis, W / H, src_w, src_h, allow_dual=(fmt == "face916"))
        else:
            w, h, x, y = center_crop(src_w, src_h, W / H)
            segs = [{"s": 0.0, "e": 0.0, "kind": "single", "boxes": [(w, h, x, y)]}]
        if fmt == "face916" and analysis and opts.get("shots"):
            overrides = {(round(item["s"], 4), round(item["e"], 4)): item for item in opts["shots"]}
            for shot in segs:
                chosen = overrides.get((round(shot["s"], 4), round(shot["e"], 4)))
                if chosen:
                    shot.update(kind="single", boxes=[manual_fill(src_w, src_h, W / H, chosen)])
        return segs
    if fmt == "gaming916":
        gc = gaming_crop or {}
        manual = gc.get("mode") == "manual"
        ranges = (analysis or {}).get("facecams") if not manual else None
        if not ranges:
            ranges = [{"s": 0.0, "e": 0.0, "facecam": (analysis or {}).get("facecam")}]
        return [_gaming_layout(seg, src_w, src_h, W, H, gaming_split, gc) for seg in ranges]
    raise ValueError(f"format tidak dikenal: {fmt}")


def _gaming_layout(seg, sw, sh, W, H, split, gc):
    top_h = even(H * split)
    bot_h = H - top_h
    manual = gc.get("mode") == "manual"
    fc = seg["facecam"]
    if not manual and not fc and gc.get("no_facecam") == "fit":
        return {**seg, "kind": "fit-gameplay"}
    if manual and gc.get("facecam"):
        top = _manual_crop_box(gc["facecam"], W / top_h, sw, sh)
    elif fc:
        top = tracking.facecam_box(fc, W / top_h, sw, sh)
    else:
        w, h, _, _ = center_crop(sw, sh, W / top_h)
        w, h = max(2, even(w / 2)), max(2, even(h / 2))
        top = (w, h, even((sw - w) / 2), 0)

    if gc.get("gameplay_fit"):
        bottom = None
    elif manual and gc.get("gameplay"):
        bottom = _manual_crop_box(gc["gameplay"], W / bot_h, sw, sh)
    else:
        w, h, x, y = center_crop(sw, sh, W / bot_h)
        bottom = (w, h, gameplay_avoid_facecam(x, w, fc, sw), y)
    if gc.get("swap"):
        top, bottom, top_h = bottom, top, bot_h
    return {**seg, "kind": "gaming", "top": top_h, "boxes": [top, bottom]}


def video_graph(fmt, src_w, src_h, W, H, gaming_split=0.40, analysis=None, gaming_crop=None, framing=None):
    segs = format_layout(fmt, src_w, src_h, W, H, gaming_split, analysis, gaming_crop, framing)
    if segs[0]["kind"] not in ("fit", "blur"):
        pos = [(s["s"], s["e"], s["top"] / H if s["kind"] == "gaming"
                else 0.5 if s["kind"] == "dual" else None) for s in segs]
        return segments_graph(segs, W, H), pos
    fit = f"scale={W}:{H}:force_original_aspect_ratio=decrease:force_divisible_by=2:flags=lanczos"
    shot = segs[0]
    y = shot.get("y", 0.5)
    if shot["kind"] == "fit":
        return f"[0:v]{_fit_filter(W, H, y, shot['color'])}[base]", None
    if shot["kind"] == "blur":
        radius = min(shot["blur"], min(W, H) // 4)
        dim = shot["dim"]
        return (f"[0:v]split=2[bg][fg];"
                f"[bg]scale={W}:{H}:force_original_aspect_ratio=increase,crop={W}:{H},boxblur={radius}:2,drawbox=0:0:iw:ih:color=black@{dim}:t=fill[bgb];"
                f"[fg]{fit}[fgs];[bgb][fgs]overlay=(W-w)/2:(H-h)*{y},setsar=1[base]"), None




def parse_clip_segments(clip: dict) -> list[dict]:
    """Parse kolom clips.segments (JSON/list) menjadi daftar [{"s": float, "e": float, "note": str}, ...]."""
    import json
    raw = clip.get("segments")
    if isinstance(raw, str):
        try:
            raw = json.loads(raw or "[]")
        except ValueError:
            raw = []
    if not isinstance(raw, list):
        return []
    out = []
    for item in raw:
        try:
            if isinstance(item, dict):
                s, e = float(item["s"]), float(item["e"])
                note = str(item.get("note") or "")[:80].strip()
            elif isinstance(item, (list, tuple)) and len(item) >= 2:
                s, e = float(item[0]), float(item[1])
                note = ""
            else:
                continue
        except (KeyError, TypeError, ValueError):
            continue
        if s >= 0 and e - s >= 0.4:
            out.append({"s": round(s, 3), "e": round(e, 3), "note": note})
    return out


def clip_segments(clip: dict, source_dur: float | None = None) -> list[tuple[float, float]]:
    """Kembalikan daftar segmen sumber [(s, e), ...] untuk klip.

    - Kompilasi (segments tidak kosong): daftar potongan [(s1, e1), (s2, e2), ...].
      Jika hook_clip_on juga aktif (>=2 segmen), tambahkan teaser 5 dtk dari peak_s di awal bila belum di awal.
    - Normal: [(start_s, end_s)]
    - Hook 5 dtk di depan (hook_clip_on=1):
      [(h_start, h_end), (m_start, m_end)]
      = 5 detik momen viral/heatmap di awal, lalu sisa durasinya adalah momen tepat sebelum kejadian itu.
    """
    custom = parse_clip_segments(clip)
    if custom:
        max_e = max(x["e"] for x in custom)
        src_dur = float(source_dur) if source_dur and source_dur > 0 else max_e
        segs = []
        for x in custom:
            s = max(0.0, min(x["s"], src_dur))
            e = max(0.0, min(x["e"], src_dur))
            if e - s >= 0.4:
                segs.append((round(s, 3), round(e, 3)))
        if segs:
            if clip.get("hook_clip_on") and len(segs) >= 2:
                peak = clip.get("peak_s")
                if peak is not None:
                    pk = float(peak)
                    # jika peak berada di segmen selain segmen pertama, taruh teaser 5 dtk di depan
                    first_s, first_e = segs[0]
                    if not (first_s <= pk < first_e):
                        h_s = max(0.0, min(pk, max(0.0, src_dur - 2.5)))
                        h_e = min(src_dur, h_s + 5.0)
                        for ss, se in segs:
                            if ss <= pk < se:
                                h_e = min(se, h_s + 5.0)
                                break
                        if h_e - h_s >= 1.5:
                            segs = [(round(h_s, 3), round(h_e, 3)), *segs]
            return segs

    start, end = float(clip["start_s"]), float(clip["end_s"])
    total = max(3.0, end - start)
    if not clip.get("hook_clip_on") or total < 10.0:
        return [(start, end)]
    src_dur = float(source_dur) if source_dur and source_dur > end else end
    hook_dur = min(5.0, max(2.5, total * 0.25))
    main_dur = max(3.0, total - hook_dur)
    peak = clip.get("peak_s")
    if peak is None:
        peak = start + total * 0.65
    h_start = max(0.0, min(float(peak), max(0.0, src_dur - hook_dur)))
    h_end = min(src_dur, h_start + hook_dur)
    # bagian kedua = momen sebelum kejadian viral (mis. 25 dtk sebelum momen 5 dtk untuk klip 30 dtk)
    if h_start >= 3.0:
        m_end = h_start
        m_start = max(0.0, m_end - main_dur)
        if m_end - m_start < 3.0:
            m_start, m_end = start, min(src_dur, start + main_dur)
    else:
        m_start = start
        m_end = min(src_dur, start + main_dur)
    return [(round(h_start, 3), round(h_end, 3)), (round(m_start, 3), round(m_end, 3))]


_GPU_ENCODER_CACHE: list[str] | None = None


def detect_gpu_encoder() -> list[str] | None:
    """Deteksi encoder H.264 hardware yang benar-benar bekerja di perangkat (NVENC -> QSV -> AMF)."""
    global _GPU_ENCODER_CACHE
    if _GPU_ENCODER_CACHE is not None:
        return _GPU_ENCODER_CACHE or None
    import subprocess
    from config import NO_WINDOW
    candidates = [
        (["-c:v", "h264_nvenc", "-preset", "p4", "-rc", "vbr", "-cq", "20", "-b:v", "0"], "h264_nvenc"),
        (["-c:v", "h264_qsv", "-preset", "fast", "-global_quality", "21"], "h264_qsv"),
        (["-c:v", "h264_amf", "-quality", "balanced", "-rc", "cqp", "-qp_i", "20", "-qp_p", "20"], "h264_amf"),
    ]
    for args, name in candidates:
        try:
            r = subprocess.run(
                [str(FFMPEG), "-hide_banner", "-loglevel", "error", "-f", "lavfi", "-i", "color=black:s=256x256:d=0.1",
                 "-frames:v", "1", *args, "-f", "null", "-"],
                capture_output=True, timeout=8, creationflags=NO_WINDOW,
            )
            if r.returncode == 0:
                _GPU_ENCODER_CACHE = args
                return args
        except Exception:  # noqa: BLE001
            continue
    _GPU_ENCODER_CACHE = []
    return None


def _render_settings() -> dict:
    try:
        import db
        return db.get_settings()
    except Exception:  # noqa: BLE001
        return {}


def _wm_xy_expr(pos: str, fx: float, fy: float, size: float, W: int) -> tuple[str, str]:
    m = round(W * 0.03)
    if pos != "custom":
        ox = f"{m}" if pos in ("tl", "bl") else f"W-w-{m}"
        oy = f"{m}" if pos in ("tl", "tr") else f"H-h-{m}"
        return ox, oy
    if size > 1.0:
        return f"round((W-w)/2+W*({fx:.4f}-0.5))", f"round((H-h)/2+H*({fy:.4f}-0.5))"
    return f"round((W-w)*{fx:.4f})", f"round((H-h)*{fy:.4f})"


def _active_watermark_items(wm: dict) -> list[dict]:
    if wm.get("mode") != "image":
        return []
    slots = wm.get("slots")
    items = []
    if isinstance(slots, list) and slots:
        for sl in slots[:3]:
            img = sl.get("image") or ""
            if sl.get("enabled", True) and img and Path(img).is_file():
                pos = wm.get("position", "custom") if sl.get("id") == 1 else "custom"
                items.append({
                    "image": img, "size": float(sl.get("size", 0.18)),
                    "opacity": float(sl.get("opacity", 0.85)),
                    "position": pos, "x": float(sl.get("x", 0.94)), "y": float(sl.get("y", 0.04)),
                })
        return items
    if wm.get("image") and Path(wm["image"]).is_file():
        return [{
            "image": wm["image"], "size": float(wm.get("size", 0.18)),
            "opacity": float(wm.get("opacity", 0.85)),
            "position": wm.get("position", "tr"), "x": float(wm.get("x", 0.94)), "y": float(wm.get("y", 0.04)),
        }]
    return []


def _watermark_overlay(graph: str, wm_idx: int, W: int, H: int, wm: dict) -> tuple[str, str, list, int]:
    items = _active_watermark_items(wm)
    if not items:
        return graph, "base", [], wm_idx
    cur_lbl = "base"
    extra: list = []
    for k, it in enumerate(items):
        sz = max(0.05, min(1.50, it["size"]))
        ww = max(2, even(W * sz))
        op = max(0.05, min(1.0, it["opacity"]))
        fx = max(0.0, min(1.0, it["x"]))
        fy = max(0.0, min(1.0, it["y"]))
        ox, oy = _wm_xy_expr(it["position"], fx, fy, sz, W)
        nxt_lbl = f"basew{k}"
        graph += (f";[{wm_idx}:v]scale={ww}:-2:flags=lanczos,format=rgba,colorchannelmixer=aa={op:.2f}[wm{k}];"
                  f"[{cur_lbl}][wm{k}]overlay={ox}:{oy}:format=auto[{nxt_lbl}]")
        extra.extend(["-loop", "1", "-i", str(it["image"])])
        cur_lbl = nxt_lbl
        wm_idx += 1
    return graph, cur_lbl, extra, wm_idx


def _ass_overlay(graph: str, base_label: str, out_lbl: str, clip: dict, words, W: int, H: int,
                 work: Path, style, wm: dict, cap_pos, segs, overrides: dict, word_styles: dict,
                 sub_engine: str, sub_theme: str, subs_in_ass: bool, censor_on: bool, preview: bool,
                 sub_motion: str = "kacaunk_duo_alt") -> str:
    ass = work / ("captions.ass" if preview else f"clip_{clip['id']}.ass")
    ass.write_text(
        build_ass(words, float(clip["start_s"]), float(clip["end_s"]), W, H, style=style, overrides=overrides,
                  positions=cap_pos, subtitles=subs_in_ass, title=(clip.get("hook_title") if clip.get("title_overlay") else None),
                  title_y=(0.06 if clip["format"] == "gaming916" else 0.10),
                  watermark_text=(wm.get("text", "").strip() if wm.get("mode") == "text" else ""),
                  watermark_pos=wm.get("position", "tr"), watermark_opacity=float(wm.get("opacity", 0.85)),
                  segments=segs, word_styles=word_styles, theme_id=(sub_theme if sub_engine == "ass_v2" else None),
                  censor_enabled=censor_on, sub_pos=_json_obj(clip.get("sub_pos")), motion_preset=sub_motion),
        encoding="utf-8",
    )
    fontsdir = f":fontsdir={rel_filter_path(FONTS, work)}" if FONTS.exists() else ""
    return graph + f";[{base_label}]ass={ass.name}{fontsdir}[{out_lbl}]"


def _gloss_overlay(graph: str, base_label: str, next_idx: int, words, segs, W: int, H: int, work: Path,
                   sub_theme: str, overrides: dict, word_styles: dict, cap_pos, style, censor_on: bool,
                   preview: bool, preview_t, motion_preset: str = "kacaunk_duo_alt",
                   word_timings: dict | None = None, sub_pos: dict | None = None,
                   word_speakers: dict | None = None, speaker_sub_mode: str = "off",
                   seg_offsets: list[float] | None = None):
    import subtitle_v2
    roi = {} if not preview else None
    ov_path, beep_windows = subtitle_v2.build_gloss_overlay_concat(
        words, segs, W, H, work, sub_theme, overrides=overrides, word_styles=word_styles,
        positions=cap_pos, style_pos_y=float((style or {}).get("position_y", 0.70)),
        censor_enabled=censor_on, preview_t=(preview_t if preview else None),
        motion_preset=motion_preset, word_timings=word_timings, sub_pos=sub_pos, roi_out=roi,
        word_speakers=word_speakers, speaker_sub_mode=speaker_sub_mode, seg_offsets=seg_offsets,
    )
    ox, oy = (int(roi.get("x", 0)), int(roi.get("y", 0))) if roi else (0, 0)
    is_concat = ov_path.suffix.lower() == ".txt"
    extra = ["-f", "concat", "-safe", "0", "-i", str(ov_path)] if (not preview and is_concat) else ["-i", str(ov_path)]
    graph += f";[{base_label}][{next_idx}:v]overlay={ox}:{oy}:format=auto{'' if preview else ':eof_action=pass'}[v]"
    return graph, extra, beep_windows


def _clip_flag(clip: dict, st_global: dict, key: str, default: bool = False) -> bool:
    val = clip.get(key)
    return bool(val) if val is not None else bool(st_global.get(key, default))


def _json_obj(raw) -> dict:
    if isinstance(raw, dict):
        return dict(raw)
    if not raw:
        return {}
    try:
        parsed = json.loads(raw)
        return parsed if isinstance(parsed, dict) else {}
    except (ValueError, TypeError):
        return {}


def _overlay_config(clip: dict, wm: dict, st_global: dict) -> dict:
    subs = bool(clip.get("subtitle_on", 1))
    sub_engine = clip.get("subtitle_engine") or st_global.get("subtitle_engine") or "gloss_v2"
    use_gloss = subs and sub_engine == "gloss_v2"
    need_ass = (subs and not use_gloss) or bool(clip.get("title_overlay") and clip.get("hook_title")) or (wm.get("mode") == "text" and bool(wm.get("text", "").strip()))
    return {
        "subs": subs, "sub_engine": sub_engine, "use_gloss": use_gloss, "need_ass": need_ass,
        "sub_theme": clip.get("subtitle_theme") or st_global.get("subtitle_theme") or "kacaunk",
        "sub_motion": clip.get("subtitle_motion") or st_global.get("subtitle_motion") or "kacaunk_duo_alt",
        "vfx_flash": _clip_flag(clip, st_global, "vfx_peak_flash", False),
        "vfx_sfx": _clip_flag(clip, st_global, "vfx_sfx_hits", False),
        "censor_on": bool(st_global.get("censor_beep", True)),
        "word_styles": _json_obj(clip.get("word_styles")),
        "word_timings": _json_obj(clip.get("word_timings")),
        "sub_pos": _json_obj(clip.get("sub_pos")),
        "overrides": _json_obj(clip.get("caption_overrides")),
        "word_speakers": _json_obj(clip.get("word_speakers")),
        "speaker_sub_mode": clip.get("speaker_sub_mode") or st_global.get("speaker_sub_mode") or "off",
    }


def _gaming_caption_positions(clip: dict, cap_pos, theme_id: str):
    if not cap_pos or clip.get("format") != "gaming916":
        return cap_pos
    gc = _json_obj(clip.get("gaming_crop"))
    if gc.get("placement") == "pip":
        return cap_pos
    import subtitle_v2
    th = subtitle_v2.load_theme(theme_id)
    off = float((th.get("layout") or {}).get("gamingSplitOffset", 0.08))
    swap = bool(gc.get("swap"))
    return [
        (ps, pe, (max(0.12, round(py - off, 4)) if swap else min(0.88, round(py + off, 4))) if py is not None else None)
        for ps, pe, py in cap_pos
    ]


def overlay_graph(graph, wm_idx, clip, words, W, H, work, style, watermark, cap_pos, segs, preview=False, preview_t=None,
                  seg_offsets: list[float] | None = None):
    import subtitle_v2
    import vfx_polish

    wm = watermark or {}
    cfg = _overlay_config(clip, wm, _render_settings())
    cap_pos_eff = _gaming_caption_positions(clip, cap_pos, cfg["sub_theme"])
    graph, base_label, extra_inputs, next_idx = _watermark_overlay(graph, wm_idx, W, H, wm)
    beep_windows: list[tuple[float, float]] = []

    if not preview and cfg["vfx_flash"]:
        peak_t = vfx_polish.map_peak_to_output(clip, segs)
        vf, base_label = vfx_polish.build_peak_flash_filter(base_label, "basevfx", peak_t, W, H)
        graph += vf

    if cfg["need_ass"]:
        out_lbl = "baseass" if cfg["use_gloss"] else "v"
        subs_ass = cfg["subs"] and not cfg["use_gloss"]
        graph = _ass_overlay(graph, base_label, out_lbl, clip, words, W, H, work, style, wm, cap_pos_eff, segs,
                             cfg["overrides"], cfg["word_styles"], cfg["sub_engine"], cfg["sub_theme"],
                             subs_ass, cfg["censor_on"], preview, sub_motion=cfg["sub_motion"])
        base_label = out_lbl
        if subs_ass and cfg["censor_on"]:
            th_ass = subtitle_v2.load_theme(cfg["sub_theme"])
            _, beep_windows, _ = subtitle_v2.collect_words(
                words, segs, cfg["overrides"], int((th_ass.get("timing") or {}).get("maxWordsPerChunk", 4)), th_ass, True,
                seg_offsets=seg_offsets, preset=cfg["sub_motion"], width=W, height=H, sub_pos=cfg["sub_pos"],
            )

    if cfg["use_gloss"]:
        graph, gloss_in, beep_windows = _gloss_overlay(graph, base_label, next_idx, words, segs, W, H, work,
                                                       cfg["sub_theme"], cfg["overrides"], cfg["word_styles"],
                                                       cap_pos_eff, style, cfg["censor_on"], preview, preview_t,
                                                       motion_preset=cfg["sub_motion"],
                                                       word_timings=cfg["word_timings"], sub_pos=cfg["sub_pos"],
                                                       word_speakers=cfg["word_speakers"],
                                                       speaker_sub_mode=cfg["speaker_sub_mode"],
                                                       seg_offsets=seg_offsets)
        extra_inputs.extend(gloss_in)
    elif not cfg["need_ass"]:
        graph += f";[{base_label}]null[v]"

    return graph, extra_inputs, beep_windows


def _pip_boxes(src_w: int, src_h: int, W: int, H: int, gc: dict, analysis) -> tuple[tuple | None, tuple]:
    """Kembalikan (gameplay_box_or_None, facecam_box) untuk mode Gaming Floating PiP."""
    manual = gc.get("mode") == "manual"
    fc = (analysis or {}).get("facecam")
    shape = gc.get("pip_shape") or "rect"
    fc_ratio = 1.0 if shape in ("square", "circle") else (16.0 / 9.0)
    if manual and gc.get("facecam"):
        fc_box = _manual_crop_box(gc["facecam"], fc_ratio, src_w, src_h)
    elif fc:
        fc_box = tracking.facecam_box(fc, fc_ratio, src_w, src_h)
    else:
        w, h, _, _ = center_crop(src_w, src_h, fc_ratio)
        w, h = max(2, even(w * 0.45)), max(2, even(h * 0.45))
        fc_box = (w, h, even(src_w - w), 0)

    if gc.get("gameplay_fit"):
        gp_box = None
    elif manual and gc.get("gameplay"):
        gp_box = _manual_crop_box(gc["gameplay"], W / H, src_w, src_h)
    else:
        w, h, x, y = center_crop(src_w, src_h, W / H)
        gp_box = (w, h, gameplay_avoid_facecam(x, w, fc, src_w), y)
    return gp_box, fc_box


def _build_pip_video_graph(src_w: int, src_h: int, W: int, H: int, gc: dict, analysis,
                           base_in: str, next_idx: int, work: Path) -> tuple[str, list, int]:
    import facecam_pip
    gp_box, fc_box = _pip_boxes(src_w, src_h, W, H, gc, analysis)
    bg_filt = _crop(gp_box, W, H) if gp_box else _fit_filter(W, H)
    g = f"[{base_in}]split=2[pipbgsrc][pipfcsrc];[pipbgsrc]{bg_filt}[pipbg]"
    g, out_lbl, extra, next_idx = facecam_pip.build_pip_filter(g, "pipbg", "pipfcsrc", next_idx, fc_box, W, H, gc, work)
    g += f";[{out_lbl}]null[base]"
    return g, extra, next_idx


def _apply_audio_post(graph: str, audio_map: str, beep_windows: list[tuple[float, float]], dur: float,
                      st_global: dict, sfx_idx: int | None = None) -> tuple[str, str]:
    import subtitle_v2
    cur_in = f"[{audio_map}]" if not audio_map.startswith("[") else audio_map
    changed = False
    if st_global.get("censor_beep", True) and beep_windows:
        bf, cur_in = subtitle_v2.build_beep_audio_filter(cur_in, beep_windows, dur)
        graph += bf
        changed = True
    if sfx_idx is not None:
        graph += f";{cur_in}[{sfx_idx}:a]amix=inputs=2:duration=first:normalize=0[asfx]"
        cur_in = "[asfx]"
        changed = True
    if st_global.get("audio_loudnorm", True):
        graph += f";{cur_in}loudnorm=I=-14:TP=-1.5:LRA=11[anorm]"
        cur_in = "[anorm]"
        changed = True
    return graph, (cur_in if changed else audio_map)


SCENE_TRANSITIONS = {"cut", "fade", "fadeblack", "fadewhite", "slideleft", "smoothup", "zoomin", "wipeleft"}


def segment_timeline_offsets(segs: list[tuple[float, float]], transition: str = "cut",
                             trans_s: float = 0.35) -> tuple[list[float], float, float]:
    """Hitung offset mulai tiap segmen, total durasi output, & durasi xfade efektif (kompensasi overlap subtitle)."""
    if not segs:
        return [], 0.0, 0.0
    durs = [max(0.2, se - ss) for ss, se in segs]
    tr = (transition or "cut").strip().lower()
    use_xf = len(segs) >= 2 and tr in SCENE_TRANSITIONS and tr != "cut"
    td = round(max(0.10, min(float(trans_s or 0.35), 0.80, min(durs) * 0.35)), 3) if use_xf else 0.0
    offsets = [0.0]
    for k in range(1, len(segs)):
        offsets.append(round(max(0.0, offsets[-1] + durs[k - 1] - td), 4))
    total = round(offsets[-1] + durs[-1], 4)
    return offsets, total, td


def _build_xfade_prefix(n: int, tr: str, td: float, offsets: list[float]) -> str:
    pre = []
    for k in range(n):
        pre.append(f"[{k}:v]setpts=PTS-STARTPTS,fps=30,format=yuv420p[sv{k}]")
        pre.append(f"[{k}:a:0]aformat=sample_fmts=fltp:sample_rates=48000:channel_layouts=stereo,asetpts=PTS-STARTPTS[sa{k}]")
    chain, cur_v, cur_a = [], "sv0", "sa0"
    for k in range(1, n):
        nv = "rawv" if k == n - 1 else f"xv{k}"
        na = "aout" if k == n - 1 else f"xa{k}"
        chain.append(f"[{cur_v}][sv{k}]xfade=transition={tr}:duration={td:.3f}:offset={offsets[k]:.3f}[{nv}]")
        chain.append(f"[{cur_a}][sa{k}]acrossfade=d={td:.3f}:c1=tri:c2=tri[{na}]")
        cur_v, cur_a = nv, na
    return ";".join(pre + chain) + ";"


def _build_concat_prefix(segs: list[tuple[float, float]]) -> str:
    pre, concat_in, n = [], [], len(segs)
    for k, (ss, se) in enumerate(segs):
        d = max(0.2, se - ss)
        pre.append(f"[{k}:v]setpts=PTS-STARTPTS[sv{k}]")
        af = ["asetpts=PTS-STARTPTS"]
        if d > 0.08 and k > 0:
            af.append("afade=t=in:st=0:d=0.02")
        if d > 0.08 and k < n - 1:
            af.append(f"afade=t=out:st={max(0.0, d - 0.02):.3f}:d=0.02")
        pre.append(f"[{k}:a:0]{','.join(af)}[sa{k}]")
        concat_in.append(f"[sv{k}][sa{k}]")
    return ";".join(pre) + ";" + "".join(concat_in) + f"concat=n={n}:v=1:a=1[rawv][aout];"


def _prepare_segment_inputs(src: Path, segs: list[tuple[float, float]],
                            transition: str = "cut", trans_s: float = 0.35) -> tuple[list, str, str, int, str]:
    if len(segs) < 2:
        ss, se = segs[0]
        return ["-ss", f"{ss:.3f}", "-t", f"{max(0.2, se - ss):.3f}", "-i", src], "", "0:a:0", 1, "0:v"
    offsets, _, td = segment_timeline_offsets(segs, transition, trans_s)
    tr = (transition or "cut").strip().lower()
    input_args = []
    for ss, se in segs:
        input_args.extend(["-ss", f"{ss:.3f}", "-t", f"{max(0.2, se - ss):.3f}", "-i", src])
    prefix = _build_xfade_prefix(len(segs), tr, td, offsets) if (td > 0.0 and tr in SCENE_TRANSITIONS and tr != "cut") else _build_concat_prefix(segs)
    return input_args, prefix, "[aout]", len(segs), "rawv"


def _post_render_extras(src: Path, clip: dict, out_path: Path, work: Path, job, W: int, H: int,
                        dur: float, fmt: str, watermark, st_global: dict) -> Path:
    outro_cfg = dict(st_global.get("outro") or {})
    if _clip_flag(clip, {"outro_on": bool(outro_cfg.get("enabled", False))}, "outro_on", False):
        import outro_engine
        vcodec = (detect_gpu_encoder() if bool(st_global.get("gpu_encode", True)) else None) or ["-c:v", "libx264", "-preset", "veryfast", "-crf", "19"]
        wm_img = Path(watermark["image"]) if (watermark and watermark.get("image")) else None
        outro_engine.append_outro_transition(out_path, W, H, dur, outro_cfg, wm_img, work, job, vcodec)

    thumb = work / f"thumb_{clip['id']}.jpg"
    job.run([FFMPEG, "-hide_banner", "-y", "-ss", f"{min(1.5, dur / 2):.2f}", "-i", out_path,
             "-frames:v", "1", "-vf", "scale=360:-2", "-q:v", "4", thumb])
    try:
        import thumbnail
        thumbnail.generate_thumbnail(
            src, clip, out_path.with_name(out_path.stem + "_thumbnail.png"),
            template="auto", ratio=("169" if fmt == "landscape" else "916"),
            theme_id=clip.get("subtitle_theme") or st_global.get("subtitle_theme") or "kacaunk",
            title=None,
        )
    except Exception:  # noqa: BLE001
        pass
    return thumb


def _ensure_clip_word_speakers(src: Path, clip: dict, words, segs, st_global: dict, job) -> dict:
    mode = clip.get("speaker_sub_mode") or st_global.get("speaker_sub_mode") or "off"
    if mode == "off" or _json_obj(clip.get("word_speakers")):
        return clip
    try:
        import db
        import speaker_classifier
        # Audit §5: Dilarang memanggil LLM diam-diam saat background render; gunakan akustik lokal cepat.
        res = speaker_classifier.classify_clip_speakers(
            src, segs, words, use_llm=False, job=job,
        )
        ws_map = res.get("word_speakers") or {}
        if ws_map:
            ws_json = json.dumps(ws_map, ensure_ascii=False)
            clip = {**clip, "word_speakers": ws_json, "speaker_sub_mode": mode}
            if clip.get("id"):
                db.update("clips", clip["id"], {"word_speakers": ws_json})
    except Exception:  # noqa: BLE001
        pass
    return clip


def render_clip(src: Path, src_w, src_h, clip: dict, words, out_path: Path, work: Path, job, style=None,
                analysis=None, watermark=None, on_progress=None, source_dur=None):
    """watermark: {"mode": "off|text|image", "text", "image" (path), "slots": [...], "position", "opacity", "size"}"""
    import facecam_pip
    st_global = _render_settings()
    fmt = clip["format"]
    W, H = out_size(fmt, clip["resolution"])
    gc = _json_obj(clip.get("gaming_crop"))
    segs = clip_segments(clip, source_dur)
    clip = _ensure_clip_word_speakers(src, clip, words, segs, st_global, job)
    framing = _json_obj(clip.get("format_options")).get(fmt)
    scene_tr = (clip.get("scene_transition") or "cut").strip().lower()
    scene_tr_s = float(clip.get("scene_transition_s") or 0.35)
    seg_offsets, dur, _ = segment_timeline_offsets(segs, scene_tr, scene_tr_s)

    input_args, prefix, audio_map, wm_idx, base_in = _prepare_segment_inputs(src, segs, scene_tr, scene_tr_s)
    pip_extra: list = []
    if facecam_pip.is_pip_mode(fmt, gc):
        graph, pip_extra, wm_idx = _build_pip_video_graph(src_w, src_h, W, H, gc, analysis, base_in, wm_idx, work)
        graph = prefix + graph.replace(f"[{base_in}]", f"[{base_in}]scale={src_w}:{src_h},setsar=1,", 1)
        cap_pos = None
    else:
        graph, cap_pos = video_graph(fmt, src_w, src_h, W, H, clip.get("gaming_split", 0.40), analysis, gc, framing)
        graph = prefix + graph.replace("[0:v]", f"[{base_in}]scale={src_w}:{src_h},setsar=1,", 1)

    graph, extra_inputs, beep_windows = overlay_graph(
        graph, wm_idx, clip, words, W, H, work, style, watermark, cap_pos, segs, seg_offsets=seg_offsets
    )
    extra_inputs = [*pip_extra, *extra_inputs]
    sfx_idx = None
    if _clip_flag(clip, st_global, "vfx_sfx_hits", False):
        import vfx_polish
        sfx_wav = vfx_polish.build_sfx_track(work, dur, vfx_polish.map_peak_to_output(clip, segs))
        if sfx_wav is not None:
            sfx_idx = sum(1 for a in (*input_args, *extra_inputs) if a == "-i")
            extra_inputs = [*extra_inputs, "-i", str(sfx_wav)]
    graph, audio_map = _apply_audio_post(graph, audio_map, beep_windows, dur, st_global, sfx_idx=sfx_idx)

    tmp = out_path.with_name(out_path.stem + ".part.mp4")
    try:
        _encode(job, input_args, dur, graph, audio_map, tmp, work, extra_inputs, on_progress, use_gpu=bool(st_global.get("gpu_encode", True)))
    except BaseException:
        tmp.unlink(missing_ok=True)
        raise
    os.replace(tmp, out_path)
    return _post_render_extras(src, clip, out_path, work, job, W, H, dur, fmt, watermark, st_global)


def render_preview(src, src_w, src_h, clip, words, timestamp, work, job, style, analysis, watermark, source_dur):
    """Render satu frame pada timestamp output dengan subtitle v2/ASS dan watermark ekspor."""
    import json

    W, H = out_size(clip["format"], clip["resolution"])
    fmt = clip["format"]
    gc = _json_obj(clip.get("gaming_crop"))
    split = clip.get("gaming_split", 0.40)
    segs = clip_segments(clip, source_dur)
    seg_offsets, tot_dur, _ = segment_timeline_offsets(
        segs, clip.get("scene_transition") or "cut", float(clip.get("scene_transition_s") or 0.35)
    )
    timestamp = max(0.0, min(timestamp, max(0.05, tot_dur - 0.05)))
    source_time = segs[0][0]
    for si, (ss, se) in enumerate(segs):
        off_s = seg_offsets[si]
        if timestamp <= off_s + (se - ss) or si == len(segs) - 1:
            source_time = ss + max(0.0, min(se - ss, timestamp - off_s))
            break

    import facecam_pip
    framing = _json_obj(clip.get("format_options")).get(fmt)
    source = f"scale={src_w}:{src_h},setsar=1,setpts=PTS-STARTPTS+{timestamp:.6f}/TB"
    pip_extra: list = []
    wm_idx = 1
    if facecam_pip.is_pip_mode(fmt, gc):
        graph, pip_extra, wm_idx = _build_pip_video_graph(src_w, src_h, W, H, gc, analysis, "0:v", 1, work)
        graph = graph.replace("[0:v]", f"[0:v]{source},", 1)
        cap_pos = None
    else:
        graph, cap_pos = video_graph(fmt, src_w, src_h, W, H, split, analysis, gc, framing)
        shots = format_layout(fmt, src_w, src_h, W, H, split, analysis, gc, framing)
        if len(shots) > 1:
            shot = next((s for s in shots if timestamp < s["e"]), shots[-1])
            graph = segments_graph([shot], W, H)
        graph = graph.replace("[0:v]", f"[0:v]{source},", 1)
    graph, extra, _ = overlay_graph(
        graph, wm_idx, clip, words, W, H, work, style, watermark, cap_pos, segs,
        preview=True, preview_t=timestamp, seg_offsets=seg_offsets,
    )
    extra = [*pip_extra, *extra]
    out = work / "preview.jpg"
    preview_cmd = [
        FFMPEG, "-hide_banner", "-loglevel", "error", "-ss", f"{source_time:.6f}", "-i", src, *extra,
        "-filter_complex", graph, "-map", "[v]", "-frames:v", "1", "-q:v", "2", out,
    ]
    import hardware_profile as hp
    if hp.is_cloud_cpu():
        import resource_manager
        with resource_manager.acquire("cpu_heavy", "render_preview", timeout_s=60.0):
            job.run(preview_cmd, cwd=work, timeout=25)
    else:
        job.run(preview_cmd, cwd=work, timeout=25)
    return out.read_bytes()


def _cpu_encode_args() -> list[str]:
    import hardware_profile as hp
    d = hp.defaults()
    preset = str(d.get("x264_preset") or "veryfast")
    crf = str(int(d.get("x264_crf") or 19))
    args = ["-c:v", "libx264", "-preset", preset, "-crf", crf]
    threads = int(d.get("x264_threads") or 0)
    if threads > 0:
        args.extend(["-threads", str(threads)])
    return args


def _encode(job, input_args, dur, graph, audio_map, tmp, work, extra_inputs=(), on_progress=None, use_gpu=True):
    import hardware_profile as hp
    import resource_manager
    cloud = hp.is_cloud_cpu()
    resource_manager.require_disk_space(tmp, 1500 if cloud else 512, "Render video FFmpeg")
    allow_gpu = bool(use_gpu) and (not cloud) and bool(hp.defaults().get("gpu_encode", True))
    vcodec = detect_gpu_encoder() if allow_gpu else None
    cpu_args = _cpu_encode_args()
    chosen = vcodec or cpu_args
    cmd = [
        FFMPEG, "-hide_banner", "-nostats", "-progress", "pipe:1", "-y", *input_args, *extra_inputs,
        "-filter_complex", graph, "-map", "[v]", "-map", audio_map, "-shortest",
        *chosen, "-pix_fmt", "yuv420p",
        "-c:a", "aac", "-b:a", "160k", "-movflags", "+faststart", tmp,
    ]
    if vcodec is None:
        if cloud:
            resource_manager.require_ram(450, "Render video FFmpeg")
            with resource_manager.acquire("cpu_heavy", "x264_render", timeout_s=1800.0):
                job.run(cmd, cwd=work, on_progress=on_progress, total_s=dur)
        else:
            job.run(cmd, cwd=work, on_progress=on_progress, total_s=dur)
        return
    try:
        with resource_manager.acquire("gpu_compute", "nvenc_render", evict_llm=True, timeout_s=300.0):
            job.run(cmd, cwd=work, on_progress=on_progress, total_s=dur)
    except Exception:
        # Fallback mulus ke CPU libx264 jika GPU encoder gagal pada resolusi/driver tertentu
        fallback_cmd = [
            FFMPEG, "-hide_banner", "-nostats", "-progress", "pipe:1", "-y", *input_args, *extra_inputs,
            "-filter_complex", graph, "-map", "[v]", "-map", audio_map, "-shortest",
            *cpu_args, "-pix_fmt", "yuv420p",
            "-c:a", "aac", "-b:a", "160k", "-movflags", "+faststart", tmp,
        ]
        job.run(fallback_cmd, cwd=work, on_progress=on_progress, total_s=dur)
