"""Guards the notice's impedances: the closed-form models (impedance.py) against a field solver's values, on cross-sections the
models' two corrections were not fitted to.

Breaks if: a formula is changed or mistyped, a pair's impedance is given as one track's, or the width found for an impedance
doesn't come back to it.
"""

from __future__ import annotations

import unittest

from plugins.blackstar_router import impedance

# (copper's thickness, the plane below and above: (distance, permittivity) or None, track width, a pair's gap or None, ohms) by
# a two-dimensional field solver. A plane on one side alone is an outer layer under solder mask
# (0.0254 mm over the board and 0.015 mm over copper, at a permittivity of 3.8). mm.
SOLVED = [
    (0.035, (0.075, 3.9), None, 0.112, None, 51.6),
    (0.035, (0.14, 4.2), None, 0.112, None, 68.7),
    (0.035, (0.14, 4.2), None, 0.21, None, 52.7),
    (0.035, (0.28, 4.6), None, 0.224, None, 70.2),
    (0.035, (0.28, 4.6), None, 0.42, None, 52.8),
    (0.0175, (0.12, 4.2), (0.3, 4.5), 0.1, None, 56.6),
    (0.0175, (0.12, 4.2), (0.3, 4.5), 0.2, 0.12, 70.0),
    (0.0175, (0.3, 4.6), (0.12, 4.2), 0.1, 0.18, 101.2),
    (0.0175, (0.08, 4), (0.8, 4.5), 0.1, None, 50.8),
    (0.0175, (0.08, 4), (0.8, 4.5), 0.2, 0.12, 62.3),
    (0.035, (0.075, 3.9), None, 0.112, 0.1, 85.2),
    (0.035, (0.14, 4.2), None, 0.112, 0.1, 98.4),
    (0.035, (0.14, 4.2), None, 0.21, 0.1, 79.0),
    (0.035, (0.28, 4.6), None, 0.224, 0.1, 86.5),
    (0.035, (0.28, 4.6), None, 0.42, 0.1, 70.2),
    (0.0175, (0.12, 4.2), (0.3, 4.5), 0.1, 0.12, 93.2),
    (0.0175, (0.12, 4.2), (0.3, 4.5), 0.2, 0.18, 74.7),
    (0.0175, (0.3, 4.6), (0.12, 4.2), 0.2, None, 40.9),
    (0.0175, (0.08, 4), (0.8, 4.5), 0.1, 0.12, 86.0),
    (0.0175, (0.08, 4), (0.8, 4.5), 0.2, 0.18, 65.7),
    (0.035, (0.075, 3.9), None, 0.112, 0.16, 92.9),
    (0.035, (0.14, 4.2), None, 0.112, 0.16, 111.9),
    (0.035, (0.14, 4.2), None, 0.21, 0.16, 88.0),
    (0.035, (0.28, 4.6), None, 0.224, 0.16, 99.5),
    (0.035, (0.28, 4.6), None, 0.42, 0.16, 78.8),
    (0.0175, (0.12, 4.2), (0.3, 4.5), 0.1, 0.18, 101.2),
    (0.0175, (0.3, 4.6), (0.12, 4.2), 0.1, None, 56.7),
    (0.0175, (0.3, 4.6), (0.12, 4.2), 0.2, 0.12, 70.0),
    (0.0175, (0.08, 4), (0.8, 4.5), 0.1, 0.18, 91.8),
    (0.035, (0.075, 3.9), None, 0.112, 0.27, 98.4),
    (0.035, (0.14, 4.2), None, 0.112, 0.27, 124.0),
    (0.035, (0.14, 4.2), None, 0.21, 0.27, 95.8),
    (0.035, (0.28, 4.6), None, 0.224, 0.27, 113.7),
    (0.035, (0.28, 4.6), None, 0.42, 0.27, 87.8),
    (0.0175, (0.12, 4.2), (0.3, 4.5), 0.2, None, 40.9),
    (0.0175, (0.3, 4.6), (0.12, 4.2), 0.1, 0.12, 93.3),
    (0.0175, (0.3, 4.6), (0.12, 4.2), 0.2, 0.18, 74.7),
    (0.0175, (0.08, 4), (0.8, 4.5), 0.2, None, 36.0),
]
WITHIN = 0.035


def line(t, below, above):
    return impedance.Line(t, below, above, outer=above is None)


class Impedance(unittest.TestCase):
    def test_it_agrees_with_a_field_solver(self):
        for t, below, above, w, gap, ohms in SOLVED:
            with self.subTest(below=below, above=above, w=w, gap=gap):
                self.assertAlmostEqual(line(t, below, above).ohms(w, gap) / ohms, 1, delta=WITHIN)

    def test_the_width_found_gives_the_impedance_asked_for(self):
        outer = line(0.035, (0.21, 4.4), None)
        w = impedance.width_for(outer.ohms, 50, 0.1, 1.2)
        self.assertAlmostEqual(outer.ohms(w), 50, delta=0.1)
        w = impedance.width_for(lambda x: outer.ohms(x, 0.15), 90, 0.1, 0.8)
        self.assertAlmostEqual(outer.ohms(w, 0.15), 90, delta=0.1)

    def test_an_impedance_no_width_in_range_gives_is_none(self):
        outer = line(0.035, (0.21, 4.4), None)
        self.assertIsNone(impedance.width_for(outer.ohms, 200, 0.1, 1.2))
        self.assertIsNone(impedance.width_for(outer.ohms, 5, 0.1, 1.2))


if __name__ == "__main__":
    unittest.main()
