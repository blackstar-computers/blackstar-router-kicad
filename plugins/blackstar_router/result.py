"""A finished route in the window: its result in the router's words, the routed board fetched and compared with the board that
was sent (show), and Apply, with what KiCad holds afterwards read back and compared with the routed board (apply).
"""

from __future__ import annotations

import threading
import webbrowser

from . import apply as applying
from . import board as boards
from . import client as router
from . import preview, words
from .client import Cancelled, RouterError
from .failures import APPLY_REFUSED, APPLY_UNKNOWN, BOARD_CHANGED, FAILED_HEADINGS, UNCHANGED
from .following import STEP_SHOWN_AFTER_S
from .words import applies


def show(run, st: dict):
    # (a board whose every connection was already made, the router keeping its routing: nothing laid, nothing to apply; the one
    # way on is routing it afresh, the board sent again with options.routing "afresh", which the router counts as a board)
    if (st.get("result") or {}).get("nothing_to_lay") is True:
        said = (st.get("result") or {}).get("made_line") or "Every connection on this board is already made, so there was nothing to lay."
        lines = [said, ("small", "Route everything afresh: the router removes your tracks and vias and routes every connection again.")]
        if run.choose("Nothing to lay", lines, [("Route everything afresh", "afresh"), ("Close", "close")]) != "afresh":
            return run.finish()
        run.routing = "afresh"
        # (a send as any other: its notice first, a Terms change handled: _send_board)
        if not run._send_board():
            return run.finish()
        again = run._follow()
        return None if again is None else run._result(again)
    heading, lines = words.result(st["result"])
    # (the routed board first, so the line beside Apply says what this Apply does: one Undo, or more where KiCad must refill)
    # (the last state stays while the routed board comes; a state of its own only when that takes a while, never one that appears
    # and goes within a blink: it showed for 0.2 s in a recording. Decided on the window's thread, so it never covers the result)
    fetched = threading.Event()

    def slow():
        if not fetched.is_set() and not run.cancelled.is_set():
            run.w.show(heading, ["Getting the routed board…"], [("Cancel", run.close)], gauge=-1)

    later = threading.Timer(STEP_SHOWN_AFTER_S, lambda: run.ui(slow))
    later.daemon = True
    later.start()
    try:
        data = run._routed_board()
    finally:
        fetched.set()
        later.cancel()
    routed = boards.read(data.decode("utf-8"))
    run.routed = routed
    sent = boards.read(run.sent_text)
    ch = boards.change(sent, routed)
    if ch.refusals:
        # (a result this plugin can't lay, known before Apply is offered: said in Apply's place with the way to the routed
        # board first, never an Apply button that can only refuse)
        while True:
            if run.choose(heading, [*lines, ch.refusals[0]], [("Open the result page", "page"), ("Close", "close")]) != "page":
                return run.finish()
            webbrowser.open(run.link)
    # (a board whose own tracks and vias the router kept, every one: Apply adds to them, and its line says so, never "replaces")
    kept = bool(sent.tracks or sent.vias) and not (ch.remove_tracks or ch.remove_vias)
    # (a third Undo only where there are fills to take off first: apply._clear)
    unfills = ch.refill and unfills_first(run) and any(z.filled for z in sent.zones.values())
    lines = [*words.figures(lines), applies(ch, kept, ch.undo_steps + unfills)]
    # (the routed board drawn over the result's words: what the router laid in colour, the board's own that stay in grey)
    drawing = preview.routed(run.picture, sent, ch)
    if drawing is not None:
        stays = bool(drawing.tracks or drawing.vias)
        said = words.laid_line(drawing.track_count, drawing.via_count, stays)
        lines = [("board", drawing, lambda: "result", lambda _mode: said), *lines]
    shown_heading, shown = heading, lines
    while True:
        pick = run.choose(shown_heading, shown, [("Apply to board", "apply"), ("Open the result page", "page"), ("Don't apply", "close")])
        if pick == "page":
            webbrowser.open(run.link)
            continue
        if pick != "apply":
            return run.finish()
        try:
            return run._apply(ch)
        except RouterError as e:
            if e.code not in UNCHANGED:
                raise
            # (the board as it was: the result again, with what stopped Apply above its buttons, so Apply can be pressed again)
            shown_heading, shown = FAILED_HEADINGS[e.code], [e.message, *lines]


def routed_board(run) -> bytes:
    """The routed board, asked again a few times when the failure is one that passes."""
    for attempt in range(4):
        try:
            return run.client.routed_board(run.route_id, cancelled=run.cancelled.is_set)
        except RouterError as e:
            if not router.passing(e) or attempt == 3:
                raise
            run.cancelled.wait(e.retry_after_seconds or 5 * (attempt + 1))
            if run.cancelled.is_set():
                raise Cancelled() from None
    raise AssertionError("unreachable")


def unfills_first(run) -> bool:
    """Whether the zones' old fills go before the copper is laid: a KiCad that gives a via the net of a fill it is laid into, or
    one whose version isn't known."""
    return run.kicad_version is None or run.kicad_version < applying.KEEPS_VIA_NETS_SINCE


def apply(run, ch):
    from kipy.errors import ApiError
    from kipy.errors import ConnectionError as KiCadGone

    run.applying = True
    # (from here the board may change: a failure after this point never says it didn't, nor offers to route again)
    run.apply_began = True
    # (main takes this lock at the process's end and keeps it: an Apply not begun by then never begins. It is held until
    # KiCad confirms the commit: the copper is KiCad's then, so the window may close and the process needn't wait out the refill)
    run.apply_lock.acquire()
    held = [True]

    def committed():
        run.applying = False
        if held[0]:
            held[0] = False
            run.apply_lock.release()

    sent = None

    def unchanged() -> list:
        # (the board read again right before the commit begins: an edit made while the result was on screen stops Apply)
        try:
            now = boards.read(run.board.get_as_string())
        except (ApiError, KiCadGone, OSError) as e:
            raise applying.ApplyRefused(f"KiCad didn't answer ({str(e) or type(e).__name__}), so nothing was changed.") from None
        return boards.changed_since(sent, now)

    try:
        if run.cancelled.is_set():
            raise Cancelled()
        run.ui(run.w.show, f"Applying to {run.name}", ["Reading the board as it is now…"], [], gauge=-1)
        sent = boards.read(run.sent_text)
        since = unchanged()
        if since:
            raise RouterError(
                code=BOARD_CHANGED,
                message=(
                    f"{run.name} changed in KiCad since it was sent ({'; '.join(since)}), so the routed copper isn't laid over it. "
                    "Send it again, or open the result page."
                ),
            )
        done = applying.apply(
            run.board,
            ch,
            progress=lambda s: run.ui(run.w.show, f"Applying to {run.name}", [s], [], gauge=-1),
            ping=run.kicad.ping,
            check=unchanged,
            committed=committed,
            act=run.kicad.run_action if unfills_first(run) else None,
            untunes=run.kicad_version is not None and run.kicad_version >= applying.UNTUNES_SINCE,
        )
    except applying.BoardChanged as e:
        raise RouterError(code=BOARD_CHANGED, message=str(e)) from None
    except applying.ApplyRefused as e:
        raise RouterError(code=APPLY_REFUSED, message=str(e)) from None
    except applying.NotTaken as e:
        raise RouterError(
            code=APPLY_UNKNOWN,
            message=(
                f"KiCad didn't confirm the change ({e}). If KiCad is open, look at the board: if its copper changed, Undo takes it "
                "back, and if its zones are unfilled, press B to fill them. "
                "If KiCad closed, the file on disk is as it was last saved."
            ),
        ) from None
    finally:
        committed()
    # (what KiCad's refill was for on this board, its zones, its teardrops or both: said as Apply's own line said it)
    refill = words.after(ch)
    lines = [words.applied(done.tracks, done.vias, done.removed, done.zones, done.undo_steps, refill)]
    if done.refill_failed:
        empty = bool(done.unfilled)
        lines = [words.applied_unfilled(done.tracks, done.vias, done.removed, done.refill_failed, refill, done.fills_cleared, empty)]
    elif done.refill_pending:
        lines = [words.applied_filling(done.tracks, done.vias, done.removed, refill, done.undo_steps)]
    else:
        # (what KiCad holds now, read back and compared with the routed board: never only the numbers asked for. Where KiCad
        # doesn't answer, the copper is still laid, and the line says it wasn't checked)
        differs, renetted, rezoned = None, [], []
        try:
            now = boards.read(run.board.get_as_string())
            differs = applying.same_copper(now, run.routed)
            renetted = applying.other_nets(now, run.routed)
            rezoned = applying.other_zones(now, sent)
        except (ApiError, KiCadGone, OSError, ValueError) as e:
            lines.append(("small", f"The board couldn't be read back to check the copper ({str(e) or type(e).__name__})."))
        if differs and applying.differences(now, run.routed) == (0, 0, len(renetted), len(renetted)):
            # (all that differs is vias on another net: which, where and why, never "vias missing, others on the board")
            old = run.kicad_version is not None and run.kicad_version < applying.KEEPS_VIA_NETS_SINCE
            lines.append(
                words.other_nets(
                    renetted,
                    ".".join(map(str, run.kicad_version)) if old else None,
                    ".".join(map(str, applying.KEEPS_VIA_NETS_SINCE)),
                )
            )
        elif differs:
            lines.append(
                f"The board's copper isn't the routed board's ({differs}). "
                "Undo takes the change back; open the result page to download the routed board."
            )
        if done.unfilled:
            lines.append(words.unfilled(done.unfilled))
        if rezoned:
            lines.append(words.other_zones(rezoned))
    if ch.tuning_patterns_added:
        lines.append(
            (
                "small",
                f"The router tuned {words.counted(ch.tuning_patterns_added, 'length', 'lengths')}: "
                "the tuned tracks are laid, but KiCad's API can't make the tuning pattern that groups them.",
            )
        )
    run.choose("Applied", lines, [("Close", "close")])
    run.finish()
