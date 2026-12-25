"""Apply in a real KiCad, on three boards (BOARDS): one with a zone of every kind of setting, one with none, to which the router adds
one, and one with teardrops alone. What the stand-in of test_apply.py can't show. By hand, with Docker, for each KiCad named (a tag of
KiCad's own image, https://hub.docker.com/r/kicad/kicad):

    python tests/in_kicad.py 10.0.2 10.0.6 11.0.0-rc1

It guards what a person's board keeps: every zone's text without its fill, read from the file KiCad saves before Apply and after,
is the same, and so is all else but the copper the router changed; every zone is filled; and the Undos Apply counts give the board's
text as it was. Breaks if Apply sends KiCad a zone it answers with a setting lost (before 10.0.7: rounded or chamfered corners; in every
KiCad 10 tried: a lock, a smoothed hatch), if it leaves a zone without its fill, if a track it lays again loses its lock or its mask
opening, if a via lands on another net, if an Apply refused half way leaves anything of it behind, if an Undo it counts isn't there (the
last one then takes the person's own last edit), or if zones left empty by a Cancel in KiCad's fill window are said to be filled. Exit 1 then.
"""

from __future__ import annotations

import os
import subprocess
import sys
import time

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
# KiCad 10 answers its API from the board editor's window, so that one needs a display; KiCad 11 has a server without one, which has no Undo.
IMAGE = """FROM kicad/kicad:{tag}
USER root
RUN apt-get update -qq && apt-get install -y -qq --no-install-recommends python3-pip xvfb openbox dbus-x11 > /dev/null
COPY requirements.txt /requirements.txt
RUN python3 -m pip install -q --break-system-packages --target /py -r /requirements.txt
"""
OPEN = {
    "10": "(Xvfb :9 -screen 0 1600x1000x24 & sleep 1; openbox & dbus-run-session -- pcbnew /w/board.kicad_pcb) > /w/kicad.log 2>&1 &",
    "11": "mkdir -p /tmp/kicad; kicad-cli api-server --socket /tmp/kicad/api.sock /w/board.kicad_pcb > /w/kicad.log 2>&1 &",
}
RUN = """set -e; export HOME=/tmp/h DISPLAY=:9 PYTHONDONTWRITEBYTECODE=1 PYTHONPATH=/py KICAD_API_SOCKET=ipc:///tmp/kicad/api.sock
s=$HOME/.config/kicad/{major}.0; mkdir -p /w $s; cd $s; for k in fp_lib sym_lib design_block_lib; do echo "($k""_table (version 7))" > $(echo $k | tr _ -)-table; done
echo '{{"api": {{"enable_server": true}}, "do_not_show_again": {{"data_collection_prompt": true, "update_check_prompt": true}}, "system": {{"first_run_shown": true}}}}' > kicad_common.json
for b in board routed; do python3 /plugin/tests/in_kicad.py --$b {board} > /w/$b.kicad_pcb; kicad-cli pcb drc --refill-zones --save-board -o /w/drc.txt /w/$b.kicad_pcb > /dev/null; done
{open}
python3 /plugin/tests/in_kicad.py --inside {board}"""
BOARDS = ("zones", "no-zone", "teardrops")


def uuid(n: int) -> str:
    return f"00000000-0000-4000-8000-{n:012d}"


def zone(n: int, name: str, x: float, y: float, fill="", net="GND", layers='(layer "F.Cu")', first="", hatch="edge 0.5", pads="", polygons="") -> str:
    square = f"(polygon (pts (xy {x} {y}) (xy {x + 8} {y}) (xy {x + 8} {y + 8}) (xy {x} {y + 8})))"
    return (
        f'(zone {first} (net "{net}") {layers} (uuid "{uuid(n)}") (name "{name}") (hatch {hatch}) (connect_pads {pads} (clearance 0.2)) (min_thickness 0.25) '
        f"(fill yes (thermal_gap 0.3) (thermal_bridge_width 0.4) {fill}) {polygons or square})"
    )


def made(routed: bool, which: str) -> str:
    """The board as sent, or as the router would hand it back: a track of a tuning pattern gone, one laid, a via laid in each of two fills;
    and a plane on the board that has no zone."""
    both, back = '(layers "F.Cu" "B.Cu")', '(layer "B.Cu")'
    hatched = "(mode hatch) (hatch_thickness 0.5) (hatch_gap 0.8) (hatch_orientation 30)"
    hole = "(polygon (pts (xy 42 14) (xy 50 14) (xy 50 22) (xy 42 22))) (polygon (pts (xy 44 16) (xy 48 16) (xy 48 20) (xy 44 20)))"
    arc = "(polygon (pts (xy 32 14) (xy 40 14) (arc (start 40 14) (mid 42 18) (end 40 22)) (xy 32 22)))"
    no_tracks = "(keepout (tracks not_allowed) (vias allowed) (pads allowed) (copperpour not_allowed) (footprints allowed))"
    zones = [
        zone(1, "rounded", 2, 2, "(smoothing fillet) (radius 1.5)"),
        zone(2, "chamfered", 12, 2, "(smoothing chamfer) (radius 1)"),
        zone(3, "locked", 22, 2, first="(locked yes)"),
        zone(4, "grouped", 32, 2),
        zone(5, "smoothed hatch", 42, 2, f"{hatched} (hatch_smoothing_level 2) (hatch_smoothing_value 0.2)"),
        zone(6, "hatch", 52, 2, f"{hatched} (hatch_border_algorithm hatch_thickness) (hatch_min_hole_area 0.3)"),
        zone(7, "plain", 62, 2),
        zone(8, "islands by area", 2, 14, "(island_removal_mode 2) (island_area_min 5)", "VCC", both, pads="yes"),
        zone(9, "islands kept", 12, 14, "(island_removal_mode 1)", "VCC", back, hatch="full 0.7", pads="no"),
        zone(10, "arc", 32, 14, "", "VCC", back, hatch="none 0.5", pads="thru_hole_only", polygons=arc),
        zone(11, "hole", 42, 14, "", "VCC", back, polygons=hole),
        zone(12, "hatch moved", 52, 14, hatched, "VCC", back, first='(property (layer "B.Cu") (hatch_position (xy 0.3 0.4)))'),
        zone(13, "on no net", 62, 14, "", "", back),
        zone(15, "too thin to fill", 72, 14, polygons="(polygon (pts (xy 72 14) (xy 80 14) (xy 80 14.1) (xy 72 14.1)))"),
        zone(14, "area", 72, 2, "", "", first=f"(locked yes) {no_tracks}").replace("(fill yes", "(fill"),
    ]
    via = "(via (at {} {}) (size 0.6) (drill 0.3) (layers \"F.Cu\" \"B.Cu\") {} (net \"{}\") (uuid \"{}\"))"
    kept = [
        f'(segment (start 7 26) (end 9 26) (width 0.25) (locked yes) (layers "F.Cu" "F.Mask") (solder_mask_margin 0.1) (net "GND") (uuid "{uuid(21)}"))',
        via.format(9, 26, "(locked yes)", "GND", uuid(22)),
        f'(segment (start 60 26) (end 64 26) (width 0.25) (layer "F.Cu") (net "VCC") (uuid "{uuid(23)}"))',
    ]
    was = [
        f'(segment (start 2 26) (end 7 26) (width 0.25) (layer "F.Cu") (net "GND") (uuid "{uuid(20)}"))',
        f'(generated (uuid "{uuid(30)}") (type tuning_pattern) (name "Tuning Pattern") (layer "F.Cu") (base_line (pts (xy 2 26) (xy 9 26))) (corner_radius_percent 80) '
        f'(end (xy 9 26)) (initial_side "left") (last_netname "GND") (last_status "tuned") (last_track_width 0.25) (max_amplitude 1) (min_amplitude 0.3) (min_spacing 0.5) '
        f'(origin (xy 2 26)) (rounded yes) (single_sided no) (target_length 1000000) (tuning_mode "single") (members "{uuid(20)}" "{uuid(21)}" "{uuid(22)}"))',
    ]
    now = [
        f'(segment (start 2 26) (end 7 26.5) (width 0.25) (layer "F.Cu") (net "GND") (uuid "{uuid(40)}"))',
        via.format(26, 6, "(free yes)", "VCC", uuid(41)),
        via.format(66, 6, "(free yes)", "VCC", uuid(42)),
    ]
    group = [f'(group "a pour and a line" (uuid "{uuid(60)}") (members "{uuid(4)}" "{uuid(51)}"))']
    if which != "zones":
        zones, group = [zone(70, "plane", 2, 2)] if routed and which == "no-zone" else [], []
    if which == "teardrops":
        drops = "(teardrops (best_length_ratio 0.5) (max_length 1) (best_width_ratio 1) (max_width 2) (curved_edges no) (filter_ratio 0.9) (enabled yes) (allow_two_segments yes) (prefer_zone_connections yes))"
        kept[1], now[1] = (v.replace("(net ", f"{drops} (net ") for v in (kept[1], via.format(2, 26, "", "GND", uuid(41))))
        was.insert(0, via.format(2, 26, drops, "GND", uuid(41)))
    line = "(stroke (width 0.1) (type solid))"
    items = [
        f'(gr_rect (start 0 0) (end 82 30) {line} (fill no) (layer "Edge.Cuts") (uuid "{uuid(50)}"))',
        f'(gr_line (start 5 28) (end 9 28) {line} (layer "F.SilkS") (uuid "{uuid(51)}"))',
        *kept,
        *(now if routed else was),
        *zones,
        *group,
    ]
    layers = '(0 "F.Cu" signal) (2 "B.Cu" signal) (5 "F.SilkS" user) (1 "F.Mask" user) (3 "B.Mask" user) (25 "Edge.Cuts" user)'
    head = f'(kicad_pcb (version 20260206) (generator "pcbnew") (generator_version "10.0") (general (thickness 1.6)) (paper "A4") (layers {layers})'
    return "\n".join([head, *items, ")"])


def inside(which: str) -> None:
    sys.path.insert(0, "/plugin/plugins")
    from blackstar_router import apply, board
    from kipy import KiCad
    from kipy.board_types import BoardSegment
    from kipy.errors import ApiError
    from kipy.errors import ConnectionError as NotThere
    from kipy.geometry import Vector2
    from kipy.proto.board.board_types_pb2 import BoardLayer

    for attempt in range(120):
        try:
            kicad = KiCad(client_name="in_kicad", timeout_ms=60_000)
            version, opened = kicad.get_version(), kicad.get_board()
            break
        except (ApiError, NotThere, OSError) as e:
            if attempt == 119:
                sys.exit(f"KiCad didn't answer: {e}")
            time.sleep(1)
    version = (int(version.major), int(version.minor), int(version.patch))

    def held(name="board"):
        with open(f"/w/{name}.kicad_pcb", encoding="utf-8") as f:
            return f.read()

    # (filled in this KiCad first: a first fill leaves an empty (zone_defaults) in the setup of this board, which has none)
    opened.refill_zones(max_poll_seconds=60)
    # (and the person's own last edit, a line on the silkscreen: an Undo too many takes it)
    drawn = BoardSegment()
    drawn.start, drawn.end, drawn.layer = Vector2.from_xy(12_000_000, 28_000_000), Vector2.from_xy(16_000_000, 28_000_000), BoardLayer.BL_F_SilkS
    opened.create_items(drawn)
    opened.save()
    text = opened.get_as_string()
    sent, before, routed = board.read(text), board.read(held()), board.read(held("routed"))
    ch = board.change(sent, routed)

    def applied(sent=sent):
        return apply.apply(
            opened,
            ch,
            ping=kicad.ping,
            check=lambda: board.changed_since(sent, board.read(opened.get_as_string())),
            act=kicad.run_action if version < apply.KEEPS_VIA_NETS_SINCE else None,
            untunes=version >= apply.UNTUNES_SINCE,
        )

    def filled(copper, key) -> bool:
        return key in copper.zones and board.child(copper.zones[key].item, "filled_polygon") is not None

    def differs(now: str) -> list:
        return sorted(set(text.splitlines()) ^ set(now.splitlines()))

    def undone(steps: int, of: str) -> None:
        for _ in range(steps):
            kicad.run_action("common.Interactive.undo")
            time.sleep(1)
        # (before 10.0.5 KiCad's Undo of a fill, any fill, takes a zone out of its group)
        left = [x for x in differs(opened.get_as_string()) if version >= (10, 0, 5) or "(members " not in x]
        if left:
            wrong.append(f"the board isn't as it was after {steps} Undos of {of}: {left[:20]}")

    wrong = []
    checked, apply._check_vias = apply._check_vias, lambda made, wanted: "Refused half way"
    try:
        applied()
        wrong.append("an Apply to refuse was not")
    except apply.ApplyRefused:
        if left := differs(opened.get_as_string()):
            wrong.append(f"an Apply refused half way left the board changed: {left}")
    apply._check_vias = checked
    done = applied()
    opened.save()
    after = board.read(held())
    vias = apply.other_nets(after, routed)
    print(f"KiCad {'.'.join(map(str, version))}, {which}: {len(after.zones)} zones; {done.tracks} tracks and {done.vias} vias laid; Undos: {done.undo_steps}")
    wrong += [f"a zone changed: {z}" for z in apply.other_zones(after, before)]
    # (a teardrop is KiCad's own to draw, under a new UUID at every fill)
    theirs, now = ({k for k, z in c.zones.items() if not z.teardrop} for c in (before, after))
    if theirs - now or len(now - theirs) != len(ch.add_zones):
        wrong.append("zones added or removed")
    empty = {board.child(after.zones[k].item, "name")[1] for k in now if not after.zones[k].rule_area and not filled(after, k)}
    if empty - {"too thin to fill"} or done.unfilled or not any(filled(after, k) for k in after.zones):
        wrong.append(f"zones left without their fill: {empty}, {done.unfilled}")
    if ch.teardrops and not any(z.teardrop for z in after.zones.values()):
        wrong.append("no teardrop on the board")
    if apply.differences(after, routed) != (0, 0, 0, 0):
        wrong.append(f"the copper isn't the routed board's: {apply.differences(after, routed)}, {vias}")
    if after.tuning_patterns or before.tuning_patterns == {}:
        wrong.append(f"tuning patterns: {len(before.tuning_patterns)} before, {len(after.tuning_patterns)} after")
    for head, words in after.others - before.others:
        was = next((w for h, w in before.others - after.others if h == head), "")
        wrong.append(f"another item changed: ({head} …), {sorted(set(words.split()) ^ set(was.split()))[:20]}")
    kept = [i for i in board.top_level(held(), {"segment", "via"}) if board.child(i, "locked")]
    if [i[0] for i in kept] != ["segment", "via"] or not board.child(next(i for i in kept if i[0] == "segment"), "solder_mask_margin"):
        wrong.append(f"what the router kept isn't as it was: {kept}")
    if version[0] == 10:
        undone(done.undo_steps, "Apply")
        if version < apply.KEEPS_VIA_NETS_SINCE or which == "no-zone":
            # (Cancel in KiCad's own window for the fill: nothing filled, and an answer as after a whole fill)
            opened.refill_zones = lambda **_: None
            done = applied(board.read(opened.get_as_string()))
            if done.refilled or not done.refill_failed:
                wrong.append("a fill that was cancelled is said to be done")
            undone(done.undo_steps, "an Apply whose fill was cancelled")
    print("\n".join(f"  WRONG: {w}" for w in wrong) or "  every zone, the group, the locked track and via, and all else as they were")
    sys.exit(1 if wrong else 0)


def main(tags: list[str]) -> int:
    failed = 0
    for tag in tags:
        image, major = f"in-kicad:{tag}", tag.split(".")[0]
        subprocess.run(["docker", "build", "-q", "-t", image, "-f", "-", os.path.join(HERE, "plugins")], input=IMAGE.format(tag=tag), text=True, check=True, stdout=subprocess.DEVNULL)
        for which in BOARDS:
            inside_it = RUN.format(major=major, open=OPEN[major], board=which)
            failed += subprocess.run(["docker", "run", "--rm", "--network", "none", "-v", f"{HERE}:/plugin:ro", image, "bash", "-c", inside_it]).returncode != 0
    return 1 if failed else 0


if __name__ == "__main__":
    if sys.argv[1:2] in (["--board"], ["--routed"]):
        print(made(sys.argv[1] == "--routed", sys.argv[2]))
    elif sys.argv[1:2] == ["--inside"]:
        inside(sys.argv[2])
    else:
        sys.exit(main(sys.argv[1:] or sys.exit(__doc__)))
