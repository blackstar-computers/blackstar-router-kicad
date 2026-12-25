"""Guards the seam between a routed board's text and the items the plugin asks KiCad to make (board.py and apply.py): every
track, arc and via of the text, every via kind (through, blind, buried, micro) on its layers, made as KiCad's items and read
back, is the copper the text said, to the nanometre; and the change Apply makes is the router's alone (what it kept is left,
a footprint moved or a pad re-netted refuses). A change that would lay copper other than the router laid fails here: a via
kind or a layer mapped wrong, a unit or an arc's middle point lost, a net read by number where the file names it, or Apply
replacing copper the router kept.

The boards here are written for this test (no one's design): a KiCad 10 board, nets named on each item, and a KiCad 9 one,
nets by number from the file's net table. kicad-python makes the items (no KiCad needed): `python -m unittest` from the
plugin's folder, with the checks' environment (uv sync --group dev).
"""

import os
import sys
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "plugins"))

from blackstar_router import apply, board, words

KICAD10 = """(kicad_pcb
\t(version 20250114)
\t(generator "pcbnew")
\t(layers
\t\t(0 "F.Cu" signal)
\t\t(4 "In1.Cu" signal)
\t\t(6 "In2.Cu" power "Inner 2")
\t\t(2 "B.Cu" signal)
\t)
\t(footprint "R_0603"
\t\t(layer "F.Cu")
\t\t(uuid "fp-1")
\t\t(at 100 50 90)
\t\t(pad "1" smd roundrect (at -0.8 0) (size 0.8 0.9) (layers "F.Cu") (net "Net-(R1-Pad1)") (uuid "p1"))
\t\t(pad "2" smd roundrect (at 0.8 0) (size 0.8 0.9) (layers "F.Cu") (net "GND") (uuid "p2"))
\t)
\t(segment (start 100.123456 50.000001) (end 110.5 50) (width 0.2) (layer "F.Cu") (net "Net-(R1-Pad1)") (uuid "t-1"))
\t(segment (start 110.5 50) (end 110.5 60.25) (width 0.127) (layer "In1.Cu") (net "GND") (uuid "t-2"))
\t(arc (start 110.5 60.25) (mid 112.25 61) (end 113.5 62.5) (width 0.15) (layer "B.Cu") (net "GND") (uuid "a-1"))
\t(via (at 110.5 50) (size 0.6) (drill 0.3) (layers "F.Cu" "B.Cu") (net "GND") (uuid "v-through"))
\t(via blind (at 111 51) (size 0.45) (drill 0.2) (layers "F.Cu" "In1.Cu") (net "GND") (uuid "v-blind"))
\t(via buried (at 112 52) (size 0.45) (drill 0.2) (layers "In1.Cu" "In2.Cu") (net "GND") (uuid "v-buried"))
\t(via micro (at 113 53) (size 0.3) (drill 0.1) (layers "F.Cu" "In1.Cu") (free yes) (net "Net-(R1-Pad1)") (uuid "v-micro"))
\t(zone (net "GND") (layer "F.Cu") (uuid "td-1") (name "$teardrop_padvia$") (attr (teardrop (type padvia))) (polygon (pts (xy 0 0) (xy 1 0) (xy 1 1))))
\t(zone (net "GND") (layer "In2.Cu") (uuid "z-gnd") (name "GND") (polygon (pts (xy 0 0) (xy 200 0) (xy 200 100) (xy 0 100))))
)
"""

KICAD9 = """(kicad_pcb (version 20240108) (generator "pcbnew")
  (layers (0 "F.Cu" signal) (31 "B.Cu" signal))
  (net 0 "")
  (net 1 "GND")
  (net 2 "/SDA \\"quoted\\"")
  (segment (start 1 2) (end 3 4) (width 0.25) (layer "B.Cu") (net 2) (uuid "k9-t"))
  (via (at 3 4) (size 0.8) (drill 0.4) (layers "F.Cu" "B.Cu") (net 1) (uuid "k9-v"))
)
"""


class Nets(dict):
    """The open board's nets by name, as KiCad's API gives them: a kipy Net for any name asked for."""

    def __missing__(self, name):
        from kipy.board_types import Net

        net = Net()
        net.name = name
        self[name] = net
        return net


class Copper(unittest.TestCase):
    def test_kicad10_text_reads_as_written(self):
        c = board.read(KICAD10)
        self.assertEqual(c.copper_layers, ("F.Cu", "In1.Cu", "In2.Cu", "B.Cu"))
        self.assertEqual(c.tracks["t-1"], board.Track(start=(100_123_456, 50_000_001), end=(110_500_000, 50_000_000), width=200_000, layer="F.Cu", net="Net-(R1-Pad1)"))
        self.assertEqual(c.tracks["a-1"].mid, (112_250_000, 61_000_000))
        self.assertEqual({k: (v.kind, v.layers) for k, v in c.vias.items()}, {
            "v-through": ("through", ("F.Cu", "B.Cu")),
            "v-blind": ("blind", ("F.Cu", "In1.Cu")),
            "v-buried": ("buried", ("In1.Cu", "In2.Cu")),
            "v-micro": ("micro", ("F.Cu", "In1.Cu")),
        })
        self.assertTrue(c.vias["v-micro"].free)
        self.assertEqual({k: z.teardrop for k, z in c.zones.items()}, {"td-1": True, "z-gnd": False})
        self.assertEqual(c.footprints["fp-1"], (100_000_000, 50_000_000, 90))
        self.assertEqual(c.pad_nets[("fp-1", "2")], "GND")

    def test_kicad9_nets_by_number(self):
        c = board.read(KICAD9)
        self.assertEqual(c.tracks["k9-t"].net, '/SDA "quoted"')
        self.assertEqual(c.vias["k9-v"].net, "GND")

    def test_every_track_arc_and_via_made_as_kicads_items_and_read_back(self):
        for text in (KICAD10, KICAD9):
            c = board.read(text)
            nets = Nets()
            for t in c.tracks.values():
                self.assertEqual(apply.to_board(apply._track(t, nets)), t)
            for v in c.vias.values():
                back = apply.to_board(apply._via(v, nets), v.kind)
                self.assertEqual(back, board.Via(position=v.position, diameter=v.diameter, drill=v.drill, layers=v.layers, kind=v.kind, net=v.net))

    def test_the_change_is_the_routers_alone(self):
        sent = board.read(KICAD10)
        # the router took every track, via and the teardrop out and laid one track; the zone it kept
        routed_text = KICAD10.split("\t(segment")[0] + '\t(segment (start 1 1) (end 2 2) (width 0.2) (layer "F.Cu") (net "GND") (uuid "new-1"))\n' + KICAD10[KICAD10.index('\t(zone (net "GND") (layer "In2.Cu")'):]
        ch = board.change(sent, board.read(routed_text))
        self.assertEqual(sorted(ch.remove_tracks), ["a-1", "t-1", "t-2"])
        self.assertEqual(len(ch.remove_vias), 4)
        # (the teardrop is KiCad's to redraw at its refill: never removed by the plugin)
        self.assertEqual((ch.remove_zones, ch.teardrops, ch.refill), ([], True, True))
        self.assertEqual([t.net for t in ch.add_tracks], ["GND"])
        self.assertEqual((ch.add_vias, ch.add_zones, ch.refusals), ([], [], []))

    def test_copper_the_router_kept_is_left_alone(self):
        sent = board.read(KICAD10)
        kept_and_one_more = KICAD10.replace("\t(zone (net \"GND\") (layer \"F.Cu\")", '\t(segment (start 1 1) (end 2 2) (width 0.2) (layer "F.Cu") (net "GND") (uuid "new-1"))\n\t(zone (net "GND") (layer "F.Cu")')
        ch = board.change(sent, board.read(kept_and_one_more))
        self.assertEqual((ch.remove_tracks, ch.remove_vias, ch.remove_zones), ([], [], []))
        self.assertEqual(len(ch.add_tracks), 1)

    def test_a_footprint_moved_or_a_pad_renetted_refuses(self):
        sent = board.read(KICAD10)
        self.assertEqual(len(board.change(sent, board.read(KICAD10.replace("(at 100 50 90)", "(at 101 50 90)"))).refusals), 1)
        self.assertEqual(len(board.change(sent, board.read(KICAD10.replace('(net "GND") (uuid "p2")', '(net "VCC") (uuid "p2")'))).refusals), 1)
        self.assertEqual(board.changed_since(sent, board.read(KICAD10.replace("(at 100 50 90)", "(at 101 50 90)"))), ["1 footprint moved, added or removed"])

    def test_a_routed_board_without_the_sent_boards_parts_refuses(self):
        # (the stand-in worker's routed board is empty: applying it would remove every track and lay none)
        sent = board.read(KICAD10)
        empty = board.read('(kicad_pcb (version 20240108) (generator "fake-worker")\n)\n')
        self.assertEqual(len(board.change(sent, empty).refusals), 1)
        no_pad = KICAD10.replace('\t\t(pad "2" smd roundrect (at 0.8 0) (size 0.8 0.9) (layers "F.Cu") (net "GND") (uuid "p2"))\n', "")
        self.assertEqual(len(board.change(sent, board.read(no_pad)).refusals), 1)
        self.assertEqual(board.change(sent, board.read(KICAD10)).refusals, [])


    def test_zones_on_the_board_mean_a_refill_and_two_undos_none_mean_one(self):
        # (KiCad makes its refill after the commit an Undo step of its own; with no zones there is no refill)
        sent = board.read(KICAD10)
        ch = board.change(sent, board.read(KICAD10))
        self.assertEqual((ch.refill, ch.undo_steps, ch.zones_after), (True, 2, 1))
        bare = KICAD10[: KICAD10.index("\t(zone")] + ")\n"
        none = board.change(board.read(bare), board.read(bare))
        self.assertEqual((none.refill, none.undo_steps, none.zones_after), (False, 1, 0))

    def test_a_zone_changed_since_the_send_stops_apply(self):
        sent = board.read(KICAD10)
        # the zone changed in KiCad since the send (its priority, its outline): Apply stops
        for edit in ('(name "GND") (polygon', '(name "GND") (priority 3) (polygon'), ("(xy 200 100) (xy 0 100)", "(xy 201 100) (xy 0 100)"):
            now = board.read(KICAD10.replace(*edit))
            self.assertIn("a zone changed", board.changed_since(sent, now))
        # a fill alone differing (KiCad refilled it) is not a change of the zone
        refilled = KICAD10.replace('(xy 0 100))))', '(xy 0 100))) (filled_polygon (layer "In2.Cu") (pts (xy 1 1) (xy 2 1) (xy 2 2))))')
        self.assertEqual(board.changed_since(sent, board.read(refilled)), [])


class ChangedSince(unittest.TestCase):
    """Guards: Apply is stopped by any edit made to the open board since it was sent, not only to its copper and footprints'
    places: the outline and graphics, a footprint's pads, its side, the layer set. And the router's change to zones is applied
    or refused out loud. Breaks if changed_since goes back to comparing copper and places alone, or a zone the router reshaped
    is laid as it was, or a teardrop KiCad redrew at the router's check is read as a zone to make, remove or refuse (Apply was
    refused on every board that has teardrops: the service's KiCad gives each a new UUID)."""

    def test_any_edit_since_the_send_is_named(self):
        sent = board.read(KICAD10)
        self.assertEqual(board.changed_since(sent, board.read(KICAD10)), [])
        edits = {
            "the outline or graphics": KICAD10.replace("\t(segment (start 100.123456", '\t(gr_line (start 0 0) (end 10 0) (layer "Edge.Cuts") (width 0.1))\n\t(segment (start 100.123456'),
            "a footprint's pads, side or fields": KICAD10.replace('(size 0.8 0.9) (layers "F.Cu") (net "GND")', '(size 1.0 0.9) (layers "F.Cu") (net "GND")'),
            "the layer set": KICAD10.replace('(6 "In2.Cu" power "Inner 2")', '(6 "In2.Cu" signal)'),
        }
        for said, text in edits.items():
            self.assertEqual(board.changed_since(sent, board.read(text)), [said], said)
        flipped = KICAD10.replace('\t\t(layer "F.Cu")\n\t\t(uuid "fp-1")', '\t\t(layer "B.Cu")\n\t\t(uuid "fp-1")')
        self.assertIn("a footprint's pads, side or fields", board.changed_since(sent, board.read(flipped)))

    def test_a_zone_the_router_reshaped_refuses(self):
        sent = board.read(KICAD10)
        reshaped = KICAD10.replace("(xy 200 100) (xy 0 100)", "(xy 150 100) (xy 0 100)")
        self.assertIn("changed 1 of the board's zones", board.change(sent, board.read(reshaped)).refusals[0])

    def test_teardrops_are_left_to_kicads_refill(self):
        sent = board.read(KICAD10)
        # the routed board as the service gives it: the board's teardrop redrawn by its KiCad, under a new UUID and another shape
        redrawn = KICAD10.replace('(uuid "td-1")', '(uuid "td-new")').replace("(xy 1 0) (xy 1 1))))", "(xy 2 0) (xy 2 2))))")
        ch = board.change(sent, board.read(redrawn))
        self.assertEqual((ch.refusals, ch.remove_zones, ch.add_zones, ch.zones_removed), ([], [], [], 0))
        self.assertEqual((ch.teardrops, ch.refill, ch.undo_steps), (True, True, 2))
        self.assertIn("redraws its teardrops", words.applies(ch))
        # a teardrop kept under its UUID with another shape is not a zone the router changed
        kept = KICAD10.replace("(xy 1 0) (xy 1 1))))", "(xy 2 0) (xy 2 2))))")
        self.assertEqual(board.change(sent, board.read(kept)).refusals, [])
        # teardrops and no other zone: the refill that redraws them is still asked for, and said
        plain = '\t(zone (net "GND") (layer "In2.Cu") (uuid "z-gnd") (name "GND") (polygon (pts (xy 0 0) (xy 200 0) (xy 200 100) (xy 0 100))))\n'
        only = board.change(board.read(KICAD10.replace(plain, "")), board.read(redrawn.replace(plain, "")))
        self.assertEqual((only.refill, only.zones_after, only.refusals), (True, 0, []))
        self.assertIn("and redraws its teardrops", words.applies(only))
        # every line after Apply names the same thing: the teardrops, never "the zones" of a board that has none
        kind = words.after(only)
        self.assertEqual((kind, words.after(ch), words.after(board.change(sent, sent))), ("teardrops", "both", "both"))
        self.assertIn("once for the teardrops, once for the copper", words.applied(1, 1, 1, 0, 2, kind))
        self.assertIn("still redrawing the teardrops", words.applied_filling(1, 1, 1, kind))
        self.assertIn("didn't redraw the teardrops (refused): the old ones are still on the board", words.applied_unfilled(1, 1, 1, "refused", kind))
        # teardrops redrawn in the open board since the send (B pressed while the board routed) are not an edit that stops Apply
        self.assertEqual(board.changed_since(sent, board.read(redrawn)), [])

    def test_the_zones_apply_removes_and_adds_are_said(self):
        sent = board.read(KICAD10)
        no_zone = KICAD10.replace('\t(zone (net "GND") (layer "In2.Cu") (uuid "z-gnd") (name "GND") (polygon (pts (xy 0 0) (xy 200 0) (xy 200 100) (xy 0 100))))\n', "")
        ch = board.change(sent, board.read(no_zone))
        self.assertEqual((ch.zones_removed, ch.refusals), (1, []))
        self.assertIn("and removes 1 of the board's zones.", words.applies(ch))
        new_zone = KICAD10.replace('(uuid "z-gnd")', '(uuid "z-new")')
        ch = board.change(sent, board.read(new_zone))
        self.assertIn("adds 1 zone the router laid", words.applies(ch))

    def test_the_boards_own_tuning_patterns_the_router_dropped_are_removed(self):
        tuned = KICAD10.replace("\t(zone (net", '\t(generated (uuid "tp-1") (type tuning_pattern) (name "Tuning Pattern") (members "t-1"))\n\t(zone (net', 1)
        ch = board.change(board.read(tuned), board.read(KICAD10))
        self.assertEqual(ch.remove_patterns, ["tp-1"])



class ZoneFill(unittest.TestCase):
    """Guards: whether a zone is filled is never a change to the zone. Breaks if a zone's (fill yes) counts in its shape: a board
    sent with a zone unfilled would never apply (the service refills every board it routes), and a person pressing B after the
    send would stop Apply."""

    def test_filled_or_not_is_the_same_zone_both_ways(self):
        unfilled = KICAD10.replace('(name "GND") (polygon', '(name "GND") (fill (thermal_gap 0.5) (thermal_bridge_width 0.5)) (polygon')
        filled = unfilled.replace("(fill (thermal_gap", "(fill yes (thermal_gap").replace(
            "(xy 0 100))))", "(xy 0 100))) (filled_polygon (layer \"In2.Cu\") (pts (xy 0 0) (xy 1 0) (xy 1 1))))"
        )
        self.assertNotEqual(unfilled, filled)
        for sent, routed in ((unfilled, filled), (filled, unfilled)):
            self.assertEqual(board.change(board.read(sent), board.read(routed)).refusals, [])
            self.assertEqual(board.changed_since(board.read(sent), board.read(routed)), [])
        # (a setting another KiCad 10.0.x may write otherwise is not the zone changing; its outline is)
        resettled = filled.replace("(thermal_gap 0.5)", "(thermal_gap 0.6)")
        self.assertEqual(board.change(board.read(unfilled), board.read(resettled)).refusals, [])
        reshaped = filled.replace("(xy 200 100) (xy 0 100)", "(xy 150 100) (xy 0 100)")
        self.assertEqual(len(board.change(board.read(unfilled), board.read(reshaped)).refusals), 1)



class Patterns(unittest.TestCase):
    """Guards: a tuning pattern the router rewrote under the same UUID is removed with its old tracks and said as one the API can't
    make; one it kept as it was is left. Breaks if patterns are compared by UUID alone (the open board would keep a pattern
    grouping tracks that are gone)."""

    def test_a_pattern_rewritten_under_its_uuid_is_removed_and_said(self):
        tp = '\t(generated (uuid "tp-1") (type tuning_pattern) (name "Tuning Pattern") (members "t-1"))\n'
        sent = KICAD10.replace("\t(zone (net", tp + "\t(zone (net", 1)
        kept = board.change(board.read(sent), board.read(sent))
        self.assertEqual((kept.remove_patterns, kept.tuning_patterns_added), ([], 0))
        rewritten = sent.replace('(members "t-1")', '(members "new-1")')
        ch = board.change(board.read(sent), board.read(rewritten))
        self.assertEqual((ch.remove_patterns, ch.tuning_patterns_added), (["tp-1"], 1))

    def test_what_the_router_kept_of_a_pattern_it_took_out_is_named(self):
        # (a KiCad that takes a pattern off only with all of its copper: Apply removes these with the rest and lays them again)
        tp = '\t(generated (uuid "tp-1") (type tuning_pattern) (name "Tuning Pattern") (members "t-1" "a-1" "v-through"))\n'
        sent = board.read(KICAD10.replace("\t(zone (net", tp + "\t(zone (net", 1))
        routed = board.read("".join(x for x in KICAD10.splitlines(True) if '"t-1"' not in x))
        ch = board.change(sent, routed)
        self.assertEqual((ch.remove_patterns, ch.remove_tracks, ch.remove_vias), (["tp-1"], ["t-1"], []))
        self.assertEqual(ch.kept_in_patterns, {"a-1": sent.tracks["a-1"], "v-through": sent.vias["v-through"]})
        self.assertEqual(board.change(sent, sent).kept_in_patterns, {})



class AcrossKiCads(unittest.TestCase):
    """Guards: what two KiCads may word otherwise never removes or refuses: a tuning pattern is compared by its members, a
    zone's outline by its points, arcs included, and a footprint's place by where it is. Breaks if a pattern's other tokens
    count, an arc in an outline is skipped, or KiCad 11's (transform …) is not read as KiCad 10's (at …)."""

    def test_a_footprints_place_is_one_place_in_kicad_10s_words_and_in_11s(self):
        # (an open KiCad 11 board, and the routed board as the router hands it back: in KiCad 10's words)
        for turn, at in (("90", "(at 100 50 90)"), ("-90", "(at 100 50 270)"), ("270", "(at 100 50 -90)"), ("0", "(at 100 50)"), ("360", "(at 100 50 0)")):
            in_10 = KICAD10.replace("(at 100 50 90)", at)
            in_11 = KICAD10.replace("(at 100 50 90)", f"(transform (translate 100 50) (rotate {turn}) (scale 1 1))")
            self.assertEqual(board.change(board.read(in_11), board.read(in_10)).refusals, [], (turn, at))
        moved = KICAD10.replace("(at 100 50 90)", "(transform (translate 100 50.5) (rotate 90) (scale 1 1))")
        self.assertIn("The router moved 1 footprint", board.change(board.read(moved), board.read(KICAD10)).refusals[0])
        # (and no place at all is a footprint the routed board doesn't have, never one that agrees)
        nowhere = KICAD10.replace("(at 100 50 90)", "(transform (scale 1 1))")
        self.assertEqual(len(board.change(board.read(nowhere), board.read(KICAD10)).refusals), 1)

    def test_a_pattern_worded_otherwise_is_kept(self):
        tp = '\t(generated (uuid "tp-1") (type tuning_pattern) (name "Tuning Pattern") (max_amplitude 1) (members "t-1"))\n'
        sent = KICAD10.replace("\t(zone (net", tp + "\t(zone (net", 1)
        ch = board.change(board.read(sent), board.read(sent.replace("(max_amplitude 1)", "(max_amplitude 1.0)")))
        self.assertEqual((ch.remove_patterns, ch.tuning_patterns_added), ([], 0))

    def test_an_arc_in_a_zones_outline_is_seen(self):
        arced = KICAD10.replace("(xy 200 100) (xy 0 100)", "(xy 200 100) (arc (start 200 100) (mid 100 120) (end 0 100))")
        moved = arced.replace("(mid 100 120)", "(mid 100 130)")
        self.assertEqual(len(board.change(board.read(arced), board.read(moved)).refusals), 1)


if __name__ == "__main__":
    unittest.main()
