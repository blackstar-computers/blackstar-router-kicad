"""Guards the window's drawing (app.Window.show) on its second and later draws, the ones every poll makes: a state drawn again is
left as it is, a state with only new words or a new bar value is set in place on the controls already there, and any other state
is built afresh and drawn again after it.

Breaks if: show() keeps something other than the state it drew (once, the buttons' list, which raised on every second draw and
ended each press in the plugin's own error); a poll rebuilds the window instead of setting its words and bar in place; or a
sweeping bar is not kept moving.

Runs on the stand-in wx (fake_wx) where no wxPython is installed, the checks' environment; window_pictures.py draws the real one.
"""

from __future__ import annotations

import importlib
import unittest

from tests import fake_wx

fake_wx.install()
app = importlib.import_module("plugins.blackstar_router.app")
words = importlib.import_module("plugins.blackstar_router.words")


def nothing():
    pass


def texts(w):
    return [c.label for c in w.panel.children if c.label]


@unittest.skipUnless(isinstance(app.Window.__mro__[1], type) and app.Window.__mro__[1].__module__ == fake_wx.__name__, "a real wxPython: window_pictures.py draws it")
class Drawing(unittest.TestCase):
    def setUp(self):
        self.w = app.Window()

    def test_each_kind_of_redraw(self):
        w = self.w
        w.show("Route b.kicad_pcb on router.blackstar.inc?", ["It goes to the router.", ("small", "By sending you agree.")], [("Route this board", nothing), ("Use a key…", nothing), ("Cancel", nothing)])
        self.assertTrue(w.IsShown())
        notice = list(w.panel.children)
        # (drawn again unchanged: nothing touched)
        w.show("Route b.kicad_pcb on router.blackstar.inc?", ["It goes to the router.", ("small", "By sending you agree.")], [("Route this board", nothing), ("Use a key…", nothing), ("Cancel", nothing)])
        self.assertEqual(w.panel.children, notice)
        # (another state: built afresh, its bar sweeping)
        w.show("Routing b.kicad_pcb", words.waiting(words.not_answering("network", 30)), [("Cancel", nothing)], gauge=-1)
        self.assertTrue(all(c.destroyed for c in notice))
        waiting = list(w.panel.children)
        self.assertTrue(w._pulse.running)
        # (the next poll, only its words new: set in place, the bar still the one sweeping)
        w.show("Routing b.kicad_pcb", words.waiting(words.not_answering("network", 33)), [("Cancel", nothing)], gauge=-1)
        self.assertEqual(w.panel.children, waiting)
        self.assertIn("The router has not answered for 33 s. The plugin keeps asking.", texts(w))
        self.assertTrue(w._pulse.running)
        # (a measured bar, then its next poll: the value set on the same bar)
        w.show("Routing b.kicad_pcb", ["24 connections still open", "about 3 min left"], [("Cancel", nothing)], gauge=0.25)
        self.assertFalse(w._pulse.running)
        routing = list(w.panel.children)
        bar = w._bar
        w.show("Routing b.kicad_pcb", ["6 connections still open", "about 2 min left"], [("Cancel", nothing)], gauge=0.75)
        self.assertEqual(w.panel.children, routing)
        self.assertIs(w._bar, bar)
        self.assertEqual(bar.value, 750)
        self.assertIn("6 connections still open", texts(w))
        # (the result: built afresh, and drawn again after it)
        w.show("Routed", ["all 40, none left open"], [("Apply to board", nothing), ("Don't apply", nothing)])
        w.show("Applied", ["Laid 40 tracks."], [("Close", nothing)])
        self.assertEqual(texts(w)[:2], ["Applied", "Laid 40 tracks."])

    def test_a_choice_among_the_lines(self):
        # (the notice of a board with tracks of its own: its options drawn in order, the one given as picked set, each press
        # told with that option's value; and the same state drawn again keeps what the person picked)
        picks = []
        choice = ("choice", words.ROUTING_CHOICES, "keep", picks.append)
        lines = ["It goes to the router.", choice, ("small", "By sending you agree.")]
        buttons = [("Route this board", nothing), ("Cancel", nothing)]
        self.w.show("Route b.kicad_pcb on router.blackstar.inc?", lines, buttons)
        radios = [c for c in self.w.panel.children if isinstance(c, fake_wx._Radio)]
        self.assertEqual([r.label for r in radios], [label for label, _ in words.ROUTING_CHOICES])
        self.assertEqual([r.value for r in radios], [True, False])
        # (drawn between the line before it and the line after it)
        labels = texts(self.w)
        self.assertLess(labels.index("It goes to the router."), labels.index(radios[0].label))
        self.assertLess(labels.index(radios[1].label), labels.index("By sending you agree."))
        radios[1].pick()
        self.assertEqual(picks, ["afresh"])
        self.w.show("Route b.kicad_pcb on router.blackstar.inc?", lines, buttons)
        self.assertEqual([c for c in self.w.panel.children if isinstance(c, fake_wx._Radio)], radios)
        self.assertEqual([r.value for r in radios], [False, True])
        # (the same options asked again by another caller, with nothing drawn between: built afresh, so a press tells the new
        # caller and never the one whose question is over)
        later = []
        self.w.show("Route b.kicad_pcb on router.blackstar.inc?", ["It goes to the router.", ("choice", words.ROUTING_CHOICES, "keep", later.append), ("small", "By sending you agree.")], buttons)
        again = [c for c in self.w.panel.children if isinstance(c, fake_wx._Radio)]
        self.assertTrue(all(r.destroyed for r in radios))
        self.assertEqual([r.value for r in again], [True, False])
        again[1].pick()
        self.assertEqual([picks, later], [["afresh"], ["afresh"]])

    def test_words_are_shown_as_written(self):
        self.w.show("Route R&D.kicad_pcb?", ["R&D.kicad_pcb goes to the router."], [("Cancel", nothing)])
        self.assertIn("R&D.kicad_pcb goes to the router.", texts(self.w))


if __name__ == "__main__":
    unittest.main()
