# fixed-dates through 2027-01-01: version names a stand-in router lists, read as text
"""Guards the window's run (app.py) where a close must answer nothing: choose() never hands back an answer given to an earlier
question, and the notice shown again after the router says the Terms changed, closed, accepts nothing, saves no Terms version
and makes no draft.

Breaks if: choose() returns the last choice when the window is closed (a closed notice read as "Route this board", or a closed
result as "Apply"); or the second notice's close sends the board under Terms the person never saw.

wx is stood in for (the run's logic, not its drawing: window_pictures.py draws the window): `python -m unittest` from the plugin's
folder, with the checks' environment.
"""

from __future__ import annotations

import importlib
import importlib.util
import time
import types
import unittest

from tests import fake_wx

# (a stand-in wx where none is installed, as in the checks' environment; the Windows runner has the real one. Either way the
# window class is never made here, and each run's ui() calls at once on its own thread: run_with)
fake_wx.install()
# (imported after the stand-in, which app imports)
app = importlib.import_module("plugins.blackstar_router.app")
router = importlib.import_module("plugins.blackstar_router.client")
# (the modules the run's steps read their words and boards from: a test stands in for one of their functions there)
words = importlib.import_module("plugins.blackstar_router.words")
boards = importlib.import_module("plugins.blackstar_router.board")
RouterError, Terms = router.RouterError, router.Terms


def terms(version):
    return Terms(version=version, shown="13 December 2026", terms_url="https://router.blackstar.inc/terms", accept="By routing…", not_trained="Not trained on.", kept={}, max_upload_mb=None, key_page=None)


class Window:
    """Presses, for each state shown, the next scripted answer: a button's label, or "close" for the window's own close."""

    def __init__(self, script):
        self.script = list(script)
        self.shown: list[str] = []
        self.closable = lambda: True
        self.run = None

    def show(self, heading, lines, buttons, **kw):
        self.shown.append(heading)
        self.lines = lines
        self.closable_then = self.closable()
        if not any(callable(a) for _, a in buttons) or not self.script or heading == app.TITLE:
            return
        if self.script[0] != "close" and self.script[0] not in dict(buttons):
            # (a state the script has no answer for, such as one waiting with Cancel: left as it is)
            return
        answer = self.script.pop(0)
        if answer == "close":
            self.run.close()
            return
        dict(buttons)[answer]()

    def Destroy(self):
        self.shown.append("destroyed")


class Client:
    """The router: its Terms change between the first notice and the draft."""

    def __init__(self):
        self.versions = ["2026-12-13", "2027-01-01"]
        self.drafts: list[str] = []

    def terms(self):
        return terms(self.versions[0] if not self.drafts else self.versions[1])

    def new_draft(self, t):
        self.drafts.append(t.version)
        raise RouterError(router.TERMS_CHANGED, "The Terms changed.")


def run_with(script):
    w = Window(script)
    run = app.Run(w)
    run.ui = lambda fn, *a, **k: fn(*a, **k)
    w.run = run
    saved = []
    run._save = lambda: saved.append(run.settings.accepted_terms)
    run._connect = lambda: None
    run._client = Client
    run._project_files = lambda: []
    run._has_copper = lambda: False
    run._board_file = lambda: ("b.kicad_pcb", b"(kicad_pcb)")
    return run, w, saved


class Closing(unittest.TestCase):
    def test_a_closed_window_never_answers_with_an_earlier_choice(self):
        run, w, _ = run_with(["close"])
        run.choice = "apply"
        self.assertEqual(run.choose("Routed", [], [("Apply to board", "apply"), ("Don't apply", "close")]), "close")

    def test_the_notice_after_terms_changed_closed_accepts_nothing(self):
        run, w, saved = run_with(["Route this board", "close"])
        run._steps()
        # (the first notice accepted the Terms it showed; the second, closed, saved nothing and made no draft under the new ones)
        self.assertEqual(saved, ["2026-12-13"])
        self.assertEqual(run.settings.accepted_terms, "2026-12-13")
        self.assertEqual(run.client.drafts, ["2026-12-13"])
        self.assertIsNone(run.draft)
        self.assertEqual(w.shown[-1], "destroyed")



class NothingToLay(unittest.TestCase):
    """Guards the plugin's way on from a board with nothing to lay (result.show, the router keeping a board's own routing):
    its window says the router's sentence and offers "Route everything afresh", which, after the notice every send gets, sends the board
    again with options.routing "afresh" and shows that run's result. Breaks if the plugin offers Apply for such a result (nothing to
    apply), sends without the notice, or its button can't send afresh."""

    def test_route_everything_afresh_sends_the_board_again_afresh_after_its_notice(self):
        from tests import test_apply as t

        run, w, _ = run_with(["Route everything afresh", "Don't apply"])
        noticed, sent = [], []
        run._notice = lambda terms, full: noticed.append(full) or True
        run._read_for_send = lambda rules: ([("b.kicad_pcb", b"(kicad_pcb)")], 11)
        run._send = lambda files, size: sent.append(run.routing)
        run._follow = lambda: {"result": {"made": 40, "open": 0, "rule_errors": 0}}
        run.terms = types.SimpleNamespace(version="2026-12-13")
        run.settings.accepted_terms = "2026-12-13"
        run.link = "https://router.blackstar.inc/r/x"
        run.sent_text = t.SENT
        run._routed_board = lambda: t.ROUTED.encode()
        result, words.result = words.result, lambda r: ("Routed", ["40 connections made"])
        try:
            run._result({"result": {"nothing_to_lay": True, "made_line": "Every connection on this board is already made, so there was nothing to lay."}})
        finally:
            words.result = result
        self.assertEqual([noticed, sent], [[False], ["afresh"]])
        self.assertEqual(w.shown[0], "Nothing to lay")


class KeepOrAfresh(unittest.TestCase):
    """Guards the notice's choice on a board that has tracks or vias of its own (sending.notice), and Apply's line for a board
    whose own copper the router kept (result.show). Only such a board is asked; what is picked at the press of Route this board
    is what the board is sent with: options.routing "afresh", or no option, which the router reads as keeping the board's routes.
    Breaks if a board with nothing routed is asked, a pick doesn't reach the send, a board sent again afresh opens with "keep"
    picked, or a kept board's result says Apply replaces every track."""

    def notice(self, copper, pick=None, routing=None):
        run, w, _ = run_with(["Route this board"])
        run.has_copper, run.routing = copper, routing
        asked = []
        shown = w.show

        def show(heading, lines, buttons, **kw):
            for line in lines:
                if isinstance(line, tuple) and line[0] == "choice":
                    asked.append(([value for _, value in line[1]], line[2]))
                    if pick:
                        line[3](pick)
            shown(heading, lines, buttons, **kw)

        w.show = show
        self.assertTrue(run._notice(terms("2026-12-13"), full=True))
        return run.routing, asked

    def test_the_board_is_read_for_copper_before_its_notice(self):
        # (the run's own read, and the notice it leads to: Run._steps. Breaks if the read is dropped, and every board is then
        # sent the default way unasked)
        for copper in (True, False):
            run, w, _ = run_with(["close"])
            run._has_copper = lambda copper=copper: copper
            run._steps()
            self.assertEqual(w.shown[1], "Route the board on router.blackstar.inc?")
            self.assertEqual(any(isinstance(line, tuple) and line[0] == "choice" for line in w.lines), copper)

    def test_a_track_or_a_via_is_copper_and_a_kicad_that_cant_say_counts_as_yes(self):
        from kipy.errors import ApiError

        opening = importlib.import_module("plugins.blackstar_router.opening")

        def gone():
            raise ApiError("no answer")

        def board(tracks, vias):
            return types.SimpleNamespace(board=types.SimpleNamespace(get_tracks=tracks, get_vias=vias))

        self.assertFalse(opening.has_copper(board(lambda: [], lambda: [])))
        self.assertTrue(opening.has_copper(board(lambda: ["a track"], lambda: [])))
        self.assertTrue(opening.has_copper(board(lambda: [], lambda: ["a via"])))
        self.assertTrue(opening.has_copper(board(gone, lambda: [])))
        self.assertTrue(opening.has_copper(board(lambda: [], gone)))
        # (a kicad-python with no such call)
        self.assertTrue(opening.has_copper(types.SimpleNamespace(board=types.SimpleNamespace())))

    def test_a_board_with_nothing_routed_is_not_asked(self):
        self.assertEqual(self.notice(copper=False), (None, []))
        # (and a board sent afresh from "Nothing to lay" keeps that where it isn't asked)
        self.assertEqual(self.notice(copper=False, routing="afresh"), ("afresh", []))

    def test_keep_is_picked_as_the_notice_opens_and_sends_no_option(self):
        self.assertEqual(self.notice(copper=True), (None, [(["keep", "afresh"], "keep")]))

    def test_afresh_picked_is_what_the_board_is_sent_with(self):
        self.assertEqual(self.notice(copper=True, pick="afresh"), ("afresh", [(["keep", "afresh"], "keep")]))

    def test_a_board_sent_again_afresh_opens_with_afresh_picked_and_can_be_taken_back(self):
        self.assertEqual(self.notice(copper=True, routing="afresh"), ("afresh", [(["keep", "afresh"], "afresh")]))
        self.assertEqual(self.notice(copper=True, routing="afresh", pick="keep"), (None, [(["keep", "afresh"], "afresh")]))

    def test_the_pick_is_the_starts_option(self):
        started = []
        run, _, _ = run_with([])
        run.terms = terms("2026-12-13")
        run._wait = lambda *a, **k: None
        run.client = types.SimpleNamespace(
            new_draft=lambda t: "draft",
            upload=lambda *a, **k: None,
            start=lambda draft, t, options: started.append(options) or types.SimpleNamespace(id="r1", link="https://router.blackstar.inc/r/r1"),
        )
        for routing in (None, "afresh"):
            run.routing = routing
            run._send([("b.kicad_pcb", b"(kicad_pcb)")], 11)
        self.assertEqual(started, [None, {"routing": "afresh"}])

    def result_line(self, routed):
        from tests import test_apply as t

        run, w, _ = run_with(["Don't apply"])
        run.sent_text = t.SENT
        run.link = "https://router.blackstar.inc/r/x"
        run._routed_board = lambda: routed.encode()
        result, words.result = words.result, lambda r: ("Routed", ["40 connections made"])
        try:
            run._result({"result": {}})
        finally:
            words.result = result
        return w.lines[-1]

    def test_apply_is_said_to_add_where_the_boards_own_copper_is_kept(self):
        from tests import test_apply as t

        old = '\t(segment (start 1 1) (end 2 2) (width 0.2) (layer "F.Cu") (net "A") (uuid "old-t"))\n'
        new = '\t(segment (start 2 2) (end 3 3) (width 0.2) (layer "F.Cu") (net "A") (uuid "n-t1"))\n'
        self.assertIn(old, t.SENT)
        kept = self.result_line(t.SENT.replace(old, old + new))
        self.assertTrue(kept.startswith(words.KEEPS), kept)
        self.assertNotIn("replaces", kept)
        # (the same board routed afresh, its own track gone: replaced, as before)
        afresh = self.result_line(t.ROUTED)
        self.assertTrue(afresh.startswith(words.REPLACES), afresh)
        # (the two lines differ in their opening alone: the refill and the Undos are said the same)
        self.assertEqual(kept[len(words.KEEPS):], afresh[len(words.REPLACES):])


class ApplyPath(unittest.TestCase):
    """Guards the run's own Apply (app.py Run._result and _apply) on stand-ins for KiCad's board API (tests/test_apply.py): the
    close is refused from the press of Apply; an Apply that changed nothing comes back to the result with Apply offered again and
    its lock let go; a read-back KiCad doesn't answer keeps the Applied line. Breaks if the veto starts late, a refusal ends the
    run, the lock is kept after a refusal, or the read-back's failure reaches the plugin-error path after the copper is laid."""

    def run_apply(self, script, kicad):
        from tests import test_apply as t

        run, w, _ = run_with(script)
        run.board = kicad
        run.kicad = types.SimpleNamespace(ping=kicad.ping)
        run.sent_text = t.SENT
        run.link = "https://router.blackstar.inc/r/x"
        run._routed_board = lambda: t.ROUTED.encode()
        result, words.result = words.result, lambda r: ("Routed", ["40 connections made"])
        try:
            run._result({"result": {}})
        finally:
            words.result = result
        return run, w

    def board(self, **kw):
        from tests import test_apply as t

        kicad = t.StandIn(**kw)
        reads = kw.pop("reads", None)
        kicad.get_as_string = reads or (lambda: t.SENT)
        return kicad

    def test_the_close_is_refused_from_the_press_of_apply(self):
        run, w, _ = run_with(["Apply to board"])
        run.choose("Routed", [], [("Apply to board", "apply"), ("Don't apply", "close")])
        self.assertTrue(run.applying)
        self.assertFalse(w.closable())

    def test_an_apply_that_changed_nothing_comes_back_to_the_result(self):
        kicad = self.board(fail={"begin"}, fail_kind="gone")
        run, w = self.run_apply(["Apply to board", "Don't apply"], kicad)
        self.assertEqual(w.shown[-2], "Nothing was applied")
        self.assertIn("so nothing was changed", w.lines[0])
        self.assertEqual(w.shown[-1], "destroyed")
        self.assertTrue(run.apply_lock.acquire(blocking=False))
        self.assertFalse(run.applying)

    def test_a_result_the_plugin_cant_lay_never_offers_apply(self):
        # Breaks if Apply is offered for a result that can only refuse: the reason once showed only after the press, with Apply
        # still the lead button.
        from tests import test_apply as t

        run, w, _ = run_with(["Close"])
        offered = []
        show = w.show
        w.show = lambda heading, lines, buttons, **kw: (offered.append([b for b, _ in buttons]), show(heading, lines, buttons, **kw))
        run.sent_text = t.SENT
        run.link = "https://router.blackstar.inc/r/x"
        run._routed_board = lambda: t.ROUTED.encode()
        why = "The router changed 1 of the board's zones, which this plugin doesn't apply. Open the result page and download the routed board instead."
        change, boards.change = boards.change, lambda sent, routed: boards.Change(refusals=[why])
        result, words.result = words.result, lambda r: ("Routed", ["40 connections made"])
        try:
            run._result({"result": {}})
        finally:
            words.result, boards.change = result, change
        self.assertEqual(offered[-1], ["Open the result page", "Close"])
        self.assertEqual(w.lines[-1], why)
        self.assertEqual(w.shown[-1], "destroyed")

    def test_a_read_back_kicad_doesnt_answer_keeps_the_applied_line(self):
        from tests import test_apply as t

        kicad = self.board()
        answers = iter([t.SENT, t.SENT])

        def reads():
            try:
                return next(answers)
            except StopIteration:
                raise t.kicad_error("gone") from None

        kicad.get_as_string = reads
        run, w = self.run_apply(["Apply to board", "Close"], kicad)
        self.assertIn("Applied", w.shown)
        self.assertTrue(any(isinstance(x, tuple) and "couldn't be read back" in x[1] for x in w.lines))
        self.assertIn("laid", w.lines[0])
        self.assertTrue(run.apply_lock.acquire(blocking=False))



class ReadAtThePress(unittest.TestCase):
    """Guards: the board sent is the board as it is when Route is pressed, never as it was when the notice came up. Breaks if
    the board's text is read before the notice (an edit made while the notice is on screen would not be sent, and Apply would
    then refuse a board that differs from the one sent)."""

    def test_the_board_sent_is_read_at_the_press(self):
        # (the board as it is open: edited while the notice is on screen, just before Route is pressed)
        text = ["(kicad_pcb (old))"]
        board = types.SimpleNamespace(get_as_string=lambda: text[0], get_project=lambda: types.SimpleNamespace(path=None))
        sent = []

        def send(files, size):
            sent.append(files[0][1])
            raise RouterError("stop-here", "stopped")

        run, w, _ = run_with(["Route this board"])
        del run._board_file, run._project_files
        run.board = board
        run._send = send
        notice = run.choose

        def choose(*a, **k):
            answer = notice(*a, **k)
            text[0] = "(kicad_pcb (new))"
            return answer

        run.choose = choose
        try:
            run._steps()
        except RouterError:
            pass
        self.assertEqual(sent, [b"(kicad_pcb (new))"])



class AfterApplyBegan(unittest.TestCase):
    """Guards: once Apply has begun, a failure nobody expected never says the board was not changed, nor offers Route again (the
    copper may be laid). Breaks if "not changed" goes back to being decided by the failure's code alone."""

    def test_no_not_changed_after_apply_began(self):
        run, w, _ = run_with(["Close"])
        run.route_id = "r" * 22
        run.apply_began = True
        run.failed(RouterError("plugin", "Something went wrong in the plugin (ValueError: bad reply)."))
        text = " ".join(x[1] if isinstance(x, tuple) else x for x in w.lines)
        self.assertNotIn("not changed", text)
        self.assertIn("may have changed", text)

    def test_not_changed_and_route_again_before_apply(self):
        run, w, _ = run_with(["Close"])
        run.route_id = "r" * 22
        offered = []
        show = w.show
        w.show = lambda heading, lines, buttons, **kw: (offered.append([b for b, _ in buttons]), show(heading, lines, buttons, **kw))
        run.failed(RouterError("failed", "The router stopped unexpectedly during the route."))
        self.assertIn("Your board was not changed.", w.lines)
        self.assertIn("Route again", offered[0])



class FailureDefaults(unittest.TestCase):
    """Guards: after a failure the default button is the act that can change the outcome: a key where a key lifts the refusal,
    Route again only after a failure that may not repeat, Close after a refusal the router would give again. Breaks if Route again
    leads after a refusal like a board too large."""

    def offered(self, code, key=None):
        run, w, _ = run_with(["Close"])
        if key:
            run.settings.key, run.settings.key_host = key, run.host
        run.route_id = "r" * 22
        run.link = "https://router.blackstar.inc/r/x"
        seen = []
        show = w.show
        w.show = lambda heading, lines, buttons, **kw: (seen.append([b for b, _ in buttons]), show(heading, lines, buttons, **kw))
        run.failed(RouterError(code, "words"))
        return seen[0]

    def test_each_failure_leads_with_what_can_change_it(self):
        self.assertEqual(self.offered("failed")[0], "Route again")
        self.assertEqual(self.offered("day-used")[0], "Use a key…")
        # (a day used up under a key: another key changes nothing, so Close leads)
        self.assertEqual(self.offered("day-used", key="brk_" + "a" * 40)[0], "Close")
        too_large = self.offered("too-large")
        self.assertEqual(too_large[0], "Close")
        self.assertNotIn("Route again", too_large)



class SteadyWait(unittest.TestCase):
    """Guards: a step of the wait shows only once it has lasted STEP_SHOWN_AFTER_S, and what the person waits for (the counts)
    shows at once. Breaks if a step's words or bar are drawn the moment it starts again (a full bar flashed for one frame at the
    press, and steps showed for 1.5 s, in a recording)."""

    def test_a_quick_step_never_shows_and_the_counts_show_at_once(self):
        run, w, _ = run_with([])
        drawn = []
        w.show = lambda heading, lines, buttons, **kw: drawn.append([str(line) for line in lines])
        clock = [100.0]
        real = time.monotonic
        time.monotonic = lambda: clock[0]
        try:
            run._wait("starting", ["Starting…"], -1, at_once=True)
            run._wait("sending", ["Sending the board…", "0.9 of 0.9 MB"], 1.0)
            clock[0] += 0.5
            run._wait("phase:reading", ["Reading the board."], -1)
            clock[0] += 2.0
            run._wait("phase:reading", ["Reading the board."], -1)
            run._wait("phase:routing", ["40 connections still open · 0 of 40 laid"], 0.0, at_once=True)
        finally:
            time.monotonic = real
        self.assertEqual([d[0] for d in drawn], ["Starting…", "Reading the board.", "40 connections still open · 0 of 40 laid"])


if __name__ == "__main__":
    unittest.main()
