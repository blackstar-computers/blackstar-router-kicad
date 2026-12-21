"""The plugin's window drawn in each of its states with its real code (app.Window and words.py), each saved as a picture: what a person
sees on this machine's toolkit, without KiCad or a router. Run on a Windows runner by CI, and by hand anywhere wxPython is installed:

    python tests/window_pictures.py <folder>

Not a test of words: a check that the window lays out and draws every state on this system (Windows' fonts, DPI and controls), and the
pictures for a person to look at.
"""

from __future__ import annotations

import os
import sys
import traceback

sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "plugins"))

import wx
from blackstar_router import app, board, words

NAME = "praline.kicad_pcb"
ROUTING = {
    "phase": "routing", "note": "Routing: 24 connections still open.", "place_in_line": None, "board": {"copper_layers": 6, "connections": 1677},
    "route": {"open": 24, "laid": 1653, "seconds": 146, "expected_seconds_left": 219, "taking_longer": False},
}
RESULT = {
    "connections": 1677, "made": 1677, "open": 0, "rule_errors": 0, "vias": 1104, "seconds": 297, "stopped": False,
    "made_line": "all 1,677, none left open", "judge_line": "by KiCad 10.0.6's own check", "own_errors_line": "3 errors were already in your board.",
}


# (the result's Apply line for a board with zones that stay: the change Apply would make, as board.change builds it)
REFILL = board.Change(refill=True, zones_after=25)


def nothing():
    pass


def states():
    yield "01-notice", (f"Route {NAME} on router.blackstar.inc?", [
        *words.sends(NAME, [".kicad_pro", ".kicad_dru"], []),
        "We will not use your boards, or the routed boards made from them, to train machine-learning models, and we will not sell them.",
        ("small", "By sending a board you agree to the Terms."),
    ], [("Route this board", nothing), ("Use a key…", nothing), ("Cancel", nothing)], None, ("Read the Terms of 2026-12-12", "https://router.blackstar.inc/terms"))
    # (a board with tracks of its own, on a later press: the choice between keeping them and routing afresh, among the lines)
    yield "01b-notice-keep-or-afresh", (f"Route {NAME} on router.blackstar.inc?", [
        *words.sends(NAME, [".kicad_pro", ".kicad_dru"], []),
        ("choice", words.ROUTING_CHOICES, "keep", lambda value: None),
        ("small", "By sending a board you agree to the Terms."),
    ], [("Route this board", nothing), ("Use a key…", nothing), ("Cancel", nothing)], None, ("Read the Terms of 2026-12-12", "https://router.blackstar.inc/terms"))
    # (a result where the router kept the board's own copper: Apply adds, and says so)
    heading, lines = words.result({**RESULT, "made_by_router": 212})
    yield "06f-result-kept", (heading, [*lines, words.applies(REFILL, kept=True)], [("Apply to board", nothing), ("Open the result page", nothing), ("Don't apply", nothing)], None, None)
    yield "02-sending", (f"Sending {NAME}", ["4.1 of 8.0 MB"], [("Cancel", nothing)], 0.51, None)
    heading, lines = words.progress({"phase": "queued", "note": "3rd in line: 2 boards ahead of this one.", "place_in_line": 3}, NAME)
    yield "03-in-line", (heading, lines, [("Cancel", nothing)], -1, None)
    heading, lines = words.progress(ROUTING, NAME)
    yield "04-routing", (heading, lines, [("Cancel", nothing)], words.gauge(ROUTING), None)
    # (the next poll: the same shape with new counts and a fuller bar, set in place, not rebuilt)
    later = {**ROUTING, "route": {**ROUTING["route"], "open": 6, "laid": 1671, "seconds": 171, "expected_seconds_left": 120}}
    heading, lines = words.progress(later, NAME)
    yield "04b-routing-next-poll", (heading, lines, [("Cancel", nothing)], words.gauge(later), None)
    yield "05-not-answering", (f"Routing {NAME}", words.not_answering("edge", 90), [("Cancel", nothing)], -1, None)
    yield "05b-not-answering-next-poll", (f"Routing {NAME}", words.not_answering("edge", 93), [("Cancel", nothing)], -1, None)
    heading, lines = words.result(RESULT)
    yield "06-result", (heading, [*lines, words.applies(REFILL)], [("Apply to board", nothing), ("Open the result page", nothing), ("Don't apply", nothing)], None, None)
    open_result = {**RESULT, "made": 1674, "open": 3, "rule_errors": 2, "made_line": "1,674 of 1,677, 3 left open"}
    heading, lines = words.result(open_result)
    yield "06b-result-open", (heading, [*lines, words.applies(REFILL)], [("Apply to board", nothing), ("Open the result page", nothing), ("Don't apply", nothing)], None, None)
    for name, extra in (("06d-result-errors", {"rule_errors": 2}), ("06e-result-open-only", {"made": 1674, "open": 3, "made_line": "1,674 of 1,677, 3 left open"})):
        heading, lines = words.result({**RESULT, **extra})
        yield name, (heading, [*lines, words.applies(REFILL)], [("Apply to board", nothing), ("Open the result page", nothing), ("Don't apply", nothing)], None, None)
    yield "06c-ampersand", (f"Route R&D-{NAME}?", [f"R&D-{NAME} and its project file go to the router."], [("Route this board", nothing), ("Cancel", nothing)], None, None)
    yield "07-applied", ("Applied", [words.applied(5885, 1143, 5643, 0, 2)], [("Close", nothing)], None, None)
    yield "08-failed", ("Today's boards are used up", ["This network has used today's free boards. Try again after 09:00, or use a key."], [("Use a key…", nothing), ("Close", nothing)], None, None)


def main(out: str) -> None:
    """Each state shown, then pictured from the screen after the event loop has drawn it (a timer in the running loop, never a picture
    taken before the window repainted)."""
    os.makedirs(out, exist_ok=True)
    a = wx.App(False)
    w = app.Window()
    todo = list(states())
    failed: list = []

    def raised(kind, value, tb):
        # (a draw that raises in the running loop, which wx would only print: the job fails at once, keeping the pictures taken,
        # never waiting out its time limit)
        traceback.print_exception(kind, value, tb)
        failed.append(todo[0][0] if todo else "?")
        print(f"{failed[-1]}: the window raised while drawing this state")
        a.ExitMainLoop()

    sys.excepthook = raised

    def show_next():
        if not todo:
            w.Destroy()
            a.ExitMainLoop()
            return
        name, (heading, lines, buttons, gauge, link) = todo[0]
        w.show(heading, lines, buttons, gauge=gauge, link=link)
        w.Refresh()
        wx.CallLater(700, picture, name)

    def picture(name):
        todo.pop(0)
        rect = w.GetScreenRect()
        # (the screen's own pixels, as the system drew them: Pillow's grab, which wx's ScreenDC is not on every system)
        from PIL import ImageGrab

        ImageGrab.grab(bbox=(rect.x, rect.y, rect.x + rect.width, rect.y + rect.height), all_screens=True).save(os.path.join(out, f"{name}.png"))
        print(f"{name}: {rect.width}x{rect.height}")
        wx.CallLater(100, show_next)

    wx.CallLater(300, show_next)
    a.MainLoop()
    if failed:
        sys.exit(1)


if __name__ == "__main__":
    main(sys.argv[1] if len(sys.argv) > 1 else "window-pictures")
