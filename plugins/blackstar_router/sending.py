"""Sending a board: the notice before anything leaves the computer, shown at every send; a key pasted from the person's key
page; the board read at the press; and its files uploaded and started on the router.
"""

from __future__ import annotations

from . import client as router
from . import words
from .client import KEY_SHAPE, Cancelled, RouterError, Terms
from .failures import TOO_LARGE


def send_board(run, rules: list) -> bool:
    """One send of the board as it is now, after its notice (before every send, never only the first: the full notice the first
    time and when the Terms change, else its one line). False where the person closed the notice: nothing is sent."""
    if not run._notice(run.terms, full=run.settings.accepted_terms != run.terms.version):
        return False
    files, size = run._read_for_send(rules)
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
        files, size = run._read_for_send(rules)
        run._send(files, size)
    return True


def read_for_send(run, rules: list) -> "tuple[list, int]":
    """At each press of Route this board: the board read from KiCad as it is then, its size checked, and the window turned to
    "Starting…". Drawn after the read, never during: the window resized while KiCad answered that read was painted before it took
    its new size, one frame of the new state over the notice's lower half, in both themes under GTK 3; drawn after, one clean
    frame. And after the size check, so a board too large goes from the notice straight to the refusal."""
    files = [run._board_file(), *rules]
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


def notice(run, terms: Terms, full: bool) -> bool:
    """The step before a board leaves the computer, on every press: what is sent, where, under which Terms, beside the button
    that sends it. `full` adds the Terms' training promise: the first time, and whenever the Terms change. Few words: what
    Apply does is said beside Apply with every result, and how long boards are kept is in the Terms the link opens.

    A board with tracks or vias of its own is asked one thing more: keep them and lay only what is open (the router's default,
    and what a start without the option gets), or route everything afresh. A board with none is not asked: both are the same."""
    lines: list = words.sends(run.name, run.sent_suffixes, run.skipped)
    # (the pick as it stands while the notice is up: set by the window at each press of a choice, read at Route this board)
    picked = {"routing": "afresh" if run.routing == "afresh" else "keep"}
    if run.has_copper:
        lines.append(("choice", words.ROUTING_CHOICES, picked["routing"], lambda value: picked.__setitem__("routing", value)))
    if full:
        lines.append(terms.not_trained)
    lines.append(("small", terms.accept))
    while True:
        pick = run.choose(
            f"Route {run.name} on router.blackstar.inc?",
            lines,
            [("Route this board", "go"), ("Use a key…", "key"), ("Cancel", "close")],
            link=(words.terms_link(terms), run._ours(terms.terms_url, "/terms")),
        )
        if pick == "key":
            run._ask_key(terms)
            continue
        if pick != "go":
            return False
        if run.has_copper:
            run.routing = "afresh" if picked["routing"] == "afresh" else None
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
            box["key"] = run.w.ask(
                f"{note}Paste the key from {page} (sign in with Google there). It is kept in KiCad's settings for this plugin, "
                "readable by you only, and sent only to the router. Leave it empty to route as a visitor.",
                "Your key",
            )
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

    run.draft = run.client.new_draft(run.terms)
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
