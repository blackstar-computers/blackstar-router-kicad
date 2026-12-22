"""A run that failed, in the window: what happened as a sentence, the act that can change the outcome as the first button, and
what is true of the board.
"""

from __future__ import annotations

import webbrowser

from . import client as router
from . import words
from .client import RouterError

# The window's own codes for what failed on this computer (the router's, and the client's for what never reached it, are in
# client.py). TOO_LARGE is also what the client reads a 413 as, and ROUTE_FAILED what a route that ended without a result is.
KICAD_API = "kicad-api"
NO_BOARD = "no-board"
SETTINGS = "settings"
HOST = "host"
PLUGIN = "plugin"
TOO_LARGE = "too-large"
TOO_LONG = "too-long"
BOARD_CHANGED = "board-changed"
APPLY_REFUSED = "apply-refused"
APPLY_UNKNOWN = "apply-unknown"
ROUTE_FAILED = "failed"

# Apply's failures that left the board as it was: the result is shown again with them, and Apply can be pressed again.
UNCHANGED = (APPLY_REFUSED, BOARD_CHANGED)
FAILED_HEADINGS = {
    router.NETWORK: "The router can't be reached",
    router.TLS: "The router's certificate couldn't be checked",
    router.EDGE: "The router can't be reached",
    KICAD_API: "The plugin can't reach KiCad",
    BOARD_CHANGED: "The board changed since it was sent",
    APPLY_REFUSED: "Nothing was applied",
    APPLY_UNKNOWN: "KiCad didn't confirm the change",
    NO_BOARD: "No board is open",
    SETTINGS: "The plugin's settings can't be read",
    PLUGIN: "Something went wrong in the plugin",
    TOO_LONG: "Still routing",
    TOO_LARGE: "The board is too large to send",
    router.DAY_USED: "Today's boards are used up",
}


# What failed() answers when the person chose to send the board again: the run then starts over from its first step.
AGAIN = "again"


def failed(run, e: RouterError):
    """Shows the failure and waits for the person: AGAIN where they then send the board again (Route again, or a key pasted),
    else None, the window closed."""
    # (the default, first, is the act that can change the outcome: a key where a key lifts the refusal; Route again only after a
    # failure that may not repeat (the route itself failed, or the router stopped answering), never after a refusal it would give
    # again; else Close)
    keyed = e.code in (router.DAY_USED, router.SIGN_IN_NEEDED, router.KEY)
    # (a day used up under a key is that account's day: another key is offered, but it is not the act that changes the outcome)
    key_used = e.code == router.DAY_USED and bool(run.settings.key) and run.settings.key_host == run.host
    again = bool(run.route_id) and not run.apply_began and not keyed and (e.code in (ROUTE_FAILED, PLUGIN) or router.passing(e))
    page = [("Open the result page", "page")] if run.link else []
    if key_used:
        options = [("Close", "close"), *page, ("Use a key…", "key")]
    elif keyed:
        options = [("Use a key…", "key"), *page, ("Close", "close")]
    elif again:
        options = [("Route again", "again"), *page, ("Close", "close")]
    else:
        options = [("Close", "close"), *page]
    unchanged = bool(run.route_id) and not run.apply_began and e.code not in (APPLY_UNKNOWN,)
    lines = [e.message]
    said = (e.extra or {}).get("said")
    if e.code == KICAD_API and isinstance(said, str) and said:
        lines.append(("small", f"Error: {said}"))
    if unchanged:
        lines.append("Your board was not changed.")
    elif run.apply_began and e.code == PLUGIN:
        # (a failure nobody expected, after Apply began: what is true is that the board may have changed)
        lines.append("Your board may have changed. Look at it in KiCad; if it has, Undo takes the change back.")
    heading = FAILED_HEADINGS.get(e.code, "The board wasn't routed" if run.route_id else "The board wasn't sent")
    # (a refusal the router says signing in lifts: its sentence says so, and under it the way there is one click, to the
    # person's key page, where they sign in and copy the key that "Use a key…" then takes)
    link = {"link": (words.SIGN_UP, run._ours(run.terms.key_page if run.terms else None, "/key"))} if keyed and e.sign_in else {}
    while True:
        pick = run.choose(heading, lines, options, **link)
        if pick == "page":
            webbrowser.open(run.link)
            continue
        if pick == "again":
            # (the board sent again, read afresh, after the notice as every send is)
            run.route_id = run.link = None
            run.draft = None
            return AGAIN
        if pick == "key" and run.client:
            try:
                run._ask_key(run.client.terms())
            except RouterError:
                continue
            if run.settings.key:
                # (a key pasted: the board is sent again, as the account's)
                run.route_id = run.link = None
                run.draft = None
                return AGAIN
            continue
        run.finish()
        return None
