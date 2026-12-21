"""A run's first reads from KiCad, through its API: the open board, KiCad's version and the plugin's settings (connect), whether
the board has tracks or vias of its own (has_copper), the board's text as it is at the press of Route (board_file), and its
project's rules files from its folder (project_files).
"""

from __future__ import annotations

import os

from . import IDENTIFIER, project
from . import settings as stored
from .client import RouterError
from .failures import HOST, KICAD_API, NO_BOARD, PLUGIN, SETTINGS


def connect(run):
    try:
        from kipy import KiCad
        from kipy.errors import ApiError
        from kipy.errors import ConnectionError as KiCadGone
    except ImportError:
        raise RouterError(
            code=PLUGIN,
            message=(
                "The plugin's environment is not ready: KiCad installs kicad-python into it on the first run. "
                "Wait a minute, then press the button again."
            ),
        ) from None
    try:
        run.kicad = KiCad(client_name=f"blackstar-router-{os.getpid()}", timeout_ms=15000)
        version = run.kicad.get_version()
        try:
            run.kicad_version = (int(version.major), int(version.minor), int(version.patch))
        except (AttributeError, TypeError, ValueError):
            # (a kicad-python that names the version otherwise: not known, and nothing is said that depends on it)
            run.kicad_version = None
    except (ApiError, KiCadGone, OSError) as e:
        # (the fix first; KiCad's own words last, on a quieter line of their own, however long they are)
        raise RouterError(
            code=KICAD_API,
            # (a person who sees this window had the API on when the editor opened, or there'd be no button: reopening is the likelier fix)
            message=(
                "Close and reopen the PCB editor. If that doesn't help, check that the API is on: "
                "Preferences → Plugins (the Plugins near the end of the list) → Enable KiCad API."
            ),
            extra={"said": str(e) or type(e).__name__},
        ) from None
    try:
        run.board = run.kicad.get_board()
    except (ApiError, KiCadGone, OSError):
        raise RouterError(code=NO_BOARD, message="No board is open. Open one in the PCB editor, then press the button again.") from None
    run.name = run.board.name or "the board"
    try:
        run.folder = run.kicad.get_plugin_settings_path(IDENTIFIER)
    except (ApiError, KiCadGone, AttributeError, OSError):
        # (no folder for the plugin's settings: it routes as a visitor this once, and keeps nothing)
        run.folder = None
    if run.folder:
        try:
            run.settings = stored.load(run.folder)
        except stored.SettingsUnreadable as e:
            raise RouterError(code=SETTINGS, message=str(e)) from None
    try:
        run.host = stored.router_host()
    except ValueError as e:
        raise RouterError(code=HOST, message=f"{stored.HOST_VARIABLE} is set to an address the plugin won't send a board to: {e}") from None


def has_copper(run) -> bool:
    """Whether the open board has a track or a via of its own: only then does the notice ask whether to keep them or route
    everything afresh. A KiCad that can't say counts as yes: the choice shown where it changes nothing, never hidden where it
    would."""
    from kipy.errors import ApiError
    from kipy.errors import ConnectionError as KiCadGone

    try:
        return bool(run.board.get_tracks()) or bool(run.board.get_vias())
    except (ApiError, KiCadGone, AttributeError, OSError):
        return True


def board_file(run) -> tuple[str, bytes]:
    """The board as it is open at this moment (unsaved edits included): read at the press of Route, never before."""
    run.sent_text = run.board.get_as_string()
    stem = os.path.splitext(run.name)[0]
    return (run.name if run.name.endswith(".kicad_pcb") else f"{stem}.kicad_pcb", run.sent_text.encode("utf-8"))


def project_files(run) -> list[tuple[str, bytes]]:
    """The project's .kicad_pro and .kicad_dru from the board's folder, read before the notice so it names the ones sent
    (those bytes are what is sent); those there and not sent go to run.skipped, with why."""
    stem = os.path.splitext(run.name)[0]
    files: list = []
    from kipy.errors import ApiError
    from kipy.errors import ConnectionError as KiCadGone

    try:
        folder = run.board.get_project().path
    except ApiError:
        # (a board with no project is routed under KiCad's default rules, and the result says so)
        folder = None
    except (KiCadGone, OSError) as e:
        raise RouterError(
            code=KICAD_API,
            message=f"KiCad stopped answering ({str(e) or type(e).__name__}). Press the button again once KiCad answers.",
        ) from None
    except AttributeError:
        # (a kicad-python that can't say where the project is: the board would be routed without its own rules, a wrong
        # result that looks right)
        raise RouterError(
            code=PLUGIN,
            message=(
                "This kicad-python can't say where the board's project is, so its rules can't be sent with it. "
                "Update the plugin, then press the button again."
            ),
        ) from None
    run.skipped = []
    for ext in project.SUFFIXES:
        data, why = project.look(folder, stem + ext) if folder else (None, None)
        if data is not None:
            files.append((stem + ext, data))
        elif why:
            run.skipped.append((stem + ext, why))
    return files
