"""Apply: the router's change (board.change) made in the open board through KiCad's API, as one commit, so nothing shows until
it is whole; then KiCad refills the zones, which it makes an Undo step of its own (measured): two Undos take Apply back where the board
has zones or teardrops (KiCad redraws every teardrop at that refill; the plugin makes and removes none), one where it has neither,
and the window says which. Only what the router did is done: the tracks, arcs and vias it took
out are taken out (by their UUIDs, as the board was sent), the copper it laid is laid, a zone it added is added. A via KiCad
makes of another kind or on other layers than the router laid is never left on the board: the commit is dropped and Apply
refuses with a sentence.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Callable, Optional

from .board import Change, Copper, Track, Via, Zone, child, nm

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
    # how many Undos take it back (Change.undo_steps), and whether KiCad refilled the zones after the commit
    undo_steps: int = 1
    refilled: bool = False
    # the refill asked for and failed (its reason): the copper is laid, the zones' fills are the old ones
    refill_failed: Optional[str] = None
    # KiCad was still refilling when the plugin stopped waiting: its refill becomes the second Undo step once it ends
    refill_pending: bool = False
    # the zones' fills were cleared inside the commit (`clear_fills`): where the refill then fails they are unfilled, not old
    fills_cleared: bool = False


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


def _without_fill(zone):
    """A zone as KiCad gave it with its fill taken off, to send back. KiCad then answers the zone as not filled."""
    zone._proto.ClearField("filled_polygons")
    zone._proto.filled = False
    return zone


def _holds_copper(zone) -> bool:
    """Whether a zone of KiCad's is one KiCad fills with copper, not a rule area. (kicad-python 0.9 answers is_rule_area as a
    method; read as a value it was always true, and no zone's fill was cleared: 24 vias on another net in a real 10.0.2.)"""
    rule = zone.is_rule_area
    return not (rule() if callable(rule) else rule)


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
    clear_fills: bool = False,
) -> Applied:
    """Makes `ch` in the open `board` (kipy's Board) as one commit, then refills its zones, waiting with `ping` (KiCad.ping).
    Raises ApplyRefused, with nothing changed, where the change cannot be made exactly or KiCad refuses a request before or
    inside the commit (BoardChanged where `check`, run right before the commit begins, says how the board changed since it was
    sent); NotTaken where whether it changed is not known. `committed` is called once KiCad confirms the commit and, where a
    refill follows, has been asked for it.
    `clear_fills`: the commit first takes the fill off every zone that stays, for a KiCad that would give a via the net of a
    fill it is laid into (KEEPS_VIA_NETS_SINCE); only where the refill follows."""
    import time

    from kipy.errors import ApiError
    from kipy.errors import ConnectionError as KiCadGone

    if ch.refusals:
        raise ApplyRefused(ch.refusals[0])
    t0 = time.monotonic()
    try:
        return _apply(board, ch, progress, ping or (lambda: None), t0, check, committed, clear_fills and ch.refill)
    except (ApiError, KiCadGone, OSError) as e:
        # (a request before the commit began: nothing changed)
        raise ApplyRefused(f"KiCad didn't answer ({_said(e)}), so nothing was changed.") from None


def _apply(board, ch: Change, progress, ping, t0, check=None, committed=None, clear_fills=False) -> Applied:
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
    tracks = [_track(t, nets) for t in ch.add_tracks]
    vias = [_via(v, nets) for v in ch.add_vias]
    zones = [_zone(z, nets) for z in ch.add_zones]
    by_id = {}
    held = board.get_zones()
    for item in [*board.get_tracks(), *board.get_vias(), *held]:
        by_id[item.id.value] = item
    # (the zones that stay and hold copper, for clear_fills: never one the commit removes, never a rule area)
    stale = [z for z in held if z.id.value not in ch.remove_zones and _holds_copper(z)] if clear_fills else []
    wanted = [*ch.remove_tracks, *ch.remove_vias, *ch.remove_zones]
    absent = [k for k in wanted if k not in by_id]
    if absent:
        # (copper the router took out that the open board no longer has: it changed since it was sent)
        raise ApplyRefused(
            f"{len(absent):,} of the board's items the router replaced are no longer on it, so nothing was changed. "
            "Send the board again."
        )
    gone = [by_id[k] for k in wanted]
    if check:
        since = check()
        if since:
            raise BoardChanged(
                f"The board changed in KiCad since it was sent ({'; '.join(since)}), so the routed copper isn't laid over it. "
                "Send it again, or open the result page."
            )
    from kipy.proto.common.types import KIID

    commit = board.begin_commit()
    try:
        if stale:
            # (first in the commit, so no copper is laid into a fill that is about to go: KEEPS_VIA_NETS_SINCE. And inside it,
            # so the Undo that takes the copper back brings these fills back; KiCad's refill after the commit fills the zones anew)
            progress("Clearing the zones' old fills…")
            cleared = 0
            for i in range(0, len(stale), BATCH):
                # (KiCad answers each zone as it now holds it: counted by what the answer says, not by how many it answers)
                cleared += sum(1 for z in board.update_items([_without_fill(z) for z in stale[i : i + BATCH]]) if not z.filled)
            if cleared != len(stale):
                # (a zone KiCad left filled would still give a via its net: not laid over, as with copper KiCad didn't make)
                raise ApplyRefused(
                    f"KiCad cleared the fill of {cleared:,} of the board's {len(stale):,} zones, so nothing was changed. "
                    "Send the board again, or open the result page."
                )
        progress("Removing the board's old copper…")
        for i in range(0, len(gone), BATCH):
            board.remove_items(gone[i : i + BATCH])
        if ch.remove_patterns:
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
        wrong = _check_vias(made_vias, ch.add_vias)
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
    refill_failed, refill_pending = None, False
    if ch.refill:
        # (KiCad pours the zones round the new copper and rebuilds its connectivity: an Undo step of its own. A refill that fails
        # leaves the copper laid and the old fills, or none where they were cleared: said as that, never as a failed route.
        # `committed` only once the refill is asked for: a process that ended between the commit and that request would leave
        # the zones as the commit left them, unfilled where it cleared their fills, with no window to say so)
        progress("Refilling the zones…")
        refill_failed, refill_pending = _refill(board, ping, asked=committed)
    elif committed:
        committed()
    return Applied(
        removed=len(gone),
        tracks=len(made_tracks),
        vias=len(made_vias),
        zones=len(zones),
        seconds=time.monotonic() - t0,
        undo_steps=1 if refill_failed else ch.undo_steps,
        refilled=ch.refill and not refill_failed and not refill_pending,
        refill_failed=refill_failed,
        refill_pending=refill_pending,
        fills_cleared=bool(stale),
    )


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
# board as it was sent are solid where the routed copper goes. Measured in KiCad's own published builds, on a public board
# (LibreVNA at b282c4cd: its own 3,708 tracks and 2,932 vias laid by Apply over the board without them, its zones filled):
# 25 vias on another net in 10.0.2, 27 in 10.0.4, none in 10.0.5, 10.0.6 and 10.0.7; and in a person's 10.0.3, 3 of a routed
# board's 781. So for an earlier KiCad Apply clears the zones' fills inside its commit (apply's clear_fills): none of the 2,932
# on another net in 10.0.2 and in 10.0.4, and two Undos still give the board as it was, fills and all.
# (A via's "free" mark, is_free in _via, is another matter: KiCad's API reads it from 10.0.7 on, and no earlier KiCad kept one.)
KEEPS_VIA_NETS_SINCE = (10, 0, 5)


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
