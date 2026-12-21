"""Draws the toolbar button's icons (plugins/icons/route-<theme>-<size>.png) from the router's mark in resources/icon.svg.

The mark is a star of hairline spikes: at a toolbar's 24 px its spikes are under a pixel wide, so a plain scaling of it drew them
grey and off the pixel grid, nowhere solid (10% to under 80% opaque along their length), and the button read as blurred beside
KiCad's own icons. Each size here is the same outline made
a little heavier, with its long spikes' axes set on pixel edges and a core of whole solid pixels along each of them (two
pixels wide at 24), so the star reads sharp however small the icon.

One file for each height KiCad asks for: its toolbar icon sizes 16, 24 and 32, and their doubles for a screen of twice the
density (KiCad takes the listed file of exactly the toolbar's size, and of twice it, and rescales another only where one is missing).

`python make_icons.py` writes the files; `--check` fails when the files beside it don't hold the pixels it draws (the pixels, not
the files' bytes: two builds of zlib pack the same pixels into other bytes). Standard library only.
"""

from __future__ import annotations

import math
import os
import re
import struct
import sys
import zlib

HERE = os.path.dirname(os.path.abspath(__file__))
MARK = os.path.join(HERE, "resources", "icon.svg")
OUT = os.path.join(HERE, "plugins", "icons")

SIZES = (16, 24, 32, 48, 64)
# The glyph on a light toolbar and on a dark one.
COLOURS = {"light": (0x2B, 0x2A, 0x27), "dark": (0xE8, 0xE6, 0xE0)}
# Samples a side inside each pixel on the mark's edge.
SAMPLES = 8
# Straight pieces each curve of the mark is cut into (its curves are the rounded tips, a unit or so across in its 310).
CURVE_STEPS = 4

_NUMBER = re.compile(r"[-+]?(?:\d*\.\d+|\d+)(?:[eE][-+]?\d+)?")
_COMMAND = re.compile(r"([MmLlCcHhVvZz])([^MmLlCcHhVvZz]*)")
SIGNATURE = b"\x89PNG\r\n\x1a\n"


def weight(size: int) -> int:
    """Half the width, in pixels, of the solid core along each long spike of an icon of that height; also its clear edge."""
    return max(1, round(size / 24))


def outline(path: str) -> list:
    """The mark's outline as the corners of one closed polygon, its curves cut into straight pieces."""
    if re.sub(r"[MmLlCcHhVvZz\s,]", "", _NUMBER.sub("", path)):
        # (an arc, a smooth or a quadratic curve: read as numbers of the command before it, the outline would come out wrong in silence)
        raise ValueError("the mark's path uses a command this script cannot read (it reads M, L, H, V, C and Z)")
    points: list = []
    x = y = 0.0
    for command, rest in _COMMAND.findall(path):
        n = [float(v) for v in _NUMBER.findall(rest)]
        relative = command.islower()
        kind = command.upper()
        if kind == "Z":
            continue
        step = {"M": 2, "L": 2, "H": 1, "V": 1, "C": 6}[kind]
        if not n or len(n) % step:
            raise ValueError(f"the mark's path has a {command} this script cannot read")
        for i in range(0, len(n), step):
            a = n[i : i + step]
            if kind == "H":
                x = x + a[0] if relative else a[0]
            elif kind == "V":
                y = y + a[0] if relative else a[0]
            elif kind == "C":
                ox, oy = (x, y) if relative else (0.0, 0.0)
                x1, y1, x2, y2, x3, y3 = ox + a[0], oy + a[1], ox + a[2], oy + a[3], ox + a[4], oy + a[5]
                for k in range(1, CURVE_STEPS):
                    t = k / CURVE_STEPS
                    u = 1 - t
                    points.append(
                        (
                            u**3 * x + 3 * u * u * t * x1 + 3 * u * t * t * x2 + t**3 * x3,
                            u**3 * y + 3 * u * u * t * y1 + 3 * u * t * t * y2 + t**3 * y3,
                        )
                    )
                x, y = x3, y3
            else:
                x, y = (x + a[0], y + a[1]) if relative else (a[0], a[1])
            if not points or points[-1] != (x, y):
                points.append((x, y))
    if len(points) > 1 and points[0] == points[-1]:
        points.pop()
    return points


def mark() -> list:
    """The mark's outline with its middle at (0, 0) and its longest spikes reaching 1."""
    with open(MARK, encoding="utf-8") as f:
        found = re.search(r'<path[^>]*\sd="([^"]+)"', f.read())
    if not found:
        raise ValueError("resources/icon.svg has no path: the mark is its one path")
    points = outline(found.group(1))
    xs, ys = [p[0] for p in points], [p[1] for p in points]
    cx, cy = (min(xs) + max(xs)) / 2, (min(ys) + max(ys)) / 2
    reach = max(max(xs) - cx, max(ys) - cy)
    return [((px - cx) / reach, (py - cy) / reach) for px, py in points]


def _inside(x: float, y: float, edges: list) -> bool:
    """Whether the point is inside the outline, by its winding number (the SVG's own rule: the mark's path retraces itself)."""
    winding = 0
    for x1, y1, x2, y2 in edges:
        if y1 <= y:
            if y2 > y and (x2 - x1) * (y - y1) - (x - x1) * (y2 - y1) > 0:
                winding += 1
        elif y2 <= y and (x2 - x1) * (y - y1) - (x - x1) * (y2 - y1) < 0:
            winding -= 1
    return winding != 0


def _away(x: float, y: float, edges: list) -> float:
    """The distance from the point to the outline, squared."""
    best = math.inf
    for x1, y1, x2, y2 in edges:
        dx, dy = x2 - x1, y2 - y1
        length = dx * dx + dy * dy
        t = 0.0 if length == 0 else max(0.0, min(1.0, ((x - x1) * dx + (y - y1) * dy) / length))
        ex, ey = x1 + t * dx - x, y1 + t * dy - y
        d = ex * ex + ey * ey
        if d < best:
            best = d
    return best


def coverage(size: int) -> list:
    """How much of each pixel the heavier mark inks, 0 to 255, row by row: every point of the mark, every point within half
    the weight of it, and a bar of the full weight either side of each long spike's axis, tip to tip (the solid core)."""
    heavier = weight(size)
    middle = size / 2
    around = heavier / 2
    # (the mark's tips, made heavier, stop `heavier` pixels short of the icon's edge)
    reach = middle - heavier - around
    points = [(middle + px * reach, middle + py * reach) for px, py in mark()]
    edges = [(*points[i], *points[(i + 1) % len(points)]) for i in range(len(points))]
    edges = [e for e in edges if (e[0], e[1]) != (e[2], e[3])]

    def inked(x: float, y: float) -> bool:
        ax, ay = abs(x - middle), abs(y - middle)
        if (ax <= heavier and ay <= reach + around) or (ay <= heavier and ax <= reach + around):
            return True
        return _away(x, y, edges) <= around * around or _inside(x, y, edges)

    rows = []
    for py in range(size):
        row = bytearray(size)
        for px in range(size):
            x, y = px + 0.5, py + 0.5
            if math.sqrt(_away(x, y, edges)) > 1.2 * heavier + 0.75:
                # (no part of this pixel is within reach of the outline or of a spike's core: all in the mark's body, or all clear)
                row[px] = 255 if _inside(x, y, edges) else 0
                continue
            count = 0
            for sy in range(SAMPLES):
                for sx in range(SAMPLES):
                    if inked(px + (sx + 0.5) / SAMPLES, py + (sy + 0.5) / SAMPLES):
                        count += 1
            row[px] = round(255 * count / (SAMPLES * SAMPLES))
        rows.append(bytes(row))
    return rows


def png(rows: list, colour: tuple) -> bytes:
    """An 8-bit RGBA PNG of one colour with the given coverage as its opacity."""
    size = len(rows)

    def chunk(kind: bytes, body: bytes) -> bytes:
        return struct.pack(">I", len(body)) + kind + body + struct.pack(">I", zlib.crc32(kind + body))

    raw = b"".join(b"\x00" + b"".join(bytes((*colour, a)) for a in row) for row in rows)
    return (
        SIGNATURE
        + chunk(b"IHDR", struct.pack(">IIBBBBB", size, size, 8, 6, 0, 0, 0))
        + chunk(b"IDAT", zlib.compress(raw, 9))
        + chunk(b"IEND", b"")
    )


def pixels(data: bytes) -> tuple:
    """A PNG's header and its pixels as stored, unpacked: what --check compares. (None, None) for what is not a PNG."""
    if data[:8] != SIGNATURE:
        return (None, None)
    at, header, packed = 8, None, b""
    while at + 8 <= len(data):
        (length,) = struct.unpack(">I", data[at : at + 4])
        kind, body = data[at + 4 : at + 8], data[at + 8 : at + 8 + length]
        if kind == b"IHDR":
            header = body
        elif kind == b"IDAT":
            packed += body
        at += 12 + length
    try:
        return (header, zlib.decompress(packed))
    except zlib.error:
        return (header, None)


def icons() -> dict:
    """Every icon file's bytes by its name."""
    out = {}
    for size in SIZES:
        rows = coverage(size)
        for theme, colour in COLOURS.items():
            out[f"route-{theme}-{size}.png"] = png(rows, colour)
    return out


def main(argv: list) -> int:
    check = "--check" in argv
    stale = []
    for name, data in icons().items():
        path = os.path.join(OUT, name)
        if check:
            try:
                with open(path, "rb") as f:
                    same = pixels(f.read()) == pixels(data)
            except FileNotFoundError:
                same = False
            if not same:
                stale.append(name)
        else:
            with open(path, "wb") as f:
                f.write(data)
            print(f"wrote plugins/icons/{name} ({len(data)} bytes)")
    if stale:
        print(f"plugins/icons doesn't hold the pixels make_icons.py draws ({', '.join(stale)}). Run: python make_icons.py", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
