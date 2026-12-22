"""A track's impedance over its reference planes, and the track width that gives a wanted one: closed-form models, written from
the papers they are named after. Lengths in mm, impedances in ohms, a pair's always its differential one.

- Microstrip (an outer layer): E. Hammerstad and O. Jensen, IEEE MTT-S Digest, 1980.
- Coupled microstrip: M. Kirschning and R. H. Jansen, IEEE Trans. MTT-32(1), 1984 (static), thickness by Hammerstad and Jensen.
- Stripline (an inner layer between planes): S. B. Cohn, IRE Trans. MTT-2, 1954 and MTT-3(5), 1955; H. A. Wheeler, IEEE Trans.
  MTT-26(11), 1978, off centre by the superposition in B. C. Wadell, Transmission Line Design Handbook, 1991.

An estimate to route by, not a fab's calculation: no copper poured beside the track is counted, and the solder mask over an
outer layer only as MASK says. tests/test_impedance.py holds it to a field solver's values.
"""

from __future__ import annotations

import math
from typing import Callable, Optional

ETA0 = 376.730313668
# Two corrections the formulas leave out, both fitted to a field solver's values. MASK: the share the solder mask over an outer
# layer (about 20 µm at a permittivity of 3.8) takes off a single track's impedance, and off a pair's, whose field between its
# two tracks runs through the mask: more the nearer they stand (a gap in mm). OFF_CENTRE: how much high the superposition
# reads for a track nearer one plane than the other, by the log of the two distances' ratio, single and pair.
MASK, MASK_PAIR = 0.03, (0.022, 0.0100)
OFF_CENTRE, OFF_CENTRE_PAIR = 0.040, 0.021


def _z01(u: float) -> float:
    f = 6 + (2 * math.pi - 6) * math.exp(-((30.666 / u) ** 0.7528))
    return ETA0 / (2 * math.pi) * math.log(f / u + math.sqrt(1 + (2 / u) ** 2))


def _eps(u: float, er: float) -> float:
    a = 1 + math.log((u**4 + (u / 52) ** 2) / (u**4 + 0.432)) / 49 + math.log(1 + (u / 18.1) ** 3) / 18.7
    b = 0.564 * ((er - 0.9) / (er + 3)) ** 0.053
    return (er + 1) / 2 + (er - 1) / 2 * (1 + 10 / u) ** (-a * b)


def _thicker(u: float, t: float, er: float) -> "tuple[float, float]":
    """How much wider a track of thickness `t` acts, in air and on its dielectric (all over the dielectric's height)."""
    if t <= 0:
        return 0.0, 0.0
    coth = 1 / math.tanh(math.sqrt(6.517 * u))
    air = t / math.pi * math.log(1 + 4 * math.e / (t * coth * coth))
    return air, 0.5 * (1 + 1 / math.cosh(math.sqrt(max(0.0, er - 1)))) * air


def microstrip(w: float, h: float, t: float, er: float) -> float:
    u = w / h
    _, on = _thicker(u, t / h, er)
    return _z01(u + on) / math.sqrt(_eps(u + on, er))


def coupled_microstrip(w: float, s: float, h: float, t: float, er: float) -> float:
    """The differential impedance of two tracks `w` wide, `s` apart."""
    u, g = w / h, s / h
    if t > 0:
        _, on = _thicker(u, t / h, er)
        dt = t / h / (g * er)
        u += on * (1 - 0.5 * math.exp(-0.69 * on / dt)) + dt
    zl = _z01(u) / math.sqrt(_eps(u, er))
    e0 = _eps(u, er)
    q1 = 0.8695 * u**0.194
    q2 = 1 + 0.7519 * g + 0.189 * g**2.31
    q3 = 0.1975 + (16.6 + (8.4 / g) ** 6) ** -0.387 + math.log(g**10 / (1 + (g / 3.4) ** 10)) / 241
    q4 = 2 * q1 / q2 / (math.exp(-g) * u**q3 + (2 - math.exp(-g)) * u**-q3)
    ao = 0.7287 * (e0 - 0.5 * (er + 1)) * (1 - math.exp(-0.179 * u))
    bo = 0.747 * er / (0.15 + er)
    co = bo - (bo - 0.207) * math.exp(-0.414 * u)
    do = 0.593 + 0.694 * math.exp(-0.562 * u)
    eo = (0.5 * (er + 1) + ao - e0) * math.exp(-co * g**do) + e0
    q5 = 1.794 + 1.14 * math.log(1 + 0.638 / (g + 0.517 * g**2.43))
    q6 = 0.2305 + math.log(g**10 / (1 + (g / 5.8) ** 10)) / 281.3 + math.log(1 + 0.598 * g**1.154) / 5.1
    q7 = (10 + 190 * g * g) / (1 + 82.3 * g**3)
    q8 = math.exp(-6.5 - 0.95 * math.log(g) - (g / 0.15) ** 5)
    q9 = math.log(q7) * (q8 + 1 / 16.5)
    q10 = q4 - q5 / q2 * math.exp(q6 * math.log(u) * u**-q9)
    return 2 * zl * math.sqrt(e0 / eo) / (1 - zl / ETA0 * math.sqrt(e0) * q10)


def _k_ratio(k: float, kp: float) -> float:
    """K(k)/K(k'), the complete elliptic integrals, by the arithmetic-geometric mean."""

    def mean(a: float, b: float) -> float:
        for _ in range(40):
            a, b = (a + b) / 2, math.sqrt(a * b)
        return a

    return mean(1.0, k) / mean(1.0, kp)


def _stripline(w: float, b: float, t: float) -> float:
    """A centred track between planes `b` apart, in air."""
    if t <= 0:
        a = math.pi * w / (2 * b)
        return ETA0 / 4 * _k_ratio(1 / math.cosh(a), math.tanh(a))
    x = t / b
    m = 2 / (1 + 2 / 3 * x / (1 - x))
    dw = x / (math.pi * (1 - x)) * (1 - 0.5 * math.log((x / (2 - x)) ** 2 + (0.0796 * x / (w / b + 1.1 * x)) ** m))
    k = 8 / math.pi / (w / (b - t) + dw)
    return ETA0 / (4 * math.pi) * math.log(1 + k / 2 * (k + math.sqrt(k * k + 6.27)))


def _fringe(x: float) -> float:
    if x <= 0:
        return 2 * math.log(2) / math.pi
    y = 1 / (1 - x)
    return (2 * y * math.log(y + 1) - (y - 1) * math.log(y * y - 1)) / math.pi


def _coupled_stripline(w: float, s: float, b: float, t: float) -> float:
    """The odd-mode impedance of one track of a centred pair, in air."""
    k = math.tanh(math.pi * w / (2 * b)) / math.tanh(math.pi * (w + s) / (2 * b))
    odd = ETA0 / 4 * _k_ratio(math.sqrt((1 - k) * (1 + k)), k)
    if t <= 0:
        return odd
    thick, thin = _stripline(w, b, t), _stripline(w, b, 0)
    if s >= 5 * t:
        return 1 / (1 / thick + _fringe(t / b) / _fringe(0) * (1 / odd - 1 / thin))
    return 1 / (1 / odd + (1 / thick - 1 / thin) - 2 / ETA0 * (_fringe(t / b) - _fringe(0)) + 2 * t / (ETA0 * s))


def _between(low: float, er_low: float, high: float, er_high: float) -> float:
    """One track's impedance from its impedance in air to the plane under it and to the one over it."""
    filled = 0.5 * ETA0 * (er_low / low + er_high / high)
    air = 0.5 * ETA0 * (1 / low + 1 / high)
    return ETA0 / math.sqrt(filled * air)


class Line:
    """A layer's surroundings: `outer` with one plane `below` = (height, permittivity) from it, or an inner layer with one below
    and one above, either None where that side has none."""

    def __init__(self, t: float, below: Optional[tuple], above: Optional[tuple] = None, outer: bool = True):
        self.t, self.below, self.above, self.outer = t, below, above, outer

    def ohms(self, w: float, gap: Optional[float] = None) -> float:
        """The impedance of a track `w` wide, or of a pair of them `gap` apart."""
        if self.outer:
            h, er = self.below
            if gap is None:
                return microstrip(w, h, self.t, er) * (1 - MASK)
            return coupled_microstrip(w, gap, h, self.t, er) * (1 - MASK_PAIR[0] - MASK_PAIR[1] / max(gap, 0.08))
        sides = [s for s in (self.below, self.above) if s is not None]
        # (a side with no plane: one far enough off to hold little of the field)
        far = (8 * max(h for h, _ in sides), sides[0][1])
        (h1, e1), (h2, e2) = self.below or far, self.above or far
        uneven = abs(math.log(h1 / h2))
        if gap is None:
            both = _between(_stripline(w, 2 * h1 + self.t, self.t), e1, _stripline(w, 2 * h2 + self.t, self.t), e2)
            return both / (1 + OFF_CENTRE * uneven)
        low, high = (_coupled_stripline(w, gap, 2 * h + self.t, self.t) for h in (h1, h2))
        return 2 * _between(low, e1, high, e2) / (1 + OFF_CENTRE_PAIR * uneven)


def width_for(ohms: Callable[[float], float], target: float, least: float, most: float) -> Optional[float]:
    """The track width between `least` and `most` whose impedance is `target` (a wider track's is lower), or None where none is."""
    if not ohms(most) <= target <= ohms(least):
        return None
    lo, hi = least, most
    for _ in range(50):
        mid = (lo + hi) / 2
        lo, hi = (mid, hi) if ohms(mid) > target else (lo, mid)
    return (lo + hi) / 2
