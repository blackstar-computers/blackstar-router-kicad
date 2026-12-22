"""The plugin's run, from the toolbar button to the routed copper in the open board.

One window (window.py), one thing at a time: the notice before a board first leaves the computer, the send, the route as it
goes (place in line, connections still open, time so far, Cancel), the result in the router's own words with Apply, and every
failure as a sentence that says what to do. The calls to the router and to KiCad run on a thread of their own, so the window
answers while they wait and a slow network never freezes KiCad (the plugin is a process of its own; KiCad waits only while it
is asked something).

Run holds one press of the button: its state, its thread and how it asks the person. Each step is a function in a module of its
own that takes the run (opening, sending, following, result, failures); Run keeps a method for each that forwards to it.
"""

from __future__ import annotations

import sys
import threading
from typing import Optional

import wx

from . import client as router
from . import failures, following, opening, result, sending
from . import settings as stored
from .client import Cancelled, Draft, RouterClient, RouterError, Terms
from .failures import FAILED_HEADINGS, PLUGIN
from .window import TITLE, Window

# The thread a run's steps go on: a failure it raises unexpectedly is shown by the thread's exception hook (main).
RUN_THREAD = "blackstar-router-run"
# How long the process waits at its end for a stop or a give-up sent on Cancel.
TIDY_WAIT_S = 15
# How long the process waits at its end for an Apply under way (KiCad's refill is given 600 s).
APPLY_WAIT_S = 660


class Run:
    """One press of the toolbar button: the board sent, routed, and (on Apply) its copper laid in the open board."""

    def __init__(self, window: Window):
        self.w = window
        self.cancelled = threading.Event()
        self.chosen = threading.Event()
        self.choice: Optional[str] = None
        self.kicad = None
        # KiCad's own version (major, minor, patch), or None where it isn't known
        self.kicad_version: Optional[tuple] = None
        self.board = None
        self.folder = None
        self.settings = stored.Settings()
        self.client: Optional[RouterClient] = None
        self.tidying: list = []
        # whether Apply began in this run (failed() says "not changed" and offers Route again only where it didn't)
        self.apply_began = False
        # the project files read beside the board (their suffixes), and those there and not sent, with why
        self.sent_suffixes: list = []
        self.skipped: list = []
        self.applying = False
        # (set by the window thread's failure hook: the run ends without closing the window that says so)
        self.holding = False
        # (held from Apply's first request to KiCad until KiCad confirms the commit: the process waits for it at its end, so an
        # Apply is never cut off midway, whatever closed the window)
        self.apply_lock = threading.Lock()
        window.closable = lambda: not self.applying
        self.host = router.ROUTER_HOST
        self.terms: Optional[Terms] = None
        self.draft: Optional[Draft] = None
        self.route_id: Optional[str] = None
        self.link: Optional[str] = None
        self.sent_text: Optional[str] = None
        # the routed board as the router returned it (board.Copper), from the result on: what Apply's read-back is compared with
        self.routed = None
        self.name = "the board"
        # (the run's routing option: None, the router's default (keeping the board's own routing where the router keeps it), or
        # "afresh" once the person asked for it, in the notice of a board with tracks of its own or on a board with nothing to
        # lay; sent as the start's options.routing)
        self.routing: Optional[str] = None
        # (whether the open board has tracks or vias of its own, read before the notice: the notice asks about them only then)
        self.has_copper = False
        # (the project's files as they were last read, at the press of Route or before it: the ones sent)
        self.rules: list = []
        # (what those files say of the board's rules, for the notice's list: rules.Rules, or None where the project file can't
        # be read as one)
        self.project_rules = None
        # (the open board's stackup and controlled signals, for the notice: stackup.Stackup and controlled.Found, or None; and
        # the impedances the person picked, [(controlled.Group, ohms), …], sent with the board as custom rules)
        self.stack = None
        self.found = None
        self.impedances: list = []
        # (whether KiCad opened its Board Setup from the stackup's card, None where it wasn't asked to: the card says the way there
        # where it didn't, and the rules' card says when they count where it did)
        self.setup_opened: Optional[bool] = None
        # (the open board's drawing, with the tracks and vias it has of its own: preview.Picture, or None where KiCad gave none)
        self.picture = None
        # (the wait's step now, and since when: _wait)
        self._step: Optional[str] = None
        self._step_since = 0.0
        window.on_close = self.close

    # --- the thread, and asking the person -------------------------------------------------------------------------------------

    def ui(self, fn, *args, **kwargs):
        # (decided on the window's thread when it runs: a draw queued before the failure hook held the window is dropped)
        wx.CallAfter(lambda: None if self.holding else fn(*args, **kwargs))

    def choose(self, heading, lines, options, **kw) -> str:
        """Shows a state whose buttons answer (label, value) and waits on this thread for the person's choice: "close" when the
        window was closed or the run cancelled, never an answer given to an earlier question."""
        self.chosen.clear()
        self.choice = None
        self.ui(self.w.show, heading, lines, [(label, lambda v=value: self.answer(v)) for label, value in options], **kw)
        while not self.chosen.wait(0.2):
            if self.cancelled.is_set():
                return "close"
        if self.cancelled.is_set():
            return "close"
        return self.choice or "close"

    def answer(self, value: str):
        """What choose() waits for: called on the window's own thread, by a button or by a link among the lines."""
        if value == "apply":
            # (at the press: from here a close is vetoed until Apply ends)
            self.applying = True
        self.choice = value
        self.chosen.set()

    def close(self):
        """The window was closed or Cancel pressed: a route that runs is stopped, an upload not started is given up."""
        if self.cancelled.is_set():
            return
        self.cancelled.set()
        self.chosen.set()
        client, draft, route_id = self.client, self.draft, self.route_id

        def tidy():
            try:
                if route_id:
                    client.stop(route_id)
                elif draft:
                    client.abandon(draft)
            except RouterError:
                pass

        if client and (draft or route_id):
            # (the process waits for it at its end, up to TIDY_WAIT_S, so the stop reaches the router; a daemon, so never longer)
            t = threading.Thread(target=tidy, name="blackstar-router-tidy", daemon=True)
            t.start()
            self.tidying.append(t)

    def finish(self):
        # (a failure on the window's own thread keeps its message on screen: the run ends, the window stays until Close)
        if self.holding:
            return
        self.ui(self.w.Destroy)

    def start(self):
        threading.Thread(target=self._run, daemon=True, name=RUN_THREAD).start()

    def _run(self):
        """The run's steps, again from the start each time a failure's window sends the board again (failures.AGAIN)."""
        while True:
            try:
                self._steps()
            except Cancelled:
                self.finish()
            except RouterError as e:
                if self.failed(e) == failures.AGAIN:
                    continue
            # (anything else reaches the person through the run thread's exception hook, unexpected(): never a silent window)
            return

    def unexpected(self, e: BaseException):
        """A failure nobody expected on the run's thread, which it ended: shown as every failure is, and the run goes on from the
        start where the person then sends the board again."""
        if (
            self.failed(RouterError(code=PLUGIN, message=f"Something went wrong in the plugin ({type(e).__name__}: {e}). Try again."))
            == failures.AGAIN
        ):
            self._run()

    # --- what a run keeps and reads ------------------------------------------------------------------------------------------

    def _save(self):
        if self.folder:
            stored.save(self.folder, self.settings)

    def _remember_visitor(self, visitor: str):
        self.settings.visitor = visitor
        self.settings.visitor_host = self.host
        self._save()

    def _steps(self):
        self.ui(self.w.show, TITLE, [f"Getting {self.name} from KiCad…"], [("Cancel", self.close)], gauge=-1)
        self._connect()
        self.client = self._client()
        self.terms = self.client.terms()
        # (the project's files read first, on this computer, so the notice names the ones that are sent, and again at the press;
        # the board itself is read at the press, so what is sent is the board as it is then)
        opening.read_project(self)
        self.picture = self._picture()
        self.stack, self.found = self._signals()
        self.has_copper = self._has_copper()
        if not self._send_board():
            return self.finish()
        ended = self._follow()
        if ended is None:
            return
        self._result(ended)

    def _ours(self, url: Optional[str], fallback: str) -> str:
        """An address from the router's answer, opened only when it is on the router's own host: else the router's own page."""
        if isinstance(url, str) and url.startswith(self.host + "/"):
            return url
        return self.host + fallback

    def _client(self) -> RouterClient:
        return RouterClient(self.settings.credentials(self.host), host=self.host, on_visitor=self._remember_visitor)

    # --- the steps, each in its own module ------------------------------------------------------------------------------------

    def _connect(self):
        return opening.connect(self)

    def _has_copper(self) -> bool:
        return opening.has_copper(self)

    def _board_file(self) -> tuple[str, bytes]:
        return opening.board_file(self)

    def _project_files(self) -> list[tuple[str, bytes]]:
        return opening.project_files(self)

    def _signals(self) -> tuple:
        return opening.signals(self)

    def _board_setup(self) -> bool:
        return opening.board_setup(self)

    def _picture(self):
        return opening.picture(self)

    def _project_rules(self, files: list):
        return opening.project_rules(self, files)

    def _send_board(self) -> bool:
        return sending.send_board(self)

    def _read_for_send(self) -> "tuple[list, int]":
        return sending.read_for_send(self)

    def _notice(self, terms: Terms, full: bool) -> bool:
        return sending.notice(self, terms, full)

    def _ask_key(self, terms: Terms):
        return sending.ask_key(self, terms)

    def _send(self, files, size):
        return sending.send(self, files, size)

    def _wait(self, step: str, lines: list, gauge: float, at_once: bool = False):
        return following.wait(self, step, lines, gauge, at_once)

    def _follow(self) -> Optional[dict]:
        return following.follow(self)

    def _result(self, st: dict):
        return result.show(self, st)

    def _routed_board(self) -> bytes:
        return result.routed_board(self)

    def _apply(self, ch):
        return result.apply(self, ch)

    def failed(self, e: RouterError):
        return failures.failed(self, e)


def main():
    app = wx.App(False)
    w = Window()
    run = Run(w)
    previous = threading.excepthook

    def hook(args):
        # (a failure the run didn't expect: shown to the person in the window, as every failure is)
        if args.thread is not None and args.thread.name == RUN_THREAD and args.exc_value is not None:
            run.unexpected(args.exc_value)
        else:
            previous(args)

    threading.excepthook = hook
    previous_ui = sys.excepthook

    def ui_hook(kind, value, tb):
        # (a failure on the window's own thread, in a button's action or a drawing: the run is stopped as by Cancel, and the
        # window says so with Close, never a window that stops answering)
        if threading.current_thread() is not threading.main_thread():
            return previous_ui(kind, value, tb)
        run.holding = True
        run.close()
        w.closable = lambda: True
        # (always built fresh: its Close is the window's own, never a kept button of a state that looked the same)
        w._drawn = None
        w.show(
            FAILED_HEADINGS[PLUGIN],
            [f"Something went wrong in the plugin's window ({kind.__name__}: {value}). Close it and try again."],
            [("Close", w.Destroy)],
        )

    sys.excepthook = ui_hook
    run.start()
    app.MainLoop()
    # (a stop or a give-up sent on Cancel reaches the router before the process ends, or is given up after a few seconds)
    for t in run.tidying:
        t.join(TIDY_WAIT_S)
    # (an Apply under way ends before the process does: the run thread is a daemon, but never across a commit. The lock is kept,
    # so an Apply the thread had not begun never begins)
    run.apply_lock.acquire(timeout=APPLY_WAIT_S)
