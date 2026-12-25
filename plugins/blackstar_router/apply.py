"""Apply: the router's change (board.change) made in the open board through KiCad's API, as one commit, so nothing shows until
it is whole; then KiCad refills the zones, which it makes an Undo step of its own (measured): two Undos take Apply back where the board
has zones or teardrops (KiCad redraws every teardrop at that refill; the plugin makes and removes none), one where it has neither,
three where the zones' old fills had to go first (KEEPS_VIA_NETS_SINCE), and the window says which. Only what the router did is
done: the tracks, arcs and vias it took out are taken out (by their UUIDs, as the board was sent), the copper it laid is laid, a zone
it added is added. A via KiCad makes of another kind or on other layers than the router laid is never left on the board: the commit
is dropped and Apply refuses with a sentence.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Callable, Optional

from .board import Change, Copper, Track, Via, Zone, child, nm

# KiCad's own Edit > Unfill All Zones, as its API names it (KiCad.run_action).
UNFILL = "pcbnew.ZoneFiller.zoneUnfillAll"

# Items are sent to KiCad in batches of this many, inside the one commit (each batch is one request).
BATCH = 2000
# How long the plugin waits for KiCad's refill (seconds), and how often it asks whether KiCad is still filling.
REFILL_WAIT_S = 600
REFILL_POLL_S = 0.5


class ApplyRefused(Exception):
    """Apply cannot make the change as the router made it; the sentence says why and what to do."""


@dataclass
class Applied:
    removed: int
    tracks: int
    vias: int
    zones: int
    seconds: float
    # how many Undos take it back (the commit, KiCad's refill, the unfill before), and whether KiCad refilled the zones after the commit
    undo_steps: int = 1
    refilled: bool = False
    # the refill asked for and failed (its reason): the copper is laid, the zones' fills are the old ones
    refill_failed: Optional[str] = None
    # KiCad was still refilling when the plugin stopped waiting: its refill becomes the last Undo step once it ends
    refill_pending: bool = False
    # the zones' fills were taken off before the commit (`act`): an Undo step of its own
    fills_cleared: bool = False
    # the zones the open board holds with no fill once KiCad said its refill was done (_left_unfilled), as (name, net, layers)
    unfilled: list = field(default_factory=list)


class NotTaken(Exception):
    """KiCad did not take the commit as asked (pushing it failed): whether anything changed is not known, and the person is told
    to look at the board and Undo if it changed."""


def _counted(made, asked: int, what: str):
    if len(made) != asked:
        raise ApplyRefused(
            f"KiCad made {len(made):,} of the {asked:,} {what} asked for, so nothing was changed. "
            "Send the board again, or open the result page."
        )
    return made


def _layer(name: str):
    from kipy.proto.board.board_types_pb2 import BoardLayer

    if name == "F.Cu":
        return BoardLayer.BL_F_Cu
    if name == "B.Cu":
        return BoardLayer.BL_B_Cu
    if name.startswith("In") and name.endswith(".Cu"):
        try:
            return BoardLayer.Value(f"BL_{name[:-3]}_Cu")
        except ValueError:
            pass
    raise ApplyRefused(
        f"The routed board has copper on a layer this plugin doesn't know ({name}). "
        "Open the result page and download the routed board instead."
    )


def _via_kind(kind: str):
    from kipy.proto.board.board_types_pb2 import ViaType

    names = {
        "through": ["VT_THROUGH"],
        "blind": ["VT_BLIND", "VT_BLIND_BURIED"],
        "buried": ["VT_BURIED", "VT_BLIND_BURIED"],
        "micro": ["VT_MICRO"],
    }[kind]
    return [ViaType.Value(n) for n in names if n in ViaType.keys()]


def _vector(xy):
    from kipy.geometry import Vector2

    return Vector2.from_xy(xy[0], xy[1])


def _track(t: Track, nets):
    from kipy.board_types import ArcTrack
    from kipy.board_types import Track as KTrack

    k = ArcTrack() if t.is_arc else KTrack()
    k.start = _vector(t.start)
    if t.is_arc:
        k.mid = _vector(t.mid)
    k.end = _vector(t.end)
    k.width = t.width
    k.layer = _layer(t.layer)
    if t.net:
        k.net = nets[t.net]
    return k


def _via(v: Via, nets):
    from kipy.board_types import Via as KVia

    k = KVia()
    k.position = _vector(v.position)
    k.diameter = v.diameter
    k.drill_diameter = v.drill
    kinds = _via_kind(v.kind)
    if not kinds:
        raise ApplyRefused(
            f"The routed board has {v.kind} vias, which this KiCad's API cannot make. "
            "Open the result page and download the routed board instead."
        )
    k.type = kinds[0]
    if v.kind != "through":
        k.padstack.drill.start_layer = _layer(v.layers[0])
        k.padstack.drill.end_layer = _layer(v.layers[1])
    if v.net:
        k.net = nets[v.net]
    if v.free:
        _mark_free(k)
    return k


# --- what kicad-python gives no way to set: done on the item's own message, each in one place --------------------------------


def _mark_free(via) -> None:
    """Marks a via of KiCad's as free (a stitching via: KiCad leaves its net as laid through netlist updates). KiCad reads the
    mark from 10.0.7 on and passes over it before."""
    via._proto.is_free = True


def _again(item):
    """A track or via of the board's own, to lay again once it is removed: a copy of KiCad's own message, so its lock, its mask
    opening and its teardrop settings stay, without the UUID, which KiCad gives anew."""
    copy = type(item)(item._proto)
    copy._proto.ClearField("id")
    return copy


def _zone(z: Zone, nets):
    """A zone the router added, from the zone's own text: its net, layer, name,
    priority, pad connection and clearance, minimum width, thermal relief and island removal, and its outline. Filled after."""
    from kipy.board_types import Zone as KZone
    from kipy.geometry import PolygonWithHoles, PolyLine, PolyLineNode
    from kipy.proto.board.board_types_pb2 import IslandRemovalMode, ZoneConnectionStyle

    item = z.item
    polygons = [p for p in item[1:] if isinstance(p, tuple) and p and p[0] == "polygon"]
    if len(polygons) != 1 or len(z.layers) != 1:
        raise ApplyRefused(
            "The router added a zone this plugin cannot make as it is (more than one outline or layer). "
            "Open the result page and download the routed board instead."
        )
    k = KZone()
    k.layers = [_layer(z.layers[0])]
    if z.net:
        k.net = nets[z.net]
    name = child(item, "name")
    if name and len(name) > 1:
        k.name = name[1]
    priority = child(item, "priority")
    if priority and len(priority) > 1:
        k.priority = int(priority[1])
    connect = child(item, "connect_pads")
    if connect is not None:
        mode = next((x for x in connect[1:] if isinstance(x, str)), "thermal_reliefs")
        k.connection.zone_connection = {
            "yes": ZoneConnectionStyle.ZCS_FULL,
            "no": ZoneConnectionStyle.ZCS_NONE,
            "thru_hole_only": ZoneConnectionStyle.ZCS_PTH_THERMAL,
        }.get(mode, ZoneConnectionStyle.ZCS_THERMAL)
        clearance = child(connect, "clearance")
        if clearance and len(clearance) > 1:
            k.clearance = nm(clearance[1])
    thickness = child(item, "min_thickness")
    if thickness and len(thickness) > 1:
        k.min_thickness = nm(thickness[1])
    fill = child(item, "fill")
    if fill is not None:
        gap = child(fill, "thermal_gap")
        if gap and len(gap) > 1:
            k.connection.thermal_spokes.gap = nm(gap[1])
        bridge = child(fill, "thermal_bridge_width")
        if bridge and len(bridge) > 1:
            k.connection.thermal_spokes.width = nm(bridge[1])
        mode = child(fill, "island_removal_mode")
        if mode and len(mode) > 1:
            k.island_mode = {
                "0": IslandRemovalMode.IRM_ALWAYS,
                "1": IslandRemovalMode.IRM_NEVER,
                "2": IslandRemovalMode.IRM_AREA,
            }.get(mode[1], IslandRemovalMode.IRM_ALWAYS)
        area = child(fill, "island_area_min")
        if area and len(area) > 1:
            k.min_island_area = round(float(area[1]) * 1_000_000 * 1_000_000)
    pts = child(polygons[0], "pts")
    line = PolyLine()
    for p in pts[1:] if pts else ():
        if isinstance(p, tuple) and p and p[0] == "xy":
            line.append(PolyLineNode.from_xy(nm(p[1]), nm(p[2])))
    line.closed = True
    outline = PolygonWithHoles()
    outline.outline = line
    k.outline = outline
    return k


def _layer_name(layer) -> str:
    from kipy.proto.board.board_types_pb2 import BoardLayer

    name = BoardLayer.Name(layer)  # "BL_F_Cu", "BL_In1_Cu"
    return name[3:].replace("_Cu", ".Cu")


def _kind_name(t) -> str:
    from kipy.proto.board.board_types_pb2 import ViaType

    return {"VT_THROUGH": "through", "VT_BLIND": "blind", "VT_BURIED": "buried", "VT_MICRO": "micro"}.get(
        ViaType.Name(t), "blind-or-buried"
    )


def to_board(item, kind: Optional[str] = None):
    """A KiCad item read back as the plugin's own (board.Track or board.Via): what the routed text said, to check KiCad made
    it so. A via KiCad names only "blind or buried" (an older API) takes `kind`, the one it was asked for."""
    from kipy.board_types import ArcTrack
    from kipy.board_types import Via as KVia

    if isinstance(item, KVia):
        made = _kind_name(item.type)
        layers = (_layer_name(item.padstack.drill.start_layer), _layer_name(item.padstack.drill.end_layer))
        return Via(
            position=(item.position.x, item.position.y),
            diameter=item.diameter,
            drill=item.drill_diameter,
            layers=layers,
            kind=kind if made == "blind-or-buried" and kind in ("blind", "buried") else made,
            net=item.net.name,
        )
    return Track(
        start=(item.start.x, item.start.y),
        end=(item.end.x, item.end.y),
        width=item.width,
        layer=_layer_name(item.layer),
        net=item.net.name,
        mid=(item.mid.x, item.mid.y) if isinstance(item, ArcTrack) else None,
    )


def _check_vias(made, wanted: list[Via]) -> Optional[str]:
    """Whether KiCad made each via as the router laid it (its kind, and a blind, buried or micro via's layers)."""
    if len(made) != len(wanted):
        return f"KiCad made {len(made):,} of the {len(wanted):,} vias asked for"
    for k, v in zip(made, wanted):
        back = to_board(k, v.kind)
        if back.kind != v.kind:
            return f"KiCad made a {v.kind} via as a {back.kind} one"
        if v.kind != "through" and back.layers != v.layers:
            return f"KiCad made a {v.kind} via between other layers than {v.layers[0]} and {v.layers[1]}"
    return None


def _said(e: BaseException) -> str:
    return str(e) or type(e).__name__


def _no_answer(e: BaseException) -> ApplyRefused:
    return ApplyRefused(f"KiCad didn't answer ({_said(e)}), so nothing was changed.")


def _clear(board, act: Callable) -> bool:
    """Has KiCad run its own Unfill All Zones, on a board with a zone filled; whether it did. Read from its zones, never from its
    answer, which may be late."""
    from kipy.errors import ApiError
    from kipy.errors import ConnectionError as KiCadGone

    try:
        act(UNFILL)
    except (ApiError, KiCadGone, OSError):
        pass
    return not any(z.filled for z in board.get_zones())


def _left_unfilled(board, before: dict) -> tuple:
    """The zones KiCad left with no fill at the refill it said was done: (whether it filled none, those that were filled before
    (`before`, by UUID) or are new, as (name, net, layers)). KiCad's window for that fill has a Cancel, which puts back what was there, and
    KiCad answers the ping as after a whole fill. (A teardrop says it only where there is no zone: a fill draws each anew, under a new
    UUID, so an old one with no fill is one KiCad didn't get to; the commit alone draws some, filled.) (False, []) where KiCad doesn't
    say: the board is read back after, and that says it."""
    from kipy.errors import ApiError
    from kipy.errors import ConnectionError as KiCadGone
    from kipy.proto.board.board_types_pb2 import ZoneType

    try:
        now = [z for z in board.get_zones() if not z.is_rule_area()]
    except (ApiError, KiCadGone, OSError):
        return False, []
    zones = [z for z in now if z.type != ZoneType.ZT_TEARDROP]
    none = not any(z.filled for z in zones) if zones else any(z.id.value in before and not z.filled for z in now)
    left = [z for z in zones if not z.filled and (none or before.get(z.id.value, True))]
    return none, [(z.name, z.net.name if z.net else "", tuple(_layer_name(x) for x in z.layers)) for z in left]


def _refill(board, ping: Callable[[], None], clock=None, sleep=None, asked: Optional[Callable[[], None]] = None) -> tuple:
    """Asks KiCad to refill the zones and waits for it in the plugin's own loop: a reply that times out (kipy's ConnectionError,
    an OSError) or BUSY is KiCad still filling, never a failure (kipy's own wait ends on the first timeout). Returns (failed,
    pending): the reason KiCad refused the refill, or whether it was still filling after REFILL_WAIT_S. `asked` is called once
    the request has gone to KiCad, answered or refused: from there the refill is KiCad's, whatever becomes of this process."""
    import time

    from kipy.errors import ApiError
    from kipy.errors import ConnectionError as KiCadGone
    from kipy.proto.common import ApiStatusCode

    clock, sleep = clock or time.monotonic, sleep or time.sleep
    try:
        board.refill_zones(block=False)
    except (ApiError, KiCadGone, OSError) as e:
        return _said(e), False
    finally:
        if asked:
            asked()
    until = clock() + REFILL_WAIT_S
    while clock() < until:
        sleep(REFILL_POLL_S)
        try:
            ping()
        except (KiCadGone, OSError):
            continue
        except ApiError as e:
            if e.code == ApiStatusCode.AS_BUSY:
                continue
            return _said(e), False
        return None, False
    return None, True


class BoardChanged(ApplyRefused):
    """The open board changed since it was sent (found right before the commit): nothing changed."""


def apply(
    board,
    ch: Change,
    progress: Callable[[str], None] = lambda s: None,
    ping: Optional[Callable[[], None]] = None,
    check: Optional[Callable[[], list]] = None,
    committed: Optional[Callable[[], None]] = None,
    act: Optional[Callable] = None,
    untunes: bool = False,
) -> Applied:
    """Makes `ch` in the open `board` (kipy's Board) as one commit, then refills its zones, waiting with `ping` (KiCad.ping).
    Raises ApplyRefused, with nothing changed, where the change cannot be made exactly or KiCad refuses a request before or
    inside the commit (BoardChanged where `check`, run right before the commit begins, says how the board changed since it was
    sent); NotTaken where whether it changed is not known. `committed` is called once KiCad confirms the commit and, where a
    refill follows, has been asked for it.
    `act` (KiCad.run_action), given for a KiCad that would give a via the net of a fill it is laid into (KEEPS_VIA_NETS_SINCE):
    where a zone is filled and a refill follows, KiCad's own Unfill All Zones runs right before the commit, an Undo step of its
    own (with no zone filled there is nothing to take off, and with no zone at all KiCad makes no step of it). An Apply refused
    after it has KiCad fill them again. Where KiCad doesn't run it Apply goes on, and a via that takes a fill's net is named
    afterwards (other_nets).
    `untunes`: a KiCad that lays a plain track where a tuning pattern it is told to remove stood (UNTUNES_SINCE)."""
    import time

    from kipy.errors import ApiError
    from kipy.errors import ConnectionError as KiCadGone

    if ch.refusals:
        raise ApplyRefused(ch.refusals[0])
    t0 = time.monotonic()
    try:
        return _apply(board, ch, progress, ping or (lambda: None), t0, check, committed, act if ch.refill else None, untunes)
    except (ApiError, KiCadGone, OSError) as e:
        # (a request before the commit began: nothing changed)
        raise _no_answer(e) from None


def _apply(board, ch: Change, progress, ping, t0, check=None, committed=None, act=None, untunes=False) -> Applied:
    import time

    from kipy.errors import ApiError
    from kipy.errors import ConnectionError as KiCadGone

    nets = {n.name: n for n in board.get_nets()}
    missing = sorted({x.net for x in [*ch.add_tracks, *ch.add_vias, *ch.add_zones] if x.net and x.net not in nets})
    if missing:
        raise ApplyRefused(
            f"The routed board names nets the open board doesn't have ({', '.join(missing[:3])}{'…' if len(missing) > 3 else ''}). "
            "Send the board again."
        )
    # (built before the commit begins: a refusal here changes nothing)
    again = ch.kept_in_patterns if untunes else {}
    tracks = [_track(t, nets) for t in ch.add_tracks]
    vias = [_via(v, nets) for v in ch.add_vias]
    zones = [_zone(z, nets) for z in ch.add_zones]
    by_id = {item.id.value: item for item in [*board.get_tracks(), *board.get_vias()]}
    their_zones = {z.id.value: z for z in board.get_zones()}
    by_id.update(their_zones)
    filled = {u: z.filled for u, z in their_zones.items()}
    wanted = [*ch.remove_tracks, *ch.remove_vias, *again, *ch.remove_zones]
    absent = [k for k in wanted if k not in by_id]
    if absent:
        # (copper the router took out that the open board no longer has: it changed since it was sent)
        raise ApplyRefused(
            f"{len(absent):,} of the board's items the router replaced are no longer on it, so nothing was changed. "
            "Send the board again."
        )
    gone = [by_id[k] for k in wanted]
    tracks += [_again(by_id[k]) for k, x in again.items() if isinstance(x, Track)]
    vias += [_again(by_id[k]) for k, x in again.items() if isinstance(x, Via)]
    laid_vias = [*ch.add_vias, *(x for x in again.values() if isinstance(x, Via))]
    if check:
        since = check()
        if since:
            raise BoardChanged(
                f"The board changed in KiCad since it was sent ({'; '.join(since)}), so the routed copper isn't laid over it. "
                "Send it again, or open the result page."
            )
    if not any(filled.values()):
        act = None
    cleared = False
    try:
        cleared = act is not None and _clear(board, act)
        made_tracks, made_vias = _lay(board, ch, progress, gone, tracks, vias, zones, laid_vias, untunes)
    except NotTaken:
        raise
    except BaseException as e:
        if isinstance(e, (ApiError, KiCadGone, OSError)):
            e = _no_answer(e)
        if act:
            # (the commit is dropped, and the zones filled again, also where KiCad didn't say it unfilled them: never left empty
            # with no word of it. Not by an Undo: before 10.0.5 KiCad's Undo of a fill takes a zone out of its group)
            progress("Refilling the zones…")
            if (_refill(board, ping)[0] or any(_left_unfilled(board, filled))) and isinstance(e, ApplyRefused):
                e = ApplyRefused(f"{e} If the zones are left unfilled, press B in KiCad to fill them.")
        raise e from None
    refill_failed, refill_pending, unfilled = None, False, []
    if ch.refill:
        # (KiCad pours the zones round the new copper and rebuilds its connectivity: an Undo step of its own. A refill that fails
        # leaves the copper laid and the old fills, or none where they were taken off: said as that, never as a failed route.
        # `committed` only once the refill is asked for: a process that ended between the commit and that request would leave
        # the zones as the commit left them, unfilled where their fills went first, with no window to say so)
        progress("Refilling the zones…")
        refill_failed, refill_pending = _refill(board, ping, asked=committed)
        if not refill_failed and not refill_pending:
            none, unfilled = _left_unfilled(board, filled)
            if none:
                refill_failed = "its fill was stopped"
    elif committed:
        committed()
    return Applied(
        removed=len(gone),
        tracks=len(made_tracks),
        vias=len(made_vias),
        zones=len(zones),
        seconds=time.monotonic() - t0,
        undo_steps=(1 if refill_failed else ch.undo_steps) + cleared,
        refilled=ch.refill and not refill_failed and not refill_pending,
        refill_failed=refill_failed,
        refill_pending=refill_pending,
        fills_cleared=cleared,
        unfilled=unfilled,
    )


def _lay(board, ch: Change, progress, gone, tracks, vias, zones, laid_vias, untunes) -> tuple:
    """The commit itself: `gone` taken out, `tracks`, `vias` and `zones` laid and checked, and the commit pushed. (the tracks, the
    vias KiCad made); or it is dropped and ApplyRefused says why; NotTaken where what became of it is not known."""
    from kipy.errors import ApiError
    from kipy.errors import ConnectionError as KiCadGone
    from kipy.proto.common.types import KIID

    commit = board.begin_commit()
    try:
        progress("Removing the board's old copper…")
        for i in range(0, len(gone), BATCH):
            board.remove_items(gone[i : i + BATCH])
        if ch.remove_patterns and not untunes:
            board.remove_items_by_id([KIID(value=u) for u in ch.remove_patterns])
        progress("Laying the routed copper…")
        made_tracks = []
        for i in range(0, len(tracks), BATCH):
            made_tracks.extend(board.create_items(tracks[i : i + BATCH]))
        _counted(made_tracks, len(tracks), "tracks")
        made_vias = []
        for i in range(0, len(vias), BATCH):
            made_vias.extend(board.create_items(vias[i : i + BATCH]))
        _counted(made_vias, len(vias), "vias")
        wrong = _check_vias(made_vias, laid_vias)
        if wrong:
            raise ApplyRefused(f"{wrong}, so nothing was changed. Open the result page and download the routed board instead.")
        if zones:
            _counted(board.create_items(zones), len(zones), "zones")
    except ApplyRefused:
        _drop(board, commit)
        raise
    except (ApiError, KiCadGone, OSError) as e:
        # (KiCad refused a request inside the commit, or stopped answering: dropped, the board as it was; or, where the drop
        # itself fails, not known)
        _drop(board, commit)
        raise ApplyRefused(f"KiCad refused part of the change ({_said(e)}), so nothing was changed.") from None
    except BaseException:
        _drop(board, commit)
        raise
    try:
        board.push_commit(commit, "Blackstar Router: routed copper")
    except (ApiError, KiCadGone, OSError) as e:
        raise NotTaken(_said(e)) from None
    return made_tracks, made_vias


def _drop(board, commit):
    """Drops the commit; where KiCad doesn't answer that either, whether the board changed is not known (NotTaken)."""
    from kipy.errors import ApiError
    from kipy.errors import ConnectionError as KiCadGone

    try:
        board.drop_commit(commit)
    except (ApiError, KiCadGone, OSError) as e:
        raise NotTaken(f"KiCad stopped answering while the copper was being laid: {_said(e)}") from None


# The first KiCad that leaves a via on the net it was laid with when a commit puts it into another net's zone fill. An earlier
# one gives a via no track holds (a stitching via, a via between two zones) the net of a fill it lands in, and the fills of the
# board as it was sent are solid where the routed copper goes. Measured in KiCad's own published builds. On a public board laid
# whole (LibreVNA at b282c4cd: its own 3,708 tracks and 2,932 vias, its zones filled): 25 vias on another net in 10.0.2, 27 in
# 10.0.4, none from 10.0.5 on; and in a person's 10.0.3, 3 of a routed board's 781. On six public boards the router routed: one
# via on another net on two of them in 10.0.5 and in 10.0.6, none in 10.0.7 and 10.0.9. So for an earlier KiCad Apply first has KiCad
# take the fills off (UNFILL): none on another net then, no zone changed, and three Undos give the board as it was, fills and all
# (but that before 10.0.5 KiCad's Undo of a fill, any fill, takes a zone out of its group).
# (Never by sending KiCad its zones back without their fills: before 10.0.7 it answers them with their corners square, and in every
# KiCad 10 tried without their lock and their hatch's smoothing.)
# (A via's "free" mark, is_free in _via, is another matter: KiCad's API reads it from 10.0.7 on, and no earlier KiCad kept one.)
KEEPS_VIA_NETS_SINCE = (10, 0, 7)

# The first KiCad that lays a plain track where a tuning pattern it is told to remove stood; an earlier one takes the pattern off and
# lays nothing. And from it on a pattern goes with the last of its tracks. So there Apply removes a pattern's tracks alone, the ones
# the router kept among them, and lays those again. Measured in KiCad's own 11.0.0-rc1, on a public board: removing the patterns
# too left 47 tracks nobody drew, whichever went first; removing their tracks alone left neither track nor pattern.
# (10.99 is what KiCad's own builds on the way to 11 call themselves)
UNTUNES_SINCE = (10, 99, 0)


def _via_shape(v: Via) -> tuple:
    return (v.position, v.diameter, v.drill, v.layers if v.kind != "through" else None, v.kind)


def differences(now: Copper, routed: Copper) -> tuple:
    """How the open board's copper after Apply differs from the routed board's, by what each track and via is (not its UUID,
    which KiCad gives anew): (routed tracks missing, other tracks, routed vias missing, other vias). All 0 where it is the same."""
    from collections import Counter

    def tracks(c):
        return Counter((t.start, t.end, t.width, t.layer, t.net, t.mid) for t in c.tracks.values())

    def vias(c):
        return Counter((*_via_shape(v), v.net) for v in c.vias.values())

    return (
        sum((tracks(routed) - tracks(now)).values()),
        sum((tracks(now) - tracks(routed)).values()),
        sum((vias(routed) - vias(now)).values()),
        sum((vias(now) - vias(routed)).values()),
    )


def same_copper(now: Copper, routed: Copper) -> Optional[str]:
    """Whether the open board's copper after Apply is the routed board's (differences): None, or what differs, in words."""
    tracks_missing, tracks_extra, vias_missing, vias_extra = differences(now, routed)
    out = []
    if tracks_missing or tracks_extra:
        out.append(f"{tracks_missing:,} of the routed tracks missing, {tracks_extra:,} others on the board")
    if vias_missing or vias_extra:
        out.append(f"{vias_missing:,} of the routed vias missing, {vias_extra:,} others on the board")
    return "; ".join(out) or None


def other_nets(now: Copper, routed: Copper) -> list:
    """The routed vias the open board holds on another net, the same in every other way: [(place, the routed net, the board's
    net)], in order of place. What KiCad did to them is known then (KEEPS_VIA_NETS_SINCE), and the window says which and where."""
    from collections import Counter

    def nets(c):
        out: dict = {}
        for v in c.vias.values():
            out.setdefault(_via_shape(v), Counter())[v.net] += 1
        return out

    ours, theirs = nets(now), nets(routed)
    out = []
    for shape, wanted in theirs.items():
        held = ours.get(shape)
        if held is None:
            continue
        missing, extra = sorted((wanted - held).elements()), sorted((held - wanted).elements())
        out.extend((shape[0], was, became) for was, became in zip(missing, extra))
    return sorted(out)


def other_zones(now: Copper, sent: Copper) -> list:
    """The zones of the board sent that the open board holds with other settings after Apply, by name, net and layers: both texts are
    the person's own KiCad's, and Apply changes none of a zone but its fill. Not a teardrop, which KiCad redraws."""
    out = []
    for key, z in sent.zones.items():
        held = now.zones.get(key)
        if z.teardrop or held is None or held.shape == z.shape:
            continue
        name = child(z.item, "name")
        out.append((name[1] if name and len(name) > 1 else "", z.net, z.layers))
    return out
