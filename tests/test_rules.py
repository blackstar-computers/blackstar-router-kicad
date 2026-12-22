"""Guards the notice's list of a board's rules (rules.read, words.rules_list, the window's table): what a person checks before
a board is sent must be what the files that are sent say.

Breaks if: a class's unset size stops falling back to the project's Default and then to KiCad's own; a net is counted in a
class by anything but the project's labels and patterns (a pattern as a wildcard over the whole name, or a regular expression
found at the name's start), or left out of Default when it has none; a KiCad 8 project's nets, listed in their classes, stop
counting; a project file that isn't one lists made-up rules; or the window stops drawing the table, or lets a project of many
classes grow it past the screen.
"""

from __future__ import annotations

import importlib
import json
import unittest

from tests import fake_wx

fake_wx.install()
app = importlib.import_module("plugins.blackstar_router.app")
rules = importlib.import_module("plugins.blackstar_router.rules")
window = importlib.import_module("plugins.blackstar_router.window")
words = importlib.import_module("plugins.blackstar_router.words")
opening = importlib.import_module("plugins.blackstar_router.opening")

PROJECT = {
    "board": {"design_settings": {"rules": {"min_clearance": 0.0, "min_track_width": 0.13, "min_via_diameter": 0.3, "min_through_hole_diameter": 0.15, "min_copper_edge_clearance": 0.3}}},
    "net_settings": {
        "meta": {"version": 5},
        "classes": [
            {"name": "Default", "clearance": 0.15, "track_width": 0.15, "via_diameter": 0.45, "via_drill": 0.3, "priority": 2147483647},
            {"name": "Power", "track_width": 0.5, "clearance": 0.2, "priority": 1},
            {"name": "USB", "diff_pair_width": 0.2, "diff_pair_gap": 0.15, "priority": 0},
            {"name": "Unused", "track_width": 0.3, "priority": 2},
        ],
        "netclass_patterns": [
            {"netclass": "Power", "pattern": "1V8|3V3*|VBUS"},
            {"netclass": "Power", "pattern": "/supply/*"},
            {"netclass": "USB", "pattern": "USB_D?"},
            {"netclass": "Ghost", "pattern": "SWCLK"},
        ],
        "netclass_assignments": {"VBUS": ["USB"], "LED": "Power"},
    },
}
NETS = ["", "1V8", "3V3_LDO", "VBUS", "Net-(U8-VBUS)", "/supply/5V", "USB_DP", "USB_DM", "USB_DET", "SWCLK", "LED", "GND"]


def read(project=PROJECT, dru=None, nets=NETS):
    return rules.read(json.dumps(project).encode(), dru, nets)


class Reading(unittest.TestCase):
    def test_each_class_with_its_sizes_and_its_nets(self):
        r = read()
        by = {c.name: c for c in r.classes}
        self.assertEqual([c.name for c in r.classes], ["Default", "Power", "USB", "Unused"])
        # (a size a class leaves out is the project's Default's)
        self.assertEqual((by["Power"].track, by["Power"].clearance, by["Power"].via, by["Power"].drill), (0.5, 0.2, 0.45, 0.3))
        self.assertEqual((by["USB"].track, by["USB"].pair_width, by["USB"].pair_gap), (0.15, 0.2, 0.15))
        self.assertIsNone(by["Power"].pair_width)
        # (Power: 1V8, 3V3_LDO and VBUS by the first pattern, read as a regular expression found at the name's start, so never
        # Net-(U8-VBUS); /supply/5V by the wildcard; LED by its label. USB: its two pairs' nets by "?", and VBUS by its label)
        self.assertEqual({c.name: c.nets for c in r.classes}, {"Default": 4, "Power": 5, "USB": 3, "Unused": 0})
        # (VBUS is in two classes; SWCLK's only class is one the project doesn't define, so it is Default's)
        self.assertEqual(r.shared, 1)
        self.assertTrue(r.from_project)
        self.assertEqual(r.minimums["min_track_width"], 0.13)
        # (a minimum the project leaves out is KiCad's own)
        self.assertEqual(r.minimums["min_hole_clearance"], 0.25)

    def test_no_project_file_is_kicads_defaults(self):
        r = rules.read(None, None, ["A", "B"])
        self.assertFalse(r.from_project)
        self.assertEqual([(c.name, c.nets, c.track, c.clearance, c.via, c.drill) for c in r.classes], [("Default", 2, 0.25, 0.2, 0.8, 0.4)])
        self.assertEqual(r.minimums, rules.DEFAULT_MINIMUMS)

    def test_an_older_projects_nets_are_listed_in_their_classes(self):
        old = {"net_settings": {"meta": {"version": 2}, "classes": [{"name": "Default"}, {"name": "HV", "track_width": 1.0, "nets": ["MAINS_L", "MAINS_N"]}]}}
        r = read(old, nets=["MAINS_L", "MAINS_N", "GND"])
        self.assertEqual({c.name: c.nets for c in r.classes}, {"Default": 1, "HV": 2})

    def test_nets_kicad_could_not_list_leave_the_counts_out(self):
        r = read(nets=None)
        self.assertTrue(all(c.nets is None for c in r.classes))
        self.assertNotIn("Nets", words.rules_list(r, "b.kicad_pro", None)[1][1])

    def test_a_file_that_is_no_project_lists_nothing(self):
        self.assertIsNone(rules.read(b"not json", None, NETS))
        self.assertIsNone(rules.read(b"[1, 2]", None, NETS))

    def test_a_label_that_is_no_class_name_is_passed_over(self):
        p = json.loads(json.dumps(PROJECT))
        p["net_settings"]["netclass_assignments"] = {"GND": [["Power"], {"a": 1}, 5], "1V8": {"a": 1}}
        self.assertEqual([c.nets for c in read(p, nets=["GND", "1V8"]).classes], [1, 1, 0, 0])

    def test_custom_rules_are_counted_comments_aside(self):
        dru = b'(version 1)\n# (rule "off" (constraint clearance (min 1mm)))\n(rule "hv" (constraint clearance (min 2mm)))\n( rule "pair"\n  (constraint diff_pair_gap (opt 0.15mm)))\n'
        self.assertEqual(rules.custom_rules(dru), (2, True))
        self.assertEqual(rules.custom_rules(b'(rule "hv" (constraint clearance (min 2mm)))'), (1, False))
        self.assertEqual(rules.custom_rules(None), (0, False))

    def test_the_run_reads_them_from_the_files_it_sends(self):
        class Net:
            def __init__(self, name):
                self.name = name

        class Board:
            def get_nets(self):
                return [Net(n) for n in NETS]

        class Run:
            board = Board()

        files = [("b.kicad_pro", json.dumps(PROJECT).encode()), ("b.kicad_dru", b'(rule "hv")')]
        r = opening.project_rules(Run(), files)
        self.assertEqual((r.custom, {c.name: c.nets for c in r.classes}["Power"]), (1, 5))
        # (a KiCad that can't list the board's nets: the classes still, without their counts)
        Run.board = object()
        self.assertIsNone(opening.project_rules(Run(), files).classes[0].nets)


class Saying(unittest.TestCase):
    def test_the_list_as_the_notice_shows_it(self):
        lines = words.rules_list(read(dru=b'(rule "hv")'), "b.kicad_pro", "b.kicad_dru")
        self.assertEqual(lines[0], ("title", "Rules in b.kicad_pro (mm)"))
        kind, header, rows = lines[1]
        self.assertEqual((kind, header), ("table", ("Net class", "Nets", "Track", "Clearance", "Via / drill", "Pair / gap")))
        self.assertEqual(rows, (
            ("Default", "4", "0.15", "0.15", "0.45 / 0.3", ""),
            ("Power", "5", "0.5", "0.2", "0.45 / 0.3", ""),
            ("USB", "3", "0.15", "0.15", "0.45 / 0.3", "0.2 / 0.15"),
            ("Unused", "0", "0.3", "0.15", "0.45 / 0.3", ""),
        ))
        self.assertEqual(lines[2:], [
            ("quiet", "Board minimums: track 0.13, via 0.3 / 0.15, hole to copper 0.25, hole to hole 0.25, copper to edge 0.3."),
            ("quiet", "1 custom rule in b.kicad_dru."),
            ("quiet", "1 net is in more than one class, and takes each size from the first of its classes, by priority, that sets it."),
        ])

    def test_a_board_sent_alone_is_told_kicads_defaults(self):
        lines = words.rules_list(rules.read(None, None, ["A"]), None, None)
        self.assertEqual(lines[0], ("title", "KiCad's default rules (mm)"))
        # (no class sets a pair's sizes: no column for them)
        self.assertEqual(lines[1][1:], (("Net class", "Nets", "Track", "Clearance", "Via / drill"), (("Default", "1", "0.25", "0.2", "0.8 / 0.4"),)))
        self.assertEqual(len(lines), 3)

    def test_a_long_class_name_keeps_its_start_and_its_end(self):
        long = {"net_settings": {"meta": {"version": 5}, "classes": [{"name": "HighSpeed_Differential_90R_USB3_SuperSpeed"}]}}
        name = words.rules_list(read(long, nets=[]), "b.kicad_pro", None)[1][2][1][0]
        self.assertEqual(name, "HighSpeed_…uperSpeed")
        self.assertLessEqual(len(name), words.CLASS_NAME)


@unittest.skipUnless(isinstance(app.Window.__mro__[1], type) and app.Window.__mro__[1].__module__ == fake_wx.__name__, "a real wxPython: window_pictures.py draws it")
class Drawing(unittest.TestCase):
    def table(self, rows):
        w = app.Window()
        lines = ["It goes to the router.", "Rules in b.kicad_pro (mm):", ("table", ("Net class", "Nets"), rows), ("small", "By sending you agree.")]
        w.show("Route b.kicad_pcb on router.blackstar.inc?", lines, [("Route this board", lambda: None), ("Cancel", lambda: None)])
        return w

    def test_the_table_is_drawn_with_its_header_over_its_rows(self):
        w = self.table((("Default", "4"), ("Power", "5")))
        labels = [c.label for c in w.panel.children if c.label]
        self.assertEqual(labels[2:9], ["Rules in b.kicad_pro (mm):", "Net class", "Nets", "Default", "4", "Power", "5"])
        # (each column as wide as its widest cell, the header's too: "Net class" is the widest of the first, "Nets" of the second)
        cells = [c for c in w.panel.children if c.label in ("Net class", "Default", "Power")]
        self.assertEqual(len({c.GetMinSize().width for c in cells}), 1)
        # (drawn again unchanged, nothing is touched; with another row, the state is built afresh)
        before = list(w.panel.children)
        w.show("Route b.kicad_pcb on router.blackstar.inc?", ["It goes to the router.", "Rules in b.kicad_pro (mm):", ("table", ("Net class", "Nets"), (("Default", "4"), ("Power", "5"))), ("small", "By sending you agree.")], [("Route this board", lambda: None), ("Cancel", lambda: None)])
        self.assertEqual(w.panel.children, before)

    def test_more_rows_than_the_window_shows_scroll_under_the_header(self):
        rows = tuple((f"Class{i}", str(i)) for i in range(window.TABLE_ROWS + 3))
        w = self.table(rows)
        panes = [c for c in w.panel.children if c.children]
        self.assertEqual(len(panes), 1)
        # (the rows are the pane's, the header stays the window's; the pane is half a row short of TABLE_ROWS, its last row cut)
        self.assertEqual([c.label for c in panes[0].children][:2], ["Class0", "0"])
        self.assertIn("Net class", [c.label for c in w.panel.children])
        self.assertEqual(panes[0].GetMinSize().height, window.TABLE_ROWS * (19 + 6) - 12)
        # (as many rows as it shows, or fewer: no pane)
        w = self.table(rows[: window.TABLE_ROWS])
        self.assertEqual([c for c in w.panel.children if c.children], [])
