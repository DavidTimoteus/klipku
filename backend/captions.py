"""Caption word-by-word sebagai file ASS (satu sumber untuk render).

Kata dikelompokkan per 1-3 kata. Kata yang sedang diucapkan diberi warna highlight.
"""
import re

DEFAULT_STYLE = {
    "font_family": "Arial",
    "font_size": 82,           # pada tinggi 1920; diskalakan ke resolusi output
    "color": "#FFFFFF",
    "highlight_color": "#FFD400",
    "outline_color": "#000000",
    "outline_px": 6,
    "bold": 1,
    "uppercase": 1,
    "words_per_line": 3,
    "position_y": 0.70,
}


def ass_color(hex_):
    h = hex_.lstrip("#")
    r, g, b = h[0:2], h[2:4], h[4:6]
    return f"&H00{b}{g}{r}".upper()


def ass_time(t):
    t = max(0.0, t)
    cs = int(round(t * 100))
    return f"{cs // 360000}:{(cs // 6000) % 60:02d}:{(cs // 100) % 60:02d}.{cs % 100:02d}"


def clean(text):
    return text.replace("\\", "").replace("{", "(").replace("}", ")").replace("\n", " ")


def group_words(words, max_words):
    groups, cur = [], []
    for i, w in enumerate(words):
        cur.append(w)
        nxt = words[i + 1] if i + 1 < len(words) else None
        brk = (
            len(cur) >= max_words
            or re.search(r"[.,?!…;:]$", w["t"])
            or (nxt is not None and nxt["s"] - w["e"] > 0.5)
            or nxt is None
        )
        if brk:
            groups.append(cur)
            cur = []
    return groups


def _format_ass_word(x: dict, is_active: bool, st: dict, base: str, hi: str, size: int,
                     word_styles: dict, theme: dict | None, motion_preset: str | None = None) -> str:
    txt = clean(x["t"])
    ws = (word_styles or {}).get(str(x.get("orig_idx", ""))) or {}
    if not ws and not theme:
        shown = txt.upper() if st["uppercase"] else txt
        return f"{{\\c{hi}}}{shown}{{\\c{base}}}" if is_active else shown
    import subtitle_v2
    th = theme or subtitle_v2.load_theme()
    vis = subtitle_v2.resolve_word_visual(x, is_active, th, word_styles or {})
    shown = txt.upper() if (vis["uppercase"] if theme else (vis["uppercase"] or (st["uppercase"] and not ws))) else txt
    col = ass_color(vis["stops"][1])
    scol = ass_color(vis["stroke_color"])
    wsize = max(16, round(size * vis["scale"]))
    tags = f"\\c{col}\\3c{scol}"
    if wsize != size:
        tags += f"\\fs{wsize}"
    if is_active:
        if motion_preset == "kacaunk_ori_1line":
            tags += "\\t(0,100,\\fscx114\\fscy114)\\t(100,200,\\fscx107\\fscy107)"
        else:
            tags += "\\t(0,120,\\fscx107\\fscy107)\\t(120,240,\\fscx100\\fscy100)"
    return f"{{{tags}}}{shown}{{\\rCap}}"


def _ass_word_sep(word_gap: float | None, size: int) -> str:
    """Bangun pemisah spasi antar-kata ASS yang skalanya mengikuti word_gap."""
    try:
        wg = max(0.30, min(2.40, float(word_gap if word_gap is not None else 1.0)))
    except (TypeError, ValueError):
        wg = 1.0
    if abs(wg - 1.0) < 0.04:
        return " "
    sp_fs = max(4, min(320, round(size * wg)))
    return f"{{\\fs{sp_fs}}} {{\\rCap}}"


def _build_cap_style(theme: dict | None, st: dict, font_name: str, size: int, base: str, out_col: str,
                     bold_flag: int, italic_flag: int, outline: int, shad_px: int) -> str:
    if not theme and st.get("box"):
        return (f"Style: Cap,{font_name},{size},{base},{base},{out_col},"
                f"&H00000000,{bold_flag},{italic_flag},0,0,100,100,0,0,3,{outline},0,5,40,40,0,1\n")
    return (f"Style: Cap,{font_name},{size},{base},{base},{out_col},"
            f"&H80000000,{bold_flag},{italic_flag},0,0,100,100,0,0,1,{outline},{shad_px},"
            "5,40,40,0,1\n")


def _ass_y_at(t: float, positions, height: int, default_y: float, sub_pos: dict | None) -> int:
    if sub_pos and sub_pos.get("y") is not None:
        return round(height * max(0.08, min(0.94, float(sub_pos["y"]))))
    yy = None
    for k, (ps, pe, py) in enumerate(positions or []):
        last = k == len(positions) - 1
        if ps <= t and (t < pe or last or pe <= ps):
            yy = py
            break
    return round(height * (yy if yy is not None else default_y))


def _ass_dialogue_lines(words, segs, overrides, width: int, height: int, st: dict, base: str, hi: str,
                        size: int, word_styles, theme, censor_enabled: bool, positions, sub_pos,
                        motion_preset: str) -> list[str]:
    import subtitle_v2
    out, offset = [], 0.0
    sep = _ass_word_sep((sub_pos or {}).get("word_gap"), size)
    max_w = (subtitle_v2._resolve_layout_cfg(sub_pos, motion_preset, int(theme["timing"].get("maxWordsPerChunk", 4)))["max_words"]
             if theme else max(1, int(st["words_per_line"] or 3)))
    wfn, mlw, wg_px = subtitle_v2._make_line_budget_helper(theme, width, height, sub_pos, 1, motion_preset) if theme else (None, 0, 0)
    for seg_s, seg_e in segs:
        seg_dur = max(0.0, seg_e - seg_s)
        sel = [
            {"orig_idx": idx, "t": overrides.get(str(idx), w["t"]).strip(),
             "s": offset + (max(w["s"], seg_s) - seg_s), "e": offset + (min(w["e"], seg_e) - seg_s)}
            for idx, w in enumerate(words)
            if w["e"] > seg_s and w["s"] < seg_e and overrides.get(str(idx), w["t"]).strip()
        ]
        if censor_enabled:
            sel, _ = subtitle_v2.apply_editorial(sel, theme or subtitle_v2.load_theme(), censor_enabled=True)
        groups = subtitle_v2._group_words_local(sel, max_w, width_fn=wfn, max_line_w=mlw, word_gap_px=wg_px) if theme else group_words(sel, max_w)
        seg_end_out = offset + seg_dur
        for gi, g in enumerate(groups):
            nxt_start = groups[gi + 1][0]["s"] if gi + 1 < len(groups) else seg_end_out
            hold = min(nxt_start, g[-1]["e"] + 0.4, seg_end_out)
            for wi, w in enumerate(g):
                s, e = w["s"], (g[wi + 1]["s"] if wi + 1 < len(g) else hold)
                if e <= s:
                    continue
                text = sep.join(_format_ass_word(x, k == wi, st, base, hi, size, word_styles, theme, motion_preset=motion_preset) for k, x in enumerate(g))
                out.append(f"Dialogue: 0,{ass_time(s)},{ass_time(e)},Cap,,0,0,0,,{{\\pos({width // 2},{_ass_y_at(s, positions, height, st['position_y'], sub_pos)})}}{text}")
        offset = seg_end_out
    return out


def build_ass(words, clip_start, clip_end, width, height, style=None, overrides=None, positions=None,
              subtitles=True, title=None, title_y=0.10, watermark_text="", watermark_pos="tr",
              watermark_opacity=0.85, segments=None, word_styles=None, theme_id=None, censor_enabled=False,
              sub_pos=None, motion_preset=None):
    """words: transkrip penuh [{t,s,e}]. Kembalikan teks file ASS untuk satu klip.

    positions: [(s, e, y)] posisi vertikal caption (0..1) per rentang waktu klip.
    y=None berarti posisi bawaan gaya. e=0 di segmen terakhir = sampai akhir.
    title: judul hook yang tampil di 3 detik pertama (None = tidak ada).
    segments: daftar segmen sumber [(src_s, src_e), ...] untuk mode Hook 5 detik di depan.
    """
    import subtitle_v2
    st = {**DEFAULT_STYLE, **(style or {})}
    overrides = overrides or {}
    theme = subtitle_v2.load_theme(theme_id) if theme_id else None
    scale = (height / 1080 * 0.75) if width > height else (height / 1920)
    font_name = theme["font"]["family"] if theme else st["font_family"]
    size = max(18, round((theme["font"]["sizeNormal"] if theme else st["font_size"]) * scale))
    outline = max(1, round((theme["stroke"]["widthNormal"] if theme else st["outline_px"]) * scale))
    bold_flag = -1 if ((int(theme["font"].get("weight", 700)) >= 700) if theme else st["bold"]) else 0
    italic_flag = -1 if (theme and theme["font"].get("style") == "italic") else 0

    base = ass_color(theme["gloss"]["settled"]["stops"][1] if theme else st["color"])
    hi = ass_color(theme["gloss"]["active"]["stops"][1] if theme else st["highlight_color"])
    out_col = ass_color(theme["stroke"]["color"] if theme else st["outline_color"])
    shad_px = max(1, round(((theme["gloss"].get("settled", {}).get("shadow") or {}).get("dy", 3) if theme else (outline // 2)) * scale))

    segs = list(segments) if segments else [(clip_start, clip_end)]
    total_dur = sum(max(0.0, e - s) for s, e in segs)

    cap_style = _build_cap_style(theme, st, font_name, size, base, out_col, bold_flag, italic_flag, outline, shad_px)
    tsize = max(16, round(76 * scale))
    title_style = (f"Style: Title,Poppins ExtraBold,{tsize},&H00111111,&H00111111,&H00FFFFFF,&H00000000,"
                   f"0,0,0,0,100,100,0,0,3,{max(2, round(16 * scale))},0,5,60,60,0,1\n")

    a = f"{round((1 - max(0.05, min(1.0, watermark_opacity))) * 255):02X}"
    wm_style = (f"Style: WM,Poppins SemiBold,{max(14, round(44 * scale))},&H{a}FFFFFF,&H{a}FFFFFF,&H{a}000000,"
                f"&H{a}000000,0,0,0,0,100,100,0,0,1,{max(1, round(3 * scale))},0,7,0,0,0,1\n")

    head = (
        "[Script Info]\nScriptType: v4.00+\nWrapStyle: 0\nScaledBorderAndShadow: yes\n"
        f"PlayResX: {width}\nPlayResY: {height}\n\n"
        "[V4+ Styles]\n"
        "Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, BackColour, Bold, Italic, "
        "Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, Shadow, Alignment, MarginL, "
        "MarginR, MarginV, Encoding\n"
        + cap_style + title_style + wm_style + "\n"
        "[Events]\nFormat: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text\n"
    )
    lines = []
    if title and title.strip():
        lines.append(f"Dialogue: 1,{ass_time(0)},{ass_time(min(3.0, total_dur))},Title,,0,0,0,,"
                     f"{{\\pos({width // 2},{round(height * title_y)})\\fad(150,250)\\q0}}{clean(title.strip())}")
    if watermark_text:
        m = round(width * 0.03)
        an = {"tl": 7, "tr": 9, "bl": 1, "br": 3}.get(watermark_pos, 9)
        x = m if an in (7, 1) else width - m
        y = m if an in (7, 9) else height - m
        lines.append(f"Dialogue: 2,{ass_time(0)},{ass_time(total_dur + 1)},WM,,0,0,0,,"
                     f"{{\\an{an}\\pos({x},{y})}}{clean(watermark_text)}")
    if subtitles:
        lines.extend(_ass_dialogue_lines(
            words, segs, overrides, width, height, st, base, hi, size,
            word_styles, theme, censor_enabled, positions, sub_pos, motion_preset or "kacaunk_duo_alt",
        ))
    return head + "\n".join(lines) + "\n"
