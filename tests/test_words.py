"""Guards: what the window says for each phase of a route (words.py), from the router's v1 status as it is: every key present in
every phase, null where it doesn't apply.

Breaks if: a phase's answer with its nulls (no place in line yet, no route yet, no result yet, an empty sentence) makes the window's
words fail, which shows the person a plugin error instead of where their board is.
"""

from __future__ import annotations

import unittest

from plugins.blackstar_router import words
from plugins.blackstar_router.client import RouterError

# A status as v1 answers it before the worker has taken the board: every key, most of them null.
BASE = {
    "version": 1,
    "id": "i" * 22,
    "name": "b.kicad_pcb",
    "link": "https://router.blackstar.inc/r/x",
    "phase": "queued",
    "note": "Waiting for the router to take the board.",
    "finished": False,
    "place_in_line": None,
    "boards_ahead": None,
    "waiting_for_your_boards": None,
    "waiting_for_your_network": None,
    "board": None,
    "route": None,
    "stop_requested": False,
    "can_stop": True,
    "result": None,
    "refusal": None,
    "failure": None,
    "kept_until": "2026-12-13T10:00:00.000Z",
}
RESULT = {
    "connections": 40,
    "made": 40,
    "open": 0,
    "rule_errors": 0,
    "vias": 12,
    "seconds": 31,
    "stopped": False,
    "made_line": "All 40, none left open.",
    "judge_line": "By KiCad's own check.",
    "own_errors_line": None,
    "own_errors_title": None,
    "board_ready": True,
}


def at(**kw):
    return {**BASE, **kw}


class WordsTest(unittest.TestCase):
    def test_every_phase_with_its_nulls(self):
        cases = [
            at(),
            at(note=""),
            at(place_in_line=1, boards_ahead=0, note="Next in line."),
            at(place_in_line=3, boards_ahead=2, note="3rd in line: 2 boards ahead of this one."),
            at(phase="reading", note="Reading the board."),
            at(phase="estimating", note="Estimating the route.", board={"copper_layers": 2, "connections": 40}),
            at(phase="routing", note="Routing.", board={"copper_layers": 2, "connections": 40}),
            at(phase="routing", note="Routing: 12 connections still open.", board={"copper_layers": 2, "connections": 40},
               route={"open": 12, "laid": 28, "seconds": 75, "expected_seconds_left": None, "taking_longer": True}),
            at(phase="routing", note="Routing: 1 connection still open.", board=None,
               route={"open": 1, "laid": 39, "seconds": 20, "expected_seconds_left": 5, "taking_longer": False}),
            at(phase="checking", note="Checking the result against the board's rules.",
               route={"open": 0, "laid": 40, "seconds": 30, "expected_seconds_left": None, "taking_longer": False}),
        ]
        for st in cases:
            heading, lines = words.progress(st, "b.kicad_pcb")
            self.assertTrue(heading)
            self.assertTrue(all(isinstance(x, (str, tuple)) for x in lines))
            g = words.gauge(st)
            self.assertTrue(g == -1 or 0 <= g <= 1)
        self.assertEqual(words.progress(cases[3], "b")[0], "Routing b")
        self.assertTrue(words.progress(cases[3], "b")[1][0].startswith("3rd in line"))
        self.assertIn("12 connections still open · 28 of 40 made", words.progress(cases[7], "b")[1][0])
        self.assertIn("taking longer", words.progress(cases[7], "b")[1][1])
        self.assertIn("at most 5 s left", words.progress(cases[8], "b")[1][1])

    def test_a_route_with_no_counts_shows_the_note(self):
        # Guards: what the window says while the router routes a board a second time. The service then answers the route's two
        # counts as null and says the count in its note, with why the board is being routed again (this plugin has no words of
        # its own for that). Breaks if a null count is read as 0, or the note is dropped where the route has its time: the open
        # count would climb back, or nothing would say why the board is still routing.
        note = "Routing: 12 connections still open. The first try left 1 connection open, so the router is routing the board a second time, another way."
        again = at(phase="routing", note=note, board={"copper_layers": 2, "connections": 40},
                   route={"open": None, "laid": None, "seconds": 200, "expected_seconds_left": 275, "taking_longer": False})
        self.assertEqual(words.progress(again, "b"), ("Routing b", [note]))
        self.assertFalse(words.counts_known(again))
        # its bar still runs on the route's time
        self.assertAlmostEqual(words.gauge(again), 200 / 475)
        # and its check says the check, as any
        checking = {**again, "phase": "checking"}
        self.assertEqual(words.progress(checking, "b")[1], ["Checking the result against the board's rules…"])

    def test_the_bar_is_the_routes_time_never_its_connections(self):
        # Guards: the routing bar. Breaks if it goes back to the share of connections made: a route makes most of them in its
        # first seconds, so that bar stood full for minutes on a board still routing (seen on a board of 1,405 connections).
        early = at(phase="routing", route={"open": 3, "laid": 1402, "seconds": 30, "expected_seconds_left": 570, "taking_longer": False})
        self.assertAlmostEqual(words.gauge(early), 0.05)
        # past its bound, or with none, the bar says only that it is working; so does the check after the route
        self.assertEqual(words.gauge(at(phase="routing", route={"open": 3, "laid": 1402, "seconds": 700, "expected_seconds_left": None, "taking_longer": True})), -1)
        self.assertEqual(words.gauge(at(phase="checking", route={"open": 0, "laid": 1405, "seconds": 200, "expected_seconds_left": 0, "taking_longer": False})), -1)
        self.assertTrue(words.counts_known(early))
        self.assertFalse(words.counts_known(at(phase="reading")))

    def test_the_end_a_result_a_refusal_or_a_failure(self):
        done = at(phase="done", finished=True, note="Routed.", result=RESULT)
        self.assertEqual(words.ended(done), RESULT)
        self.assertEqual(words.result(RESULT)[0], "Routed")
        stopped = {**RESULT, "stopped": True, "open": 3, "made": 37, "own_errors_line": "3 errors were already in your board."}
        heading, lines = words.result(stopped)
        self.assertEqual(heading, "Stopped, 3 connections still open")
        self.assertIn(("small", "3 errors were already in your board."), lines)
        with self.assertRaises(RouterError) as e:
            words.ended(at(phase="refused", finished=True, note="Too big.", refusal={"code": "too-many-parts", "message": "Too big."}))
        self.assertEqual((e.exception.code, str(e.exception)), ("too-many-parts", "Too big."))
        with self.assertRaises(RouterError) as e:
            words.ended(at(phase="failed", finished=True, note="", failure={"message": ""}))
        self.assertEqual(str(e.exception), "The route did not finish.")
        with self.assertRaises(RouterError):
            words.ended(at(phase="done", finished=True, result=None))


    def test_the_window_prints_the_terms_shown_day_never_their_version(self):
        from plugins.blackstar_router.client import Terms

        t = Terms(version="2026-12-13.apps", shown="2026-12-13", terms_url="", accept="", not_trained="", kept={}, max_upload_mb=None, key_page=None)
        self.assertEqual(words.terms_link(t), "Read the Terms of 2026-12-13")
        self.assertNotIn(".apps", words.terms_link(t))


    def test_while_the_router_is_not_answering_two_lines_and_nothing_unknown(self):
        # (the wait layout's two lines, so the window keeps its size; no error text, and nothing said of the board)
        self.assertEqual(words.not_answering("network"), ["The router is not answering. The plugin keeps asking.", "Check this computer's internet connection."])
        # (the router busy or restarting behind its edge: nothing of the person's to check)
        for code in ("edge", "busy", "server", "slow-down"):
            self.assertNotIn("internet", " ".join(words.not_answering(code)))


    def test_every_count_the_window_prints_is_grouped_the_same_way(self):
        big = {**RESULT, "connections": 1677, "made": 1677, "rule_errors": 1234, "made_line": "all 1,677, none left open"}
        _, lines = words.result(big)
        self.assertEqual(lines[0], "1,677 connections made")
        self.assertIn("1,234 rule errors added", lines)
        heading, lines = words.progress(at(phase="routing", board={"copper_layers": 6, "connections": 1677},
                                           route={"open": 1024, "laid": 653, "seconds": 75, "expected_seconds_left": None, "taking_longer": False}), "b")
        self.assertEqual(lines[0], "1,024 connections still open · 653 of 1,677 made")
        self.assertEqual(words.ordinal(1001), "1,001st")
        self.assertEqual(
            words.applied(5885, 1143, 5643, 0, 2),
            "5,885 tracks and 1,143 vias laid, 5,643 old items removed. Undo twice takes it all back: once for the zones' fill, once for the copper.",
        )
        self.assertEqual(words.applied(1, 1, 1, 1, 1), "1 track and 1 via laid, 1 old item removed, 1 zone added. One Undo takes it all back.")



class Heading(unittest.TestCase):
    """Guards: a heading never holds a word longer than its line (a long board name), whose wrap in wx loses the rest of the
    heading (measured with a 61-character name: "on router.blackstar.inc?" was gone). Breaks if headings take the name whole."""

    def test_a_long_name_is_cut_in_its_middle(self):
        name = "JTAG-programmer-FT2232H-rev-C-final-for-fab-2026-12-13-v2.kicad_pcb"
        h = words.heading(f"Route {name} on router.blackstar.inc?")
        self.assertTrue(h.startswith("Route JTAG-programmer-FT2232"))
        self.assertTrue(h.endswith("-v2.kicad_pcb on router.blackstar.inc?"))
        self.assertTrue(all(len(w) <= words.HEADING_WORD for w in h.split(" ")))
        self.assertEqual(words.heading("Route b.kicad_pcb on router.blackstar.inc?"), "Route b.kicad_pcb on router.blackstar.inc?")



class BodyWords(unittest.TestCase):
    """Guards: a path the person must act on is never cut in the window's body, only broken at its separators; and the checking
    phase says it is checking within the window's two lines. Breaks if a long settings path loses its middle, or the checking line
    falls off the end of the two lines words.waiting keeps."""

    def test_a_long_path_breaks_at_its_separators_whole(self):
        path = "/home/someone-with-a-long-name/.local/share/kicad/10.0/plugin-settings/inc.blackstar.router/settings.json"
        self.assertGreater(len(path), words.LINE_WORD)
        out = words.body(f"The plugin's settings at {path} could not be read.")
        self.assertNotIn("…", out)
        self.assertEqual(out.replace("\n", ""), f"The plugin's settings at {path} could not be read.")

    def test_checking_is_said_in_the_two_lines(self):
        st = {"phase": "checking", "route": {"open": 0, "laid": 40, "seconds": 12, "expected_seconds_left": 3}, "board": {"connections": 40}}
        lines = words.waiting(words.progress(st, "b")[1])
        self.assertEqual(lines[1], "Checking the result against the board's rules…")



class InLine(unittest.TestCase):
    """Guards: waiting in line is one line, one fact (the service's note said the place again). Breaks if a second line comes back."""

    def test_the_place_said_once(self):
        st = {"phase": "queued", "place_in_line": 3, "boards_ahead": 2, "note": "3rd in line: 2 boards ahead of this one."}
        heading, lines = words.progress(st, "b")
        self.assertEqual((heading, lines), ("Routing b", ["3rd in line: 2 boards start before this one."]))
        one = words.progress({"phase": "queued", "place_in_line": 2, "boards_ahead": 1, "note": ""}, "b")[1]
        self.assertEqual(one, ["2nd in line: 1 board starts before this one."])



class Headings(unittest.TestCase):
    """Guards: a result's heading says its open connections or added rule errors (never "Routed" alone over one that isn't clean),
    and not answering says for how long. Breaks if either goes back to words that look the same as the clean or fresh case."""

    def test_a_kept_result_says_the_routers_work_first_never_the_boards_own(self):
        # Guards: a result where the router kept the board's own routing (made_by_router present) opens with what the router laid,
        # as the page does; breaks if the plugin counts the person's own connections as made by the router.
        heading, lines = words.result({"made": 247, "made_by_router": 115, "made_by_board": 132, "open": 4, "rule_errors": 0, "made_line": "132 already made by your board · 4 left open"})
        self.assertEqual(lines[0], "115 connections laid by the router")
        self.assertIn(("small", "132 already made by your board · 4 left open"), lines)

    def test_a_result_that_is_not_clean_says_so_in_its_heading(self):
        self.assertEqual(words.result({"made": 40, "open": 0, "rule_errors": 0})[0], "Routed")
        self.assertEqual(words.result({"made": 40, "open": 0, "rule_errors": 2})[0], "Routed with 2 rule errors")
        self.assertEqual(words.result({"made": 37, "open": 3, "rule_errors": 0})[0], "Routed, 3 connections still open")
        self.assertEqual(words.result({"made": 37, "open": 3, "rule_errors": 2})[0], "Routed, 3 connections still open, 2 rule errors")

    def test_not_answering_says_for_how_long(self):
        self.assertEqual(words.not_answering("network", 90)[0], "The router has not answered for 1 min 30 s. The plugin keeps asking.")


if __name__ == "__main__":
    unittest.main()
