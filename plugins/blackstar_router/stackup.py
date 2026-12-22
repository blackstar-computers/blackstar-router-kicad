"""The board's stackup, for the notice's drawing of it and for impedance: read from the board's own file where the person set it
(KiCad's Board Setup, Physical Stackup), else a common build of as many layers and that thickness, said to be assumed. And
which copper layers are planes: those poured over most of the board, or marked as power layers, else, on a board with
nothing poured yet, the ones a board is usually given, said to be assumed too.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Any, Optional

from . import board as boards
from . import impedance

# A dielectric whose permittivity the file leaves out: FR-4's.
FR4 = 4.5
OUTER, INNER = 0.035, 0.0175
# A layer is a plane where its pours cover this share of the board.
PLANE_SHARE = 0.5
# What the head of a board's file ends at: its settings all come before the first of these.
_BODY = re.compile(r"\n\s*\((?:net|footprint|segment|via|zone|gr_line|gr_rect|arc)\s")


@dataclass
class Copper:
    name: str
    thickness: float
    plane: bool = False


@dataclass
class Stackup:
    copper: list = field(default_factory=list)
    # (thickness, permittivity) of what lies under each copper layer but the last
    between: list = field(default_factory=list)
    # whether the board's file says it, else a common build is assumed
    detected: bool = False
    # whether its planes are the board's own, else assumed
    planes_detected: bool = False

    @property
    def thickness(self) -> float:
        return sum(c.thickness for c in self.copper) + sum(h for h, _ in self.between)

    def signal_layers(self) -> list:
        """The layers a track's impedance is worked out on: the two outer ones, and every inner one that is no plane."""
        last = len(self.copper) - 1
        return [i for i, c in enumerate(self.copper) if i in (0, last) or not c.plane]

    def _plane(self, i: int, step: int) -> Optional[tuple]:
        """The nearest plane from layer `i` going up (-1) or down (1): (distance, permittivity between), or None."""
        height = through = 0.0
        j = i
        while 0 <= j + step < len(self.copper):
            h, er = self.between[j if step > 0 else j - 1]
            height += h
            through += h / er
            j += step
            if self.copper[j].plane:
                return (height, height / through)
            height += self.copper[j].thickness
            through += self.copper[j].thickness / FR4
        return None

    def line(self, i: int) -> Optional[impedance.Line]:
        """Layer `i`'s surroundings for impedance, or None where no plane is near it."""
        if i in (0, len(self.copper) - 1):
            under = self._plane(i, 1 if i == 0 else -1)
            return impedance.Line(self.copper[i].thickness, under) if under else None
        below, above = self._plane(i, 1), self._plane(i, -1)
        return impedance.Line(self.copper[i].thickness, below, above, outer=False) if below or above else None


def _atom(item: Any, name: str) -> Optional[str]:
    found = next((c for c in item if isinstance(c, list) and c and c[0] == name), None)
    return found[1] if found and len(found) > 1 and isinstance(found[1], str) else None


def _size(item: Any, name: str) -> Optional[float]:
    try:
        return float(_atom(item, name) or "")
    except ValueError:
        return None


def sheets(layer: list) -> list:
    """A dielectric's sheets: one, or several, where each one's sizes follow an "addsublayer" in the same list."""
    out: list = [[]]
    for x in layer[2:]:
        if x == "addsublayer":
            out.append([])
        else:
            out[-1].append(x)
    return out


def head_of(text: str) -> str:
    """The start of a board's text that holds its layers and its setup, whole by itself: a big board's copper is never read."""
    end = _BODY.search(text)
    return text[: end.start()] + "\n)" if end else text


def _from_file(setup: list, names: list) -> Optional[Stackup]:
    """The stackup as the board's setup gives it, or None where it gives none, or one that isn't these copper layers."""
    layers = next((c for c in setup if isinstance(c, list) and c and c[0] == "stackup"), None)
    if layers is None:
        return None
    out = Stackup(detected=True)
    height = through = 0.0
    for layer in (x for x in layers if isinstance(x, list) and x and x[0] == "layer"):
        kind = (_atom(layer, "type") or "").lower()
        if kind == "copper":
            if out.copper:
                if height <= 0:
                    return None
                out.between.append((height, height / through))
            height = through = 0.0
            out.copper.append(Copper(str(layer[1]), _size(layer, "thickness") or OUTER))
        elif kind in ("core", "prepreg", "dielectric") and out.copper:
            for sheet in sheets(layer):
                h, er = _size(sheet, "thickness") or 0.0, _size(sheet, "epsilon_r") or FR4
                height, through = height + h, through + h / max(er, 1.0)
    return out if [c.name for c in out.copper] == names else None


def common(names: list, thickness: float) -> Stackup:
    """A common build: thin prepreg under each outer layer (0.21 mm on four layers, 0.1 mm on more), cores and prepregs in turn
    inside, the cores sharing the rest of the thickness; one core on two layers."""
    n = len(names)
    out = Stackup(copper=[Copper(name, OUTER if i in (0, n - 1) else INNER) for i, name in enumerate(names)])
    left = max(0.2, thickness - sum(c.thickness for c in out.copper))
    if n <= 2:
        out.between = [(left, FR4)] * (n - 1)
        return out
    prepreg, er = (0.21, 4.4) if n == 4 else (0.1, 4.1)
    prepregs, cores = n // 2, n - 1 - n // 2
    if cores == 0 or prepreg * prepregs > 0.8 * left:
        out.between = [(left / (n - 1), FR4)] * (n - 1)
        return out
    core = (left - prepreg * prepregs) / cores
    out.between = [(prepreg, er) if i % 2 == 0 else (core, 4.6) for i in range(n - 1)]
    return out


def _area(pts: list) -> float:
    return abs(sum(x0 * y1 - x1 * y0 for (x0, y0), (x1, y1) in zip(pts, [*pts[1:], *pts[:1]]))) / 2


def read(text: str, pours: Optional[list] = None, board_area: float = 0.0) -> Optional[Stackup]:
    """The stackup of a board from its file's text and its pours ((layer name, the outline's points in mm), …; None where KiCad
    couldn't list them), `board_area` in mm². None where the text names no copper layers."""
    items = {item[0]: item for item in boards.top_level(head_of(text), {"general", "layers", "setup"})}
    table = [x for x in items.get("layers", [])[1:] if isinstance(x, list) and len(x) > 2]
    copper = [x for x in table if str(x[1]).endswith(".Cu")]
    if len(copper) < 2:
        return None
    # (the file lists the back copper in its own place by number, not always last: top, the inner ones in order, bottom)
    copper.sort(key=lambda x: (x[1] == "B.Cu", x[1] != "F.Cu", int(re.sub(r"\D", "", x[1]) or 0)))
    names = [x[1] for x in copper]
    out = _from_file(items.get("setup", []), names) or common(names, _size(items.get("general", []), "thickness") or 1.6)
    covered: dict = {}
    for layer, pts in pours or []:
        covered[layer] = covered.get(layer, 0.0) + _area(pts)
    power = {x[1] for x in copper if x[2] == "power"}
    for c in out.copper:
        c.plane = c.name in power or (board_area > 0 and covered.get(c.name, 0.0) >= PLANE_SHARE * board_area)
    out.planes_detected = any(c.plane for c in out.copper)
    if not out.planes_detected:
        # (nothing poured: the layer under each outer one, as boards are built; on two layers, each is the other's)
        for i in {1, len(names) - 2} if len(names) > 2 else {0, 1}:
            out.copper[i].plane = True
    return out
