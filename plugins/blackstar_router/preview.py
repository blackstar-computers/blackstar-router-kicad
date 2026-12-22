"""The open board as a small drawing for the window: its outline, its pads, and the tracks and vias it has of its own, the
ones the router keeps when a person keeps the board's routes. Read once from KiCad through its API, into plain numbers (mm):
no window toolkit here, so it is tested without one; drawn.py draws it.

A drawing, not a check: an item KiCad's API gives in a form this doesn't know is left out, and a board too large to draw
quickly is drawn by a sample of its tracks (MOST_TRACKS).
"""

from __future__ import annotations

import math
from dataclasses import dataclass, field
from typing import Any, Optional

NM = 1_000_000
# The most tracks drawn: a board with more is drawn by every nth, so the window opens as fast on a large board.
MOST_TRACKS = 30_000
MOST_PADS = 30_000
# How many straight pieces a full circle is drawn as.
CIRCLE_STEPS = 32


@dataclass
class Picture:
    # (min x, min y, max x, max y) of what is drawn, mm
    bounds: tuple = (0.0, 0.0, 1.0, 1.0)
    # the board's edge: polylines of (x, y)
    outline: list = field(default_factory=list)
    # (x, y, width, height, round?) per pad
    pads: list = field(default_factory=list)
    # (layer name as KiCad shows it, width, [(x, y), …]) per track, arcs as polylines
    tracks: list = field(default_factory=list)
    # (x, y, diameter) per via
    vias: list = field(default_factory=list)
    # how many tracks and vias the board has (all of them, also where only a sample is drawn)
    track_count: int = 0
    via_count: int = 0
    # how many of the board's own tracks and vias are locked in KiCad
    locked: int = 0
    # the nets those tracks and vias are on
    nets: frozenset = frozenset()
    # in a result's drawing: the tracks and vias the router laid, as `tracks` and `vias` are the board's own that stay
    laid: list = field(default_factory=list)
    laid_vias: list = field(default_factory=list)


def _xy(v: Any) -> tuple:
    return (v.x / NM, v.y / NM)


def arc(start: tuple, mid: tuple, end: tuple) -> list:
    """An arc through three points as a polyline; the three points themselves where they lie on a line."""
    (ax, ay), (bx, by), (cx, cy) = start, mid, end
    d = 2 * (ax * (by - cy) + bx * (cy - ay) + cx * (ay - by))
    if abs(d) < 1e-12:
        return [start, mid, end]
    ux = ((ax * ax + ay * ay) * (by - cy) + (bx * bx + by * by) * (cy - ay) + (cx * cx + cy * cy) * (ay - by)) / d
    uy = ((ax * ax + ay * ay) * (cx - bx) + (bx * bx + by * by) * (ax - cx) + (cx * cx + cy * cy) * (bx - ax)) / d
    r = math.hypot(ax - ux, ay - uy)
    a0, a1, a2 = (math.atan2(y - uy, x - ux) for x, y in (start, mid, end))
    # (the way round that passes the middle point)
    sweep = (a2 - a0) % (2 * math.pi)
    if (a1 - a0) % (2 * math.pi) > sweep:
        sweep -= 2 * math.pi
    steps = max(2, int(abs(sweep) / (2 * math.pi) * CIRCLE_STEPS) + 1)
    between = [(ux + r * math.cos(a0 + sweep * i / steps), uy + r * math.sin(a0 + sweep * i / steps)) for i in range(1, steps)]
    # (its ends are the arc's own, to the last digit: the track it meets ends there)
    return [start, *between, end]


def _circle(centre: tuple, radius: float) -> list:
    turns = [2 * math.pi * i / CIRCLE_STEPS for i in range(CIRCLE_STEPS + 1)]
    return [(centre[0] + radius * math.cos(a), centre[1] + radius * math.sin(a)) for a in turns]


def _layer_name(layer: Any, names: Any) -> str:
    """A layer as KiCad shows it ("F.Cu", "In2.Cu") from the API's own name for it (BL_F_Cu)."""
    try:
        return names.Name(layer)[3:].replace("_", ".")
    except (AttributeError, ValueError, TypeError):
        return str(layer)


def _shape(s: Any) -> list:
    """One of the board's drawn shapes as polylines, by what it has: a segment, an arc, a circle, a rectangle, a polygon."""
    kind = type(s).__name__
    if kind.endswith("Segment"):
        return [[_xy(s.start), _xy(s.end)]]
    if kind.endswith("Arc"):
        return [arc(_xy(s.start), _xy(s.mid), _xy(s.end))]
    if kind.endswith("Circle"):
        c, p = _xy(s.center), _xy(s.radius_point)
        return [_circle(c, math.hypot(p[0] - c[0], p[1] - c[1]))]
    if kind.endswith("Rectangle"):
        (x0, y0), (x1, y1) = _xy(s.top_left), _xy(s.bottom_right)
        return [[(x0, y0), (x1, y0), (x1, y1), (x0, y1), (x0, y0)]]
    if kind.endswith("Polygon"):
        out = []
        for p in s.polygons:
            pts: list = []
            for node in p.outline.nodes:
                if node.has_point:
                    pts.append(_xy(node.point))
                elif node.has_arc:
                    pts.extend(arc(_xy(node.arc.start), _xy(node.arc.mid), _xy(node.arc.end)))
            if pts:
                out.append([*pts, pts[0]])
        return out
    return []


def _each(items: Any, most: int):
    """At most about `most` of the items, evenly through them."""
    items = list(items)
    step = max(1, math.ceil(len(items) / most))
    return items[::step]


def read(board: Any) -> Optional[Picture]:
    """The open board's drawing, or None where KiCad gives none of its items (an API that can't, or that stopped answering:
    the window then shows no drawing)."""
    try:
        from kipy.board_types import BoardLayer, PadStackShape
        from kipy.errors import ApiError
        from kipy.errors import ConnectionError as KiCadGone
    except ImportError:
        return None
    # (what a read of KiCad's items can raise: its API's own refusals, a KiCad that stopped answering, an item in a form this
    # doesn't know)
    gone = (ApiError, KiCadGone, AttributeError, TypeError, ValueError, OSError)
    try:
        tracks, vias = list(board.get_tracks()), list(board.get_vias())
    except gone:
        return None
    locked = sum(getattr(item, "locked", False) is True for item in (*tracks, *vias))
    names = (getattr(getattr(item, "net", None), "name", None) for item in (*tracks, *vias))
    pic = Picture(track_count=len(tracks), via_count=len(vias), locked=locked, nets=frozenset(n for n in names if n))
    for t in _each(tracks, MOST_TRACKS):
        try:
            pts = arc(_xy(t.start), _xy(t.mid), _xy(t.end)) if hasattr(t, "mid") else [_xy(t.start), _xy(t.end)]
            pic.tracks.append((_layer_name(t.layer, BoardLayer), t.width / NM, pts))
        except (AttributeError, TypeError, ValueError):
            continue
    for v in vias:
        try:
            x, y = _xy(v.position)
            try:
                d = v.diameter / NM
            except (AttributeError, TypeError, ValueError):
                d = 0.6
            pic.vias.append((x, y, d))
        except (AttributeError, TypeError, ValueError):
            continue
    try:
        pads = _each(board.get_pads(), MOST_PADS)
    except gone:
        # (a drawing without its pads)
        pads = []
    for p in pads:
        try:
            x, y = _xy(p.position)
            layers = p.padstack.copper_layers
            w, h = _xy(layers[0].size) if len(layers) else (0.5, 0.5)
            try:
                quarter = round(p.padstack.angle.degrees / 90) % 2 == 1
            except (AttributeError, TypeError, ValueError):
                quarter = False
            try:
                round_pad = "CIRCLE" in PadStackShape.Name(layers[0].shape)
            except (AttributeError, ValueError, TypeError, IndexError):
                round_pad = False
            pic.pads.append((x, y, h if quarter else w, w if quarter else h, round_pad))
        except (AttributeError, TypeError, ValueError, IndexError):
            continue
    try:
        shapes = list(board.get_shapes())
    except gone:
        # (a drawing without the board's edge)
        shapes = []
    for s in shapes:
        try:
            if _layer_name(s.layer, BoardLayer) == "Edge.Cuts":
                pic.outline.extend(_shape(s))
        except (AttributeError, TypeError, ValueError):
            continue
    # (what frames the drawing: the board's edge where it has one, else everything on it)
    xs, ys = [], []
    for line in pic.outline:
        xs.extend(x for x, _ in line)
        ys.extend(y for _, y in line)
    if not xs:
        for _, _, pts in pic.tracks:
            xs.extend(x for x, _ in pts)
            ys.extend(y for _, y in pts)
        for x, y, w, h, _ in pic.pads:
            xs.extend((x - w / 2, x + w / 2))
            ys.extend((y - h / 2, y + h / 2))
        for x, y, d in pic.vias:
            xs.extend((x - d / 2, x + d / 2))
            ys.extend((y - d / 2, y + d / 2))
    if not xs:
        return None
    pic.bounds = (min(xs), min(ys), max(max(xs), min(xs) + 1e-6), max(max(ys), min(ys) + 1e-6))
    return pic


def routed(base: Optional[Picture], sent: Any, change: Any) -> Optional[Picture]:
    """A result's drawing: the board as `base` drew it, with the tracks and vias it keeps (those of `sent`, board.Copper, that
    `change`, board.Change, does not remove) and the ones the router laid (the change's own). None where there is no drawing."""
    if base is None:
        return None

    def line(t: Any) -> tuple:
        a, b = (t.start[0] / NM, t.start[1] / NM), (t.end[0] / NM, t.end[1] / NM)
        pts = arc(a, (t.mid[0] / NM, t.mid[1] / NM), b) if t.mid is not None else [a, b]
        return (t.layer, t.width / NM, pts)

    def dot(v: Any) -> tuple:
        return (v.position[0] / NM, v.position[1] / NM, v.diameter / NM)

    gone_tracks, gone_vias = set(change.remove_tracks), set(change.remove_vias)
    return Picture(
        bounds=base.bounds,
        outline=base.outline,
        pads=base.pads,
        tracks=[line(t) for key, t in sent.tracks.items() if key not in gone_tracks],
        vias=[dot(v) for key, v in sent.vias.items() if key not in gone_vias],
        laid=[line(t) for t in change.add_tracks],
        laid_vias=[dot(v) for v in change.add_vias],
        track_count=len(change.add_tracks),
        via_count=len(change.add_vias),
    )
