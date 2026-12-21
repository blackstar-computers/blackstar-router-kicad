"""Guards Apply against KiCad's board API (apply.py), on a stand-in for that API that answers as KiCad 10 does and can be made
to fail at any request: the change goes in as one commit or not at all, what KiCad made is counted against what was asked, and
every failure says what the board is like at that moment (before the commit, inside it, after it).

Breaks if: a short answer from create_items is zipped away and Applied counts copper that isn't there; a failure inside the
commit leaves it open or half pushed; a UUID the router replaced that is no longer on the board is skipped silently; a refill
that fails after the copper is laid is told as a failed route; a stitching via loses (free yes); or the read-back after Apply
stops noticing copper KiCad didn't lay.

kicad-python makes the items (no KiCad needed): `python -m unittest` from the plugin's folder, with the checks' environment.
"""

from __future__ import annotations

import os
import sys
import unittest
from types import SimpleNamespace

sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "plugins"))

from blackstar_router import apply, board, words

# A board written for this test (no one's design): one track and one via the router replaces, one zone that stays.
SENT = """(kicad_pcb
\t(version 20250114)
\t(generator "pcbnew")
\t(layers (0 "F.Cu" signal) (2 "B.Cu" signal))
\t(footprint "R_0603" (layer "F.Cu") (uuid "fp-1") (at 100 50 0)
\t\t(pad "1" smd roundrect (at -0.8 0) (size 0.8 0.9) (layers "F.Cu") (net "A") (uuid "p1"))
\t\t(pad "2" smd roundrect (at 0.8 0) (size 0.8 0.9) (layers "F.Cu") (net "GND") (uuid "p2")))
\t(segment (start 1 1) (end 2 2) (width 0.2) (layer "F.Cu") (net "A") (uuid "old-t"))
\t(via (at 2 2) (size 0.6) (drill 0.3) (layers "F.Cu" "B.Cu") (net "A") (uuid "old-v"))
\t(zone (net "GND") (layer "B.Cu") (uuid "z-gnd") (name "GND") (polygon (pts (xy 0 0) (xy 20 0) (xy 20 20))))
)
"""
ROUTED = (
    SENT.replace('\t(segment (start 1 1) (end 2 2) (width 0.2) (layer "F.Cu") (net "A") (uuid "old-t"))\n', "")
    .replace('\t(via (at 2 2) (size 0.6) (drill 0.3) (layers "F.Cu" "B.Cu") (net "A") (uuid "old-v"))\n', "")
    .replace(
        "\t(zone",
        '\t(segment (start 1 1) (end 3 3) (width 0.2) (layer "F.Cu") (net "A") (uuid "n-t1"))\n'
        '\t(segment (start 3 3) (end 4 4) (width 0.2) (layer "B.Cu") (net "A") (uuid "n-t2"))\n'
        '\t(via (at 3 3) (size 0.6) (drill 0.3) (layers "F.Cu" "B.Cu") (net "A") (uuid "n-v"))\n'
        '\t(via (at 9 9) (size 0.6) (drill 0.3) (layers "F.Cu" "B.Cu") (free yes) (net "GND") (uuid "n-stitch"))\n'
        "\t(zone",
    )
)


def kicad_error(kind: str):
    from kipy.errors import ApiError
    from kipy.errors import ConnectionError as KiCadGone

    return ApiError("refused") if kind == "api" else KiCadGone("KiCad closed")


class FillOf:
    """A zone's message as far as Apply touches it: whether it is filled, and which of its fields were cleared."""

    def __init__(self):
        self.filled = True
        self.cleared: list[str] = []

    def ClearField(self, name):
        self.cleared.append(name)


class ZoneOf:
    """A zone as kicad-python gives it, as far as Apply touches it: its id, `is_rule_area` (a method there: read as a value it
    is always true), its message, and `filled`, which reads the message."""

    def __init__(self, uuid):
        self.id = SimpleNamespace(value=uuid)
        self._proto = FillOf()

    def is_rule_area(self):
        return False

    @property
    def filled(self):
        return self._proto.filled


class StandIn:
    """kipy's Board as Apply uses it. `short` makes create_items and update_items answer one item fewer; `fail` names a request
    ("create", "drop", "push", "refill") that raises; `on_board` is the UUIDs the open board holds; `fill_stays` makes KiCad
    answer a zone still filled after its fill was cleared."""

    def __init__(self, short=False, fail=(), fail_kind="api", on_board=("old-t", "old-v", "z-gnd"), fill_stays=False):
        self.short, self.fail, self.fail_kind, self.on_board, self.fill_stays = short, set(fail), fail_kind, on_board, fill_stays
        self.calls: list[str] = []
        self.made: list = []
        self.busy = 0

    def _maybe(self, name):
        self.calls.append(name)
        if name in self.fail:
            raise kicad_error(self.fail_kind)

    def get_nets(self):
        from kipy.board_types import Net

        out = []
        for name in ("A", "GND"):
            n = Net()
            n.name = name
            out.append(n)
        return out

    def _items(self, prefix):
        return [SimpleNamespace(id=SimpleNamespace(value=u)) for u in self.on_board if u.startswith(prefix)]

    def get_tracks(self):
        return self._items("old-t")

    def get_vias(self):
        return self._items("old-v")

    def get_zones(self):
        # (each with its fill, as KiCad's message holds it: what clear_fills takes off)
        return [ZoneOf(u) for u in self.on_board if u.startswith("z-")]

    def update_items(self, items):
        self._maybe("update")
        items = list(items)
        self.unfilled = [z.id.value for z in items if not z._proto.filled and z._proto.cleared == ["filled_polygons"]]
        if self.fill_stays:
            items[-1]._proto.filled = True
        # (as kicad-python answers: each item as KiCad now holds it)
        return items[:-1] if self.short else items

    def begin_commit(self):
        self._maybe("begin")
        return "commit"

    def remove_items(self, items):
        self._maybe("remove")

    def create_items(self, items):
        self._maybe("create")
        items = list(items)
        self.made.extend(items)
        return items[:-1] if self.short else items

    def push_commit(self, commit, message):
        self._maybe("push")

    def drop_commit(self, commit):
        self._maybe("drop")

    def refill_zones(self, block=True, max_poll_seconds=0):
        self._maybe("refill")

    def ping(self):
        # (KiCad still filling answers the first ping late: kipy's ConnectionError on a reply timeout, then BUSY, then it answers)
        self.calls.append("ping")
        if self.busy:
            self.busy -= 1
            if self.busy % 2:
                raise kicad_error("gone")
            from kipy.errors import ApiError
            from kipy.proto.common import ApiStatusCode

            raise ApiError("busy", code=ApiStatusCode.AS_BUSY)


def change():
    return board.change(board.read(SENT), board.read(ROUTED))


class Apply(unittest.TestCase):
    def test_the_whole_change_is_one_commit_then_a_refill(self):
        kicad = StandIn()
        done = apply.apply(kicad, change(), ping=kicad.ping)
        self.assertEqual(kicad.calls, ["begin", "remove", "create", "create", "push", "refill", "ping"])
        self.assertEqual((done.removed, done.tracks, done.vias, done.undo_steps, done.refilled, done.refill_failed), (2, 2, 2, 2, True, None))

    def test_a_short_answer_from_kicad_drops_the_commit(self):
        kicad = StandIn(short=True)
        with self.assertRaisesRegex(apply.ApplyRefused, "KiCad made 1 of the 2 tracks asked for, so nothing was changed"):
            apply.apply(kicad, change())
        self.assertIn("drop", kicad.calls)
        self.assertNotIn("push", kicad.calls)

    def test_a_request_kicad_refuses_inside_the_commit_drops_it(self):
        kicad = StandIn(fail={"create"})
        with self.assertRaisesRegex(apply.ApplyRefused, "nothing was changed"):
            apply.apply(kicad, change())
        self.assertEqual(kicad.calls[-1], "drop")
        self.assertNotIn("push", kicad.calls)

    def test_kicad_gone_inside_the_commit_is_not_known_not_nothing(self):
        kicad = StandIn(fail={"create", "drop"}, fail_kind="gone")
        with self.assertRaisesRegex(apply.NotTaken, "stopped answering"):
            apply.apply(kicad, change())

    def test_a_push_kicad_doesnt_confirm_is_not_known(self):
        with self.assertRaises(apply.NotTaken):
            apply.apply(StandIn(fail={"push"}), change())

    def test_an_item_the_router_replaced_that_is_gone_changes_nothing(self):
        kicad = StandIn(on_board=("old-t", "z-gnd"))
        with self.assertRaisesRegex(apply.ApplyRefused, "1 of the board's items the router replaced are no longer on it"):
            apply.apply(kicad, change())
        self.assertEqual(kicad.calls, [])

    def test_a_refill_kicad_is_still_doing_is_waited_out_not_failed(self):
        kicad = StandIn()
        kicad.busy = 4
        apply.REFILL_POLL_S, poll = 0, apply.REFILL_POLL_S
        try:
            done = apply.apply(kicad, change(), ping=kicad.ping)
        finally:
            apply.REFILL_POLL_S = poll
        self.assertEqual(kicad.calls.count("ping"), 5)
        self.assertEqual((done.refilled, done.refill_failed, done.refill_pending, done.undo_steps), (True, None, False, 2))

    def test_a_refill_past_the_wait_is_said_as_still_filling(self):
        clock = iter(range(0, 10_000, 100))
        failed, pending = apply._refill(StandIn(), lambda: (_ for _ in ()).throw(kicad_error("gone")), clock=lambda: next(clock), sleep=lambda s: None)
        self.assertEqual((failed, pending), (None, True))
        self.assertIn("once it finishes, two Undos", words.applied_filling(2, 2, 2))

    def test_kicad_not_answering_before_the_commit_changes_nothing(self):
        kicad = StandIn(fail={"begin"}, fail_kind="gone")
        with self.assertRaisesRegex(apply.ApplyRefused, r"KiCad didn't answer \(KiCad closed\), so nothing was changed"):
            apply.apply(kicad, change())
        self.assertEqual(kicad.calls, ["begin"])

    def test_a_refill_that_fails_after_the_commit_says_the_copper_is_laid(self):
        done = apply.apply(StandIn(fail={"refill"}), change())
        self.assertEqual((done.tracks, done.vias, done.undo_steps, done.refilled), (2, 2, 1, False))
        self.assertEqual(done.refill_failed, "refused")
        line = words.applied_unfilled(done.tracks, done.vias, done.removed, done.refill_failed)
        self.assertIn("2 tracks and 2 vias laid", line)
        self.assertIn("Press B", line)
        self.assertNotIn("wasn't routed", line)

    def test_for_an_older_kicad_the_zones_old_fills_go_first_inside_the_commit(self):
        # Guards: a KiCad before 10.0.5 gives a via laid into another net's zone fill that net (25 of a public board's 2,932
        # vias in 10.0.2, 27 in 10.0.4; none of them with the fills cleared first). Breaks if the fills are cleared after the
        # copper is laid (the vias take the old fills' nets again), outside the commit (an Undo would not bring them back), or
        # where no refill follows (the zones would be left unfilled).
        kicad = StandIn()
        done = apply.apply(kicad, change(), ping=kicad.ping, clear_fills=True)
        self.assertEqual(kicad.calls, ["begin", "update", "remove", "create", "create", "push", "refill", "ping"])
        self.assertEqual((kicad.unfilled, done.fills_cleared, done.undo_steps), (["z-gnd"], True, 2))
        # a board with no zone has no refill after the commit, and nothing is cleared
        def bare(text):
            return text[: text.index("\t(zone")] + ")\n"

        kicad = StandIn(on_board=("old-t", "old-v"))
        done = apply.apply(kicad, board.change(board.read(bare(SENT)), board.read(bare(ROUTED))), ping=kicad.ping, clear_fills=True)
        self.assertEqual((kicad.calls, done.fills_cleared), (["begin", "remove", "create", "create", "push"], False))
        # a refill that fails after the fills were cleared leaves the zones unfilled, and the line says that
        kicad = StandIn(fail={"refill"})
        done = apply.apply(kicad, change(), clear_fills=True)
        line = words.applied_unfilled(done.tracks, done.vias, done.removed, done.refill_failed, "zones", done.fills_cleared)
        self.assertIn("didn't refill the zones (refused): they are left unfilled. Press B in KiCad to refill them", line)

    def test_a_stitching_via_is_laid_free(self):
        kicad = StandIn()
        apply.apply(kicad, change())
        from kipy.board_types import Via

        free = {(v.position.x, v._proto.is_free) for v in kicad.made if isinstance(v, Via)}
        self.assertEqual(free, {(3_000_000, False), (9_000_000, True)})

    def test_the_read_back_notices_copper_kicad_didnt_lay(self):
        routed = board.read(ROUTED)
        self.assertIsNone(apply.same_copper(board.read(ROUTED), routed))
        one_short = ROUTED.replace('\t(segment (start 3 3) (end 4 4) (width 0.2) (layer "B.Cu") (net "A") (uuid "n-t2"))\n', "")
        self.assertEqual(apply.same_copper(board.read(one_short), routed), "1 of the routed tracks missing, 0 others on the board")
        # (KiCad gives every item a new UUID: the same copper under other UUIDs is the same copper)
        self.assertIsNone(apply.same_copper(board.read(ROUTED.replace('"n-t1"', '"kicad-new"')), routed))

    def test_a_via_kicad_put_on_another_net_is_named_with_its_place(self):
        # Breaks if such a via goes back to "1 routed via missing, 1 other on the board": a KiCad before 10.0.5 gives a via
        # the net of a zone fill it is laid into, and 3 of a board's 781 came back so (seen in 10.0.3).
        routed = board.read(ROUTED)
        now = board.read(ROUTED.replace('(free yes) (net "GND") (uuid "n-stitch")', '(net "A") (uuid "kicad-new")'))
        self.assertEqual(apply.differences(now, routed), (0, 0, 1, 1))
        self.assertEqual(apply.other_nets(now, routed), [((9_000_000, 9_000_000), "GND", "A")])
        since = ".".join(map(str, apply.KEEPS_VIA_NETS_SINCE))
        line = words.other_nets(apply.other_nets(now, routed), "10.0.3", since)
        self.assertIn("1 routed via is on another net here: GND, now A, at 9.000, 9.000 mm.", line)
        self.assertIn("KiCad 10.0.3 gives a via laid into another net's zone fill that net; KiCad 10.0.5 and later keep its own.", line)
        self.assertNotIn("zone fill", words.other_nets(apply.other_nets(now, routed), None, since))
        # a via that is gone, or one of another size, is not one on another net
        self.assertEqual(apply.other_nets(board.read(ROUTED.replace("(via (at 9 9) (size 0.6)", "(via (at 9 9) (size 0.7)")), routed), [])
        self.assertEqual(apply.other_nets(routed, routed), [])


class Checks(unittest.TestCase):
    """Guards: the board is read again right before the commit begins, and nothing is sent to KiCad when it changed; the window is
    told the moment KiCad confirms the commit (so it may close); the board's own tuning patterns the router dropped are removed in
    the same commit. Breaks if the check moves after begin_commit, `committed` is called before the push, before the refill is
    asked for (a process that ended there would leave the zones as the commit left them) or never, or a dropped tuning pattern
    is left grouping tracks that are gone."""

    def test_a_board_changed_right_before_the_commit_changes_nothing(self):
        kicad = StandIn()
        with self.assertRaisesRegex(apply.BoardChanged, "changed in KiCad since it was sent \\(the outline or graphics\\)"):
            apply.apply(kicad, change(), check=lambda: ["the outline or graphics"])
        self.assertEqual(kicad.calls, [])

    def test_committed_is_said_once_the_refill_is_asked_for_and_before_its_wait(self):
        kicad = StandIn()
        apply.apply(kicad, change(), ping=kicad.ping, committed=lambda: kicad.calls.append("committed"))
        self.assertEqual(kicad.calls[-4:], ["push", "refill", "committed", "ping"])
        # a refill KiCad refuses is still one that was asked for; and with no zone, the push is the end
        kicad = StandIn(fail={"refill"})
        apply.apply(kicad, change(), committed=lambda: kicad.calls.append("committed"))
        self.assertEqual(kicad.calls[-3:], ["push", "refill", "committed"])

        def bare(text):
            return text[: text.index("\t(zone")] + ")\n"

        kicad = StandIn(on_board=("old-t", "old-v"))
        apply.apply(kicad, board.change(board.read(bare(SENT)), board.read(bare(ROUTED))), committed=lambda: kicad.calls.append("committed"))
        self.assertEqual(kicad.calls[-2:], ["push", "committed"])

    def test_a_zone_kicad_left_filled_refuses_with_nothing_changed(self):
        # (KiCad answers each zone as it now holds it: one it answers still filled, or doesn't answer, was not cleared)
        for kicad in (StandIn(fill_stays=True), StandIn(short=True)):
            with self.assertRaisesRegex(apply.ApplyRefused, "cleared the fill of 0 of the board's 1 zones, so nothing was changed"):
                apply.apply(kicad, change(), clear_fills=True)
            self.assertEqual(kicad.calls, ["begin", "update", "drop"])

    def test_a_dropped_tuning_pattern_is_removed_in_the_commit(self):
        kicad = StandIn()
        removed = []
        kicad.remove_items_by_id = lambda ids: (kicad.calls.append("remove-ids"), removed.extend(i.value for i in ids))
        ch = change()
        ch.remove_patterns = ["tp-1"]
        apply.apply(kicad, ch)
        self.assertEqual(removed, ["tp-1"])
        self.assertLess(kicad.calls.index("remove-ids"), kicad.calls.index("push"))


if __name__ == "__main__":
    unittest.main()
