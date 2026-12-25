"""The plugin's window drawn in each of its states with its real code (app.Window and words.py), each saved as a picture: what a person
sees on this machine's toolkit, without KiCad or a router. Run on a Windows runner by CI, and by hand anywhere wxPython is installed:

    python tests/window_pictures.py <folder>

Not a test of words: a check that the window lays out and draws every state on this system (Windows' fonts, DPI and controls), and the
pictures for a person to look at.
"""

from __future__ import annotations

import json
import os
import sys
import traceback
from types import SimpleNamespace

sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "plugins"))

import wx
from blackstar_router import app, board, client, controlled, preview, rules, sending, stackup, words

NAME = "praline.kicad_pcb"
ROUTING = {
    "phase": "routing", "note": "Routing: 24 connections still open.", "place_in_line": None, "board": {"copper_layers": 6, "connections": 1677},
    "route": {"open": 24, "laid": 1653, "seconds": 146, "expected_seconds_left": 219, "taking_longer": False},
}
RESULT = {
    "connections": 1677, "made": 1677, "open": 0, "rule_errors": 0, "vias": 1104, "seconds": 297, "stopped": False,
    "made_line": "all 1,677, none left open", "judge_line": "by KiCad 10.0.6's own check", "own_errors_line": "3 errors were already in your board.",
}


def listed(classes: list, minimums: dict, dru: "bytes | None" = None) -> rules.Rules:
    """A made-up project's rules, read as the plugin reads a real one: its classes ((name, track, clearance, via, drill, a pair's
    width and gap or None, its nets), …)."""
    keys = ("name", "track_width", "clearance", "via_diameter", "via_drill", "diff_pair_width", "diff_pair_gap")
    made = [{k: v for k, v in zip(keys, c) if v is not None} for c in classes]
    given = {net: [c[0]] for c in classes[1:] for net in c[7]}
    project = {
        "board": {"design_settings": {"rules": {**rules.DEFAULT_MINIMUMS, **minimums}}},
        "net_settings": {"meta": {"version": 5}, "classes": made, "netclass_assignments": given},
    }
    return rules.read(json.dumps(project).encode(), dru, [net for c in classes for net in c[7]])


def many(name: str, n: int) -> list:
    return [f"/{name}{i}" for i in range(n)]


def pairs(name: str, n: int) -> list:
    return [f"/{name}{i}_{side}" for i in range(n) for side in "PN"]


# (the notice's list of the board's rules, and its controlled signals: a project of a few net classes; one of many, with long
# names, custom rules, more pairs than show at once and a pair KiCad doesn't pair; and a board sent alone, under KiCad's defaults)
FEW = listed([
    ("Default", 0.15, 0.15, 0.45, 0.3, 0.15, 0.2, [*many("IO", 199), "/USB_D+", "/USB_D-", *pairs("LANE", 2)]),
    ("FINE", 0.13, 0.13, 0.45, 0.3, None, None, many("FINE", 7)),
    ("POWER", 0.5, 0.2, 0.45, 0.3, 0.2, 0.25, many("P", 5)),
    ("POWER_LO", 0.25, 0.15, 0.45, 0.3, None, None, many("PL", 12)),
    ("RF50", 0.15, 0.15, 0.45, 0.3, None, None, many("RF_X", 28)),
], {"min_track_width": 0.13, "min_via_diameter": 0.3, "min_through_hole_diameter": 0.15})
MANY = listed([
    ("Default", 0.127, 0.127, 0.6, 0.3, None, None, [*many("IO", 1410), "USB_DP", "USB_DM"]),
    ("DDR4_Address_Command_Control", 0.09, 0.1, 0.45, 0.2, None, None, many("DDR_A", 46)),
    ("DDR4_Data_Byte_Lane_0", 0.09, 0.1, 0.45, 0.2, 0.09, 0.12, [*many("DQA", 9), "/DQS0_P", "/DQS0_N"]),
    ("DDR4_Data_Byte_Lane_1", 0.09, 0.1, 0.45, 0.2, 0.09, 0.12, [*many("DQB", 9), "/DQS1_P", "/DQS1_N"]),
    ("DDR4_Clock", 0.09, 0.1, 0.45, 0.2, 0.09, 0.12, ["/DDR_CK_P", "/DDR_CK_N"]),
    ("USB3_SuperSpeed_90R_Differential_Pairs", 0.11, 0.1, 0.45, 0.2, 0.11, 0.15, pairs("USB3_TX", 4)),
    ("USB2_90R", 0.13, 0.1, 0.45, 0.2, 0.13, 0.18, pairs("USB2_D", 2)),
    ("HDMI_TMDS_100R", 0.1, 0.1, 0.45, 0.2, 0.1, 0.16, pairs("HDMI_D", 4)),
    ("PCIe_Gen3_85R", 0.105, 0.1, 0.45, 0.2, 0.105, 0.14, pairs("PCIE_TX", 8)),
    ("Ethernet_MDI_100R", 0.12, 0.1, 0.45, 0.2, 0.12, 0.2, pairs("MDI", 4)),
    ("Power_12V", 1.2, 0.1, 0.45, 0.2, None, None, many("V12_", 3)),
    ("Power_5V", 0.8, 0.1, 0.45, 0.2, None, None, many("V5_", 6)),
    ("Power_3V3", 0.5, 0.1, 0.45, 0.2, None, None, many("V3_", 14)),
    ("Analog_Guarded", 0.2, 0.1, 0.45, 0.2, None, None, []),
], {"min_clearance": 0.09, "min_track_width": 0.09}, b"(version 1)" + b'\n(rule "a" (constraint diff_pair_gap (opt 0.15mm)))' * 6)
ALONE = rules.read(None, None, [f"N{i}" for i in range(88)])
# (their stackups: four layers as the board's file gives them; eight, and two, that the board doesn't set)
FOUR = stackup.Stackup(
    copper=[stackup.Copper("F.Cu", 0.035), stackup.Copper("In1.Cu", 0.0152, True), stackup.Copper("In2.Cu", 0.0152, True), stackup.Copper("B.Cu", 0.035)],
    between=[(0.2104, 4.4), (1.065, 4.6), (0.2104, 4.4)], detected=True, planes_detected=True,
)
EIGHT = stackup.common(["F.Cu", *(f"In{i}.Cu" for i in range(1, 7)), "B.Cu"], 1.6)
for at in (1, 4, 6):
    EIGHT.copper[at].plane = EIGHT.planes_detected = True
TWO = stackup.common(["F.Cu", "B.Cu"], 1.6)
TWO.copper[0].plane = TWO.copper[1].plane = True
TERMS = client.Terms(
    version="2026-12-12", shown="2026-12-12", terms_url="https://router.blackstar.inc/terms", accept="By sending a board you agree to the Terms.",
    not_trained="We will not use your boards, or the routed boards made from them, to train machine-learning models, and we will not sell them.",
    kept={}, max_upload_mb=None, key_page=None,
)


def sample_board(routed: float, laid: float = 0.0) -> preview.Picture:
    """A made-up board's drawing: parts in rows, and tracks between their pads on three layers, the first `routed` share of
    them the board's own and the next `laid` share the router's. The same board every time."""
    pads, links = [], []
    for row in range(4):
        for col in range(7):
            cx, cy = 12 + col * 13.0, 10 + row * 13.5
            for k in range(6):
                for side in (-1, 1):
                    pads.append((cx + side * 2.2, cy - 3.75 + k * 1.5, 1.4, 0.6, False))
            if col < 6:
                for k in range(6):
                    links.append(((cx + 2.2, cy - 3.75 + k * 1.5), (cx + 13 - 2.2, cy - 3.75 + ((k * 5 + row) % 6) * 1.5), (row + col + k) % 3))
            if row < 3 and col % 2 == 0 and col < 6:
                links.append(((cx - 2.2, cy + 3.75), (cx - 2.2 + 13, cy + 13.5 - 3.75), 3))
    layers = ("F.Cu", "B.Cu", "In2.Cu", "F.Cu")
    tracks, vias = [], []
    for i, ((ax, ay), (bx, by), layer) in enumerate(links):
        bend = ax + 1.6 + (i % 4) * 1.1
        lean = abs(by - ay)
        pts = [(ax, ay), (bend, ay), (bend + lean, by) if bx - bend > lean else (bend, by), (bx, by)]
        tracks.append((layers[layer], 0.5 if layer == 3 else 0.2, pts))
        if layer in (1, 2):
            vias.extend([(bend, ay, 0.7), (pts[2][0], by, 0.7)])
    own, new = int(len(tracks) * routed), int(len(tracks) * (routed + laid))
    return preview.Picture(
        bounds=(0.0, 0.0, 100.0, 62.0), outline=[[(0, 0), (100, 0), (100, 62), (0, 62), (0, 0)]], pads=pads,
        tracks=tracks[:own], vias=vias[: own // 2], laid=tracks[own:new], laid_vias=vias[own // 2: new // 2],
        track_count=(new - own) if laid else own, via_count=(new // 2 - own // 2) if laid else own // 2,
    )


def notice(listed_rules, stack, pic, copper: bool, ohms: dict, setup_opened=None) -> list:
    """The notice's lines as the plugin builds them (sending.notice_lines) for a made-up board, with impedances picked for the
    signals `ohms` names, and after KiCad's Board Setup was opened from it (`setup_opened`)."""
    found = controlled.find(listed_rules)
    files = [("praline.kicad_pro", b"")] if listed_rules.from_project else []
    files += [("praline.kicad_dru", b"")] if listed_rules.custom else []
    run = SimpleNamespace(
        name=NAME, rules=files, sent_suffixes=[n[-10:] for n, _ in files], skipped=[], routing=None, has_copper=copper, picture=pic,
        stack=stack, setup_opened=setup_opened, project_rules=listed_rules, found=found, impedances=[(g, ohms[g.label]) for g in found.groups if g.label in ohms],
    )
    return sending.notice_lines(run, TERMS, True)[0]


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
    for name, listed_rules, stack, copper, ohms in (
        ("01c-notice-rules", FEW, FOUR, True, {}),
        ("01d-notice-rules-many", MANY, EIGHT, True, {"PCI Express": 85}),
        ("01e-notice-rules-alone", ALONE, TWO, False, {}),
        ("01f-notice-impedance-picked", FEW, FOUR, False, {"USB_D": 90, "LANE": 120, "RF50": 50}),
    ):
        lines = notice(listed_rules, stack, sample_board(0.6 if copper else 0.0), copper, ohms)
        yield name, (f"Route {NAME} on router.blackstar.inc?", lines, [("Route this board", nothing), ("Use a key…", nothing), ("Cancel", nothing)], None, ("Read the Terms of 2026-12-12", "https://router.blackstar.inc/terms"))
    # (Board Setup opened from the window, and the rules saved there since: the most the notice ever says)
    lines = [words.CHANGED, *notice(FEW, FOUR, sample_board(0.6), True, {"USB_D": 90}, setup_opened=True)]
    yield "01g-notice-changed", (f"Route {NAME} on router.blackstar.inc?", lines, [("Route this board", nothing), ("Use a key…", nothing), ("Cancel", nothing)], None, ("Read the Terms of 2026-12-12", "https://router.blackstar.inc/terms"))
    # (a result where the router kept the board's own copper: Apply adds, and says so)
    heading, lines = words.result({**RESULT, "made_by_router": 212})
    yield "06f-result-kept", (heading, [*lines, words.applies(REFILL, kept=True)], [("Apply to board", nothing), ("Open the result page", nothing), ("Don't apply", nothing)], None, None)
    yield "02-sending", (f"Sending {NAME}", ["4.1 of 8.0 MB"], [("Cancel", nothing)], 0.51, None)
    heading, lines = words.progress({"phase": "queued", "note": "3rd in line: 2 boards ahead of this one.", "place_in_line": 3}, NAME)
    yield "03-in-line", (heading, lines, [("Cancel", nothing)], -1, None)
    heading, lines = words.progress(ROUTING, NAME)
    yield "04-routing", (heading, lines, [("Cancel", nothing), (words.WATCH, nothing)], words.gauge(ROUTING), None)
    # (the next poll: the same shape with new counts and a fuller bar, set in place, not rebuilt)
    later = {**ROUTING, "route": {**ROUTING["route"], "open": 6, "laid": 1671, "seconds": 171, "expected_seconds_left": 120}}
    heading, lines = words.progress(later, NAME)
    yield "04b-routing-next-poll", (heading, lines, [("Cancel", nothing), (words.WATCH, nothing)], words.gauge(later), None)
    yield "05-not-answering", (f"Routing {NAME}", words.not_answering("edge", 90), [("Cancel", nothing)], -1, None)
    yield "05b-not-answering-next-poll", (f"Routing {NAME}", words.not_answering("edge", 93), [("Cancel", nothing)], -1, None)
    heading, lines = words.result(RESULT)
    yield "06-result", (heading, [*lines, words.applies(REFILL)], [("Apply to board", nothing), ("Open the result page", nothing), ("Don't apply", nothing)], None, None)
    # (on a KiCad before 10.0.7: the old fill's Undo too, the longest that line gets)
    yield "06i-result-three-undos", (heading, [*lines, words.applies(REFILL, undo_steps=3)], [("Apply to board", nothing), ("Open the result page", nothing), ("Don't apply", nothing)], None, None)
    # (the result with the routed board drawn over its words: afresh, every track the router's; and kept, the board's own in grey)
    for name, own in (("06g-result-drawn", 0.0), ("06h-result-drawn-kept", 0.6)):
        routed = sample_board(own, 1.0 - own)
        said = words.laid_line(routed.track_count, routed.via_count, own > 0)
        drawing = ("board", routed, lambda: "result", lambda _mode, said=said: said)
        yield name, (heading, [drawing, *words.figures(lines), words.applies(REFILL, kept=own > 0)], [("Apply to board", nothing), ("Open the result page", nothing), ("Don't apply", nothing)], None, None)
    open_result = {**RESULT, "made": 1674, "open": 3, "rule_errors": 2, "made_line": "1,674 of 1,677, 3 left open"}
    heading, lines = words.result(open_result)
    yield "06b-result-open", (heading, [*words.figures(lines), words.applies(REFILL)], [("Apply to board", nothing), ("Open the result page", nothing), ("Don't apply", nothing)], None, None)
    for name, extra in (("06d-result-errors", {"rule_errors": 2}), ("06e-result-open-only", {"made": 1674, "open": 3, "made_line": "1,674 of 1,677, 3 left open"})):
        heading, lines = words.result({**RESULT, **extra})
        yield name, (heading, [*words.figures(lines), words.applies(REFILL)], [("Apply to board", nothing), ("Open the result page", nothing), ("Don't apply", nothing)], None, None)
    yield "06c-ampersand", (f"Route R&D-{NAME}?", [f"R&D-{NAME} and its project file go to the router."], [("Route this board", nothing), ("Cancel", nothing)], None, None)
    yield "07-applied", ("Applied", [words.applied(5885, 1143, 5643, 0, 2)], [("Close", nothing)], None, None)
    # (a visitor's day used up: the router's own sentence, and under it the link to signing up, which gives more)
    yield "08-failed", ("Today's boards are used up", ["You have used today's free board. Sign in with Google to route up to 50 a day, or come back at 09:00."], [("Use a key…", nothing), ("Close", nothing)], None, (words.SIGN_UP, "https://router.blackstar.inc/key"))


def asks():
    """The window's one dialog, the key step: as it opens, and after a paste that was no key."""
    link = words.key_link("https://router.blackstar.inc/key")
    yield "09-key", (words.KEY_ASK, "Your key", link, words.KEY_KEPT)
    yield "09b-key-not-a-key", (f"That is not a router key: a key starts with brk_. {words.KEY_ASK}", "Your key", link, words.KEY_KEPT)


def main(out: str) -> None:
    """Each state shown, then pictured from the screen after the event loop has drawn it (a timer in the running loop, never a picture
    taken before the window repainted)."""
    os.makedirs(out, exist_ok=True)
    a = wx.App(False)
    w = app.Window()
    todo = [*states(), *asks()]
    asked: list = []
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
        name, state = todo[0]
        if len(state) == 4:
            # (the dialog, shown beside the window as ask() builds it, without waiting for an answer)
            asked.append(w.asking(*state))
            asked[-1].Show()
        else:
            heading, lines, buttons, gauge, link = state
            w.show(heading, lines, buttons, gauge=gauge, link=link)
            w.Refresh()
        wx.CallLater(700, picture, name)

    def picture(name):
        todo.pop(0)
        rect = (asked[-1] if asked else w).GetScreenRect()
        # (the screen's own pixels, as the system drew them: Pillow's grab, which wx's ScreenDC is not on every system)
        from PIL import ImageGrab

        ImageGrab.grab(bbox=(rect.x, rect.y, rect.x + rect.width, rect.y + rect.height), all_screens=True).save(os.path.join(out, f"{name}.png"))
        print(f"{name}: {rect.width}x{rect.height}")
        if asked:
            asked.pop().Destroy()
        wx.CallLater(100, show_next)

    wx.CallLater(300, show_next)
    a.MainLoop()
    if failed:
        sys.exit(1)


if __name__ == "__main__":
    main(sys.argv[1] if len(sys.argv) > 1 else "window-pictures")
