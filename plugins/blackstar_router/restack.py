"""A board's physical stackup read and changed from a command, for an agent or a script (plugins/stackup.py; the README's "For
agents"): printed as JSON, or set from JSON of the same shape. The stackup is the board's own, the one KiCad shows in Board Setup,
Board Stackup, Physical Stackup, so the plugin's window, KiCad and the copy the router gets all hold the one that was set.

A board KiCad has open is KiCad's to change: its copy is what the plugin sends, and what a save writes over the file. There the
board is saved, its file changed, and KiCad asked, through its API, to load it again; its API has no call that sets a stackup.
"""

from __future__ import annotations

import argparse
import glob
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
from typing import Any, Optional

from . import IDENTIFIER, stackup
from . import board as boards

USAGE = """\
Prints a KiCad board's physical stackup as JSON, or sets it from JSON of the same shape.

  python stackup.py board.kicad_pcb                 print it
  python stackup.py board.kicad_pcb --set new.json  set it (--set - reads standard input)

"layers" goes from the top of the board to the bottom, in millimetres: every copper layer of the board as
{"copper": "F.Cu", "mm": 0.035}, and between two of them one or more sheets as
{"dielectric": "prepreg", "mm": 0.2104, "er": 4.4, "material": "7628"} ("core" or "prepreg"; "material" and
"loss_tangent" may be left out). Solder masks, silkscreens and the copper finish stay as they are; a dielectric keeps what is
named here alone, not a colour or a lock it had. A board open in KiCad is saved there, changed and loaded again, which empties
its undo list; it needs KiCad's API switched on, as the plugin's button does."""

LOSS = 0.02
# The thinnest layer the file can say (mm).
THINNEST = 0.0001
# Set for the one run again under the plugin's own Python, so there is never a third.
AGAIN = "BLACKSTAR_STACKUP_AGAIN"
# What KiCad writes round the copper of a board that sets no more.
ABOVE = [
    '(layer "F.SilkS"\n(type "Top Silk Screen")\n)',
    '(layer "F.Paste"\n(type "Top Solder Paste")\n)',
    '(layer "F.Mask"\n(type "Top Solder Mask")\n(thickness 0.01)\n)',
]
BELOW = [
    '(layer "B.Mask"\n(type "Bottom Solder Mask")\n(thickness 0.01)\n)',
    '(layer "B.Paste"\n(type "Bottom Solder Paste")\n)',
    '(layer "B.SilkS"\n(type "Bottom Silk Screen")\n)',
]
AFTER = ['(copper_finish "None")', "(dielectric_constraints no)"]


class Refused(Exception):
    """The stackup was not changed; its words say why and what to do."""


class OtherPython(Exception):
    """KiCad has to be asked, and this Python has no kicad-python: `path` is the plugin's own, which has."""

    def __init__(self, path: str):
        super().__init__(path)
        self.path = path


# --- the file's text --------------------------------------------------------------------------------------------------------


def _children(text: str, start: int, end: int) -> list:
    """The lists directly inside the list that opens at `start` and closes before `end`, as (head, start, end) places in the text."""
    out, depth, opened = [], 0, 0
    for m in boards._TOKEN.finditer(text, start, end):
        if m.group(0) == "(":
            depth += 1
            if depth == 2:
                opened = m.start()
        elif m.group(0) == ")":
            depth -= 1
            if depth == 1:
                head = boards._TOKEN.match(text, opened + 1)
                out.append((head.group(0) if head else "", opened, m.end()))
            elif depth == 0:
                break
    return out


def _named(children: list, head: str) -> Optional[tuple]:
    return next(((a, b) for name, a, b in children if name == head), None)


def _number(v: float) -> str:
    return f"{v:.6f}".rstrip("0").rstrip(".")


def _quoted(v: str) -> str:
    return '"' + v.replace("\\", "\\\\").replace('"', '\\"') + '"'


def _indented(lines: list, depth: int) -> str:
    """The lists as KiCad lays them out: one item a line, a tab for each list it is in."""
    out = []
    for line in "\n".join(lines).split("\n"):
        depth -= line == ")"
        out.append("\t" * depth + line)
        depth += line.startswith("(") and line.count("(") > line.count(")")
    return "\n".join(out)


# --- the stackup as JSON ----------------------------------------------------------------------------------------------------


def described(text: str) -> dict:
    """The stackup of a board's text as this command prints it: `set_in_board` false where the board sets none, and the layers
    are then the common build the plugin assumes."""
    stack = stackup.read(text)
    if stack is None:
        raise Refused("This file has no copper layers: it is not a KiCad board.")
    layers: list = []
    raw = _raw_layers(text) if stack.detected else None
    if raw is not None:
        for layer in raw:
            kind = (stackup._atom(layer, "type") or "").lower()
            if kind == "copper":
                layers.append({"copper": layer[1], "mm": stackup._size(layer, "thickness") or stackup.OUTER})
            elif kind in ("core", "prepreg", "dielectric"):
                for sheet in stackup.sheets(layer):
                    layers.append({
                        "dielectric": kind,
                        "mm": stackup._size(sheet, "thickness") or 0.0,
                        "er": stackup._size(sheet, "epsilon_r") or stackup.FR4,
                        "loss_tangent": stackup._size(sheet, "loss_tangent") or 0.0,
                        "material": stackup._atom(sheet, "material") or "FR4",
                    })
    else:
        for i, copper in enumerate(stack.copper):
            layers.append({"copper": copper.name, "mm": round(copper.thickness, 4)})
            if i < len(stack.between):
                height, er = stack.between[i]
                sheet = "core" if len(stack.copper) == 2 or i % 2 else "prepreg"
                layers.append({"dielectric": sheet, "mm": round(height, 4), "er": er, "loss_tangent": LOSS, "material": "FR4"})
    return {"set_in_board": stack.detected, "layers": layers}


def _raw_layers(text: str) -> Optional[list]:
    setup = next(iter(boards.top_level(stackup.head_of(text), {"setup"})), [])
    block = boards.child(setup, "stackup") if setup else None
    return [x for x in block[1:] if isinstance(x, list) and x and x[0] == "layer"] if block else None


def _checked(asked: Any, names: list) -> list:
    """The JSON's layers, each copper layer with the sheets under it: [(its name, mm, [sheet, …]), …]. Refused where they are not
    this board's copper layers in order with a sheet between each two."""
    layers = asked.get("layers") if isinstance(asked, dict) else asked
    if not isinstance(layers, list) or not all(isinstance(x, dict) for x in layers):
        raise Refused('The JSON has no "layers" list. Print the board\'s stackup first and change what it prints.')

    def size(layer: dict, key: str, least: float, otherwise: Optional[float] = None) -> float:
        v = layer.get(key, otherwise)
        if isinstance(v, bool) or not isinstance(v, (int, float)) or not least < v < 100:
            raise Refused(f'"{key}" of {json.dumps(layer)} has to be a number over {_number(least)}.')
        return float(v)

    def material(layer: dict) -> str:
        v = layer.get("material") or "FR4"
        # (KiCad can't open a board whose text has a line break inside a name, and half a character can't be written)
        if not isinstance(v, str) or re.search(r"[\x00-\x1f\x7f\ud800-\udfff]", v):
            raise Refused(f'"material" of {json.dumps(layer)} has to be a name on one line.')
        return v

    out: list = []
    for layer in layers:
        if "copper" in layer:
            out.append((layer["copper"], size(layer, "mm", THINNEST), []))
        elif layer.get("dielectric") in ("core", "prepreg", "dielectric"):
            if not out:
                raise Refused("The first layer has to be the top copper; solder masks and silkscreens are kept as they are.")
            sheet = (layer["dielectric"], size(layer, "mm", THINNEST), size(layer, "er", 0.999), size(layer, "loss_tangent", -1e-9, LOSS))
            out[-1][2].append((*sheet, material(layer)))
        else:
            raise Refused(f'{json.dumps(layer)} is neither {{"copper": …}} nor {{"dielectric": "core" or "prepreg", …}}.')
    if [name for name, _, _ in out] != names:
        raise Refused(f"The copper layers have to be this board's, from top to bottom: {', '.join(names)}.")
    bare = next((i for i, (_, _, sheets) in enumerate(out[:-1]) if not sheets), None)
    if bare is not None:
        raise Refused(f"There is no dielectric between {names[bare]} and {names[bare + 1]}.")
    if out[-1][2]:
        raise Refused(f"The last layer has to be the bottom copper, {names[-1]}.")
    return out


def changed(text: str, asked: Any) -> str:
    """The board's text with the stackup asked for, and the board thickness that makes; everything else as it was, its solder
    masks, silkscreens and copper finish among it."""
    stack = stackup.read(text)
    if stack is None:
        raise Refused("This file has no copper layers: it is not a KiCad board.")
    layers = _checked(asked, [c.name for c in stack.copper])
    # (KiCad keeps a sheet's permittivity only beside a material: one is always written)
    lines: list = []
    for i, (name, mm, sheets) in enumerate(layers):
        lines.append(f'(layer {_quoted(name)}\n(type "copper")\n(thickness {_number(mm)})\n)')
        if sheets:
            said = [
                f"(thickness {_number(h)})\n(material {_quoted(material)})\n(epsilon_r {_number(er)})\n(loss_tangent {_number(loss)})"
                for _, h, er, loss, material in sheets
            ]
            lines.append(f'(layer "dielectric {i + 1}"\n(type "{sheets[0][0]}")\n' + "\naddsublayer\n".join(said) + "\n)")
    top = _children(text, 0, len(text))
    setup = _named(top, "setup")
    if setup is None:
        raise Refused("This board has no setup of its own yet. Open it in KiCad and save it once, then run this again.")
    old = _named(_children(text, *setup), "stackup")
    above, below, after = ABOVE, BELOW, AFTER
    if old is not None:
        above, below, after = [], [], []
        for head, a, b in _children(text, *old):
            item = text[a:b]
            layer = boards._parse(boards._tokens(item[1:])) if head == "layer" else None
            if layer is None:
                after.append(item)
            elif (stackup._atom(layer, "type") or "").lower() not in ("copper", "core", "prepreg", "dielectric"):
                (below if layer[1].startswith("B.") else above).append(item)
        above, below, after = ([_reflowed(x) for x in part] for part in (above, below, after))
    block = _indented(["(stackup", *above, *lines, *below, *after, ")"], 2)
    masks = sum(stackup._size(boards._parse(boards._tokens(x[1:])), "thickness") or 0.0 for x in [*above, *below])
    if "\r\n" in text:
        # (a board of a Windows checkout keeps its line endings)
        block = block.replace("\n", "\r\n")
    total = masks + sum(mm for _, mm, _ in layers) + sum(sheet[1] for _, _, sheets in layers for sheet in sheets)
    if old is not None:
        text = text[: old[0]] + block.lstrip("\t") + text[old[1]:]
    else:
        at = setup[0] + len("(setup")
        text = text[:at] + ("\r\n" if "\r\n" in text else "\n") + block + text[at:]
    general = _named(_children(text, 0, len(text)), "general")
    thickness = _named(_children(text, *general), "thickness") if general else None
    if thickness is not None:
        text = f"{text[: thickness[0]]}(thickness {_number(total)}){text[thickness[1]:]}"
    return text


def _reflowed(item: str) -> str:
    """A list of the file with its own line breaks and no indent of its own: _indented gives it its place."""
    return "\n".join(line.strip() for line in item.splitlines())


# --- the command ------------------------------------------------------------------------------------------------------------


def _plugins_python() -> Optional[str]:
    """The Python KiCad made for the plugin, kicad-python in it, or None where it isn't found."""
    places = (
        ("~/Library/Caches/kicad", "bin/python"),
        ("~/.cache/kicad", "bin/python"),
        (os.path.join(os.environ.get("LOCALAPPDATA", "~"), "KiCad"), "Scripts/python.exe"),
    )
    found = []
    for base, python in places:
        found += glob.glob(os.path.join(os.path.expanduser(base), "*", "python-environments", IDENTIFIER, python))
    return max(found, default=None)


def _kicads_errors() -> tuple:
    """What a call to KiCad raises when it refuses, is busy or gone, or answers with what this kicad-python can't read."""
    from kipy.errors import ApiError
    from kipy.errors import ConnectionError as KiCadGone

    return (ApiError, KiCadGone, AttributeError, TypeError, ValueError, OSError)


def _open_board(path: str) -> Any:
    """The board as KiCad has it open, or None where KiCad doesn't. Refused where it does and can't be asked."""
    # (KiCad's lock is beside the path it was opened by: this one, or the file itself where this one is a link to it)
    locks = [os.path.join(os.path.dirname(p), f"~{os.path.basename(p)}.lck") for p in (path, os.path.realpath(path))]
    lock = next((p for p in locks if os.path.exists(p)), None)
    if lock is None:
        return None
    ways = f"Close the board in KiCad and run this again. (If KiCad isn't running, {lock} was left behind by one that was: remove it.)"
    try:
        from kipy import KiCad
    except ImportError:
        other = _plugins_python()
        if other is not None and not os.environ.get(AGAIN):
            raise OtherPython(other) from None
        raise Refused(f"KiCad has this board open, and this Python has no kicad-python to ask it with. {ways}") from None
    try:
        board = KiCad(client_name=f"blackstar-stackup-{os.getpid()}", timeout_ms=30000).get_board()
        if os.path.samefile(os.path.join(board.get_project().path, board.name), path):
            return board
    except _kicads_errors() as e:
        raise Refused(f"KiCad has this board open and its API didn't answer ({e or type(e).__name__}). {ways}") from None
    raise Refused(f"KiCad's API answers for another board than this one. {ways}")


def _asked(call: Any) -> Any:
    """What KiCad answers a call to the open board; Refused where it doesn't (busy with a tool of its own, or gone)."""
    try:
        return call()
    except _kicads_errors() as e:
        raise Refused(f"KiCad has this board open and didn't answer ({e or type(e).__name__}). Try again once it is idle.") from None


def _read(path: str) -> str:
    # (its line endings kept as they are)
    with open(path, encoding="utf-8", newline="") as f:
        return f.read()


def _write(path: str, text: str) -> None:
    """The file, whole or not at all: written beside it under a name nothing else has, then put in its place."""
    handle, beside = tempfile.mkstemp(prefix=f"{os.path.basename(path)}.", dir=os.path.dirname(path))
    try:
        with os.fdopen(handle, "w", encoding="utf-8", newline="") as f:
            f.write(text)
        shutil.copymode(path, beside)
        os.replace(beside, path)
    except BaseException:
        os.unlink(beside)
        raise


def main(argv: Optional[list] = None) -> int:
    given = sys.argv[1:] if argv is None else argv
    if not given or {"-h", "--help"} & set(given):
        print(USAGE)
        return 0
    parser = argparse.ArgumentParser(usage=USAGE, add_help=False)
    parser.add_argument("board")
    parser.add_argument("--set", dest="new")
    args = parser.parse_args(given)
    saved = False
    try:
        path = os.path.abspath(args.board)
        text = _read(path)
        live = _open_board(path)
        if live is not None:
            # (KiCad's own copy, unsaved edits included: what the plugin sends)
            text = _asked(live.get_as_string)
        if args.new is None:
            print(json.dumps(described(text), indent=2))
            return 0
        with open(args.new, encoding="utf-8") if args.new != "-" else sys.stdin as f:
            asked = json.load(f)
        new = changed(text, asked)
        real = os.path.realpath(path)
        if not os.access(real, os.W_OK):
            raise Refused(f"{real} is read-only.")
        if live is not None:
            # (once what is asked for is known to fit the board: nothing is saved for a stackup that is refused)
            _asked(live.save)
            saved = True
            new = changed(_read(path), asked)
        _write(real, new)
    except OtherPython as e:
        script = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "stackup.py")
        return subprocess.run([e.path, script, *given], env={**os.environ, AGAIN: "1"}).returncode
    except (Refused, ValueError, OSError) as e:
        kept = f"The stackup was not changed{', though KiCad saved the board' if saved else ''}. "
        print(f"{kept if args.new else ''}{e}", file=sys.stderr)
        return 1
    said = described(new)
    if live is not None:
        try:
            _asked(live.revert)
            shown = described(_asked(live.get_as_string))
        except Refused as e:
            shown = e
        if shown != said:
            print(
                "The file has the new stackup, but KiCad still has the board open with the old one, and saving it there would write "
                f"the old one back. In the PCB editor: File, Revert.{f' ({shown})' if isinstance(shown, Refused) else ''}",
                file=sys.stderr,
            )
            return 1
    print(json.dumps(said, indent=2))
    return 0
