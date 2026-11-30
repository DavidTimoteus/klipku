"""Floating PiP Facecam Placement Engine untuk Klipku Pro.

Memungkinkan user menempatkan facecam di posisi mana saja di atas gameplay penuh:
- Posisi cepat (tl, tc, tr, bl, bc, br) atau koordinat bebas (pip_x, pip_y 0..1)
- Bentuk frame: rect (16:9), square (1:1 rounded), circle (lingkaran)
- Ukuran (pip_size 0.18..0.48 lebar layar) + border aksen warna bebas
"""
from pathlib import Path

from PIL import Image, ImageDraw

PIP_POSITIONS = {
    "tl": (0.04, 0.04),
    "tc": (0.50, 0.04),
    "tr": (0.96, 0.04),
    "bl": (0.04, 0.84),
    "bc": (0.50, 0.84),
    "br": (0.96, 0.84),
}


def even(x: float) -> int:
    return max(2, int(round(x / 2.0)) * 2)


def is_pip_mode(fmt: str, gaming_crop: dict | None) -> bool:
    return fmt == "gaming916" and isinstance(gaming_crop, dict) and gaming_crop.get("placement") == "pip"


def resolve_pip_box(W: int, H: int, gc: dict) -> tuple[int, int, int, int, str, str]:
    """Kembalikan (pw, ph, ox, oy, shape, border_hex) dalam piksel kanvas output."""
    size_f = max(0.16, min(0.55, float(gc.get("pip_size") or 0.32)))
    shape = gc.get("pip_shape") if gc.get("pip_shape") in ("rect", "square", "circle") else "rect"
    pw = even(W * size_f)
    ph = pw if shape in ("square", "circle") else even(pw * 9.0 / 16.0)
    pos = gc.get("pip_pos") or "tr"
    if pos == "custom":
        fx = max(0.0, min(1.0, float(gc.get("pip_x") if gc.get("pip_x") is not None else 0.92)))
        fy = max(0.0, min(1.0, float(gc.get("pip_y") if gc.get("pip_y") is not None else 0.06)))
    else:
        fx, fy = PIP_POSITIONS.get(pos, PIP_POSITIONS["tr"])
    ox = max(0, min(W - pw, int(round((W - pw) * fx))))
    oy = max(0, min(H - ph, int(round((H - ph) * fy))))
    border = str(gc.get("pip_border") or "").strip()
    return pw, ph, ox, oy, shape, border


def _hex_rgb(h: str) -> tuple[int, int, int]:
    h = (h or "").strip().lstrip("#")
    if len(h) != 6:
        return (255, 225, 0)
    return int(h[0:2], 16), int(h[2:4], 16), int(h[4:6], 16)


def build_pip_mask_and_border(pw: int, ph: int, shape: str, border_hex: str, work: Path) -> tuple[Path, Path | None]:
    """Buat PNG alpha mask (rounded/circle) + PNG border overlay sekali di folder work."""
    work.mkdir(parents=True, exist_ok=True)
    mask_path = work / f"pip_mask_{shape}_{pw}x{ph}.png"
    rad = min(pw, ph) // 2 if shape == "circle" else max(12, round(min(pw, ph) * 0.12))

    mask = Image.new("L", (pw, ph), 0)
    md = ImageDraw.Draw(mask)
    if shape == "circle":
        md.ellipse((0, 0, pw - 1, ph - 1), fill=255)
    else:
        md.rounded_rectangle((0, 0, pw - 1, ph - 1), radius=rad, fill=255)
    mask.save(mask_path, format="PNG")

    border_path = None
    if border_hex.startswith("#") and len(border_hex) == 7:
        border_path = work / f"pip_border_{shape}_{pw}x{ph}_{border_hex[1:]}.png"
        b_im = Image.new("RGBA", (pw, ph), (0, 0, 0, 0))
        bd = ImageDraw.Draw(b_im)
        bw = max(4, round(min(pw, ph) * 0.028))
        r, g, b = _hex_rgb(border_hex)
        if shape == "circle":
            bd.ellipse((bw // 2, bw // 2, pw - 1 - bw // 2, ph - 1 - bw // 2), outline=(r, g, b, 255), width=bw)
        else:
            bd.rounded_rectangle((bw // 2, bw // 2, pw - 1 - bw // 2, ph - 1 - bw // 2), radius=rad, outline=(r, g, b, 255), width=bw)
        b_im.save(border_path, format="PNG")
    return mask_path, border_path


def build_pip_filter(
    graph: str,
    base_label: str,
    src_label: str,
    next_idx: int,
    fc_box: tuple[int, int, int, int],
    W: int,
    H: int,
    gc: dict,
    work: Path,
) -> tuple[str, str, list, int]:
    """Sisipkan overlay facecam PiP (crop -> scale -> shape mask -> border -> overlay) ke filtergraph."""
    pw, ph, ox, oy, shape, border = resolve_pip_box(W, H, gc)
    mask_path, border_path = build_pip_mask_and_border(pw, ph, shape, border, work)
    fw, fh, fx, fy = fc_box
    extra = ["-loop", "1", "-i", str(mask_path)]
    mask_idx = next_idx
    next_idx += 1

    graph += (
        f";[{src_label}]crop={fw}:{fh}:{fx}:{fy},"
        f"scale={pw}:{ph}:force_original_aspect_ratio=increase:flags=lanczos,"
        f"crop={pw}:{ph},format=rgba[pipfg];"
        f"[{mask_idx}:v]format=gray[pipmk];"
        f"[pipfg][pipmk]alphamerge[pipcut];"
        f"[{base_label}][pipcut]overlay={ox}:{oy}:shortest=1:format=auto[basepip]"
    )
    out_lbl = "basepip"
    if border_path is not None:
        extra.extend(["-loop", "1", "-i", str(border_path)])
        b_idx = next_idx
        next_idx += 1
        graph += f";[{out_lbl}][{b_idx}:v]overlay={ox}:{oy}:shortest=1:format=auto[basepipb]"
        out_lbl = "basepipb"
    return graph, out_lbl, extra, next_idx
