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
    ("Keep the board's routes", "keep"),
    ("Route everything afresh", "afresh"),
]

# What Apply does, said with every result beside the Apply button (applies). REPLACES opens the line; where the router kept the board's own
# routes and Apply removes none, KEEPS does.
REPLACES = "Apply replaces every track, arc and via on this board, locked ones too"
KEEPS = "Apply adds the router's tracks and vias to this board and leaves its own as they are"

# What KiCad's refill after the copper is for, by what the board has (after()): Apply's line and every line after Apply say the
# same thing of it. Each: (what it does, what the first Undo takes back, what KiCad is still doing, what it didn't do, what is then stale,
# the way out, and what is left instead where the old fills went first). A board's teardrops are redrawn, all of them, whenever it refills.
_AFTER = {
    "zones": (
        "refills its zones",
        "the zones' fill",
        "refilling the zones",
        "refill the zones",
        "their fills are the old ones",
        "Press B in KiCad to refill them",
        "they are left unfilled",
    ),
    "teardrops": (
        "redraws its teardrops",
        "the teardrops",
        "redrawing the teardrops",
        "redraw the teardrops",
        "the old ones are still on the board, some at tracks that are gone",
        "Press B in KiCad to redraw them",
        "the board is left without them",
    ),
    "both": (
        "refills its zones and redraws its teardrops",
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
# start and its end, so it never makes the window wider.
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
        # (KiCad writes the project file when the board is saved: one KiCad 5 saved, opened and not saved since, has its rules
        # in KiCad alone)
        what = ("Sends the board alone: it has no project file, so it gets KiCad's default rules. "
                "If you set its rules, save it in KiCad first.")
    lines = [f"{what} Nothing changes in KiCad until you press Apply."]
    for file, why in skipped:
        fix = SKIPPED_FIX.get(why, "")
        lines.append(f"{file} isn't sent: it is {why}, so the board is routed and checked without its rules.{fix}")
    return lines


# A refusal that signing in lifts carries this link, to the person's key page: they sign in there and copy a key. (No count
# of boards here: how many an account routes a day is the service's to say, and its own sentence over the link says it.)
SIGN_UP = "Sign up for more free routes a day"
# The wait's second button once the board has its page on the router, where the route is drawn as it is laid.
WATCH = "Watch it live"
# The key step: the link to the person's key page (its address shown, as they will see it in their browser), what to do
# there, and, quieter, where the key is kept.
KEY_ASK = "Sign in with Google there, copy your key, and paste it here:"
KEY_KEPT = (
    "It is kept in KiCad's settings for this plugin, readable by you only, and sent only to the router. "
    "Leave it empty to route as a visitor."
)


def key_link(page: str) -> "tuple[str, str]":
    """The key step's link: (its words, with the page's address as a person reads one, and the address)."""
    shown = page.split("://", 1)[-1].rstrip("/")
    return (f"Get your key at {shown}", page)


def figures(lines: list) -> list:
    """A result's lines (result) with its two counts, the connections made and the rule errors added, as two cards side by side:
    each count drawn large over what it counts, its quieter lines under it. The lines that follow stay as they are; lines
    that don't open with two such counts are given back unchanged."""
    groups: list = []
    for line in lines:
        if isinstance(line, tuple) and groups:
            groups[-1].append(line)
        else:
            groups.append([line])
    if len(groups) < 2 or any(not isinstance(g[0], str) or not g[0][:1].isdigit() for g in groups[:2]):
        return lines
    cards = []
    for i, group in enumerate(groups[:2]):
        count, what = group[0].split(" ", 1)
        cards.append([("card", [("figure", count, bool(i) and count != "0"), what, *(("quiet", line[1]) for line in group[1:])])])
    return [("columns", cards, "even"), *(line for group in groups[2:] for line in group)]


def routes_line(tracks: int, vias: int, mode: str, locked: int = 0) -> str:
    """The line under the board's drawing in the notice: what becomes of the board's own tracks and vias for the pick as it
    stands ("keep" or "afresh"), in as many words either way so the window keeps its size at a pick; or that it has none."""
    if not tracks and not vias:
        return "No tracks or vias yet: the router lays every connection."
    own = f"{counted(tracks, 'track', 'tracks')} and {counted(vias, 'via', 'vias')}"
    if mode == "afresh":
        # (KiCad's lock keeps nothing here: a person who locked tracks to protect them is told before they are gone)
        too = f", {num(locked)} locked {'one' if locked == 1 else 'ones'} too," if locked else ""
        return f"Greyed: its {own}{too} are removed, and the router lays every connection again."
    return f"In colour: its {own} stay as they are, and the router lays only what is still open."


def laid_line(tracks: int, vias: int, kept: bool) -> str:
    """The line under a result's drawing: what is in colour, and what the grey under it is where the board kept routes."""
    laid = f"In colour: the {counted(tracks, 'track', 'tracks')} and {counted(vias, 'via', 'vias')} the router laid."
    return f"{laid} In grey: the board's own, kept." if kept else laid


def mm(v: float) -> str:
    """A size in millimetres as a person writes one: 0.15, 0.5, 0."""
    return f"{v:.4f}".rstrip("0").rstrip(".")


# The longest net class name a row of the rules' list keeps whole (characters): a longer one keeps its start and its end.
CLASS_NAME = 20


def ohms_text(v: float) -> str:
    return f"{v:.0f} Ω"


# What a row of the impedances picks where the person leaves it: its tracks are laid by the rules, as every other.
BY_RULES = "by the rules"
BY_RULES_TIP = "By the board's rules; the impedance is the top layer's."
OUT_OF_REACH = "Out of reach"


def signals_label(g) -> str:
    """A group of controlled signals by its name and how many: "USB · 2 pairs", "RF50 · 26 nets", "Lane0"."""
    name = g.label if len(g.label) <= CLASS_NAME else f"{g.label[:CLASS_NAME - 10]}…{g.label[-9:]}"
    return name if len(g.nets) == 1 else f"{name} · {num(len(g.nets))} {'pairs' if g.pair else 'nets'}"


def ohms_options(g, now: Optional[float], offered: tuple) -> list:
    """The impedances a group's row offers, (words, ohms): first what it comes to by the rules (`now`, None where that can't be
    told), which leaves it to them; then the others, the one its class names and the one its interface usually has said so."""
    known = {g.usual: "usual", g.declared: "its class"}
    values = sorted({*offered, *(v for v in known if v)})
    kept = f"{ohms_text(now)} ({BY_RULES})" if now else BY_RULES.capitalize()
    return [(kept, None), *((f"{ohms_text(v)} ({known[v]})" if v in known else ohms_text(v), v) for v in values)]


def laid_text(sizes: dict) -> str:
    """The track and gap a picked impedance is laid at, on the first layer that reaches it."""
    if not sizes:
        return OUT_OF_REACH
    width, gap = next(iter(sizes.values()))
    return mm(width) if gap is None else f"{mm(width)} / {mm(gap)}"


def laid_tip(sizes: dict, layers: list, least: float) -> str:
    """The same for every layer, on hovering it, and the layers its tracks are kept off; or why no layer reaches it."""
    if not sizes:
        return f"No layer gives this with a track between the board's {mm(least)} mm minimum and the widest worth routing."
    said = [f"{layer}: {mm(w)} mm" + (f", {mm(gap)} mm apart" if gap is not None else "") for layer, (w, gap) in sizes.items()]
    others = [layer for layer in layers if layer not in sizes]
    return "\n".join([*said, *([f"No tracks on {', '.join(others)}"] if others else [])])


def controlled_list(found, picks: tuple, copper: bool = False, custom_sizes: bool = False) -> list:
    """The card of the board's controlled signals: its rows (`picks`: the window's line for them, or () where there are none),
    what becomes of a pick, and the nets that look like a pair and are none to KiCad. `copper`: the board has tracks of its own;
    `custom_sizes`: its custom rules set widths or gaps, which the figures don't know."""
    lines: list = [("title", "Differential pairs and impedance")]
    if picks:
        lines += [picks, ("quiet", " ".join([
            "A pick sets these signals' track, gap and layers for this route, not in your project.",
            *(["Signals with tracks or vias you keep stay at the board's rules."] if copper else []),
            "Figures are estimates from the stackup" + (", without your custom rules." if custom_sizes else "."),
        ]))]
    elif not found.not_paired:
        lines.append(("quiet", "None found. KiCad pairs two nets whose names end in P and N, or in + and −."))
    if found.not_paired:
        p, n = (x.rsplit("/", 1)[-1] for x in found.not_paired[0])
        more = len(found.not_paired) - 1
        others = f" (and {num(more)} more pair{'s' if more > 1 else ''} named like them)" if more else ""
        lines.append(("small", (
            f"{p} and {n}{others} are not a pair to KiCad, so they are routed as separate tracks. "
            "Name them with P and N, or + and −, to have them routed together."
        )))
    return lines


CHANGED = "The board's rules or stackup changed while this window was open, so nothing is sent yet. This is how they are now."
# (KiCad writes the project file at the board's save, not at Board Setup's OK; the stackup is in the board as it is open)
RULES_SAVED = "Rules changed in Board Setup are sent once you save the board in KiCad. A new stackup counts at once."


def stackup_list(stack, change=None, unopened: bool = False) -> list:
    """The stackup's card: whose it is, its drawing, what is assumed of it, and where it is changed, a link that calls `change`;
    `unopened`: KiCad didn't open its Board Setup from here, so the way there is said."""
    planes = [c.name for c in stack.copper if c.plane]
    named = planes[0] if len(planes) == 1 else f"{', '.join(planes[:-1])} and {planes[-1]}"
    lines: list = [("title", f"Stackup, {mm(round(stack.thickness, 2))} mm" + ("" if stack.detected else ", assumed")), ("stack", stack)]
    if not stack.detected:
        lines.append(("small", "The board sets no stackup, so a common one is assumed."))
    if not stack.planes_detected:
        taken = "is taken as a plane" if len(planes) == 1 else "are taken as planes"
        lines.append(("small", f"Nothing is poured over most of a layer yet: {named} {taken}."))
    if unopened:
        lines.append(("small", (
            "KiCad didn't open Board Setup from here. Change the stackup in the PCB editor: File, Board Setup, Physical Stackup."
        )))
    elif change is not None:
        lines.append(("link", f"{'Change it' if stack.detected else 'Set yours'} in Board Setup, Physical Stackup…", change))
    return lines


def rules_list(r, pro: Optional[str], dru: Optional[str], most: Optional[int] = None) -> list:
    """The notice's list of the board's rules, before the board is sent (`r`: rules.Rules, read from the files that are sent;
    `pro` and `dru`: their names, None for one not sent), as a card's lines: a title that says whose rules they are, a table
    of the net classes (each with how many of the board's nets are in it, where KiCad could list them, and its sizes), and under
    it, quieter, the board's minimums, its custom rules where it has any, and the nets in more than one class where there are
    any. `most`: how many classes show at once, fewer than usual where another card stands under this one."""
    counted_nets = all(c.nets is not None for c in r.classes)
    paired = any(c.pair_width is not None or c.pair_gap is not None for c in r.classes)
    header = ["Net class", *(["Nets"] if counted_nets else []), "Track", "Clearance", "Via / drill", *(["Pair / gap"] if paired else [])]
    rows = []
    for c in r.classes:
        name = c.name if len(c.name) <= CLASS_NAME else f"{c.name[:CLASS_NAME - 10]}…{c.name[-9:]}"
        width, gap = ("–" if v is None else mm(v) for v in (c.pair_width, c.pair_gap))
        pair = "" if c.pair_width is None and c.pair_gap is None else f"{width} / {gap}"
        sizes = (mm(c.track), mm(c.clearance), f"{mm(c.via)} / {mm(c.drill)}")
        rows.append((name, *([num(c.nets)] if counted_nets else []), *sizes, *([pair] if paired else [])))
    m = r.minimums
    least = [
        *([f"clearance {mm(m['min_clearance'])}"] if m["min_clearance"] > 0 else []),
        f"track {mm(m['min_track_width'])}",
        f"via {mm(m['min_via_diameter'])} / {mm(m['min_through_hole_diameter'])}",
        f"hole to copper {mm(m['min_hole_clearance'])}",
        f"hole to hole {mm(m['min_hole_to_hole'])}",
        f"copper to edge {mm(m['min_copper_edge_clearance'])}",
    ]
    lines: list = [
        ("title", f"Rules in {pro} (mm)" if r.from_project and pro else "KiCad's default rules (mm)"),
        ("table", tuple(header), tuple(rows), *([most] if most else [])),
        ("quiet", f"Board minimums: {', '.join(least)}."),
    ]
    if r.custom and dru:
        lines.append(("quiet", f"{counted(r.custom, 'custom rule', 'custom rules')} in {dru}."))
    if r.shared:
        takes, whose = ("takes", "its") if r.shared == 1 else ("take", "their")
        lines.append(("quiet", (
            f"{counted(r.shared, 'net is', 'nets are')} in more than one class, and "
            f"{takes} each size from the first of {whose} classes, by priority, that sets it."
        )))
    return lines


def undos(steps: int, refill: str = "zones", what: str = "it") -> str:
    """How many Undos take Apply back, and what each takes: the copper is one step, KiCad's refill after it another (`refill`:
    after()), and the zones' old fills a third where they went first (apply.KEEPS_VIA_NETS_SINCE)."""
    if steps == 1:
        return f"One Undo takes {what} back."
    each = (f"once for {_AFTER[refill][1]}", "once for the copper", "once for the old fill")[:steps]
    return f"Undo {'twice' if steps == 2 else 'three times'} takes {what} back: {', '.join(each)}."


def applies(ch, kept: bool = False, undo_steps: Optional[int] = None) -> str:
    """Apply's line for this result: what it replaces, the zones it removes and adds where it does, and how many Undos (the
    change's own, where not given). `kept`: the board sent had tracks or vias of its own and this change removes none of them, so
    Apply is said to add, not to replace."""
    does = [KEEPS if kept else REPLACES]
    if ch.refill:
        does.append(_AFTER[after(ch)][0])
    zones = []
    if ch.zones_removed:
        theirs = "of the board's zones"
        zones.append(f"removes {counted(ch.zones_removed, theirs, theirs)}")
    if ch.add_zones:
        zones.append(f"adds {counted(len(ch.add_zones), 'zone', 'zones')} the router laid")
    if zones:
        does.append(" and ".join(zones))
    return f"{', and '.join(does)}. {undos(undo_steps or ch.undo_steps, after(ch))}"


def terms_link(terms) -> str:
    """The notice's link to the Terms, by the day the router says to print (terms_shown), never the version it is sent back as."""
    return f"Read the Terms of {terms.shown}"


def applied(tracks: int, vias: int, removed: int, zones: int, undo_steps: int, refill: str = "zones") -> str:
    """The Applied state's line: what was laid and removed, and how many Undos take it back (`refill`: after(), what KiCad's
    refill was for)."""
    added = f", {counted(zones, 'zone', 'zones')} added" if zones else ""
    return (
        f"{counted(tracks, 'track', 'tracks')} and {counted(vias, 'via', 'vias')} laid, "
        f"{counted(removed, 'old item', 'old items')} removed{added}. {undos(undo_steps, refill, 'it all')}"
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


def _zones_named(zones: list) -> str:
    """The first five of these zones, each (name, net, layers), and how many more there are."""
    named = "; ".join(f"{name or net or 'a zone on no net'} on {', '.join(layers)}" for name, net, layers in zones[:5])
    return named + (f"; and {num(len(zones) - 5)} more" if len(zones) > 5 else "")


def other_zones(zones: list) -> str:
    """The Applied state's line where KiCad holds a zone with other settings than it had (apply.other_zones): which, and what to do."""
    n = len(zones)
    return (
        f"KiCad changed the settings of {counted(n, 'zone', 'zones')} here: {_zones_named(zones)}. "
        f"Set {'it' if n == 1 else 'them'} back in KiCad, or Undo to take the change back."
    )


def applied_filling(tracks: int, vias: int, removed: int, refill: str = "zones", undo_steps: int = 2) -> str:
    """The Applied state's line when KiCad was still at its refill as the plugin stopped waiting."""
    return (
        f"{counted(tracks, 'track', 'tracks')} and {counted(vias, 'via', 'vias')} laid, "
        f"{counted(removed, 'old item', 'old items')} removed. "
        f"KiCad is still {_AFTER[refill][2]}: once it finishes, {'two' if undo_steps == 2 else 'three'} Undos take the change back."
    )


def applied_unfilled(
    tracks: int, vias: int, removed: int, why: str, refill: str = "zones", cleared: bool = False, empty: bool = False
) -> str:
    """The Applied state's line when KiCad's refill failed after the copper was laid: the true state, and what to do.
    `cleared`: the zones' old fills went first (Applied.fills_cleared), so they are unfilled, not old, until a second Undo; `empty`:
    they are unfilled and had no fill before either."""
    _, _, _, did_not, stale, press, left = _AFTER[refill]
    undo = "Undo once to take the copper back"
    if cleared:
        undo = "Undo twice to take the copper back and have the old fill again"
    return (
        f"{counted(tracks, 'track', 'tracks')} and {counted(vias, 'via', 'vias')} laid, "
        f"{counted(removed, 'old item', 'old items')} removed, "
        f"but KiCad didn't {did_not} ({why}): {left if cleared or empty else stale}. {press}, or {undo}."
    )


def unfilled(zones: list) -> str:
    """The Applied state's line where KiCad filled the zones and left some with no fill (apply.Applied.unfilled): which, and what to do."""
    n, them = len(zones), "it" if len(zones) == 1 else "them"
    return f"KiCad left {counted(n, 'zone', 'zones')} unfilled: {_zones_named(zones)}. Press B in KiCad to fill {them}."
