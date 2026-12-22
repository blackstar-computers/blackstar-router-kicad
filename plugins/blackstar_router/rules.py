"""The board's rules as its project's files give them, for the notice's list before a board is sent: each net class with its
sizes and how many of the open board's nets are in it, the board's minimums, and how many custom rules it has. Read from the
very bytes the plugin is about to send (the .kicad_pro and .kicad_dru), so the list is of what the router gets, not of what
KiCad holds unsaved.

A net's classes are found as KiCad finds them, and as the router's reader does: every class a label gives it
(netclass_assignments) and every class one of whose patterns matches its full name, Default where none. A pattern matches as a
wildcard (* and ?) over the whole name, or as a regular expression found at the name's start. A project older than KiCad 9
lists a class's nets in the class itself, and those are read as its patterns.
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass, field, replace
from typing import Any, Callable, Optional

# A class's sizes where neither it nor the project's Default sets one, and the board's minimums where the project sets none:
# KiCad's own, which a board sent with no project file is routed under (mm).
DEFAULT_CLASS = {"clearance": 0.2, "track_width": 0.25, "via_diameter": 0.8, "via_drill": 0.4}
DEFAULT_MINIMUMS = {
    "min_clearance": 0.0,
    "min_track_width": 0.2,
    "min_via_diameter": 0.5,
    "min_through_hole_diameter": 0.3,
    "min_hole_clearance": 0.25,
    "min_hole_to_hole": 0.25,
    "min_copper_edge_clearance": 0.5,
}
DEFAULT = "Default"


@dataclass
class NetClass:
    name: str
    track: float
    clearance: float
    via: float
    drill: float
    # (a differential pair's width and gap, only where the class sets them itself)
    pair_width: Optional[float] = None
    pair_gap: Optional[float] = None
    # whether it sets pair sizes that are not Default's (in Rules.of_net alone)
    own_pair: bool = False
    # how many of the open board's nets are in it; None where KiCad couldn't list the board's nets
    nets: Optional[int] = None


@dataclass
class Rules:
    # (Default first, then the project's own order)
    classes: list = field(default_factory=list)
    # the board's minimums by the project file's own names (DEFAULT_MINIMUMS' keys)
    minimums: dict = field(default_factory=dict)
    # how many rules the .kicad_dru holds
    custom: int = 0
    # whether one of them sets a track's width or a pair's gap
    custom_sizes: bool = False
    # nets in more than one class: each takes each size from the first of its classes, by priority, that sets it
    shared: int = 0
    # whether a project file was read (else these are KiCad's defaults)
    from_project: bool = False
    # each net's sizes as it takes them (a NetClass: of its one class, or put together from several, named by them), and each
    # class's impedance profile, where the project gives it one that names its impedance (KiCad 10): ohms
    of_net: dict = field(default_factory=dict)
    ohms: dict = field(default_factory=dict)


def _number(v: Any) -> Optional[float]:
    return float(v) if isinstance(v, (int, float)) and not isinstance(v, bool) else None


def _matcher(pattern: str) -> Callable[[str], bool]:
    """Whether a net's full name matches one pattern of a net class, as KiCad matches it."""
    wild = re.compile("".join(".*" if ch == "*" else "." if ch == "?" else re.escape(ch) for ch in pattern))
    try:
        found = re.compile(f"{'' if pattern.startswith('^') else '^'}{pattern}{'' if pattern.endswith('$') else '$'}")
    except re.error:
        found = None

    def matches(net: str) -> bool:
        if wild.fullmatch(net):
            return True
        m = found.search(net) if found else None
        return m is not None and m.start() == 0

    return matches


def _profile_ohms(project: dict, raw: list) -> dict:
    """The impedance each net class's KiCad 10 tuning profile is made for, by class: only where the project says one."""
    block = project.get("tuning_profiles")
    listed = block.get("tuning_profiles_impedance_geometric") if isinstance(block, dict) else None
    aims = {}
    for t in listed if isinstance(listed, list) else []:
        if isinstance(t, dict) and isinstance(t.get("profile_name"), str) and (_number(t.get("target_impedance")) or 0) > 0:
            aims[t["profile_name"]] = _number(t["target_impedance"])
    return {c["name"]: aims[c["tuning_profile"]] for c in raw if isinstance(c.get("tuning_profile"), str) and c["tuning_profile"] in aims}


def custom_rules(dru: Optional[bytes]) -> "tuple[int, bool]":
    """How many rules a .kicad_dru holds, its `(rule …)` forms, comments aside; and whether one sets a track's width or a
    pair's gap."""
    text = re.sub(r"#.*$", "", (dru or b"").decode("utf-8", "replace"), flags=re.MULTILINE)
    return len(re.findall(r"\(\s*rule\s", text)), bool(re.search(r"\(\s*constraint\s+(?:track_width|diff_pair_gap)\b", text))


def read(pro: Optional[bytes], dru: Optional[bytes], nets: Optional[list]) -> Optional[Rules]:
    """The rules of a board sent with these project files (`pro` and `dru`: their bytes, None for one not sent) and with these
    net names (None where they aren't known: then no class says how many nets it has). None where the project file isn't one
    KiCad would read (not JSON, or not an object): nothing is listed of a file whose rules can't be told."""
    project: dict = {}
    if pro is not None:
        try:
            project = json.loads(pro.decode("utf-8"))
        except (UnicodeDecodeError, ValueError):
            return None
        if not isinstance(project, dict):
            return None
    board = project.get("board")
    settings = board.get("design_settings") if isinstance(board, dict) else None
    given = settings.get("rules") if isinstance(settings, dict) else None
    given = given if isinstance(given, dict) else {}
    ns = project.get("net_settings")
    ns = ns if isinstance(ns, dict) else {}
    listed_classes = ns.get("classes") if isinstance(ns.get("classes"), list) else []
    raw = [c for c in listed_classes if isinstance(c, dict) and isinstance(c.get("name"), str)]
    default = next((c for c in raw if c["name"] == DEFAULT), {})

    def size(c: dict, key: str) -> float:
        own, fallback = _number(c.get(key)), _number(default.get(key))
        return own if own is not None else fallback if fallback is not None else DEFAULT_CLASS[key]

    def made(c: dict, name: str) -> NetClass:
        return NetClass(
            name=name,
            track=size(c, "track_width"),
            clearance=size(c, "clearance"),
            via=size(c, "via_diameter"),
            drill=size(c, "via_drill"),
            pair_width=_number(c.get("diff_pair_width")),
            pair_gap=_number(c.get("diff_pair_gap")),
        )

    custom, custom_sizes = custom_rules(dru)
    classes = {DEFAULT: made(default, DEFAULT)}
    for c in raw:
        classes.setdefault(c["name"], made(c, c["name"]))
    out = Rules(
        classes=list(classes.values()),
        minimums={k: (_number(given.get(k)) if _number(given.get(k)) is not None else v) for k, v in DEFAULT_MINIMUMS.items()},
        custom=custom,
        custom_sizes=custom_sizes,
        from_project=pro is not None,
        ohms=_profile_ohms(project, raw),
    )
    if nets is None:
        return out
    meta = ns.get("meta")
    version = meta.get("version") if isinstance(meta, dict) and isinstance(meta.get("version"), int) else 0
    if version < 3:
        listed = [(n, c["name"]) for c in raw if isinstance(c.get("nets"), list) for n in c["nets"] if isinstance(n, str)]
    else:
        given_patterns = ns.get("netclass_patterns") if isinstance(ns.get("netclass_patterns"), list) else []
        listed = [
            (p["pattern"], p["netclass"])
            for p in given_patterns
            if isinstance(p, dict) and isinstance(p.get("pattern"), str) and isinstance(p.get("netclass"), str)
        ]
    patterns = [(name, _matcher(pattern)) for pattern, name in listed]
    assigned = ns.get("netclass_assignments") if isinstance(ns.get("netclass_assignments"), dict) else {}
    for c in out.classes:
        c.nets = 0
    # (the order a net in several classes takes its sizes in: the lowest priority number first, Default last; a project older
    # than KiCad 9 has its classes in that order)
    given_by = {c["name"]: c for c in raw}

    def rank(name: str) -> tuple:
        if name == DEFAULT:
            return (2, 0, name)
        at = _number(given_by.get(name, {}).get("priority"))
        return (1, [c["name"] for c in raw].index(name) if version < 4 else at if at is not None else -1, name)

    together: dict = {}
    whole: dict = {}
    usual_pair = (classes[DEFAULT].pair_width, classes[DEFAULT].pair_gap)
    for net in sorted({n for n in nets if isinstance(n, str) and n}):
        label = assigned.get(net)
        names = {n for n in (label if isinstance(label, list) else [label]) if isinstance(n, str) and n}
        names.update(name for name, matches in patterns if matches(net))
        # (a class the project doesn't define sets no size: the net's sizes are then Default's)
        mine = [classes[n] for n in sorted(names) if n in classes]
        if not mine:
            mine = [classes[DEFAULT]]
        for c in mine:
            c.nets += 1
        out.shared += len(mine) > 1
        key = tuple(sorted((c.name for c in mine), key=rank))
        if len(key) > 1 and key not in together:
            # (each size from the first class that sets it itself)
            sizes = {k: next((given_by[n][k] for n in key if _number(given_by.get(n, {}).get(k)) is not None), None)
                     for k in ("track_width", "clearance", "via_diameter", "via_drill", "diff_pair_width", "diff_pair_gap")}
            together[key] = made({k: v for k, v in sizes.items() if v is not None}, ",".join(key))
        sizes = together[key] if len(key) > 1 else mine[0]
        # (a class that sets no pair sizes of its own takes the project's Default's)
        out.of_net[net] = whole.setdefault(sizes.name, replace(
            sizes,
            own_pair=sizes.name != DEFAULT and (sizes.pair_width, sizes.pair_gap) not in ((None, None), usual_pair),
            pair_width=sizes.pair_width if sizes.pair_width is not None else usual_pair[0],
            pair_gap=sizes.pair_gap if sizes.pair_gap is not None else usual_pair[1],
        ))
    return out
