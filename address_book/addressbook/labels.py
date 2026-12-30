"""Address label PDFs for label sheets (Avery J8163 to start with)."""
from __future__ import annotations

import io

from reportlab.lib.units import mm
from reportlab.pdfbase.pdfmetrics import stringWidth
from reportlab.pdfgen import canvas

LAYOUTS = {
    "avery_j8163": {
        "name": "Avery J8163 (A4, 14 per sheet, 99.1 × 38.1 mm)",
        "page_w": 210.0, "page_h": 297.0, "cols": 2, "rows": 7,
        "label_w": 99.1, "label_h": 38.1, "left": 4.65, "top": 15.1,
        "pitch_x": 101.6, "pitch_y": 38.1, "pad_x": 6.0, "pad_y": 3.0,
    },
}
# Label fonts. Each is one of the PDF standard fonts for sheets, plus a font file that ReportLab ships for the
# label printer (drawn with Pillow). A label printer can only print whole black dots, about 3 to a pen stroke,
# so its sans serif is Bitstream Vera: its TrueType hinting snaps each stroke to a whole number of dots. The
# Helvetica outlines have no such hinting, and came out with strokes of 2, 3 and 4 dots mixed together.
# "scale" evens out apparent size (Vera is a larger design than Helvetica at the same point size).
FONTS = {
    "sans": {"name": "Sans serif", "pdf": "Helvetica", "pdf_bold": "Helvetica-Bold",
             "file": "Vera.ttf", "bold_file": "VeraBd.ttf", "scale": 0.92, "css": "Helvetica, Arial, sans-serif",
             "thermal_css": "'DejaVu Sans', Verdana, sans-serif"},
    "serif": {"name": "Serif", "pdf": "Times-Roman", "pdf_bold": "Times-Bold",
              "file": "_er_____.pfb", "bold_file": "_eb_____.pfb", "css": "'Times New Roman', Times, serif"},
    "mono": {"name": "Typewriter", "pdf": "Courier", "pdf_bold": "Courier-Bold",
             "file": "com_____.pfb", "bold_file": "cob_____.pfb", "css": "'Courier New', Courier, monospace"},
}
# Largest text size in points (sheet, label printer). Long addresses shrink below this to fit.
SIZES = {
    "small": {"name": "Small", "sheet": 10.0, "thermal": 12.0},
    "medium": {"name": "Medium", "sheet": 11.0, "thermal": 13.0},
    "large": {"name": "Large", "sheet": 12.0, "thermal": 14.0},
}
FONT = "Helvetica"
CORNER_SIZE = 8.0
MAX_SIZE, MIN_SIZE = 12.0, 7.0


def font_choice(settings: dict | None, setting: str = "label_font") -> dict:
    """The font for label sheets ("label_font") or the label printer ("thermal_font")."""
    key = (settings or {}).get(setting)
    return FONTS[key if key in FONTS else "sans"]


def font_css(settings: dict | None, output: str = "sheet") -> str:
    """The nearest on-screen font to what a label sheet, or the label printer, will print."""
    if output == "thermal":
        font = font_choice(settings, "thermal_font")
        return font.get("thermal_css", font["css"])
    return font_choice(settings)["css"]


def size_choice(settings: dict | None, setting: str = "label_text_size") -> dict:
    """The text size for label sheets ("label_text_size") or the label printer ("thermal_text_size")."""
    key = (settings or {}).get(setting)
    return SIZES[key if key in SIZES else "medium"]
CORNER_TEXTS = ("By hand",)  # the only corner notes a label can carry


def per_sheet(layout: str) -> int:
    lay = LAYOUTS.get(layout, LAYOUTS["avery_j8163"])
    return lay["cols"] * lay["rows"]


def fit(lines: list[str], width_mm: float, height_mm: float, font: str = FONT,
        max_size: float = MAX_SIZE) -> tuple[float, list[str]]:
    """Largest font size (pt) at which the lines fit; truncate if even the smallest doesn't."""
    width, height = width_mm * mm, height_mm * mm
    size = max(MIN_SIZE, max_size)
    while size >= MIN_SIZE:
        if len(lines) * size * 1.18 <= height and all(stringWidth(l, font, size) <= width for l in lines):
            return size, lines
        size -= 0.5
    size = MIN_SIZE
    max_lines = max(1, int(height // (size * 1.18)))
    out = []
    for line in lines[:max_lines]:
        if stringWidth(line, font, size) <= width:
            out.append(line)
            continue
        while line and stringWidth(line + "…", font, size) > width:
            line = line[:-1]
        out.append((line + "…") if line else "")
    return size, out


def _safe(text: str) -> str:
    # The standard PDF fonts cover Latin-1; replace anything outside it.
    return "".join(ch if ord(ch) < 256 else "?" for ch in text.replace("’", "'"))


def label_lines(block) -> list[str]:
    """The lines to print: blank lines at the top and bottom are dropped, but blank lines between
    others are kept as spacing (people use them in labels they write themselves)."""
    lines = [_safe(l) if l and str(l).strip() else "" for l in (block or [])]
    while lines and not lines[0]:
        lines.pop(0)
    while lines and not lines[-1]:
        lines.pop()
    return lines


SIDE_NOTE_MAX = 80  # characters of greeting kept for the side margin


def clean_side_notes(notes, count: int) -> list[str]:
    """One plain-text note (or "") per label for the side margin. Characters the PDF fonts can't show,
    such as the emoji used for pets, are dropped rather than printed as '?'."""
    notes = notes if isinstance(notes, list) else []
    out = []
    for n in (notes + [""] * count)[:count]:
        text = "".join(ch for ch in str(n or "").replace("’", "'") if ord(ch) < 256)
        out.append(" ".join(text.split())[:SIDE_NOTE_MAX])
    return out


def _side_note(c, text: str, x_centre: float, y_mid: float, length: float, font: str) -> None:
    """Write `text` turned on its side, centred in a margin strip beside a label, reading upwards."""
    size = 7.0
    while size > 4.5 and stringWidth(text, font, size) > length:
        size -= 0.5
    while text and stringWidth(text, font, size) > length:
        text = text[:-2].rstrip() + "…"
    c.saveState()
    c.translate(x_centre, y_mid)
    c.rotate(90)
    c.setFont(font, size)
    c.setFillGray(0)
    c.drawCentredString(0, -size * 0.35, text)
    c.restoreState()


def clean_corners(corners, count: int) -> list[str]:
    """One allowed corner note (or "") per label, whatever was stored."""
    corners = corners if isinstance(corners, list) else []
    return [(c if c in CORNER_TEXTS else "") for c in (corners + [""] * count)[:count]]


def render(labels: list[list[str]], layout: str = "avery_j8163", start: int = 1,
           offset_x: float = 0.0, offset_y: float = 0.0, outlines: bool = False,
           corners: list[str] | None = None, settings: dict | None = None,
           side_notes: list[str] | None = None) -> bytes:
    """Render label text blocks onto sheets. `start` is the 1-based first label position.
    `corners` optionally puts a short note (e.g. "By hand") in a label's top-right corner.
    `side_notes` optionally writes a note (e.g. the card's greeting) on its side in the page margin next
    to each label of the outer columns, for printers that print to the edge of the paper."""
    corners = clean_corners(corners, len(labels))
    side_notes = clean_side_notes(side_notes, len(labels))
    font, max_size = font_choice(settings), size_choice(settings)["sheet"]
    lay = LAYOUTS.get(layout, LAYOUTS["avery_j8163"])
    buf = io.BytesIO()
    c = canvas.Canvas(buf, pagesize=(lay["page_w"] * mm, lay["page_h"] * mm))
    c.setTitle("Address labels")
    n = per_sheet(layout)
    pos = max(1, min(int(start), n)) - 1
    for block, corner, note in zip(labels, corners, side_notes):
        if pos >= n:
            c.showPage()
            pos = 0
        col, row = pos % lay["cols"], pos // lay["cols"]
        x0 = (lay["left"] + col * lay["pitch_x"] + offset_x) * mm
        y_top = (lay["page_h"] - lay["top"] - row * lay["pitch_y"] - offset_y) * mm
        if note and col in (0, lay["cols"] - 1):
            # The margin strip on the outside of the sheet: left of the first column, right of the last.
            if col == 0:
                x_centre = (lay["left"] / 2 + offset_x) * mm
            else:
                right = lay["left"] + col * lay["pitch_x"] + lay["label_w"]
                x_centre = ((right + lay["page_w"]) / 2 + offset_x) * mm
            _side_note(c, note, x_centre, y_top - lay["label_h"] * mm / 2, (lay["label_h"] - 4) * mm,
                       font["pdf"])
        if outlines:
            c.setStrokeGray(0.75)
            c.roundRect(x0, y_top - lay["label_h"] * mm, lay["label_w"] * mm, lay["label_h"] * mm, 2 * mm)
        lines = label_lines(block)
        # A corner note takes a strip across the top; the address is centred in what's left.
        strip = CORNER_SIZE * 1.3 / mm if corner else 0.0
        size, lines = fit(lines, lay["label_w"] - 2 * lay["pad_x"], lay["label_h"] - 2 * lay["pad_y"] - strip,
                          font["pdf"], max_size)
        leading = size * 1.18
        block_h = leading * len(lines)
        if corner:
            c.setFont(font["pdf_bold"], CORNER_SIZE)
            c.setFillGray(0)
            c.drawRightString(x0 + (lay["label_w"] - lay["pad_x"]) * mm, y_top - lay["pad_y"] * mm - CORNER_SIZE,
                              _safe(corner))
            area_top = y_top - (lay["pad_y"] + strip) * mm
            area_h = (lay["label_h"] - 2 * lay["pad_y"] - strip) * mm
            y = area_top - (area_h - block_h) / 2 - size
        else:
            y = y_top - (lay["label_h"] * mm - block_h) / 2 - size
        c.setFont(font["pdf"], size)
        c.setFillGray(0)
        for line in lines:
            c.drawString(x0 + lay["pad_x"] * mm, y, line)
            y -= leading
        pos += 1
    c.showPage()
    c.save()
    return buf.getvalue()


def test_sheet(layout: str = "avery_j8163", offset_x: float = 0.0, offset_y: float = 0.0,
               settings: dict | None = None) -> bytes:
    n = per_sheet(layout)
    blocks = [[f"Label {i + 1}", "Calibration test", f"Offset x {offset_x:+.1f} mm, y {offset_y:+.1f} mm",
               "Text should sit inside the label", "with an even margin all round"] for i in range(n)]
    notes = [f"Greeting for label {i + 1} goes here" for i in range(n)] if (settings or {}).get("label_side_notes") else None
    return render(blocks, layout, 1, offset_x, offset_y, outlines=True, settings=settings, side_notes=notes)
