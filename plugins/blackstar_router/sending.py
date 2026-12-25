"""Sending a board: the notice before anything leaves the computer, shown at every send; a key pasted from the person's key
page; the board read at the press; and its files uploaded and started on the router.
"""

from __future__ import annotations

import os

from . import client as router
from . import controlled, opening, words
from .client import KEY_SHAPE, Cancelled, RouterError, Terms
from .failures import TOO_LARGE

# How many net classes show at once with the pairs' card under them.
RULE_ROWS = 5


def send_board(run) -> bool:
    """One send of the board as it is now, after its notice (before every send, never only the first: the full notice the first
    time and when the Terms change, else its one line). False where the person closed the notice: nothing is sent."""
    if not run._notice(run.terms, full=run.settings.accepted_terms != run.terms.version):
        return False
    files, size = run._read_for_send()
    try:
        run._send(files, size)
    except RouterError as e:
        if e.code != router.TERMS_CHANGED:
            raise
        # (the Terms changed between the notice and the send: shown again, and sent only on the person's yes)
        run.draft = None
        run.terms = run.client.terms()
        if not run._notice(run.terms, full=True):
            return False
        files, size = run._read_for_send()
        run._send(files, size)
    return True


def read_for_send(run) -> "tuple[list, int]":
    """At each press of Route this board: the board read from KiCad as it is then, its size checked, and the window turned to
    "Starting…". Drawn after the read, never during: the window resized while KiCad answered that read was painted before it took
    its new size, one frame of the new state over the notice's lower half, in both themes under GTK 3; drawn after, one clean
    frame. And after the size check, so a board too large goes from the notice straight to the refusal."""
    files = [run._board_file(), *with_impedances(run)]
    size = sum(len(b) for _, b in files)
    if run.terms.max_upload_mb is not None and size > run.terms.max_upload_mb * 1024 * 1024:
        raise RouterError(
            code=TOO_LARGE,
            message=(
                f"This board's files are {size / 1024 / 1024:.0f} MB together, "
                f"more than the router takes ({run.terms.max_upload_mb:g} MB)."
            ),
        )
    run._step = None
    run._wait("starting", ["Starting…"], -1, at_once=True)
    return files, size


def with_impedances(run) -> list:
    """The project's files (run.rules) as they are sent: with the impedances the person picked as custom rules after the board's own, in the
    copy the router gets. The project's files on this computer are only ever read."""
    if not run.impedances or run.found is None:
        return run.rules
    own = next((data for name, data in run.rules if name.endswith(".kicad_dru")), None)
    laid = run.picture.nets if run.picture is not None and run.routing != "afresh" else frozenset()
    dru = controlled.custom_rules(run.impedances, run.stack, run.project_rules.minimums, own, laid)
    if dru is None:
        return run.rules
    return [*(f for f in run.rules if not f[0].endswith(".kicad_dru")), (os.path.splitext(run.name)[0] + ".kicad_dru", dru)]


def impedance_rows(run, picked: dict) -> tuple:
    """The window's line for the board's controlled signals: a row a group, the impedance it has by the rules and the ones to pick,
    and the track and gap for the pick as it stands. `picked` keeps the picks, by row."""
    groups, minimums = run.found.groups, run.project_rules.minimums
    # (a second press reads the board again: a pick is found again by its group's nets)
    before = {tuple(g.names): ohms for g, ohms in run.impedances}
    layers = [c.name for c in run.stack.copper]
    rows = []
    for i, g in enumerate(groups):
        def said(ohms, g=g) -> tuple:
            if ohms is None:
                return words.laid_text({"": controlled.own_sizes(g)}), words.BY_RULES_TIP, False
            sizes = controlled.sizes_for(g, ohms, run.stack, minimums)
            return words.laid_text(sizes), words.laid_tip(sizes, layers, minimums["min_track_width"]), not sizes

        offered = controlled.PAIR_OHMS if g.pair else controlled.SINGLE_OHMS
        options = words.ohms_options(g, controlled.now(g, run.stack), offered)
        if before.get(tuple(g.names)) in [ohms for _, ohms in options[1:]]:
            picked[i] = before[tuple(g.names)]
        rows.append((words.signals_label(g), "\n".join(g.names[:24]), options, picked.get(i), said))
    return ("picks", ("Signals", "Impedance", "Track / gap"), rows, picked.__setitem__)


def notice_lines(run, terms: Terms, full: bool) -> "tuple[list, dict, dict]":
    """The notice's lines (notice), and the picks as they stand while it is up, set by the window at each press: {"routing":
    "keep" or "afresh"}, and the impedances picked, ohms by the row of run.found's group."""
    lines: list = words.sends(run.name, run.sent_suffixes, run.skipped)
    picked = {"routing": "afresh" if run.routing == "afresh" else "keep"}
    choice: list = []
    if run.has_copper:
        choice = [("choice", words.ROUTING_CHOICES, picked["routing"], lambda value: picked.__setitem__("routing", value))]
    ohms: dict = {}
    # (two columns of cards: the board, then its stackup under it; the rules, then its pairs and impedances under them)
    left: list = []
    right: list = []
    # (the board, drawn with the tracks and vias it has of its own: in colour while they are kept, greyed once the pick is to
    # route everything afresh; and the pick under the drawing it changes. None where KiCad gave no drawing: the pick alone)
    pic = run.picture
    if pic is not None:

        def said(mode: str) -> str:
            return words.routes_line(pic.track_count, pic.via_count, mode, pic.locked)

        drawing = ("board", pic, lambda: picked["routing"], said)
        left.append(("card", [("title", "The board's own routes" if run.has_copper else "The board"), drawing, *choice]))
    if run.stack is not None:
        left.append(("card", words.stackup_list(run.stack, lambda: run.answer("stackup"), run.setup_opened is False)))
    # (the rules the board is sent with, by its project's files as read for this send: what a person checks before routing.
    # None where the project file can't be read as one: nothing is listed then)
    if run.project_rules is not None:
        named = {os.path.splitext(n)[1]: n for n, _ in run.rules}
        most = RULE_ROWS if run.found is not None else None
        said_rules = words.rules_list(run.project_rules, named.get(".kicad_pro"), named.get(".kicad_dru"), most)
        right.append(("card", [*said_rules, ("small", words.RULES_SAVED)] if run.setup_opened else said_rules))
    if run.found is not None:
        right.append(("card", words.controlled_list(
            run.found, impedance_rows(run, ohms) if run.found.groups else (), run.has_copper, run.project_rules.custom_sizes)))
    # (the two columns stand side by side; one alone fills the window's width)
    lines.extend([("columns", [left, right])] if left and right else [*left, *right])
    if pic is None:
        lines.extend(choice)
    if full:
        lines.append(terms.not_trained)
    lines.append(("small", terms.accept))
    return lines, picked, ohms


def notice(run, terms: Terms, full: bool) -> bool:
    """The step before a board leaves the computer, on every press: what is sent, where, under which Terms, beside the button
    that sends it. `full` adds the Terms' training promise: the first time, and whenever the Terms change. Few words: what
    Apply does is said beside Apply with every result, and how long boards are kept is in the Terms the link opens.

    A board with tracks or vias of its own is asked one thing more: keep them and lay only what is open (the router's default,
    and what a start without the option gets), or route everything afresh. A board with none is not asked: both are the same."""
    lines, picked, ohms = notice_lines(run, terms, full)
    changed = False
    while True:
        pick = run.choose(
            f"Route {run.name} on router.blackstar.inc?",
            [words.CHANGED, *lines] if changed else lines,
            [("Route this board", "go"), ("Use a key…", "key"), ("Cancel", "close")],
            link=(words.terms_link(terms), run._ours(terms.terms_url, "/terms")),
        )
        if pick == "key":
            run._ask_key(terms)
            continue
        if pick not in ("go", "stackup"):
            return False
        if run.has_copper:
            run.routing = "afresh" if picked["routing"] == "afresh" else None
        if run.found is not None:
            # (kept where the signals couldn't be read this time, for when they are: none is sent till then)
            run.impedances = [(run.found.groups[i], v) for i, v in sorted(ohms.items()) if v is not None]
        if pick == "stackup":
            run.setup_opened = run._board_setup()
        # (the project's rules and the board's stackup read again, after Board Setup and at the press of Route: the person or an
        # agent may have changed them since they were shown, and what is sent is only ever what the window says. The stackup only
        # where a pick's track and gap come from it: the router reads the board's own)
        shown, other_rules = (run.stack, run.found), opening.read_project(run)
        if pick == "stackup" or other_rules or run.impedances:
            stack, found = run._signals()
            if stack is not None or run.project_rules is None:
                run.stack, run.found = stack, found
        changed = pick == "go" and (other_rules or (run.stack, run.found) != shown)
        if pick == "stackup" or changed:
            lines, picked, ohms = notice_lines(run, terms, full)
            continue
        run.settings.accepted_terms = terms.version
        run._save()
        return True


def ask_key(run, terms: Terms):
    """A key from the person's key page, pasted: checked for a key's shape, kept in the plugin's settings with the router it
    was pasted for, and sent only to that router."""
    page = run._ours(terms.key_page, "/key")
    note = ""
    while True:
        box: dict = {}

        def ask(note=note, box=box):
            # (the page the key is copied from is the first thing in the dialog, and one click: nobody looks for it)
            box["key"] = run.w.ask(f"{note}{words.KEY_ASK}", "Your key", link=words.key_link(page), small=words.KEY_KEPT)
            run.chosen.set()

        run.chosen.clear()
        run.ui(ask)
        run.chosen.wait()
        key = box.get("key")
        if key is None:
            return
        if key and not KEY_SHAPE.match(key):
            note = "That is not a router key: a key starts with brk_. "
            continue
        break
    run.settings.key = key or None
    run.settings.key_host = run.host if key else None
    run._save()
    run.client = run._client()


def send(run, files, size):
    sent = [0]

    def shown(n):
        run._wait(
            "sending",
            ["Sending the board…", f"{(sent[0] + n) / 1024 / 1024:.1f} of {size / 1024 / 1024:.1f} MB"],
            (sent[0] + n) / max(1, size),
        )

    run.draft = run.client.new_draft(run.terms, cancelled=run.cancelled.is_set)
    # (the sending step's clock starts with the send, not at its first chunk)
    shown(0)
    for name, data in files:
        run.client.upload(run.draft, name, data, cancelled=run.cancelled.is_set, on_sent=shown)
        sent[0] += len(data)
    if run.cancelled.is_set():
        raise Cancelled()
    started = run.client.start(run.draft, run.terms, {"routing": run.routing} if run.routing else None)
    run.draft = None
    run.route_id, run.link = started.id, run._ours(started.link, "/")
