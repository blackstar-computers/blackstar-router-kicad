"""Following a route while it runs: the window's waiting states, each shown only once it has lasted, and the router asked where
the board is until its route ends.
"""

from __future__ import annotations

import time
import webbrowser
from typing import Optional

from . import client as router
from . import words
from .client import RouterError, Status
from .failures import TOO_LONG

POLL_S = 1.5
# How long the window keeps asking where a board is while every answer fails in a way that passes, before it says so and stops.
FOLLOW_GIVE_UP_S = 600
# The longest the window follows one route (seconds): past it, the route goes on, followed on its page.
FOLLOW_MOST_S = 4 * 3600
# How long a step of the wait lasts before the window says it (seconds): a step quicker than that never shows, so no words or bar
# appear and go too fast to read (a full bar showed for one frame at the press, and steps for 1.5 s, in a recording).
STEP_SHOWN_AFTER_S = 2.0


def wait(run, step: str, lines: list, gauge: float, at_once: bool = False):
    """Draws one step of the wait, heading "Routing <board>" with Cancel. A step's own words and bar show once that step has
    lasted STEP_SHOWN_AFTER_S, and until then the window keeps what it shows; `at_once` for what the person waits for (the
    place in line, the counts), shown as soon as it is known. Called again as the step goes on, so a step that lasts is shown."""
    now = time.monotonic()
    if step != run._step:
        run._step, run._step_since = step, now
    if at_once or now - run._step_since >= STEP_SHOWN_AFTER_S:
        # (once the board has its page on the router, a button beside Cancel opens it: the route drawn there as it is laid. A
        # button, not a line: the window keeps its size and Cancel its place when it comes)
        watch = [(words.WATCH, lambda link=run.link: webbrowser.open(link))] if run.link else []
        run.ui(run.w.show, f"Routing {run.name}", words.waiting(lines), [("Cancel", run.close), *watch], gauge=gauge)


def follow(run) -> Optional[dict]:
    failing_since: Optional[float] = None
    tries = 0
    furthest = 0.0
    began = time.monotonic()
    while not run.cancelled.is_set():
        if time.monotonic() - began > FOLLOW_MOST_S:
            raise RouterError(
                code=TOO_LONG,
                message=(
                    f"{run.name} is still routing after {FOLLOW_MOST_S // 3600} hours, longer than this window follows a route. "
                    "Open the result page to follow it there; Apply is there too, as a download."
                ),
            )
        try:
            st: Status = run.client.status(run.route_id)
        except RouterError as e:
            # (a failure that passes is waited out: the board keeps routing on the router whatever this computer's connection does)
            if not router.passing(e):
                raise
            failing_since = failing_since or time.monotonic()
            if time.monotonic() - failing_since > FOLLOW_GIVE_UP_S:
                raise
            tries += 1
            # (until the next try, the time said once a second from this computer's clock, never as old as the last try)
            until = time.monotonic() + (e.retry_after_seconds or min(30, 2 * tries))
            # (the pass that ends the wait draws nothing, so a single failed try that the next one answers never shows)
            while not run.cancelled.is_set() and time.monotonic() < until:
                run._wait("not-answering", words.not_answering(e.code, round(time.monotonic() - failing_since)), -1)
                run.cancelled.wait(min(1.0, until - time.monotonic()))
            continue
        failing_since, tries = None, 0
        if st.finished:
            return {"result": words.ended(st.raw)}
        _, lines = words.progress(st.raw, run.name)
        measured = words.gauge(st.raw)
        if measured >= 0:
            # (never backward: the service may give a route more time, which moves its bound)
            measured = furthest = max(furthest, measured)
        phase = st.raw.get("phase")
        # (the place in line and the counts as soon as they are known; each other step once it has lasted)
        known = phase != "checking" and words.counts_known(st.raw)
        run._wait(f"phase:{phase}", lines, measured, at_once=known or (phase == "queued" and st.raw.get("place_in_line") is not None))
        run.cancelled.wait(POLL_S)
    run.finish()
    return None
