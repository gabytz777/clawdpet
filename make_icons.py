#!/usr/bin/env python3
"""Draws the app icon (Clawd typing away) as pixel art and writes it out as
SVG, PNGs and a macOS .icns into assets/. Run it with the project's venv:

    .venv/bin/python make_icons.py
"""
import os
import struct

HERE = os.path.dirname(os.path.abspath(__file__))
OUT = os.path.join(HERE, "assets")
G = 32  # the icon is a 32 x 32 pixel grid

BG = "#F0EEE6"
BG_EDGE = "#E3DFD3"
ORANGE = "#D97757"
ORANGE_DARK = "#B85F42"
INK = "#141413"
KEYBOARD = "#3A3833"
KEY = "#6E6A61"
KEY_LIT = "#F0EEE6"


def cells():
    """(x, y, color) for every pixel of the picture, back to front."""
    px = []

    def rect(x0, y0, x1, y1, color):
        for y in range(y0, y1 + 1):
            for x in range(x0, x1 + 1):
                px.append((x, y, color))

    # Clawd, sitting behind the keyboard
    rect(11, 8, 20, 16, ORANGE)              # body
    rect(13, 11, 13, 12, INK)                # eyes
    rect(18, 11, 18, 12, INK)
    rect(9, 12, 10, 13, ORANGE)              # left claw out...
    rect(9, 14, 10, 16, ORANGE)              # ...and down on a key
    rect(21, 12, 22, 13, ORANGE)             # right claw out...
    rect(21, 14, 22, 14, ORANGE)             # ...hovering, mid-keystroke

    # keyboard
    rect(5, 17, 26, 23, KEYBOARD)
    for x in range(7, 25, 2):
        px.append((x, 18, KEY))
    for x in range(8, 24, 2):
        px.append((x, 20, KEY))
    rect(10, 22, 21, 22, KEY)                # space bar
    rect(9, 18, 10, 18, KEY_LIT)             # the key being pressed

    # little "clack" ticks by the busy claws
    px += [(24, 12, ORANGE), (25, 11, ORANGE), (24, 15, ORANGE), (25, 15, ORANGE)]
    px += [(7, 13, ORANGE), (6, 12, ORANGE)]
    return px


def svg():
    parts = [
        f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {G} {G}" shape-rendering="crispEdges">',
        f'<rect x="1" y="1" width="{G - 2}" height="{G - 2}" rx="7" fill="{BG}" '
        f'stroke="{BG_EDGE}" stroke-width="0.5" shape-rendering="geometricPrecision"/>',
    ]
    parts += [f'<rect x="{x}" y="{y}" width="1" height="1" fill="{c}"/>' for x, y, c in cells()]
    parts.append("</svg>")
    return "\n".join(parts)


def png(size):
    from PySide6.QtCore import QRectF, Qt
    from PySide6.QtGui import QColor, QGuiApplication, QImage, QPainter, QPen

    QGuiApplication.instance() or QGuiApplication([])
    img = QImage(size, size, QImage.Format.Format_ARGB32)
    img.fill(Qt.GlobalColor.transparent)
    p = QPainter(img)
    u = size / G
    p.setRenderHint(QPainter.RenderHint.Antialiasing)
    p.setPen(QPen(QColor(BG_EDGE), max(1.0, u * 0.5)))
    p.setBrush(QColor(BG))
    p.drawRoundedRect(QRectF(u, u, size - 2 * u, size - 2 * u), 7 * u, 7 * u)
    p.setRenderHint(QPainter.RenderHint.Antialiasing, False)
    for x, y, c in cells():
        # snap to whole pixels so small sizes stay crisp
        x0, y0 = round(x * u), round(y * u)
        x1, y1 = round((x + 1) * u), round((y + 1) * u)
        p.fillRect(x0, y0, x1 - x0, y1 - y0, QColor(c))
    p.end()
    path = os.path.join(OUT, f"icon-{size}.png")
    img.save(path)
    return path


def icns(pngs):
    """Apple icon file: a header plus PNG chunks with size-specific tags."""
    tags = {16: b"icp4", 32: b"icp5", 64: b"icp6", 128: b"ic07", 256: b"ic08",
            512: b"ic09", 1024: b"ic10"}
    chunks = b""
    for size, path in sorted(pngs.items()):
        if size in tags:
            data = open(path, "rb").read()
            chunks += tags[size] + struct.pack(">I", len(data) + 8) + data
    with open(os.path.join(OUT, "clawdpet.icns"), "wb") as f:
        f.write(b"icns" + struct.pack(">I", len(chunks) + 8) + chunks)


def main():
    os.makedirs(OUT, exist_ok=True)
    with open(os.path.join(OUT, "icon.svg"), "w") as f:
        f.write(svg())
    pngs = {s: png(s) for s in (16, 32, 48, 64, 128, 256, 512, 1024)}
    icns(pngs)
    print("wrote", OUT)


if __name__ == "__main__":
    main()
