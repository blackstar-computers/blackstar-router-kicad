"""What the window says for a route's status and result, from the router's v1 answers as they are: every key present in every phase,
null where it doesn't apply (place_in_line before the board is in line, route before routing, result before the end). No window
toolkit here, so every phase's words are tested (tests/test_words.py) without KiCad or wx.
"""

from __future__ import annotations

from typing import Any, Optional, Union

from .client import RouterError

Line = Union[str, "tuple[str, str]"]


def _int(d: Any, key: str) -> Optional[int]:
    v = d.get(key) if isinstance(d, dict) else None
    return v if isinstance(v, int) and not isinstance(v, bool) else None


def _text(d: Any, key: str) -> Optional[str]:
    v = d.get(key) if isinstance(d, dict) else None
    return v if isinstance(v, str) and v else None


def not_answering(code: str, seconds: int = 0) -> "list[Line]":
    """While the router can't be asked where a board is: that it isn't answering and the plugin keeps asking, and what the person
    can do, by the failure's code: a connection that didn't reach it (the network, a cut or too-slow answer) points to this
    computer's connection; the router busy, failing or restarting behind its edge asks nothing of the person. The error's own words
    stay out of this passing state, and nothing is said of the board, whose state isn't known while the router doesn't answer."""
    # (how long, so waiting can be told from stuck)
    first = (
        f"The router has not answered for {seconds_text(seconds)}. The plugin keeps asking."
        if seconds >= 5
        else "The router is not answering. The plugin keeps asking."
    )
    if code in ("network", "too-slow", "cut-off"):
        return [first, "Check this computer's internet connection."]
    return [first, "It may be busy or restarting; nothing is needed from you."]


def num(n: int) -> str:
    """Every count the window prints, grouped as the router's own sentences group them: 1,677."""
    return f"{n:,}"


def counted(n: int, one: str, many: str) -> str:
    """A count and its noun: "1 connection", "1,677 connections"."""
    return f"{num(n)} {one if n == 1 else many}"


def ordinal(n: int) -> str:
    tens, ones = n % 100, n % 10
    suffix = "th" if 11 <= tens <= 13 else {1: "st", 2: "nd", 3: "rd"}.get(ones, "th")
    return f"{num(n)}{suffix}"


def seconds_text(s: Optional[int]) -> str:
    if s is None:
        return ""
    if s < 60:
        return f"{s} s"
    m, s = divmod(s, 60)
    return f"{m} min {s} s" if s else f"{m} min"


def progress(st: dict, name: str) -> "tuple[str, list[Line]]":
    """The heading and lines for a board that hasn't finished."""
    phase = _text(st, "phase") or "queued"
    note = _text(st, "note") or ""
    place = _int(st, "place_in_line")
    if phase == "queued" and place is not None:
        # (one line, one fact: the place, and how many boards start before this one, from the service's own count)
        where = f"{'Next' if place == 1 else ordinal(place)} in line"
        ahead = _int(st, "boards_ahead")
        if ahead is None:
            ahead = place - 1
        return (
            f"Routing {name}",
            [f"{where}: {counted(ahead, 'board starts', 'boards start')} before this one." if ahead else f"{where}."],
        )
    if phase in ("queued", "reading", "estimating"):
        return (f"Routing {name}", [note or "Reading the board."])
    route = st.get("route") if isinstance(st.get("route"), dict) else None
    lines: "list[Line]" = []
    open_, laid = _int(route, "open"), _int(route, "laid")
    if open_ is not None and laid is not None:
        total = _int(st.get("board"), "connections") or open_ + laid
        # ("made", not "laid": a kept board's own connections count from the start, and "laid" is the router's alone, as on the page)
        lines.append(f"{counted(open_, 'connection', 'connections')} still open · {num(laid)} of {num(total)} made")
        seconds = _int(route, "seconds")
        if seconds is not None:
            when = f"{seconds_text(seconds)} so far"
            left = _int(route, "expected_seconds_left")
            if route.get("taking_longer") is True:
                when += " · taking longer than expected"
            elif left is not None:
                # (the route's time bound less its time so far: an upper bound, never an estimate)
                when += f" · at most {seconds_text(left)} left"
            lines.append(when)
    if phase == "checking":
        # (second, where the window's two lines keep it: words.waiting)
        lines[1:] = ["Checking the result against the board's rules…"]
    return (f"Routing {name}", lines or [note])


def gauge(st: dict) -> float:
    """How far the route is through the time it was given, 0..1: its time so far over its time bound. -1 when that can't be told
    (no bound, a route past its bound, the check after the route), and the window then shows a bar that only says it is working.
    Never the share of connections made: a route makes most of them in its first seconds and spends the rest of its time on the
    last few, so that bar stood full for minutes on a board that was still routing."""
    if _text(st, "phase") == "checking":
        return -1
    route = st.get("route") if isinstance(st.get("route"), dict) else None
    seconds, left = _int(route, "seconds"), _int(route, "expected_seconds_left")
    if seconds is None or left is None or seconds < 0 or left < 0 or seconds + left == 0:
        return -1
    return seconds / (seconds + left)


def counts_known(st: dict) -> bool:
    """Whether the route's counts are known yet (connections open and made): the window shows them as soon as they are."""
    route = st.get("route") if isinstance(st.get("route"), dict) else None
    return _int(route, "open") is not None and _int(route, "laid") is not None


def ended(st: dict) -> dict:
    """A finished board's result, or the RouterError that says why it has none (its refusal's code and sentence, or its failure's)."""
    phase = _text(st, "phase")
    result = st.get("result")
    if phase in ("done", "stopped") and isinstance(result, dict):
        return result
    refusal = st.get("refusal")
    if isinstance(refusal, dict):
        raise RouterError(code=_text(refusal, "code") or "refused", message=_text(refusal, "message") or "The router refused the board.")
    raise RouterError(code="failed", message=_text(st.get("failure"), "message") or _text(st, "note") or "The route did not finish.")


def result(r: dict) -> "tuple[str, list[Line]]":
    """The heading and lines for a finished board's result, in the router's own sentences."""
    made, open_, errors = _int(r, "made") or 0, _int(r, "open") or 0, _int(r, "rule_errors") or 0
    # (a board whose own routing the router kept: its first line the router's work alone, as the result page's, never the board's own
    # connections counted as laid; the made line under it says what the board had made itself)
    laid = _int(r, "made_by_router")
    lines: "list[Line]" = [
        f"{counted(laid, 'connection', 'connections')} laid by the router"
        if laid is not None
        else f"{counted(made, 'connection', 'connections')} made"
    ]
    if _text(r, "made_line"):
        lines.append(("small", r["made_line"]))
    lines.append(f"{counted(errors, 'rule error', 'rule errors')} added")
    if _text(r, "judge_line"):
        lines.append(("small", r["judge_line"]))
    # (the kinds of rule errors the router added, as the result page names them)
    if _text(r, "added_kinds_line"):
        lines.append(("small", r["added_kinds_line"]))
    if _text(r, "added_next"):
        lines.append(("small", r["added_next"]))
    if _text(r, "own_errors_line"):
        lines.append(("small", r["own_errors_line"]))
    if open_:
        lines.append(
            f"{num(open_)} connection{' is' if open_ == 1 else 's are'} still open: "
            f"route {'it' if open_ == 1 else 'them'} by hand after applying, or open the result page to see where."
        )
        # (why, where the route stopped at its time limit; and which, the first few as the result page lists them)
        if _text(r, "time_limit_line"):
            lines.append(("small", r["time_limit_line"]))
        shown = [x for x in (r.get("open_lines") or []) if isinstance(x, str) and x][:5]
        if shown:
            lines.append(
                (
                    "small",
                    "Still open: "
                    + "; ".join(shown)
                    + (f"; and {num(r['open_more'])} more" if isinstance(r.get("open_more"), int) and r["open_more"] > 0 else ""),
                )
            )
    # (what the result is, in its heading: a result with connections open or rule errors added never reads as a clean one)
    heading = "Stopped" if r.get("stopped") is True else "Routed"
    if open_ and errors:
        heading += f", {counted(open_, 'connection', 'connections')} still open, {counted(errors, 'rule error', 'rule errors')}"
    elif open_:
        heading += f", {counted(open_, 'connection', 'connections')} still open"
    elif errors:
        heading += f" with {counted(errors, 'rule error', 'rule errors')}"
    return (heading, lines)


# The notice's choice on a board that has tracks or vias of its own, (words, the router's name for it as a start's
# options.routing), the router's default first: what it keeps, and what it lays.
ROUTING_CHOICES = [
    ("Keep the board's routes, and lay only what is still open", "keep"),
    ("Route everything afresh, removing its tracks and vias", "afresh"),
]

# What Apply does, said with every result beside the Apply button, as the routed board makes it (Change.undo_steps): the copper in one
# commit, then KiCad's refill of the zones, an Undo step of its own (measured); no zones, no refill, one Undo.
# (REPLACES opens each of the four lines below; where the router kept the board's own routes and Apply removes none, KEEPS is said
# in its place: applies)
REPLACES = "Apply replaces every track, arc and via on this board, locked ones too"
KEEPS = "Apply adds the router's tracks and vias to this board and leaves its own as they are"
APPLIES_PLAIN = f"{REPLACES}. One Undo takes it back."
APPLIES_REFILL = (
    f"{REPLACES}, and refills its zones. "
    "Undo twice takes it back: once for the zones' fill, once for the copper."
)
# (a board with teardrops: KiCad redraws them all when it refills, from each pad's and via's own teardrop setting)
APPLIES_TEARDROPS = (
    f"{REPLACES}, and redraws its teardrops. "
    "Undo twice takes it back: once for the teardrops, once for the copper."
)
APPLIES_REFILL_TEARDROPS = (
    f"{REPLACES}, and refills its zones and redraws its teardrops. "
    "Undo twice takes it back: once for the zones and teardrops, once for the copper."
)

# What KiCad's refill after the copper is for, by what the board has (after()): Apply's line and every line after Apply say the
# same thing of it. Each: (what the second Undo takes back, what KiCad is still doing, what it didn't do, what is then stale, the way
# out, and what is left instead where Apply cleared the old fills inside its commit).
_AFTER = {
    "zones": (
        "the zones' fill",
        "refilling the zones",
        "refill the zones",
        "their fills are the old ones",
        "Press B in KiCad to refill them",
        "they are left unfilled",
    ),
    "teardrops": (
        "the teardrops",
        "redrawing the teardrops",
        "redraw the teardrops",
        "the old ones are still on the board, some at tracks that are gone",
        "Press B in KiCad to redraw them",
        "the board is left without them",
    ),
    "both": (
        "the zones and teardrops",
        "refilling the zones and redrawing the teardrops",
        "refill the zones or redraw the teardrops",
        "the fills and the teardrops are the old ones",
        "Press B in KiCad to redo both",
        "the zones are left unfilled and the teardrops undrawn",
    ),
}


def after(ch) -> str:
    """What KiCad's refill after the copper is for on this board: "zones", "teardrops" or "both" (board.Change)."""
    if not ch.teardrops:
        return "zones"
    return "both" if ch.zones_after else "teardrops"


# What to do about a rules file that isn't sent, by why (project.look's reasons).
SKIPPED_FIX = {
    "a link to another file": " Put the file itself beside the board to send it.",
    "not a plain file": " Put the file itself beside the board to send it.",
    "not readable": " Check that you can open it, then press the button again.",
}


# The longest word a heading, or a line of the window's body, keeps whole (characters): a longer one, a long file name, keeps its
# start and its end (wx's wrap loses whatever follows a word longer than its line).
HEADING_WORD = 40
LINE_WORD = 72


def _cut_words(text: str, most: int) -> str:
    def cut(w: str) -> str:
        if len(w) <= most:
            return w
        if "/" in w or "\\" in w:
            # (a path the person must act on stays whole: broken onto lines at its separators, never cut)
            sep = "/" if "/" in w else "\\"
            parts = w.split(sep)
            out, line = [], parts[0]
            for part in parts[1:]:
                if len(line) + 1 + len(part) > most and line:
                    out.append(line)
                    line = sep + part
                else:
                    line += sep + part
            return "\n".join([*out, line])
        return f"{w[:most - 18]}…{w[-17:]}"

    return " ".join(cut(w) for w in text.split(" "))


def heading(text: str) -> str:
    """A window's heading with each word longer than HEADING_WORD cut in its middle, its start and its end (the extension) kept."""
    return _cut_words(text, HEADING_WORD)


def body(text: str) -> str:
    """A line of the window's body with each word longer than LINE_WORD cut the same way."""
    return _cut_words(text, LINE_WORD)


def waiting(lines: list) -> list:
    """A waiting state's lines, always two (the second blank until there is something to say), so the window keeps one size and
    its Cancel button one place while the board is sent, started and routed."""
    lines = [x for x in lines if x][:2]
    return lines + [" "] * (2 - len(lines))


def sends(name: str, sent: list, skipped: list) -> list:
    """The notice's first lines: what leaves the computer, by the files actually read (`sent`: the project files' suffixes;
    `skipped`: (file name, why) for a rules file that is there and isn't sent). Short: the heading over it names the board and
    where it goes, and a person reads this at every press."""
    if sent:
        what = f"Sends the board with its {' and '.join(sent)}."
    else:
        what = "Sends the board alone: it has no project file, so it is routed under KiCad's default rules."
    lines = [f"{what} Nothing changes in KiCad until you press Apply."]
    for file, why in skipped:
        fix = SKIPPED_FIX.get(why, "")
        lines.append(f"{file} isn't sent: it is {why}, so the board is routed and checked without its rules.{fix}")
    return lines


def applies(ch, kept: bool = False) -> str:
    """Apply's line for this result: what it replaces, the zones it removes and adds where it does, and how many Undos. `kept`:
    the board sent had tracks or vias of its own and this change removes none of them, so Apply is said to add, not to replace."""
    zones = []
    if ch.zones_removed:
        theirs = "of the board's zones"
        zones.append(f"removes {counted(ch.zones_removed, theirs, theirs)}")
    if ch.add_zones:
        zones.append(f"adds {counted(len(ch.add_zones), 'zone', 'zones')} the router laid")
    if not ch.refill:
        line = APPLIES_PLAIN
    else:
        line = {"zones": APPLIES_REFILL, "teardrops": APPLIES_TEARDROPS, "both": APPLIES_REFILL_TEARDROPS}[after(ch)]
    if kept:
        line = KEEPS + line[len(REPLACES):]
    if not zones:
        return line
    first, rest = line.split(". ", 1)
    return f"{first}, and {' and '.join(zones)}. {rest}"


def terms_link(terms) -> str:
    """The notice's link to the Terms, by the day the router says to print (terms_shown), never the version it is sent back as."""
    return f"Read the Terms of {terms.shown}"


def applied(tracks: int, vias: int, removed: int, zones: int, undo_steps: int, refill: str = "zones") -> str:
    """The Applied state's line: what was laid and removed, and how many Undos take it back (`refill`: after(), what KiCad's
    refill was for)."""
    added = f", {counted(zones, 'zone', 'zones')} added" if zones else ""
    undo = (
        " One Undo takes it all back."
        if undo_steps == 1
        else f" Undo twice takes it all back: once for {_AFTER[refill][0]}, once for the copper."
    )
    return (
        f"{counted(tracks, 'track', 'tracks')} and {counted(vias, 'via', 'vias')} laid, "
        f"{counted(removed, 'old item', 'old items')} removed{added}.{undo}"
    )


def other_nets(vias: list, old_kicad: Optional[str], keeps_from: str) -> str:
    """The Applied state's line where the board holds routed vias on another net (apply.other_nets: place in nm, the routed net,
    the board's): which and where, why where KiCad is one that gives a via the net of a fill it is laid into (`old_kicad`, its
    version; `keeps_from`, the first that doesn't), and what to do."""
    n = len(vias)

    def net(name: str) -> str:
        return name or "no net"

    where = "; ".join(f"{net(was)}, now {net(became)}, at {x / 1e6:.3f}, {y / 1e6:.3f} mm" for (x, y), was, became in vias[:5])
    more = f"; and {num(n - 5)} more" if n > 5 else ""
    why = (
        f" KiCad {old_kicad} gives a via laid into another net's zone fill that net; KiCad {keeps_from} and later keep its own."
        if old_kicad
        else ""
    )
    return (
        f"{counted(n, 'routed via is', 'routed vias are')} on another net here: {where}{more}.{why} "
        f"Set {'it' if n == 1 else 'them'} back in KiCad, or Undo to take the change back."
    )


def applied_filling(tracks: int, vias: int, removed: int, refill: str = "zones") -> str:
    """The Applied state's line when KiCad was still at its refill as the plugin stopped waiting."""
    return (
        f"{counted(tracks, 'track', 'tracks')} and {counted(vias, 'via', 'vias')} laid, "
        f"{counted(removed, 'old item', 'old items')} removed. "
        f"KiCad is still {_AFTER[refill][1]}: once it finishes, two Undos take the change back."
    )


def applied_unfilled(tracks: int, vias: int, removed: int, why: str, refill: str = "zones", cleared: bool = False) -> str:
    """The Applied state's line when KiCad's refill failed after the copper was laid: the true state, and what to do.
    `cleared`: Apply took the zones' old fills off inside its commit (apply's clear_fills), so they are unfilled, not old."""
    _, _, did_not, stale, press, left = _AFTER[refill]
    if cleared:
        stale = left
    return (
        f"{counted(tracks, 'track', 'tracks')} and {counted(vias, 'via', 'vias')} laid, "
        f"{counted(removed, 'old item', 'old items')} removed, "
        f"but KiCad didn't {did_not} ({why}): {stale}. {press}, or Undo once to take the copper back."
    )
