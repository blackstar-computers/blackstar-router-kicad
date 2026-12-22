"""Guards what the notice says of a board's stackup and controlled signals, and what a picked impedance sends: the stackup read
from the board's file or assumed, its planes, the pairs KiCad pairs, and the custom rules added to the copy the router gets.

Breaks if: an assumed stackup is said to be the board's; a supply (BATT+ and BATT-) is taken for a pair, or two nets KiCad does
not pair for one; a pick leaves its nets a layer at another impedance (a USB pair sized on the outer layers alone
ran 19 of its 22 mm on an inner one at its class's width); the board's own custom rules are lost; or a net whose tracks
stay is held to a width they weren't laid at.
"""

from __future__ import annotations

import json
import re
import unittest
from types import SimpleNamespace

from kipy.proto.board.board_types_pb2 import ZoneType

from plugins.blackstar_router import controlled, opening, rules, sending, stackup, words

LAYERS = '(0 "F.Cu" signal)\n(4 "In1.Cu" signal)\n(6 "In2.Cu" signal)\n(2 "B.Cu" signal)\n(1 "F.Mask" user)'
OWN = """(stackup
  (layer "F.Mask" (type "Top Solder Mask") (thickness 0.01))
  (layer "F.Cu" (type "copper") (thickness 0.035))
  (layer "dielectric 1" (type "prepreg") (thickness 0.1) (epsilon_r 4) addsublayer (thickness 0.1) (epsilon_r 4))
  (layer "In1.Cu" (type "copper") (thickness 0.0152))
  (layer "dielectric 2" (type "core") (thickness 1.1) (epsilon_r 4.6))
  (layer "In2.Cu" (type "copper") (thickness 0.0152))
  (layer "dielectric 3" (type "prepreg") (thickness 0.2) (epsilon_r 4))
  (layer "B.Cu" (type "copper") (thickness 0.035)))"""


def text(setup: str = "", layers: str = LAYERS) -> str:
    return f'(kicad_pcb (version 20260206)\n(general (thickness 1.6))\n(layers {layers})\n(setup {setup})\n(net 0 "")\n(net 1 "A"))'


SQUARE = [(0, 0), (50, 0), (50, 40), (0, 40)]
POURED = [("In1.Cu", SQUARE), ("In2.Cu", SQUARE)]
NETS = ["/USB_D+", "/USB_D-", "/LANE0_P", "/LANE0_N", "/LANE1_P", "/LANE1_N", "BATT+", "BATT-", "/ANT", "/ANT_SEL", "/RF_IN", "USB_DP", "USB_DM", "GND", "/SDA"]
PROJECT = {
    "board": {"design_settings": {"rules": {"min_track_width": 0.1, "min_clearance": 0.1}}},
    "net_settings": {
        "meta": {"version": 5},
        "classes": [
            {"name": "Default", "track_width": 0.15, "clearance": 0.12, "via_diameter": 0.45, "via_drill": 0.2, "diff_pair_width": 0.15, "diff_pair_gap": 0.2},
            {"name": "RF50", "track_width": 0.3, "priority": 0},
        ],
        "netclass_patterns": [{"pattern": "/RF_*", "netclass": "RF50"}],
    },
}


def read(project=PROJECT, nets=NETS):
    return rules.read(json.dumps(project).encode(), None, nets)


class Stackup(unittest.TestCase):
    def test_the_boards_own_is_read_with_its_sheets_and_planes(self):
        s = stackup.read(text(OWN), POURED, 2000)
        self.assertEqual((s.detected, s.planes_detected), (True, True))
        self.assertEqual([(c.name, c.plane) for c in s.copper], [("F.Cu", False), ("In1.Cu", True), ("In2.Cu", True), ("B.Cu", False)])
        # (a prepreg of two sheets is one distance)
        self.assertEqual([(round(h, 3), round(er, 2)) for h, er in s.between], [(0.2, 4), (1.1, 4.6), (0.2, 4)])
        self.assertEqual([i for i in s.signal_layers()], [0, 3])

    def test_a_board_that_sets_none_gets_a_common_one_said_to_be_assumed(self):
        s = stackup.read(text(), [], 2000)
        self.assertEqual((s.detected, s.planes_detected), (False, False))
        self.assertAlmostEqual(s.thickness, 1.6, places=3)
        self.assertEqual([c.name for c in s.copper if c.plane], ["In1.Cu", "In2.Cu"])
        said = words.stackup_list(s, print)
        self.assertEqual(said[0], ("title", "Stackup, 1.6 mm, assumed"))
        self.assertEqual(said[-1], ("link", "Set yours in Board Setup, Physical Stackup…", print))
        self.assertTrue(any("In1.Cu and In2.Cu are taken as planes" in line[1] for line in said if line[0] == "small"))

    def test_a_stackup_of_other_layers_than_the_boards_is_not_believed(self):
        two = '(0 "F.Cu" signal)\n(2 "B.Cu" signal)'
        s = stackup.read(text(OWN, two), [], 2000)
        self.assertFalse(s.detected)
        self.assertEqual([c.name for c in s.copper], ["F.Cu", "B.Cu"])

    def test_no_copper_layers_is_no_stackup(self):
        self.assertIsNone(stackup.read("(kicad_pcb (version 1))", [], 1))


class Signals(unittest.TestCase):
    def test_pairs_are_kicads_and_supplies_are_none(self):
        found = controlled.find(read(), {"GND"})
        self.assertEqual({g.label: g.nets for g in found.groups if g.pair}, {
            "USB_D": [("/USB_D+", "/USB_D-")], "LANE": [("/LANE0_P", "/LANE0_N"), ("/LANE1_P", "/LANE1_N")],
        })
        self.assertEqual({g.label: g.names for g in found.groups if not g.pair}, {"RF50": ["/RF_IN"], "RF, antenna": ["/ANT"]})
        self.assertEqual(found.not_paired, [("USB_DP", "USB_DM")])

    def test_a_poured_net_is_a_supply(self):
        self.assertNotIn("/LANE0_P", [n for g in controlled.find(read(), {"/LANE0_P"}).groups for n in g.names])

    def test_what_kicad_says_of_the_open_board_is_what_they_are_found_by(self):
        # Breaks if a pair with teardrops (each a zone of its own to KiCad) is taken for a poured supply, or signals are offered
        # where KiCad gave no nets to look among, or no drawing to say which of them have tracks that stay.
        def zone(net, kind):
            outline = SimpleNamespace(outline=SimpleNamespace(nodes=[]))
            return SimpleNamespace(is_rule_area=lambda: False, type=kind, layers=[], outline=outline, net=SimpleNamespace(name=net))

        zones = [zone("/USB_D+", ZoneType.ZT_TEARDROP), zone("/LANE0_P", ZoneType.ZT_COPPER)]
        run = SimpleNamespace(
            board=SimpleNamespace(get_zones=lambda: zones, get_as_string=lambda: text(OWN)),
            project_rules=read(), picture=SimpleNamespace(bounds=(0, 0, 50, 40)),
        )
        self.assertEqual({n for g in opening.signals(run)[1].groups if g.pair for n in g.names}, {"/USB_D+", "/USB_D-", "/LANE1_P", "/LANE1_N"})
        for lacking in ({"project_rules": read(nets=None)}, {"picture": None}):
            stack, found = opening.signals(SimpleNamespace(**{**vars(run), **lacking}))
            self.assertEqual((stack.detected, found), (True, None))

    def test_a_net_no_custom_rule_can_name_is_left_out(self):
        # (KiCad takes * and ? in a rule's condition for any letters: a pick for /CK*_P would be laid on /CK1_P too)
        nets = ["/CK*_P", "/CK*_N", "/CK1_P", "/CK1_N", "/A'_P", "/A'_N", "/ANT?"]
        self.assertEqual([g.names for g in controlled.find(read(nets=nets), set()).groups], [["/CK1_P", "/CK1_N"]])

    def test_a_class_with_no_width_has_no_figure(self):
        p = json.loads(json.dumps(PROJECT))
        p["net_settings"]["classes"][1]["track_width"] = 0
        rf = next(g for g in controlled.find(read(p), set()).groups if g.label == "RF50")
        self.assertIsNone(controlled.now(rf, stackup.read(text(OWN), POURED, 2000)))

    def test_what_a_class_names_and_an_interface_usually_has(self):
        by = {g.label: g for g in controlled.find(read(), set()).groups}
        self.assertEqual((by["USB_D"].usual, by["USB_D"].declared, by["RF50"].declared, by["LANE"].usual), (90, None, 50, None))
        for name, ohms in (("USB3_90R", 90), ("RF50", 50), ("Ethernet_100_OHM", 100), ("Power_12V", None), ("FINE", None), ("DDR4_Data", None)):
            self.assertEqual(controlled.class_ohms(name), ohms, name)

    def test_a_tuning_profile_names_its_classes_impedance(self):
        p = json.loads(json.dumps(PROJECT))
        p["net_settings"]["classes"][0]["tuning_profile"] = "usb"
        p["tuning_profiles"] = {"tuning_profiles_impedance_geometric": [{"profile_name": "usb", "target_impedance": 90.0}]}
        self.assertEqual({g.label: g.declared for g in controlled.find(read(p), set()).groups if g.pair}, {"USB_D": 90, "LANE": 90})


class Picks(unittest.TestCase):
    def setUp(self):
        self.stack = stackup.read(text(OWN), POURED, 2000)
        self.rules = read()
        self.by = {g.label: g for g in controlled.find(self.rules, {"GND"}).groups}

    def dru(self, picks, own=None, laid=frozenset()):
        out = controlled.custom_rules(picks, self.stack, self.rules.minimums, own, laid)
        return out.decode() if out is not None else None

    def test_a_pick_sizes_its_nets_where_the_layer_reaches_it_and_keeps_them_off_the_others(self):
        usb = self.by["USB_D"]
        sizes = controlled.sizes_for(usb, 90, self.stack, self.rules.minimums)
        self.assertEqual(list(sizes), ["F.Cu", "B.Cu"])
        w, gap = sizes["F.Cu"]
        self.assertAlmostEqual(self.stack.line(0).ohms(w, gap), 90, delta=0.5)
        said = self.dru([(usb, 90)])
        self.assertTrue(said.startswith("(version 1)\n"))
        held = dict(re.findall(r'\(layer "([^"]+)"\)\n  \(condition "[^"]*"\)\n  \(constraint (disallow track|track_width)', said))
        self.assertEqual(held, {"F.Cu": "track_width", "B.Cu": "track_width", "In1.Cu": "disallow track", "In2.Cu": "disallow track"})
        self.assertIn(f"(opt {w:g}mm) (max {w:g}mm)", said)
        self.assertIn(f"(constraint diff_pair_gap (min 0.12mm) (opt {gap:g}mm))", said)
        self.assertEqual(set(re.findall(r"A\.NetName == '([^']+)'", said)), {"/USB_D+", "/USB_D-"})
        self.assertEqual(said.count("("), said.count(")"))

    def test_the_boards_own_rules_stay_before_the_picks(self):
        own = b'(version 1)\n(rule "hv" (constraint clearance (min 2mm)))\n'
        said = self.dru([(self.by["RF50"], 50)], own)
        self.assertTrue(said.startswith(own.decode().rstrip()))
        self.assertLess(said.index('"hv"'), said.index("Picked in Blackstar Router"))
        self.assertEqual(said.count("(version 1)"), 1)

    def test_nets_whose_tracks_stay_keep_their_rules_a_pair_together(self):
        self.assertIsNone(self.dru([(self.by["USB_D"], 90)], laid=frozenset({"/USB_D-"})))
        self.assertIsNotNone(self.dru([(self.by["USB_D"], 90)], laid=frozenset({"/SDA"})))

    def test_an_impedance_out_of_reach_sends_nothing_and_says_why(self):
        usb = self.by["USB_D"]
        sizes = controlled.sizes_for(usb, 250, self.stack, self.rules.minimums)
        self.assertEqual(sizes, {})
        self.assertIsNone(self.dru([(usb, 250)]))
        self.assertEqual(words.laid_text(sizes), words.OUT_OF_REACH)
        self.assertIn("0.1 mm minimum", words.laid_tip(sizes, ["F.Cu"], 0.1))

    def test_the_files_sent_carry_the_pick_and_the_projects_stay(self):
        files = [("b.kicad_pro", b"{}"), ("b.kicad_dru", b'(version 1)\n(rule "hv")')]
        run = SimpleNamespace(impedances=[], rules=files, found=controlled.Found(), stack=self.stack, project_rules=self.rules, picture=None, routing=None, name="b.kicad_pcb")
        self.assertIs(sending.with_impedances(run), files)
        run.impedances = [(self.by["USB_D"], 90)]
        sent = dict(sending.with_impedances(run))
        self.assertEqual(set(sent), {"b.kicad_pro", "b.kicad_dru"})
        self.assertIn(b"USB_D 90 ohm F.Cu", sent["b.kicad_dru"])
        self.assertEqual(files[1][1], b'(version 1)\n(rule "hv")')
        # (kept tracks hold their nets to their rules; routed afresh, none are kept)
        run.picture = SimpleNamespace(nets=frozenset({"/USB_D+"}))
        self.assertIs(sending.with_impedances(run), files)
        run.routing = "afresh"
        self.assertIsNot(sending.with_impedances(run), files)

    def test_the_rows_as_the_window_shows_them(self):
        run = SimpleNamespace(impedances=[(self.by["USB_D"], 85)], stack=self.stack, project_rules=self.rules, found=controlled.find(self.rules, {"GND"}))
        picked: dict = {}
        kind, header, rows, tell = sending.impedance_rows(run, picked)
        self.assertEqual((kind, len(header)), ("picks", 3))
        at = next(i for i, r in enumerate(rows) if r[0] == "USB_D")
        label, nets, options, opens, said = rows[at]
        # (the pick made before opens picked again; the usual value is said to be)
        self.assertEqual((nets, opens, picked), ("/USB_D+\n/USB_D-", 85, {at: 85}))
        self.assertRegex(options[0][0], r"^\d+ Ω \(by the rules\)$")
        self.assertIsNone(options[0][1])
        self.assertIn(("90 Ω (usual)", 90), options)
        self.assertEqual(said(None)[0], "0.15 / 0.2")
        self.assertIn("No tracks on In1.Cu, In2.Cu", said(90)[1])
        tell(at, 90)
        self.assertEqual(picked, {at: 90})
        # (a pick its row no longer offers, a class's own figure once the class is renamed, is not made for the person unseen)
        run.impedances, picked = [(self.by["USB_D"], 87)], {}
        self.assertIsNone(sending.impedance_rows(run, picked)[2][at][3])
        self.assertEqual(picked, {})


if __name__ == "__main__":
    unittest.main()
