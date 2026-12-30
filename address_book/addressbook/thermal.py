"""Thermal label printers: render → encode → send (spec §7).

Each label is drawn once as a 1-bit image at the printer's resolution, then
encoded in the printer's language (TSPL or ZPL) and sent over USB (the
kernel's /dev/usb/lp* device) or the network (raw TCP, usually port 9100).
"""
from __future__ import annotations

import ipaddress
import os
import re
import socket
import threading
import time
from functools import lru_cache
from glob import glob

from PIL import Image, ImageDraw, ImageFont

from .db import DEFAULT_SETTINGS
from .labels import FONTS, SIZES, _safe, font_choice, label_lines, size_choice

LANGUAGES = {
    "tspl": "TSPL (Jadens, Rollo, TSC, Xprinter and most 4-inch printers)",
    "zpl": "ZPL (Zebra and compatibles; not yet tried on a real printer)",
}
TRANSPORTS = ("usb", "network")
DPIS = (203, 300)
DEVICE_RE = re.compile(r"^/dev/usb/lp[0-9]{1,2}$")
HOST_RE = re.compile(r"^(?=.{1,253}$)[A-Za-z0-9](?:[A-Za-z0-9-]{0,61}[A-Za-z0-9])?(?:\.[A-Za-z0-9](?:[A-Za-z0-9-]{0,61}[A-Za-z0-9])?)*$")

MAX_PT, MIN_PT = 14.0, 7.0
CORNER_PT = 9.0
PAD_X_MM, PAD_Y_MM = 4.0, 3.0
# A printer works through a big job in bursts: its buffer fills, it prints, then it takes more. So a job only
# fails when the printer accepts nothing at all for SEND_TIMEOUT seconds, however long the whole job takes
# (up to SEND_LIMIT, so a wedged printer can't hold the page open for ever).
SEND_TIMEOUT = 20.0
SEND_LIMIT = 30 * 60.0
CHUNK = 4096

_FONT_DIR = None
try:  # ReportLab ships the fonts (Bitstream Vera, and clones of Times and Courier), so no system fonts are needed
    import reportlab
    _FONT_DIR = os.path.join(os.path.dirname(reportlab.__file__), "fonts")
except ImportError:  # pragma: no cover
    pass


class PrinterError(Exception):
    """A label job couldn't be sent; the message is shown to the user."""


# ---------------------------------------------------------------- settings
def config(settings: dict) -> dict:
    """The thermal printer settings, bounded and with safe fallbacks."""
    def num(key, lo, hi):
        try:
            v = float(settings.get(key))
        except (TypeError, ValueError):
            return float(DEFAULTS[key])
        if v != v:  # NaN
            return float(DEFAULTS[key])
        return max(lo, min(hi, v))
    return {
        "enabled": bool(settings.get("thermal_enabled")),
        "transport": settings.get("thermal_transport") if settings.get("thermal_transport") in TRANSPORTS else "usb",
        "device": settings.get("thermal_device") if DEVICE_RE.match(str(settings.get("thermal_device") or "")) else "/dev/usb/lp0",
        "host": str(settings.get("thermal_host") or ""),
        "port": int(num("thermal_port", 1, 65535)),
        "language": settings.get("thermal_language") if settings.get("thermal_language") in LANGUAGES else "tspl",
        "width_mm": num("thermal_width_mm", 20, 120),
        "height_mm": num("thermal_height_mm", 10, 300),
        "gap_mm": num("thermal_gap_mm", 0, 10),
        "dpi": settings.get("thermal_dpi") if settings.get("thermal_dpi") in DPIS else 203,
        "offset_x": num("thermal_offset_x", -20, 20),
        "offset_y": num("thermal_offset_y", -20, 20),
        "density": int(num("thermal_density", 0, 15)),
        "upside_down": bool(settings.get("thermal_upside_down")),
        "font": settings.get("thermal_font") if settings.get("thermal_font") in FONTS else "sans",
        "text_size": settings.get("thermal_text_size") if settings.get("thermal_text_size") in SIZES else "medium",
        "font_file": font_choice(settings, "thermal_font")["file"],
        "font_bold_file": font_choice(settings, "thermal_font")["bold_file"],
        "font_scale": font_choice(settings, "thermal_font").get("scale", 1.0),
        "max_pt": size_choice(settings, "thermal_text_size")["thermal"],
    } | {"size_text": f"{_num(num('thermal_width_mm', 20, 120))} × {_num(num('thermal_height_mm', 10, 300))} mm"}


DEFAULTS = {k: v for k, v in DEFAULT_SETTINGS.items() if k.startswith("thermal_")}


def valid_host(host: str) -> bool:
    try:
        ipaddress.ip_address(host)
        return True
    except ValueError:
        return bool(HOST_RE.match(host))


# ---------------------------------------------------------------- render
def dots(mm: float, dpi: int) -> int:
    return int(round(mm / 25.4 * dpi))


@lru_cache(maxsize=256)
def _font(px: int, file: str = "Vera.ttf"):
    path = os.path.join(_FONT_DIR, os.path.basename(file)) if _FONT_DIR else ""
    if path and os.path.exists(path):
        try:
            # Basic layout keeps every letter on a whole dot, and is the same wherever the add-on runs.
            return ImageFont.truetype(path, px, layout_engine=ImageFont.Layout.BASIC)
        except OSError:  # pragma: no cover - a font FreeType can't read
            pass
    return ImageFont.load_default(px)


def _px(pt: float, dpi: int, scale: float = 1.0) -> int:
    """A text size in whole dots."""
    return max(6, round(pt * dpi / 72 * scale))


def _fit(lines: list[str], width_px: int, height_px: int, dpi: int, file: str = "Vera.ttf",
         max_pt: float = MAX_PT, scale: float = 1.0):
    """Largest font that fits; at the smallest size, drop lines and end long ones with '…'.
    The size returned (which sets the line spacing) is before `scale`."""
    pt = max(MIN_PT, max_pt)
    while pt >= MIN_PT:
        px = _px(pt, dpi)
        font = _font(_px(pt, dpi, scale), file)
        if len(lines) * px * 1.18 <= height_px and all(font.getlength(l) <= width_px for l in lines):
            return font, px, lines
        pt -= 0.5
    px = _px(MIN_PT, dpi)
    font = _font(_px(MIN_PT, dpi, scale), file)
    max_lines = max(1, int(height_px // (px * 1.18)))
    out = []
    for line in lines[:max_lines]:
        if font.getlength(line) <= width_px:
            out.append(line)
            continue
        while line and font.getlength(line + "…") > width_px:
            line = line[:-1]
        out.append((line + "…") if line else "")
    return font, px, out


def render(lines: list[str], cfg: dict, outline: bool = False, corner: str = "") -> Image.Image:
    """One label as a 1-bit image (black = 0), as wide as the label rounded up to whole bytes."""
    dpi = cfg["dpi"]
    w = dots(cfg["width_mm"], dpi)
    w = (w + 7) // 8 * 8
    h = dots(cfg["height_mm"], dpi)
    img = Image.new("1", (w, h), 1)
    draw = ImageDraw.Draw(img)
    ox, oy = dots(cfg["offset_x"], dpi), dots(cfg["offset_y"], dpi)
    if outline:
        m = dots(2, dpi)
        draw.rectangle([m + ox, m + oy, w - 1 - m + ox, h - 1 - m + oy], outline=0, width=max(2, dpi // 100))
    pad_x, pad_y = dots(PAD_X_MM, dpi), dots(PAD_Y_MM, dpi)
    clean = label_lines(lines)
    strip = 0
    if corner:
        cpx = _px(CORNER_PT, dpi)
        draw.text((dots(cfg["width_mm"], dpi) - pad_x + ox, pad_y + oy), _safe(corner),
                  font=_font(_px(CORNER_PT, dpi, cfg["font_scale"]), cfg["font_bold_file"]), fill=0, anchor="ra")
        strip = round(cpx * 1.3)
    font, px, clean = _fit(clean, dots(cfg["width_mm"], dpi) - 2 * pad_x, h - 2 * pad_y - strip, dpi,
                           cfg["font_file"], cfg["max_pt"], cfg["font_scale"])
    leading = px * 1.18
    y = (h - leading * len(clean)) / 2 + oy if not strip else pad_y + strip + (h - 2 * pad_y - strip - leading * len(clean)) / 2 + oy
    for line in clean:
        # Whole dots only: a fraction would shift the letters off the grid they're hinted for.
        draw.text((pad_x + ox, round(y)), line, font=font, fill=0, anchor="la")
        y += leading
    return img


def preview_png(img: Image.Image) -> bytes:
    import io
    buf = io.BytesIO()
    img.convert("L").save(buf, "PNG")
    return buf.getvalue()


# ---------------------------------------------------------------- encode
def _num(v: float) -> str:
    return f"{v:.1f}".rstrip("0").rstrip(".")


def encode_tspl(images: list[Image.Image], cfg: dict) -> bytes:
    """TSPL: plain (uncompressed) BITMAP, where a 0 bit prints black. Checked on a Jadens JD-168BT."""
    head = (f"SIZE {_num(cfg['width_mm'])} mm,{_num(cfg['height_mm'])} mm\r\n"
            f"GAP {_num(cfg['gap_mm'])} mm,0 mm\r\n"
            f"DIRECTION {0 if cfg['upside_down'] else 1},0\r\n"
            "REFERENCE 0,0\r\n"
            f"DENSITY {cfg['density']}\r\n").encode()
    out = [head]
    for img in images:
        wb, h = img.width // 8, img.height
        out.append(b"CLS\r\n" + f"BITMAP 0,0,{wb},{h},0,".encode() + img.tobytes() + b"\r\nPRINT 1,1\r\n")
    return b"".join(out)


def encode_zpl(images: list[Image.Image], cfg: dict) -> bytes:
    """ZPL: the image as a ^GFA graphic field, where a 1 bit prints black."""
    out = []
    for img in images:
        wb, h = img.width // 8, img.height
        data = bytes(b ^ 0xFF for b in img.tobytes())
        total = wb * h
        out.append(("^XA\n"
                    f"^PW{img.width}\n^LL{h}\n^LH0,0\n"
                    f"{'^POI' if cfg['upside_down'] else '^PON'}\n"
                    f"~SD{min(30, cfg['density'] * 2):02d}\n"
                    f"^FO0,0^GFA,{total},{total},{wb},{data.hex().upper()}^FS\n"
                    "^PQ1\n^XZ\n").encode())
    return b"".join(out)


ENCODERS = {"tspl": encode_tspl, "zpl": encode_zpl}


def build_job(blocks: list[list[str]], cfg: dict, corners: list[str] | None = None) -> bytes:
    corners = corners or [""] * len(blocks)
    return ENCODERS[cfg["language"]]([render(b, cfg, corner=c) for b, c in zip(blocks, corners)], cfg)


# ---------------------------------------------------------------- transport
def usb_devices() -> list[dict]:
    """USB printers the kernel has found (/dev/usb/lp*), with names where sysfs has them."""
    found = []
    for path in sorted(glob("/dev/usb/lp*")):
        if not DEVICE_RE.match(path):
            continue
        name = os.path.basename(path)
        desc = ""
        try:
            base = os.path.realpath(f"/sys/class/usbmisc/{name}/device/..")
            def read(f):
                with open(os.path.join(base, f)) as fh:
                    return fh.read().strip()
            ids = f"{read('idVendor')}:{read('idProduct')}"
            parts = []
            for f in ("manufacturer", "product"):
                try:
                    parts.append(read(f))
                except OSError:
                    pass
            desc = " ".join(p for p in parts if p) or ids
            desc = f"{desc} ({ids})" if parts else ids
        except OSError:
            pass
        found.append({"path": path, "desc": desc})
    return found


class _Progress:
    """Shared between the thread writing to the printer and the one waiting for it."""

    def __init__(self) -> None:
        self.last = time.monotonic()
        self.sent = 0

    def moved(self, n: int) -> None:
        self.sent += n
        self.last = time.monotonic()


def _with_timeout(fn, what: str) -> None:
    """Run fn(progress) in a thread. Give up if the printer stops taking data for SEND_TIMEOUT seconds."""
    result: dict = {}
    progress = _Progress()

    def run():
        try:
            fn(progress)
        except Exception as exc:  # noqa: BLE001 - reported to the user below
            result["error"] = exc

    t = threading.Thread(target=run, daemon=True)
    t.start()
    started = time.monotonic()
    while True:
        t.join(min(1.0, SEND_TIMEOUT))
        if not t.is_alive():
            break
        now = time.monotonic()
        if now - progress.last > SEND_TIMEOUT or now - started > SEND_LIMIT:
            if progress.sent:
                raise PrinterError("The printer stopped partway through the job. Check it has labels and isn't "
                                   "showing an error; some labels may already have printed.")
            raise PrinterError(f"The printer didn't take the job within {int(SEND_TIMEOUT)} seconds. "
                               f"Check it's switched on, has labels and isn't showing an error, then try again.")
    if "error" in result:
        exc = result["error"]
        if isinstance(exc, FileNotFoundError):
            raise PrinterError(f"No printer at {what}. Check it's plugged in, switched on and passed through "
                               "to Home Assistant, then pick it again in Settings.")
        if isinstance(exc, PermissionError):
            raise PrinterError(f"The add-on isn't allowed to use {what}. Restart the add-on after updating it.")
        raise PrinterError(f"Couldn't send to {what}: {exc}")


def send(data: bytes, cfg: dict) -> None:
    if cfg["transport"] == "network":
        host, port = cfg["host"], cfg["port"]
        if not host or not valid_host(host):
            raise PrinterError("Set the printer's IP address in Settings first.")

        def go(progress):
            with socket.create_connection((host, port), timeout=10) as s:
                s.settimeout(SEND_TIMEOUT + 5)
                view = memoryview(data)
                while view:
                    n = s.send(view[:CHUNK])
                    view = view[n:]
                    progress.moved(n)
        _with_timeout(go, f"{host}:{port}")
        return
    path = cfg["device"]
    if not DEVICE_RE.match(path):
        raise PrinterError("Pick the USB printer in Settings first.")

    def write(progress):
        with open(path, "wb", buffering=0) as f:
            view = memoryview(data)
            while view:
                n = f.write(view[:CHUNK]) or 0
                view = view[n:]
                progress.moved(n)
    _with_timeout(write, path)


def print_labels(blocks: list[list[str]], settings: dict, corners: list[str] | None = None) -> int:
    cfg = config(settings)
    if not blocks:
        return 0
    send(build_job(blocks, cfg, corners), cfg)
    return len(blocks)


def test_label(cfg: dict) -> list[str]:
    return ["Test label",
            f"{_num(cfg['width_mm'])} × {_num(cfg['height_mm'])} mm, {cfg['dpi']} dpi",
            f"Offset right {cfg['offset_x']:+.1f} mm, down {cfg['offset_y']:+.1f} mm",
            "The box should sit evenly",
            "inside the label"]


def print_test(settings: dict) -> None:
    cfg = config(settings)
    img = render(test_label(cfg), cfg, outline=True)
    send(ENCODERS[cfg["language"]]([img], cfg), cfg)
