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

import dataclasses
import importlib
import importlib.util
import json
import os
import threading
import time
import types
import unittest
from unittest import mock

from tests import fake_wx, test_controlled

# (a stand-in wx where none is installed, as in the checks' environment; the Windows runner has the real one. Either way the
# window class is never made here, and each run's ui() calls at once on its own thread: run_with)
fake_wx.install()
# (imported after the stand-in, which app imports)
app = importlib.import_module("plugins.blackstar_router.app")
router = importlib.import_module("plugins.blackstar_router.client")
# (the modules the run's steps read their words and boards from: a test stands in for one of their functions there)
words = importlib.import_module("plugins.blackstar_router.words")
boards = importlib.import_module("plugins.blackstar_router.board")
controlled = importlib.import_module("plugins.blackstar_router.controlled")
opening = importlib.import_module("plugins.blackstar_router.opening")
rules = importlib.import_module("plugins.blackstar_router.rules")
sending = importlib.import_module("plugins.blackstar_router.sending")
stackup = importlib.import_module("plugins.blackstar_router.stackup")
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

    def new_draft(self, t, cancelled):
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
    run._project_rules = lambda files: None
    run._picture = lambda: None
    run._signals = lambda: (None, None)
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
        run._read_for_send = lambda: ([("b.kicad_pcb", b"(kicad_pcb)")], 11)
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
            new_draft=lambda t, cancelled: "draft",
            upload=lambda *a, **k: None,
            start=lambda draft, t, options: started.append(options) or types.SimpleNamespace(id="r1", link="https://router.blackstar.inc/r/r1"),
        )
        for routing in (None, "afresh"):
            run.routing = routing
            run._send([("b.kicad_pcb", b"(kicad_pcb)")], 11)
        self.assertEqual(started, [None, {"routing": "afresh"}])

    def result_line(self, routed, sent=None):
        from tests import test_apply as t

        run, w, _ = run_with(["Don't apply"])
        run.sent_text = sent or t.SENT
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

    def test_a_third_undo_is_said_only_where_a_zone_of_the_board_is_filled(self):
        # Guards: an older KiCad's old fills go first, an Undo step of its own; it makes none on a board with no zone, or with none
        # filled left as it was. Breaks if the line counts it there: the third Undo takes back the person's own last edit.
        from tests import test_apply as t

        filled = '(name "GND") (fill yes (thermal_gap 0.5))'
        self.assertIn("Undo three times", self.result_line(t.ROUTED, t.SENT.replace('(name "GND")', filled)))
        self.assertIn("Undo twice", self.result_line(t.ROUTED, t.SENT))
        no_zone = t.SENT[: t.SENT.index("\t(zone")] + ")\n"
        self.assertIn("Undo twice", self.result_line(t.ROUTED, no_zone))


class ApplyPath(unittest.TestCase):
    """Guards the run's own Apply (app.py Run._result and _apply) on stand-ins for KiCad's board API (tests/test_apply.py): the
    close is refused from the press of Apply; an Apply that changed nothing comes back to the result with Apply offered again and
    its lock let go; a read-back KiCad doesn't answer keeps the Applied line. Breaks if the veto starts late, a refusal ends the
    run, the lock is kept after a refusal, or the read-back's failure reaches the plugin-error path after the copper is laid."""

    def run_apply(self, script, kicad):
        from tests import test_apply as t

        run, w, _ = run_with(script)
        run.board = kicad
        run.kicad = types.SimpleNamespace(ping=kicad.ping, run_action=kicad.run_action)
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

    def test_a_zone_kicad_changed_is_said_beside_the_copper(self):
        from tests import test_apply as t

        kicad = self.board()
        answers = iter([t.SENT, t.SENT, t.ROUTED.replace('(name "GND")', '(name "GND") (priority 1)')])
        kicad.get_as_string = lambda: next(answers)
        _, w = self.run_apply(["Apply to board", "Close"], kicad)
        self.assertEqual(len(w.lines), 2)
        self.assertIn("KiCad changed the settings of 1 zone here: GND on B.Cu.", w.lines[1])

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



class ChangedMeanwhile(unittest.TestCase):
    """Guards that what is sent is what the window says: the project's rules and the stackup read again once KiCad's Board Setup,
    opened from the stackup's card, is closed, and at the press of Route (the person or an agent may have changed them since).
    Breaks if a board is routed by rules it no longer has, or at widths worked out for a stackup it no longer has, or the picks
    are lost on the way."""

    def begin(self, script, thickness):
        """A run whose board's stackup has each of `thickness` in turn under its top layer, one for each read; and, as the
        notice came up each time, that thickness, its first line and the USB pair's track."""
        run, w, _ = run_with(script)
        run.project_rules = test_controlled.read()
        run._project_rules = lambda files: run.project_rules
        found = controlled.find(run.project_rules)

        def signals():
            mm = thickness.pop(0)
            return stackup.read(test_controlled.text(test_controlled.OWN.replace("(thickness 0.1)", f"(thickness {mm / 2})"))), found

        run._signals = signals
        run.stack, run.found = signals()
        seen, shown = [], w.show

        def show(heading, lines, buttons, **kw):
            cards = [line for column in lines[-3][1] for line in column] if lines[-3][0] == "columns" else []
            inner = [line for card in cards for line in card[1]]
            rows = next(line for line in inner if line[0] == "picks")
            i = next(n for n, row in enumerate(rows[2]) if row[0].startswith("USB"))
            seen.append((run.stack.between[0][0], lines[0] == words.CHANGED, rows[2][i][3], rows[2][i][4](90)[0]))
            if w.script[0] == "link":
                w.script.pop(0)
                rows[3](i, 90)
                next(line for line in inner if line[0] == "link")[2]()
            else:
                rows[3](i, 90)
                shown(heading, lines, buttons, **kw)

        w.show = show
        return run, w, seen

    def test_after_board_setup_the_new_stackup_is_shown_with_the_picks_kept(self):
        run, _, seen = self.begin(["link", "Route this board"], [0.2, 0.1, 0.1])
        run._board_setup = lambda: True
        self.assertTrue(run._notice(terms("2026-12-13"), full=True))
        self.assertEqual([x[:3] for x in seen], [(0.2, False, None), (0.1, False, 90)])
        self.assertNotEqual(seen[0][3], seen[1][3])
        self.assertEqual([ohms for _, ohms in run.impedances], [90])

    def test_changed_while_the_notice_was_up_it_is_shown_again_before_anything_is_sent(self):
        run, _, seen = self.begin(["Route this board", "Route this board"], [0.2, 0.1, 0.1])
        self.assertTrue(run._notice(terms("2026-12-13"), full=True))
        self.assertEqual([x[:3] for x in seen], [(0.2, False, None), (0.1, True, 90)])

    def test_rules_saved_while_the_notice_was_up_are_shown_and_are_the_ones_sent(self):
        run, w, _ = run_with(["Route this board", "Route this board"])

        def project(mm, plots):
            design = {"design_settings": {"rules": {"min_track_width": mm}}}
            return [("b.kicad_pro", json.dumps({"board": design, "pcbnew": {"last_paths": {"plot": plots}}}).encode())]

        # (the last save changes no rule: sent as it is, and not said to be a change)
        old, new = project(0.13, ""), project(0.12, "gerbers/")
        files = [old, project(0.12, ""), new]
        run._project_files = lambda: files.pop(0)
        run._project_rules = lambda files: rules.read(files[0][1], None, [])
        opening.read_project(run)
        seen, shown = [], w.show

        def show(heading, lines, buttons, **kw):
            said = str(lines)
            seen.append((lines[0] == words.CHANGED, "track 0.13" in said, "track 0.12" in said))
            shown(heading, lines, buttons, **kw)

        w.show = show
        self.assertTrue(run._notice(terms("2026-12-13"), full=True))
        self.assertEqual(seen, [(False, True, False), (True, False, True)])
        run.terms = terms("2026-12-13")
        self.assertEqual(run._read_for_send()[0][1:], new)

    def test_a_pick_outlives_a_press_whose_signals_couldnt_be_read(self):
        run, _, _ = self.begin(["Route this board"], [0.2])
        both = (run.stack, run.found)
        group = next(g for g in run.found.groups if g.label.startswith("USB"))
        run.impedances = [(group, 90)]
        answers = [(None, None), both, both]
        run._signals = lambda: answers.pop(0)
        readable, run._project_rules = run.project_rules, lambda files: None
        sent = []

        def choose(heading, lines, options, **kw):
            sent.append(str(lines).count("'picks'"))
            if len(sent) == 2:
                self.assertEqual((run.found, sending.with_impedances(run)), (None, run.rules))
                run._project_rules = lambda files: readable
            return "go"

        run.choose = choose
        self.assertTrue(run._notice(terms("2026-12-13"), full=True))
        self.assertEqual((sent, [ohms for _, ohms in run.impedances]), ([1, 0, 1], [90]))

    def test_after_board_setup_it_says_when_its_rules_are_sent(self):
        run, w, _ = self.begin(["link", "Cancel"], [0.2, 0.2])
        run._board_setup = lambda: True
        self.assertFalse(run._notice(terms("2026-12-13"), full=True))
        self.assertIn(words.RULES_SAVED, str(w.lines))

    def test_kicad_that_doesnt_open_it_is_said_with_the_way_there(self):
        run, _, _ = self.begin(["link", "Cancel"], [0.2, 0.2])
        run._board_setup = lambda: False
        self.assertFalse(run._notice(terms("2026-12-13"), full=True))
        self.assertIn("File, Board Setup, Physical Stackup", words.stackup_list(run.stack, print, run.setup_opened is False)[-1][1])


class BoardSetup(unittest.TestCase):
    """Guards that KiCad's Board Setup opens once from the plugin's link, however long the person takes in it. Breaks if the
    request is sent again while it is unanswered, as kicad-python's socket does after a minute: KiCad 10.0.9 then opened Board
    Setup a second time as the first was closed."""

    def test_the_request_is_sent_once_however_long_it_goes_unanswered(self):
        import pynng
        from kipy.kicad import KiCadClient
        from kipy.proto.common import ApiRequest, ApiResponse, ApiStatusCode
        from kipy.proto.common.commands.editor_commands_pb2 import RunActionResponse

        asked, address = [], "inproc://blackstar-router-board-setup"

        def kicad(socket):
            asked.append(ApiRequest.FromString(socket.recv()))
            answer = ApiResponse()
            answer.status.status = ApiStatusCode.AS_OK
            answer.message.Pack(RunActionResponse(status=opening.ACTION_RAN))
            socket.send(answer.SerializeToString())

        run, _, _ = run_with([])
        run.w.Hide = run.w.Show = run.w.Raise = lambda: None
        waits, send = [], KiCadClient.send

        def sent(client, *command):
            waits.append(client._conn.resend_time)
            return send(client, *command)

        with pynng.Rep0(listen=address, recv_timeout=5000) as socket:
            thread = threading.Thread(target=kicad, args=(socket,))
            thread.start()
            with mock.patch.dict(os.environ, {"KICAD_API_SOCKET": address}), mock.patch.object(KiCadClient, "send", sent):
                self.assertTrue(opening.board_setup(run))
            thread.join()
        self.assertEqual((len(asked), waits), (1, [opening.SETUP_WAIT_MS]))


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


class WaysOn(unittest.TestCase):
    """Guards the three places a person is handed the way on instead of being left to find it: a day's routes used up, where
    signing up gives more, links to the key page; a board that is routing can be watched on its page; and the key step opens
    on a link to the page the key is copied from. Breaks if the link shows where signing in changes nothing (an account's own
    day), goes anywhere but the router's own key page, or the watch button shows before the board has a page."""

    def refused(self, sign_in, key=None, key_page="https://router.blackstar.inc/key"):
        run, w, _ = run_with(["Close"])
        if key:
            run.settings.key, run.settings.key_host = key, run.host
        run.terms = dataclasses.replace(terms("2026-12-13"), key_page=key_page)
        links = []
        show = w.show
        w.show = lambda heading, lines, buttons, **kw: (links.append(kw.get("link")), show(heading, lines, buttons, **kw))
        run.failed(RouterError("day-used", "You have used today's free board. Sign in with Google to route up to 50 a day.", sign_in=sign_in))
        return links[0]

    def test_a_used_up_day_links_to_signing_up_where_that_gives_more(self):
        self.assertEqual(self.refused(True), ("Sign up for more free routes a day", "https://router.blackstar.inc/key"))
        # (an account's own day: signing in changes nothing, and the router does not say it would)
        self.assertIsNone(self.refused(False, key="brk_" + "a" * 40))
        # (an address that is not the router's own is never opened: the router's key page instead)
        self.assertEqual(self.refused(True, key_page="https://elsewhere.example/key")[1], "https://router.blackstar.inc/key")

    def test_a_routing_board_can_be_watched_once_it_has_its_page(self):
        run, w, _ = run_with([])
        drawn = []
        w.show = lambda heading, lines, buttons, **kw: drawn.append([label for label, _ in buttons])
        run._wait("sending", ["Sending the board…"], 0.5, at_once=True)
        run.link = "https://router.blackstar.inc/r/abc"
        run._wait("phase:routing", ["40 connections still open"], 0.1, at_once=True)
        # (Cancel first, so it keeps its place when the second button comes)
        self.assertEqual(drawn, [["Cancel"], ["Cancel", "Watch it live"]])

    def test_the_key_step_opens_on_a_link_to_the_key_page(self):
        run, w, _ = run_with([])
        asked = []
        w.ask = lambda message, title, **kw: (asked.append((message, title, kw)), "brk_" + "b" * 40)[1]
        saved = []
        run._save = lambda: saved.append(run.settings.key)
        run._ask_key(dataclasses.replace(terms("2026-12-13"), key_page="https://router.blackstar.inc/key"))
        message, title, kw = asked[0]
        self.assertEqual(kw["link"], ("Get your key at router.blackstar.inc/key", "https://router.blackstar.inc/key"))
        self.assertEqual((title, message), ("Your key", words.KEY_ASK))
        self.assertIn("sent only to the router", kw["small"])
        self.assertEqual(saved, ["brk_" + "b" * 40])


if __name__ == "__main__":
    unittest.main()
