"""The copper of a .kicad_pcb, read from its text: what the plugin compares between the board it sent and the board the router
sent back, so Apply does to the open board exactly what the router did to the copy it was sent, no more.

Only what the comparison needs is read: tracks (segment), arcs, vias with their kind and layers, zones (whether each is a
teardrop), length-tuning patterns (generated), and each footprint's place and its pads' nets. Units are kept as KiCad's
nanometres (integers), so equal copper compares equal. Standard library only: no KiCad needed, so it can be tested alone.
"""

from __future__ import annotations

import re
from collections import Counter
from dataclasses import dataclass, field
from typing import Optional

# --- reading the text -------------------------------------------------------------------------------------------------------

_TOKEN = re.compile(r'\(|\)|"(?:[^"\\]|\\.)*"|[^\s()"]+')


def _tokens(text: str):
    for m in _TOKEN.finditer(text):
        yield m.group(0)


def _parse(tokens) -> list:
    """One parenthesised list from an iterator whose "(" was already taken: strings unquoted, atoms as written."""
    out: list = []
    for t in tokens:
        if t == "(":
            out.append(_parse(tokens))
        elif t == ")":
            return out
        elif t.startswith('"'):
            out.append(t[1:-1].replace('\\"', '"').replace("\\\\", "\\"))
        else:
            out.append(t)
    return out


def _items(text: str):
    """The board's top-level items in the file's order, each as (its head, its own tokens from "(" to its ")"): the one pass over
    the text that every reading here is made from. An atom standing alone after the board's head comes as ("", [the atom]).
    Raises ValueError for a text that is not a KiCad board."""
    tokens = _tokens(text)
    if next(tokens, None) != "(" or next(tokens, None) != "kicad_pcb":
        raise ValueError("This is not a KiCad board file.")
    for t in tokens:
        if t == ")":
            break
        if t != "(":
            # (none in KiCad's boards)
            yield "", [t]
            continue
        head = next(tokens, None)
        if head is None:
            break
        body = ["(", head]
        depth = 1
        for u in tokens:
            body.append(u)
            if u == "(":
                depth += 1
            elif u == ")":
                depth -= 1
                if depth == 0:
                    break
        yield head, body


def _parsed(head: str, body: list) -> list:
    """An item's tokens (from _items) as a list: its head, then its atoms, strings and nested lists."""
    return [head, *_parse(iter(body[2:]))]


def top_level(text: str, heads: set[str]) -> list[list]:
    """The board's top-level items whose head is in `heads`, parsed; the rest are passed over without being built."""
    return [_parsed(head, body) for head, body in _items(text) if head in heads]


def child(item, name: str):
    """The first list inside `item` whose head is `name` (an item as parsed, or as frozen for a Zone), or None."""
    for x in item[1:]:
        if isinstance(x, (list, tuple)) and x and x[0] == name:
            return x
    return None


def nm(v: str) -> int:
    """A length as the file writes it, in millimetres, as KiCad's nanometres."""
    return round(float(v) * 1_000_000)


def _xy(item: list, name: str) -> tuple[int, int]:
    f = child(item, name)
    if f is None or len(f) < 3:
        raise ValueError(f"A {item[0]} without its {name}.")
    return (nm(f[1]), nm(f[2]))


def _uuid(item: list) -> Optional[str]:
    f = child(item, "uuid") or child(item, "tstamp")
    return f[1] if f and len(f) > 1 else None


# --- the copper -------------------------------------------------------------------------------------------------------------


@dataclass(frozen=True)
class Track:
    start: tuple[int, int]
    end: tuple[int, int]
    width: int
    layer: str
    net: str
    mid: Optional[tuple[int, int]] = None  # an arc's middle point; None for a straight track

    @property
    def is_arc(self) -> bool:
        return self.mid is not None


@dataclass(frozen=True)
class Via:
    position: tuple[int, int]
    diameter: int
    drill: int
    layers: tuple[str, str]
    # "through", "blind", "buried" or "micro", as KiCad 10 writes the kind
    kind: str
    net: str
    free: bool = False


@dataclass(frozen=True)
class Zone:
    uuid: Optional[str]
    net: str
    layers: tuple[str, ...]
    teardrop: bool
    # the zone's own text: a zone the router added is created from it
    item: tuple = field(compare=False, hash=False, default=())
    rule_area: bool = field(compare=False, hash=False, default=False)
    # KiCad writes (fill yes …) for a zone it holds filled, (fill …) for one it doesn't
    filled: bool = field(compare=False, hash=False, default=False)
    # the zone's own text without its fill (and the fill's bookkeeping): what its fill was computed for (an edit since the send,
    # both texts written by the person's own KiCad)
    shape: tuple = field(compare=False, hash=False, default=())
    # what makes it that zone (its net, layers, priority and outline): what the router may not change. Compared between the
    # person's board and the routed one, which another KiCad 10.0.x wrote, so never by the settings' every token
    key: tuple = field(compare=False, hash=False, default=())


@dataclass
class Copper:
    """A board's copper and footprints, each copper item by its UUID (a key of its own where it has none)."""

    tracks: dict[str, Track] = field(default_factory=dict)
    vias: dict[str, Via] = field(default_factory=dict)
    zones: dict[str, Zone] = field(default_factory=dict)
    # length-tuning patterns by UUID, each as its own text (what it groups, and how)
    tuning_patterns: dict = field(default_factory=dict)
    # footprint UUID -> (its place x, y in nm and its angle in degrees, 0 up to 360)
    footprints: dict[str, tuple[int, int, float]] = field(default_factory=dict)
    # (footprint UUID, pad number) -> the pad's net name
    pad_nets: dict[tuple[str, str], str] = field(default_factory=dict)
    copper_layers: tuple[str, ...] = ()
    # every other top-level item (the outline and graphics, footprints whole with their pads and side, the layer set, the setup,
    # text, dimensions, groups, tuning patterns), as its own tokens, by its head: what a change since the send is looked for in
    others: Counter = field(default_factory=Counter)


_VIA_KINDS = {"blind", "buried", "micro"}


def _net_names(items: list[list]) -> dict[str, str]:
    """A KiCad 9 file's net table (net NUMBER "NAME"): numbers to names. KiCad 10 writes items' nets by name."""
    return {str(i[1]): (i[2] if len(i) > 2 else "") for i in items if i[0] == "net" and len(i) > 1}


def _net(item: list, names: dict[str, str]) -> str:
    f = child(item, "net")
    if not f or len(f) < 2:
        return ""
    if len(f) >= 3:
        return f[2]
    return names.get(f[1], f[1]) if f[1].isdigit() and f[1] in names else f[1]


# The heads compared as copper (Track, Via, Zone without its fill), never as text.
_COPPER = {"segment", "arc", "via", "zone"}
# The heads read into a Copper's own fields.
_READ = {"net", "segment", "arc", "via", "zone", "footprint", "generated", "layers"}


def read(text: str) -> Copper:
    """The copper of a .kicad_pcb's text, in one pass over it. Raises ValueError for a text that is not a KiCad board."""
    c = Copper()
    items = []
    for head, body in _items(text):
        if head not in _COPPER:
            # (every item but the copper, as its tokens joined: a multiset, so the order KiCad writes them in never counts)
            c.others[(head, " ".join(body))] += 1
        if head in _READ:
            items.append(_parsed(head, body))
    names = _net_names(items)
    for k, item in enumerate(items):
        head = item[0]
        key = _uuid(item) or f"{head}#{k}"
        if head in ("segment", "arc"):
            # (one with a mask opening names two: its copper layer, then the mask's)
            layer = child(item, "layer") or child(item, "layers")
            c.tracks[key] = Track(
                start=_xy(item, "start"),
                end=_xy(item, "end"),
                width=nm(child(item, "width")[1]),
                layer=layer[1] if layer else "",
                net=_net(item, names),
                mid=_xy(item, "mid") if head == "arc" else None,
            )
        elif head == "via":
            kind = next((x for x in item[1:] if isinstance(x, str) and x in _VIA_KINDS), "through")
            layers = child(item, "layers")
            free = child(item, "free")
            c.vias[key] = Via(
                position=_xy(item, "at"),
                diameter=nm(child(item, "size")[1]),
                drill=nm(child(item, "drill")[1]),
                layers=(layers[1], layers[2]) if layers and len(layers) >= 3 else ("F.Cu", "B.Cu"),
                kind=kind,
                net=_net(item, names),
                free=bool(free and len(free) > 1 and free[1] == "yes"),
            )
        elif head == "zone":
            layer = child(item, "layer")
            layers = child(item, "layers")
            c.zones[key] = Zone(
                uuid=_uuid(item),
                net=_net(item, names) or (child(item, "net_name") or ["", ""])[1],
                layers=tuple(layers[1:]) if layers else ((layer[1],) if layer else ()),
                teardrop=_is_teardrop(item),
                item=_freeze(item),
                shape=_shape(item),
                key=_zone_key(item, names),
                rule_area=child(item, "keepout") is not None,
                filled="yes" in (child(item, "fill") or ()),
            )
        elif head == "generated":
            kind = child(item, "type")
            if kind and kind[1] == "tuning_pattern":
                c.tuning_patterns[key] = _freeze(item)
        elif head == "footprint":
            place = _place(item)
            if place:
                c.footprints[key] = place
            for pad in item[1:]:
                if isinstance(pad, list) and pad and pad[0] == "pad" and len(pad) > 1:
                    c.pad_nets[(key, pad[1])] = _net(pad, names)
        elif head == "layers":
            c.copper_layers = tuple(x[1] for x in item[1:] if isinstance(x, list) and len(x) > 1 and str(x[1]).endswith(".Cu"))
    return c


def _place(footprint: list) -> Optional[tuple[int, int, float]]:
    """Where a footprint stands: KiCad 10 writes (at X Y ANGLE), the angle only where there is one; KiCad 11 writes
    (transform (translate X Y) (rotate ANGLE) …). One form for both, because the router hands a KiCad 11 board back as KiCad 10
    writes it: the open board's places are compared with that file's."""
    at = child(footprint, "at")
    if at:
        return (nm(at[1]), nm(at[2]), _degrees(at[3] if len(at) > 3 else "0"))
    transform = child(footprint, "transform")
    move = transform and child(transform, "translate")
    if not move:
        return None
    turn = child(transform, "rotate")
    return (nm(move[1]), nm(move[2]), _degrees(turn[1] if turn else "0"))


def _degrees(v: str) -> float:
    return round(float(v), 6) % 360


def _is_teardrop(zone: list) -> bool:
    """KiCad writes a teardrop as a zone with (attr (teardrop (type …)))."""
    attr = child(zone, "attr")
    return attr is not None and any(isinstance(x, list) and x and x[0] == "teardrop" for x in attr[1:])


# A zone's fill and what says whether it is filled: never part of what the zone is. (KiCad writes (fill yes …) for a filled zone,
# (fill …) for an unfilled one; the service refills every board it routes, and a person presses B.)
_FILL = ("filled_polygon", "filled_areas_thickness")


def _shape(zone: list) -> tuple:
    """A zone's own text without its fill: its outline, layers, net, priority and settings, what its fill is computed for."""
    out = []
    for x in zone:
        if isinstance(x, list) and x and x[0] in _FILL:
            continue
        if isinstance(x, list) and x and x[0] == "fill":
            x = [y for y in x if y != "yes"]
        out.append(x)
    return _freeze(out)


def _members(pattern: tuple) -> tuple:
    """A tuning pattern's members (the UUIDs of the tracks it groups), from its frozen text."""
    for x in pattern[1:]:
        if isinstance(x, tuple) and x and x[0] == "members":
            return tuple(sorted(x[1:]))
    return ()


def _outline_points(pts: list) -> tuple:
    """An outline's points in nm, an arc's start, middle and end included."""
    out = []
    for p in pts[1:]:
        if isinstance(p, list) and p and p[0] == "xy":
            out.append(("xy", nm(p[1]), nm(p[2])))
        elif isinstance(p, list) and p and p[0] == "arc":
            out.append(("arc", *(tuple(nm(v) for v in (child(p, k) or ["", "0", "0"])[1:3]) for k in ("start", "mid", "end"))))
    return tuple(out)


def _zone_key(zone: list, names: dict[str, str]) -> tuple:
    """A zone's net, layers, priority and outline (each polygon's points, in nm): what makes it that zone."""
    layer = child(zone, "layer")
    layers = child(zone, "layers")
    priority = child(zone, "priority")
    outline = tuple(
        _outline_points(child(poly, "pts") or []) for poly in zone[1:] if isinstance(poly, list) and poly and poly[0] == "polygon"
    )
    return (
        _net(zone, names) or (child(zone, "net_name") or ["", ""])[1],
        tuple(layers[1:]) if layers else ((layer[1],) if layer else ()),
        priority[1] if priority and len(priority) > 1 else "0",
        outline,
    )


def _freeze(x):
    return tuple(_freeze(y) for y in x) if isinstance(x, list) else x


# --- what the router did ----------------------------------------------------------------------------------------------------


@dataclass
class Change:
    """What the router did to the board it was sent, as copper to remove from and add to the open board."""

    remove_tracks: list[str] = field(default_factory=list)
    remove_vias: list[str] = field(default_factory=list)
    remove_zones: list[str] = field(default_factory=list)
    add_tracks: list[Track] = field(default_factory=list)
    add_vias: list[Via] = field(default_factory=list)
    add_zones: list[Zone] = field(default_factory=list)
    # length-tuning patterns the router added: their tracks are added, the pattern that groups them is not (KiCad's API cannot
    # make one), and the result says so
    tuning_patterns_added: int = 0
    # the board's own length-tuning patterns whose tracks the router replaced: removed with them (by UUID), never left grouping
    # tracks that are gone
    remove_patterns: list[str] = field(default_factory=list)
    # the tracks and vias such a pattern groups that the router kept, for a KiCad that takes a pattern off only with all of its
    # copper (apply.UNTUNES_SINCE): there they are removed with the rest and laid again as they were
    kept_in_patterns: dict = field(default_factory=dict)
    # zones Apply removes and adds (never a teardrop: `teardrops`), said beside Apply
    zones_removed: int = 0
    # The board sent or the routed one has teardrops. They are KiCad's own copper, drawn from each pad's and via's teardrop
    # setting: KiCad rebuilds them all whenever it fills the board's zones (ZONE_FILLER_TOOL::FillAllZones calls the teardrop
    # manager's full update first, KiCad 10.0), and its API makes none. So Apply neither removes nor makes one, and asks for
    # that refill.
    teardrops: bool = False
    # reasons the change cannot be applied as the router made it; Apply refuses with these
    refusals: list[str] = field(default_factory=list)
    # `refill`: zones stay on the board, so Apply asks KiCad to refill them after the commit, which KiCad makes an Undo step of its own.
    # (The routed board's own fills set in the commit were one Undo, measured, but KiCad then counted the board's zone-joined
    # connections as unrouted until DRC ran: its connectivity isn't rebuilt for fills set through the API.)
    refill: bool = False
    zones_after: int = 0

    @property
    def undo_steps(self) -> int:
        """How many Undos take Apply back: one, or two where KiCad's refill follows the commit. (One more where an earlier KiCad's
        zone fills have to go first: apply.KEEPS_VIA_NETS_SINCE.)"""
        return 2 if self.refill else 1


def change(sent: Copper, routed: Copper) -> Change:
    """The router's change to the board it was sent: copper in the sent board and not in the routed one is removed, copper in
    the routed board and not in the sent one is added (an item the router kept, the same UUID in both, is left alone, so a
    result that kept the board's own copper applies with no special case). Refused where the router changed anything but
    copper: a footprint's place or a pad's net."""
    ch = Change()
    for key, t in sent.tracks.items():
        if routed.tracks.get(key) != t:
            ch.remove_tracks.append(key)
    for key, v in sent.vias.items():
        if routed.vias.get(key) != v:
            ch.remove_vias.append(key)
    # (teardrops are left to KiCad's refill, Change.teardrops. The router's service writes the routed board without the board's
    # teardrops and KiCad redraws them at its check under new UUIDs: read as zones taken out and added, they refused Apply on
    # every board that has teardrops)
    for key, z in sent.zones.items():
        if key not in routed.zones and not z.teardrop:
            ch.remove_zones.append(key)
    ch.add_tracks = [t for key, t in routed.tracks.items() if sent.tracks.get(key) != t]
    ch.add_vias = [v for key, v in routed.vias.items() if sent.vias.get(key) != v]
    ch.add_zones = [z for key, z in routed.zones.items() if key not in sent.zones and not z.teardrop]
    ch.teardrops = any(z.teardrop for z in sent.zones.values()) or any(z.teardrop for z in routed.zones.values())
    # (a pattern the router rewrote under the same UUID is the old one removed and a new one the API can't make: said as added)
    # (compared by what it groups, its members: the two texts are written by two KiCads, which may word a setting otherwise)
    rewritten = {
        k for k, t in sent.tuning_patterns.items() if k in routed.tuning_patterns and _members(routed.tuning_patterns[k]) != _members(t)
    }
    ch.tuning_patterns_added = len(set(routed.tuning_patterns) - set(sent.tuning_patterns)) + len(rewritten)
    ch.remove_patterns = sorted((set(sent.tuning_patterns) - set(routed.tuning_patterns)) | rewritten)
    removed = {*ch.remove_tracks, *ch.remove_vias}
    grouped = {m for k in ch.remove_patterns for m in _members(sent.tuning_patterns[k])}
    ch.kept_in_patterns = {k: x for k, x in {**sent.tracks, **sent.vias}.items() if k in grouped and k not in removed}
    ch.zones_removed = len(ch.remove_zones)
    # (a zone the router kept but changed, its outline or settings: Apply doesn't make that change, and says so)
    reshaped = [k for k, z in sent.zones.items() if not z.teardrop and k in routed.zones and routed.zones[k].key != z.key]
    if reshaped:
        ch.refusals.append(
            f"The router changed {len(reshaped)} of the board's zones, which this plugin doesn't apply. "
            "Open the result page and download the routed board instead."
        )
    # the zones on the open board after Apply: KiCad refills them after the commit, and redraws the teardrops with them
    staying = [z for key, z in routed.zones.items() if not z.rule_area and not z.teardrop]
    ch.zones_after = len(staying)
    ch.refill = bool(staying) or ch.teardrops
    # (the routed board is the sent board with new copper: the same footprints and pads, every one. One missing or added means it
    # is not that board, or not all of it, and its copper is never laid in its place)
    missing = len(set(sent.footprints) - set(routed.footprints)) + len(set(sent.pad_nets) - set(routed.pad_nets))
    extra = len(set(routed.footprints) - set(sent.footprints)) + len(set(routed.pad_nets) - set(sent.pad_nets))
    if missing or extra:
        ch.refusals.append(
            f"The routed board is not the board that was sent ({missing:,} footprints or pads missing, {extra:,} added), so nothing is "
            "changed. Open the result page, and send the board again if it looks wrong there."
        )
    moved = [k for k, at in sent.footprints.items() if k in routed.footprints and routed.footprints[k] != at]
    if moved:
        ch.refusals.append(
            f"The router moved {len(moved)} footprint{'s' if len(moved) != 1 else ''}, which it never does to a board it is sent. "
            "Open the result page and download the routed board instead."
        )
    renetted = [k for k, n in sent.pad_nets.items() if k in routed.pad_nets and routed.pad_nets[k] != n]
    if renetted:
        ch.refusals.append(
            f"The routed board changes the net of {len(renetted)} pad{'s' if len(renetted) != 1 else ''}, "
            "which this plugin cannot apply as one undo step. "
            "Open the result page and download the routed board instead."
        )
    return ch


def changed_since(sent: Copper, now: Copper) -> list[str]:
    """How the open board differs from the board that was sent, in words, or [] when it does not (its footprints, pads' nets
    and copper): applying over a board changed since would lay copper the router never checked against it."""
    out = []
    moved = sum(1 for k, at in sent.footprints.items() if now.footprints.get(k) != at)
    added = sum(1 for k in now.footprints if k not in sent.footprints)
    if moved or added:
        out.append(f"{moved + added} footprint{'s' if moved + added != 1 else ''} moved, added or removed")
    if sum(1 for k, n in sent.pad_nets.items() if now.pad_nets.get(k) != n) or len(now.pad_nets) != len(sent.pad_nets):
        out.append("pads' nets changed")
    if now.tracks != sent.tracks or now.vias != sent.vias:
        out.append("tracks or vias changed")
    # (teardrops apart: KiCad redraws them under new UUIDs at any fill, a B pressed while the board routes, and Apply's own
    # refill redraws them again; read as zones, that press refused Apply with "zones added or removed")
    sent_zones = {k: z for k, z in sent.zones.items() if not z.teardrop}
    now_zones = {k: z for k, z in now.zones.items() if not z.teardrop}
    if set(now_zones) != set(sent_zones):
        out.append("zones added or removed")
    elif any(now_zones[k].shape != z.shape for k, z in sent_zones.items()):
        # (a zone's outline, layers, net, priority or settings: the routed board's fill was computed for the zone as sent)
        out.append("a zone changed")
    # (everything else, as its own text: the outline and graphics, a footprint's pads, side or text, the layer set, the setup)
    heads = sorted({h for h, _ in (now.others - sent.others) + (sent.others - now.others)})
    named = {
        "footprint": "a footprint's pads, side or fields",
        "layers": "the layer set",
        "setup": "the board's setup",
        "general": "the board's thickness",
    }
    said = []
    for h in heads:
        if h == "footprint" and out and out[0].endswith("moved, added or removed"):
            continue
        word = named.get(h) or (
            "the outline or graphics" if h.startswith("gr_") else "length-tuning patterns" if h == "generated" else "other items"
        )
        if word not in said:
            said.append(word)
    out.extend(said)
    return out
