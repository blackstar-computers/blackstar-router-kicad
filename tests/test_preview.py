"""Guards the board's drawing in the window (preview.read and preview.routed, the lines under it, and the window's cards): what
a person is shown as "the routes that stay" must be the open board's own tracks and vias, and a result's drawing the copper
the router laid over the copper the board keeps.

Breaks if: a track or via KiCad gives is dropped or put on another layer; an arc is drawn the wrong way round; a board whose
items KiCad can't give draws something made up instead of nothing; a result counts a kept track as the router's, or draws one
the change removes; the line under the drawing stops following the pick; or the two cards stop being built.
"""

from __future__ import annotations

import importlib
import math
import types
import unittest

from tests import fake_wx

fake_wx.install()
app = importlib.import_module("plugins.blackstar_router.app")
boards = importlib.import_module("plugins.blackstar_router.board")
drawn = importlib.import_module("plugins.blackstar_router.drawn")
preview = importlib.import_module("plugins.blackstar_router.preview")
words = importlib.import_module("plugins.blackstar_router.words")

MM = preview.NM


def v(x, y):
    return types.SimpleNamespace(x=int(x * MM), y=int(y * MM))


class BoardRectangle:
    """One of the board's drawn shapes as KiCad's API gives a rectangle."""

    def __init__(self, layer, a, b):
        self.layer, self.top_left, self.bottom_right = layer, a, b


class Board:
    def __init__(self, fail=None):
        from kipy.board_types import BoardLayer

        self.fail = fail
        self.tracks = [
            types.SimpleNamespace(start=v(1, 1), end=v(9, 1), layer=BoardLayer.BL_F_Cu, width=int(0.25 * MM)),
            types.SimpleNamespace(start=v(1, 0), mid=v(1 - math.sqrt(0.5), 1 - math.sqrt(0.5) + 0), end=v(0, 1), layer=BoardLayer.BL_In2_Cu, width=int(0.2 * MM)),
        ]
        self.vias = [types.SimpleNamespace(position=v(9, 1), diameter=int(0.6 * MM))]
        size = types.SimpleNamespace(size=v(1.4, 0.6), shape=0)
        self.pads = [types.SimpleNamespace(position=v(5, 5), padstack=types.SimpleNamespace(copper_layers=[size], angle=types.SimpleNamespace(degrees=90.0)))]
        self.shapes = [BoardRectangle(BoardLayer.BL_Edge_Cuts, v(0, 0), v(20, 10)), BoardRectangle(BoardLayer.BL_F_SilkS, v(-50, -50), v(50, 50))]

    def get_tracks(self):
        if self.fail:
            raise self.fail
        return self.tracks

    def get_vias(self):
        return self.vias

    def get_pads(self):
        return self.pads

    def get_shapes(self):
        return self.shapes


class Reading(unittest.TestCase):
    def test_the_boards_own_copper_its_pads_and_its_edge(self):
        pic = preview.read(Board())
        self.assertEqual((pic.track_count, pic.via_count), (2, 1))
        self.assertEqual(pic.tracks[0], ("F.Cu", 0.25, [(1.0, 1.0), (9.0, 1.0)]))
        # (the arc as a polyline from its start to its end, through its middle point's side: every point a unit from (1, 1))
        layer, width, pts = pic.tracks[1]
        self.assertEqual((layer, width, pts[0], pts[-1]), ("In2.Cu", 0.2, (1.0, 0.0), (0.0, 1.0)))
        self.assertGreater(len(pts), 3)
        for x, y in pts:
            self.assertAlmostEqual(math.hypot(x - 1, y - 1), 1.0, places=5)
            self.assertLessEqual(x, 1.0 + 1e-6)
        self.assertEqual(pic.vias, [(9.0, 1.0, 0.6)])
        # (a pad turned a quarter is drawn as tall as it was wide)
        self.assertEqual(pic.pads, [(5.0, 5.0, 0.6, 1.4, False)])
        # (framed by the board's edge alone: the silkscreen's far larger box is not the board)
        self.assertEqual(pic.bounds, (0.0, 0.0, 20.0, 10.0))
        self.assertEqual(len(pic.outline), 1)

    def test_a_kicad_that_gives_no_items_draws_nothing(self):
        from kipy.errors import ApiError

        self.assertIsNone(preview.read(Board(fail=ApiError("no"))))
        self.assertIsNone(preview.read(object()))

    def test_three_points_on_a_line_are_drawn_as_they_are(self):
        self.assertEqual(preview.arc((0, 0), (1, 0), (2, 0)), [(0, 0), (1, 0), (2, 0)])

    def test_a_results_drawing_is_what_stays_and_what_the_router_laid(self):
        own = boards.Track(start=(0, 0), end=(MM, 0), width=MM // 4, layer="F.Cu", net="A")
        going = boards.Track(start=(0, MM), end=(MM, MM), width=MM // 4, layer="B.Cu", net="B")
        sent = boards.Copper(tracks={"own": own, "going": going}, vias={"v": boards.Via(position=(MM, 0), diameter=MM // 2, drill=MM // 4, layers=("F.Cu", "B.Cu"), kind="through", net="A")})
        new = boards.Track(start=(0, 2 * MM), end=(MM, 2 * MM), width=MM // 5, layer="In1.Cu", net="B")
        change = boards.Change(remove_tracks=["going"], add_tracks=[new])
        base = preview.read(Board())
        pic = preview.routed(base, sent, change)
        self.assertEqual(pic.tracks, [("F.Cu", 0.25, [(0.0, 0.0), (1.0, 0.0)])])
        self.assertEqual(pic.laid, [("In1.Cu", 0.2, [(0.0, 2.0), (1.0, 2.0)])])
        self.assertEqual((pic.vias, pic.laid_vias), ([(1.0, 0.0, 0.5)], []))
        # (its counts are the router's own copper, and it is framed as the notice's drawing was)
        self.assertEqual((pic.track_count, pic.via_count, pic.bounds, pic.pads), (1, 0, base.bounds, base.pads))
        self.assertIsNone(preview.routed(None, sent, change))


class Saying(unittest.TestCase):
    def test_the_line_under_the_drawing_follows_the_pick(self):
        self.assertEqual(words.routes_line(1343, 367, "keep"), "In colour: its 1,343 tracks and 367 vias stay as they are, and the router lays only what is still open.")
        self.assertEqual(words.routes_line(1343, 367, "afresh"), "Greyed: its 1,343 tracks and 367 vias are removed, and the router lays every connection again.")
        # (locked tracks are said to go too: the router keeps nothing by KiCad's lock)
        self.assertIn("its 5 tracks and 1 via, 2 locked ones too, are removed", words.routes_line(5, 1, "afresh", 2))
        self.assertNotIn("locked", words.routes_line(5, 1, "keep", 2))
        self.assertEqual(words.routes_line(0, 0, "keep"), "No tracks or vias yet: the router lays every connection.")

    def test_a_results_two_counts_stand_in_two_cards(self):
        _, lines = words.result({"made": 1674, "open": 3, "rule_errors": 2, "made_line": "1,674 of 1,677, 3 left open", "judge_line": "by KiCad's own check"})
        columns, *rest = words.figures(lines)
        self.assertEqual(columns, ("columns", [
            [("card", [("figure", "1,674", False), "connections made", ("quiet", "1,674 of 1,677, 3 left open")])],
            [("card", [("figure", "2", True), "rule errors added", ("quiet", "by KiCad's own check")])],
        ], "even"))
        # (what is still open follows, untouched; and lines that hold no two counts are left alone)
        self.assertEqual(rest, lines[4:])
        self.assertTrue(rest[0].startswith("3 connections are still open"))
        self.assertEqual(words.figures(["40 connections made"]), ["40 connections made"])

    def test_a_results_line_says_the_grey_only_where_something_stayed(self):
        self.assertEqual(words.laid_line(1790, 404, False), "In colour: the 1,790 tracks and 404 vias the router laid.")
        self.assertEqual(words.laid_line(12, 1, True), "In colour: the 12 tracks and 1 via the router laid. In grey: the board's own, kept.")


@unittest.skipUnless(isinstance(app.Window.__mro__[1], type) and app.Window.__mro__[1].__module__ == fake_wx.__name__, "a real wxPython: window_pictures.py draws it")
class Drawing(unittest.TestCase):
    def test_two_cards_side_by_side_and_a_pick_redraws_the_board(self):
        pic = preview.read(Board())
        picked = {"routing": "keep"}
        choice = ("choice", words.ROUTING_CHOICES, "keep", lambda value: picked.__setitem__("routing", value))
        board_card = ("card", [("title", "The board's own routes"), ("board", pic, lambda: picked["routing"], lambda mode: words.routes_line(2, 1, mode)), choice])
        rules_card = ("card", [("title", "Rules in b.kicad_pro (mm)"), ("table", ("Net class", "Nets"), (("Default", "4"), ("Unused", "0")))])
        w = app.Window()
        lines = ["Sends the board.", ("columns", [[board_card], [rules_card]]), ("small", "By sending you agree.")]
        w.show("Route b.kicad_pcb on router.blackstar.inc?", lines, [("Route this board", lambda: None), ("Cancel", lambda: None)])
        pane = next(c for c in w.panel.children if any(isinstance(k, drawn.Card) for k in c.children))
        cards = [c for c in pane.children if isinstance(c, drawn.Card)]
        self.assertEqual(len(cards), 2)
        drawings = [c for c in cards[0].children if isinstance(c, drawn.BoardPicture)]
        self.assertEqual(len(drawings), 1)
        # (a line's own breaks are the window's to place)
        said = [c.label.replace("\n", " ") for c in cards[0].children if c.label]
        self.assertEqual(said[:2], ["The board's own routes", words.routes_line(2, 1, "keep")])
        self.assertEqual([c.label for c in cards[1].children if c.label][:3], ["Rules in b.kicad_pro (mm)", "Net class", "Nets"])
        # (the pick: told, and the line under the drawing says the new pick's words, in place)
        radios = [c for c in cards[0].children if isinstance(c, fake_wx._Radio)]
        before = list(w.panel.children)
        radios[1].pick()
        self.assertEqual(picked["routing"], "afresh")
        self.assertIn(words.routes_line(2, 1, "afresh"), [c.label.replace("\n", " ") for c in cards[0].children])
        self.assertEqual(w.panel.children, before)
        # (a screen too short for them: the cards' pane is that much shorter and scrolls, the buttons stay in sight)
        self.assertEqual(pane.GetMinSize().height, 540)
        fake_wx._Sizer.asks = 918
        self.addCleanup(setattr, fake_wx._Sizer, "asks", 700)
        short = app.Window()
        short.show("Route b.kicad_pcb on router.blackstar.inc?", lines, [("Route this board", lambda: None), ("Cancel", lambda: None)])
        self.assertEqual(short._pane.GetMinSize().height, 540 - 150)
        # (the same state drawn again is left as it is, whatever is picked: the person's pick is not drawn over)
        w.show("Route b.kicad_pcb on router.blackstar.inc?", lines, [("Route this board", lambda: None), ("Cancel", lambda: None)])
        self.assertEqual(w.panel.children, before)
