"""The board's signals that are laid to an impedance, for the notice: its differential pairs, and the tracks its project names an
impedance for; what each comes to on the board's stackup by the rules as they are; and, where the person picks an impedance,
the track width and gap that give it on each layer, as KiCad custom rules for the copy of the board the router gets.

Pairs are KiCad's, which are the router's: two nets named alike but for a P and an N, or a + and a -, at the end, digits and
underscores past it allowed. A supply named that way (BATT+ and BATT-) is no pair.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Optional

from . import impedance
from .rules import Rules
from .stackup import Stackup

# A pair's sizes where no class sets them: KiCad's own.
PAIR_WIDTH, PAIR_GAP = 0.2, 0.25
# The impedances offered for a pair and for a single track, and the widest track laid for one (mm): past it, on a board whose
# plane is far below, the width would be no track any more.
PAIR_OHMS = (80, 85, 90, 95, 100, 110, 120)
SINGLE_OHMS = (40, 45, 50, 55, 60, 75)
WIDEST, WIDEST_PAIR = 1.2, 0.8
# What an interface's pairs are usually laid to, by a word in their nets' or their class's name; None where interfaces differ.
USUAL = (
    ("USB", r"USB|SS_?[TR]X", 90),
    ("PCI Express", r"PCI_?E|PE[TR]X?[PN]?\d|PERST", 85),
    ("HDMI", r"HDMI|TMDS", 100),
    ("MIPI", r"MIPI|CSI|DSI|D_?PHY", 100),
    ("Ethernet", r"ETH|ENET|MDI|RJ45|TRD\d", 100),
    ("LVDS", r"LVDS", 100),
    ("SATA", r"SATA", 100),
    ("CAN", r"(?<![A-Z])CAN(?![A-Z])", 120),
    ("RS-485", r"RS_?485", 120),
)
_SUPPLY_CLASS = re.compile(r"vin(?![a-z0-9_])|power|pwr|supply|vbat|batt|vbus|vcc|vdd", re.I)
_SUPPLY_NAME = re.compile(r"(?:vcc|vdd|vee|vss|vin|vout|vbat|vbus|vsys|vref|vsup|bat|pwr|power|supply|gnd|\d+v)", re.I)
# A radio's or an antenna's track by its name, and what such a name ends in when the net is only its switch, supply or fuse.
_RADIO = re.compile(r"(?:^|[/_.\- ])(?:ANT|RF)\d*(?=$|[/_.\- ])", re.I)
_NO_RADIO = re.compile(r"(?:^|[/_.\- ])(?:EN|SEL|CTRL|CTL|CS|RST|INT|IRQ|DET|FUSE|GND|SW|PWR|VDD|VCC|\d+V\d*)(?=$|[/_.\- ])", re.I)
# What a net's name can't have to be named in a custom rule's condition: its quotes, and what it takes for "any letters".
_UNNAMEABLE = re.compile(r"['\"\\*?]")
_CLASS_OHMS = re.compile(r"(?<!\d)(\d{2,3})[ _\-]?(?:R|OHMS?|Ω)(?![A-Z0-9])|(?:RF|Z0?|SE|DIFF|DP|IMP)[ _\-]?(\d{2,3})(?!\d)", re.I)


@dataclass
class Group:
    """Signals picked together: their name for a person, the nets (a pair's two together), and what they are laid to."""

    label: str
    nets: list
    pair: bool
    # the sizes its nets take by the rules (rules.NetClass)
    sizes: object
    # the impedance the project itself names for them, and the one such an interface usually has: ohms, or None
    declared: Optional[int] = None
    usual: Optional[int] = None

    @property
    def names(self) -> list:
        return [n for nets in self.nets for n in nets]


@dataclass
class Found:
    groups: list = field(default_factory=list)
    # two nets a person would take for a pair and KiCad does not (USB_DP and USB_DM): they are routed as two tracks
    not_paired: list = field(default_factory=list)


def polarity(name: str) -> "Optional[tuple[int, str]]":
    """KiCad's own reading of a pair's net name: (1 for P or -1 for N, its partner's name), or None."""
    end = len(name.rstrip("0123456789_")) - 1
    if end < 0 or name[end] not in "+-PN":
        return None
    return (1 if name[end] in "+P" else -1, name[:end] + {"+": "-", "-": "+", "P": "N", "N": "P"}[name[end]] + name[end + 1 :])


def _base(name: str) -> str:
    """A pair's name without its polarity and what follows: USB_D for USB_D+, /Lane0 for /Lane0_P."""
    end = len(name.rstrip("0123456789_")) - 1
    return name[:end].rstrip("_") or name


def class_ohms(name: str) -> Optional[int]:
    """The impedance a net class's name says: 90 for USB3_90R, 50 for RF50; None where it says none."""
    m = _CLASS_OHMS.search(name)
    ohms = int(m.group(1) or m.group(2)) if m else 0
    return ohms if 25 <= ohms <= 150 else None


def _supply(name: str, sizes, zoned: set) -> bool:
    leaf = name.rsplit("/", 1)[-1].lstrip("+-")
    wide = sizes.track > 2 * (sizes.pair_width or sizes.track) and not sizes.own_pair
    return name in zoned or bool(_SUPPLY_CLASS.search(sizes.name)) or not leaf or bool(_SUPPLY_NAME.match(leaf)) or wide


def _interface(*names: str) -> "tuple[Optional[str], Optional[int]]":
    text = " ".join(names).upper()
    return next(((label, ohms) for label, words, ohms in USUAL if re.search(words, text)), (None, None))


def find(rules: Rules, zoned: Optional[set] = None) -> Found:
    """The board's controlled signals, by its rules' nets (`rules.of_net`) and the nets that have a pour (`zoned`). A net no
    custom rule can name is left out: a pick could not reach it, or would reach others with it."""
    zoned = zoned or set()
    nets = sorted(n for n in rules.of_net if not _UNNAMEABLE.search(n))
    out, groups, paired = Found(), {}, set()

    def put(key: tuple, label: str, nets: tuple, pair: bool, sizes, declared, usual):
        g = groups.setdefault(key, Group(label, [], pair, sizes, declared, usual))
        g.nets.append(nets)

    for name in nets:
        read = polarity(name)
        if read is None or read[0] != 1 or read[1] not in rules.of_net:
            continue
        other, sizes = read[1], rules.of_net[name]
        if any(_supply(n, rules.of_net[n], zoned) for n in (name, other)):
            continue
        paired.update((name, other))
        said = round(rules.ohms[sizes.name]) if sizes.name in rules.ohms else class_ohms(sizes.name)
        interface, usual = _interface(name, sizes.name)
        # (a low figure on a pair's class is each track's own: RF50 says nothing of the pair)
        said = said if said and said > 75 else None
        # (an interface's pairs of one class go together, and Default's others by their name less its number: LANE0 and LANE1)
        label = interface or (_base(name).rsplit("/", 1)[-1].rstrip("0123456789_") or name if sizes.name == "Default" else sizes.name)
        put((interface or label, sizes.name, True), label, (name, other), True, sizes, said, usual)
    for name in nets:
        if name in paired:
            continue
        other = re.sub(r"(D[_\-]?)P(\d*)$", r"\1M\2", name)
        if other != name and other in rules.of_net:
            out.not_paired.append((name, other))
        sizes = rules.of_net[name]
        said = round(rules.ohms[sizes.name]) if sizes.name in rules.ohms else class_ohms(sizes.name)
        if _supply(name, sizes, zoned) or (said and said > 75):
            continue
        if said:
            put((sizes.name, sizes.name, False), sizes.name, (name,), False, sizes, said, said)
        elif _RADIO.search(name) and not _NO_RADIO.search(name):
            put(("RF", sizes.name, False), "RF, antenna", (name,), False, sizes, None, 50)
    # (one pair of an interface is named by its nets: "USB_D" says more than "USB")
    for g in groups.values():
        if g.pair and len(g.nets) == 1:
            g.label = _base(g.nets[0][0]).rsplit("/", 1)[-1] or g.label
    # (an interface in several classes: its groups by their classes' names)
    labels = [g.label for g in groups.values()]
    for g in groups.values():
        if labels.count(g.label) > 1 and g.sizes.name != "Default":
            g.label = g.sizes.name
    out.groups = sorted(groups.values(), key=lambda g: (not g.pair, -len(g.nets), g.label))
    return out


def own_sizes(g: Group) -> tuple:
    """The (track width, gap or None) the group takes by its rules."""
    return (g.sizes.pair_width or PAIR_WIDTH, g.sizes.pair_gap or PAIR_GAP) if g.pair else (g.sizes.track, None)


def now(g: Group, stack: Stackup) -> Optional[float]:
    """What the group comes to by its rules as they are, on the top layer: ohms, or None where no plane is near, or its class
    sets no width."""
    line, (width, gap) = stack.line(0), own_sizes(g)
    return line.ohms(width, gap) if line is not None and width > 0 else None


def sizes_for(g: Group, ohms: float, stack: Stackup, minimums: dict) -> dict:
    """The (track width, gap or None) that give the group `ohms`, by layer name: every signal layer where some width between the
    board's least and the widest a track is laid does, at the group's own gap where that works, else the nearest that does."""
    least = max(minimums["min_track_width"], 0.05)
    out = {}
    for i in stack.signal_layers():
        line = stack.line(i)
        if line is None:
            continue
        if not g.pair:
            w = impedance.width_for(line.ohms, ohms, least, WIDEST)
            if w is not None:
                out[stack.copper[i].name] = (round(w, 3), None)
            continue
        # (never nearer than the two nets' own clearance, which KiCad's check holds them to)
        floor = max(g.sizes.clearance, minimums["min_clearance"], 0.075)
        own = max(g.sizes.pair_gap or PAIR_GAP, floor)
        gaps = [own, *sorted((own * k for k in (0.8, 0.65, 0.5, 1.25, 1.5, 2.0)), key=lambda x: abs(x - own))]
        for gap in (round(x, 3) for x in gaps if x >= floor - 1e-9):
            w = impedance.width_for(lambda x, gap=gap, line=line: line.ohms(x, gap), ohms, least, WIDEST_PAIR)
            if w is not None:
                out[stack.copper[i].name] = (round(w, 3), gap)
                break
    return out


def custom_rules(picks: list, stack: Stackup, minimums: dict, own: Optional[bytes], laid: frozenset = frozenset()) -> Optional[bytes]:
    """The .kicad_dru to send: the board's own (`own`, or None), with the picked impedances ([(group, ohms), …]) as rules after it,
    where KiCad gives the last rule that matches the say. A picked net gets its width and gap on each layer that reaches the
    impedance, and no track on any other layer: a track there would be laid at another impedance. `laid`: the nets whose own
    tracks stay on the board; they, and a pair with one of them, keep their rules, which those tracks were laid by. None where
    nothing is left to pick for."""
    lines = []
    for g, ohms in picks:
        names = [n for nets in g.nets if not laid.intersection(nets) for n in nets]
        sizes = sizes_for(g, ohms, stack, minimums)
        if not names or not sizes:
            continue
        which = " || ".join(f"A.NetName == '{n}'" for n in names)
        said = re.sub(r"[^A-Za-z0-9 _.+\-]", " ", g.label)
        for layer, (width, gap) in sizes.items():
            least = min(max(minimums["min_track_width"], 0.05), width)
            parts = [f"(constraint track_width (min {least:g}mm) (opt {width:g}mm) (max {width:g}mm))"]
            if gap is not None:
                parts.append(f"(constraint diff_pair_gap (min {max(g.sizes.clearance, minimums['min_clearance']):g}mm) (opt {gap:g}mm))")
            for n, part in enumerate(parts):
                lines.append(
                    f'(rule "Picked in Blackstar Router: {said} {ohms:g} ohm {layer}{" gap" if n else ""}"\n'
                    f'  (layer "{layer}")\n  (condition "{which}")\n  {part})'
                )
        for layer in (c.name for c in stack.copper if c.name not in sizes):
            lines.append(
                f'(rule "Picked in Blackstar Router: {said} not on {layer}"\n'
                f'  (layer "{layer}")\n  (condition "{which}")\n  (constraint disallow track))'
            )
    if not lines:
        return None
    before = own.decode("utf-8", "replace").rstrip() if own and own.strip() else "(version 1)"
    return (before + "\n\n" + "\n".join(lines) + "\n").encode("utf-8")
