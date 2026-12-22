"""A run's first reads from KiCad, through its API: the open board, KiCad's version and the plugin's settings (connect), whether
the board has tracks or vias of its own (has_copper), the board's text as it is at the press of Route (board_file), its
project's rules files from its folder (project_files), and what those files say of its rules (project_rules, read_project).
"""

from __future__ import annotations

import os

from . import IDENTIFIER, controlled, preview, project, rules, stackup
from . import settings as stored
from .client import RouterError
from .failures import HOST, KICAD_API, NO_BOARD, PLUGIN, SETTINGS

# KiCad's own name for its menu's Board Setup…, what it answers when it ran it (RunActionStatus' RAS_OK), and how long a person
# may take in it.
BOARD_SETUP = "pcbnew.EditorControl.boardSetup"
ACTION_RAN = 1
SETUP_WAIT_MS = 60 * 60 * 1000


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


def picture(run):
    """The open board's drawing for the notice (preview.Picture), or None where KiCad gives none."""
    return preview.read(run.board)


def board_setup(run) -> bool:
    """KiCad's own Board Setup, opened from the stackup's card: KiCad answers once the person has closed it, and until then to
    nothing else. The plugin's window, which stays above KiCad's, is away meanwhile. False where KiCad didn't open it."""
    from kipy import KiCad
    from kipy.errors import ApiError
    from kipy.errors import ConnectionError as KiCadGone

    run.ui(run.w.Hide)
    try:
        asked = KiCad(client_name=f"blackstar-router-setup-{os.getpid()}", timeout_ms=SETUP_WAIT_MS)
        # (a request with no answer in a minute is sent to KiCad again, and KiCad opens Board Setup a second time for it, over
        # the plugin's window: kicad-python has no setting for that, so it is set on its socket)
        asked._client._connect()
        asked._client._conn.resend_time = SETUP_WAIT_MS
        return asked.run_action(BOARD_SETUP).status == ACTION_RAN
    except (ApiError, KiCadGone, AttributeError, OSError):
        return False
    finally:
        run.ui(run.w.Show)
        run.ui(run.w.Raise)


def signals(run) -> tuple:
    """The open board's stackup (stackup.Stackup) and its controlled signals (controlled.Found), for the notice; (None, None)
    where KiCad gives no board text or there are no rules to read them by. No signals (None) where KiCad listed no nets to look
    among, or gave no drawing, which says which nets have tracks of their own."""
    from kipy.board_types import BoardLayer
    from kipy.errors import ApiError
    from kipy.errors import ConnectionError as KiCadGone
    from kipy.proto.board.board_types_pb2 import ZoneType

    gone = (ApiError, KiCadGone, AttributeError, TypeError, ValueError, OSError)
    if run.project_rules is None:
        return None, None
    pours, zoned = [], set()
    try:
        for zone in run.board.get_zones():
            # (a teardrop is a zone of its own to KiCad: on a pair's pads it makes no pour of the pair)
            if zone.is_rule_area() or zone.type == ZoneType.ZT_TEARDROP:
                continue
            pts = [(node.point.x / preview.NM, node.point.y / preview.NM) for node in zone.outline.outline.nodes if node.has_point]
            pours.extend((BoardLayer.Name(layer)[3:].replace("_", "."), pts) for layer in zone.layers)
            if zone.net is not None and zone.net.name:
                zoned.add(zone.net.name)
    except gone:
        # (its planes are then assumed)
        pours = []
    x0, y0, x1, y1 = run.picture.bounds if run.picture is not None else (0, 0, 0, 0)
    try:
        stack = stackup.read(run.board.get_as_string(), pours, (x1 - x0) * (y1 - y0))
    except gone:
        stack = None
    known = stack is not None and run.picture is not None and run.project_rules.classes[0].nets is not None
    return stack, controlled.find(run.project_rules, zoned) if known else None


def read_project(run) -> bool:
    """The project's files as they are to be sent (run.rules, run.sent_suffixes) and the rules they hold (run.project_rules).
    Whether those are others than the ones read before: KiCad's save also writes what is no rule, such as its last plot folder."""

    def held() -> tuple:
        return run.project_rules, [data for name, data in run.rules if name.endswith(".kicad_dru")]

    before = held()
    run.rules = run._project_files()
    run.sent_suffixes = [os.path.splitext(name)[1] for name, _ in run.rules]
    run.project_rules = run._project_rules(run.rules)
    return held() != before


def project_rules(run, files: list):
    """The board's rules for the notice's list, from the project files read for this send (`files`: project_files' answer)
    and the open board's net names. A KiCad that can't list the nets leaves the classes without their counts; a project file
    that can't be read as one gives None, and nothing is listed."""
    from kipy.errors import ApiError
    from kipy.errors import ConnectionError as KiCadGone

    by_suffix = {os.path.splitext(name)[1]: data for name, data in files}
    try:
        nets = [net.name for net in run.board.get_nets()]
    except (ApiError, KiCadGone, AttributeError, TypeError, OSError):
        nets = None
    return rules.read(by_suffix.get(".kicad_pro"), by_suffix.get(".kicad_dru"), nets)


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
