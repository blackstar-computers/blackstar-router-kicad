"""Guards the stackup command (plugins/stackup.py, restack.py): what an agent prints of a board's stackup, sets, and is refused.

Breaks if: a stackup it set is not the one the plugin then reads; the rest of the file changes with it; a stackup that isn't this
board's is written; a dielectric is written without a material (KiCad then drops its permittivity at its next save); or a board
open in KiCad is changed behind KiCad, whose next save would write the old stackup back.
"""

from __future__ import annotations

import contextlib
import io
import json
import os
import sys
import tempfile
import types
import unittest
from unittest import mock

from kipy.errors import ApiError

from plugins.blackstar_router import restack, stackup

from .test_controlled import OWN, text

NEW = {"layers": [
    {"copper": "F.Cu", "mm": 0.035},
    {"dielectric": "prepreg", "mm": 0.2104, "er": 4.4, "material": "7628"},
    {"copper": "In1.Cu", "mm": 0.0152},
    {"dielectric": "core", "mm": 0.5, "er": 4.6},
    {"dielectric": "prepreg", "mm": 0.565, "er": 4.4},
    {"copper": "In2.Cu", "mm": 0.0152},
    {"dielectric": "prepreg", "mm": 0.2104, "er": 4.4},
    {"copper": "B.Cu", "mm": 0.035},
]}


def without_stackup(t: str) -> str:
    a = t.find("(stackup")
    if a < 0:
        return "".join(t.split())
    depth = 0
    for i in range(a, len(t)):
        depth += (t[i] == "(") - (t[i] == ")")
        if depth == 0:
            return "".join((t[:a] + t[i + 1:]).split())
    raise AssertionError("the stackup never closes")


class Text(unittest.TestCase):
    def test_what_is_set_is_what_the_plugin_reads(self):
        for setup in ("", OWN):
            with self.subTest("a board that had one" if setup else "a board that had none"):
                new = restack.changed(text(setup), NEW)
                s = stackup.read(new)
                self.assertTrue(s.detected)
                self.assertEqual([(round(h, 4), round(er, 2)) for h, er in s.between], [(0.2104, 4.4), (1.065, 4.49), (0.2104, 4.4)])
                # (its board thickness with the two solder masks, as KiCad counts it)
                total = 1.5862 + (0.01 if setup else 0.02)
                self.assertIn(f"(general (thickness {total:.4f}))", new)
                self.assertEqual(without_stackup(new).replace(f"{total:.4f}", "1.6"), without_stackup(text(setup)))

    def test_every_dielectric_has_a_material(self):
        self.assertEqual(restack.changed(text(), NEW).count("(material "), 4)

    def test_printed_and_set_again_is_the_same(self):
        once = restack.changed(text(OWN), restack.described(text(OWN)))
        self.assertEqual(restack.described(once), restack.described(text(OWN)))
        self.assertEqual(restack.changed(once, restack.described(once)), once)

    def test_a_material_named_with_another_kind_of_space_is_taken(self):
        named = {"layers": [{**x, "material": "生益\u3000S1000-2"} if "dielectric" in x else x for x in NEW["layers"]]}
        self.assertEqual(restack.described(restack.changed(text(), named))["layers"][1]["material"], "生益\u3000S1000-2")

    def test_the_masks_and_the_finish_stay(self):
        own = OWN[:-1] + '\n(layer "B.Mask" (type "Bottom Solder Mask") (color "Black") (thickness 0.02))\n(copper_finish "ENIG"))'
        new = restack.changed(text(own), NEW)
        self.assertIn('(color "Black")', new)
        self.assertIn('(copper_finish "ENIG")', new)
        self.assertLess(new.index('"B.Cu"\n'), new.index('"B.Mask"'))

    def test_a_windows_checkout_keeps_its_line_endings(self):
        new = restack.changed(text(OWN).replace("\n", "\r\n"), NEW)
        self.assertEqual(new.count("\n"), new.count("\r\n"))

    def test_a_board_with_none_prints_the_one_assumed(self):
        said = restack.described(text())
        self.assertFalse(said["set_in_board"])
        self.assertEqual([x.get("copper", x.get("dielectric")) for x in said["layers"]],
                         ["F.Cu", "prepreg", "In1.Cu", "core", "In2.Cu", "prepreg", "B.Cu"])

    def test_what_doesnt_fit_the_board_is_refused_with_why(self):
        def without(i):
            return {"layers": NEW["layers"][:i] + NEW["layers"][i + 1:]}

        def with_(i, **k):
            return {"layers": [{**x, **k} if n == i else x for n, x in enumerate(NEW["layers"])]}

        for asked, why in [
            (without(2), "from top to bottom: F.Cu, In1.Cu, In2.Cu, B.Cu"),
            (without(1), "no dielectric between F.Cu and In1.Cu"),
            (with_(1, mm=0), '"mm"'),
            (with_(1, er="4.4"), '"er"'),
            ({"layers": NEW["layers"] + [NEW["layers"][1]]}, "last layer has to be the bottom copper"),
            ({"stackup": []}, 'no "layers" list'),
            # (KiCad can't open a board with either)
            (with_(1, material="FR4\nhigh Tg"), '"material"'),
            (with_(1, material="FR4 \ud800"), '"material"'),
            (with_(1, mm=1e-7), '"mm"'),
        ]:
            with self.subTest(why), self.assertRaises(restack.Refused) as e:
                restack.changed(text(), asked)
            self.assertIn(why, str(e.exception))


class Command(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.folder = folder.name
        self.path = os.path.join(folder.name, "b.kicad_pcb")
        self.write(text(OWN))

    def write(self, t):
        with open(self.path, "w", encoding="utf-8") as f:
            f.write(t)

    def read(self):
        with open(self.path, encoding="utf-8") as f:
            return f.read()

    def run_(self, *args, asked=None):
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err), mock.patch("sys.stdin", io.StringIO(json.dumps(asked))):
            code = restack.main([self.path, *args])
        return code, out.getvalue(), err.getvalue()

    def open_in_kicad(self, name="b.kicad_pcb"):
        """A stand-in KiCad with the board open: its own copy, saved and loaded again as KiCad's is."""
        test = self

        class Board:
            text = test.read().replace("(epsilon_r 4.6)", "(epsilon_r 4.2)")
            calls: list = []

            def get_project(self):
                return types.SimpleNamespace(path=test.folder)

            def get_as_string(self):
                return self.text

            def save(self):
                self.calls.append("save")
                test.write(self.text)

            def revert(self):
                self.calls.append("revert")
                Board.text = test.read()

        Board.name = name
        with open(os.path.join(self.folder, "~b.kicad_pcb.lck"), "w"):
            pass
        kipy = types.ModuleType("kipy")
        kipy.KiCad = lambda **k: types.SimpleNamespace(get_board=Board)
        patch = mock.patch.dict(sys.modules, {"kipy": kipy})
        patch.start()
        self.addCleanup(patch.stop)
        return Board

    def test_closed_the_file_is_changed(self):
        code, out, _ = self.run_("--set", "-", asked=NEW)
        self.assertEqual(code, 0)
        self.assertEqual(json.loads(out), restack.described(self.read()))
        self.assertEqual(json.loads(self.run_()[1])["layers"][1]["material"], "7628")
        self.assertEqual(os.listdir(self.folder), ["b.kicad_pcb"])

    def test_refused_leaves_the_file_as_it_was(self):
        code, _, err = self.run_("--set", "-", asked={"layers": NEW["layers"][:3]})
        self.assertEqual((code, self.read()), (1, text(OWN)))
        self.assertTrue(err.startswith("The stackup was not changed. "))

    def test_a_write_that_fails_leaves_the_board_and_the_folder_as_they_were(self):
        with open(f"{self.path}.new", "w", encoding="utf-8") as f:
            f.write("theirs")
        with mock.patch.object(restack.os, "replace", side_effect=KeyboardInterrupt), self.assertRaises(KeyboardInterrupt):
            self.run_("--set", "-", asked=NEW)
        with mock.patch.object(restack.os, "replace", side_effect=PermissionError("held")):
            code, _, err = self.run_("--set", "-", asked=NEW)
        self.assertEqual((code, self.read(), err), (1, text(OWN), "The stackup was not changed. held\n"))
        self.assertEqual(self.run_("--set", "-", asked=NEW)[0], 0)
        self.assertEqual(sorted(os.listdir(self.folder)), ["b.kicad_pcb", "b.kicad_pcb.new"])
        with open(f"{self.path}.new", encoding="utf-8") as f:
            self.assertEqual(f.read(), "theirs")

    def test_a_read_only_board_is_refused_before_kicad_saves(self):
        board = self.open_in_kicad()
        with mock.patch.object(restack.os, "access", return_value=False):
            code, _, err = self.run_("--set", "-", asked=NEW)
        self.assertEqual((code, board.calls, self.read()), (1, [], text(OWN)))
        self.assertIn("read-only", err)

    def test_after_kicads_save_a_failure_says_the_board_was_saved(self):
        self.open_in_kicad()
        with mock.patch.object(restack.os, "replace", side_effect=PermissionError("held")):
            self.assertIn("The stackup was not changed, though KiCad saved the board. held", self.run_("--set", "-", asked=NEW)[2])

    @unittest.skipUnless(os.name == "posix", "links need no right of their own")
    def test_open_and_named_by_a_link_kicad_is_asked(self):
        board = self.open_in_kicad()
        elsewhere = tempfile.TemporaryDirectory()
        self.addCleanup(elsewhere.cleanup)
        self.path = os.path.join(elsewhere.name, "link.kicad_pcb")
        os.symlink(os.path.join(self.folder, "b.kicad_pcb"), self.path)
        self.assertEqual(self.run_("--set", "-", asked=NEW)[0], 0)
        self.assertEqual(board.calls, ["save", "revert"])
        self.assertTrue(os.path.islink(self.path))

    def test_open_it_prints_kicads_own_copy(self):
        self.open_in_kicad()
        self.assertIn(4.2, [x.get("er") for x in json.loads(self.run_()[1])["layers"]])

    def test_open_it_is_saved_changed_and_loaded_again(self):
        board = self.open_in_kicad()
        self.assertEqual(self.run_("--set", "-", asked={"layers": NEW["layers"][:3]})[0], 1)
        self.assertEqual(board.calls, [])
        self.assertEqual(self.run_("--set", "-", asked=NEW)[0], 0)
        self.assertEqual(board.calls, ["save", "revert"])
        self.assertEqual(stackup.read(board.text), stackup.read(restack.changed(text(OWN), NEW)))

    def test_open_and_not_loaded_again_is_said_with_what_a_save_would_do(self):
        board = self.open_in_kicad()
        with mock.patch.object(board, "revert", side_effect=ApiError("busy")):
            code, _, err = self.run_("--set", "-", asked=NEW)
        self.assertEqual(code, 1)
        self.assertIn("File, Revert. (KiCad has this board open and didn't answer (busy)", err)
        self.assertEqual(stackup.read(self.read()), stackup.read(restack.changed(text(OWN), NEW)))

    def test_open_and_another_board_answers_nothing_is_changed(self):
        self.open_in_kicad(name="other.kicad_pcb")
        code, _, err = self.run_("--set", "-", asked=NEW)
        self.assertEqual((code, self.read()), (1, text(OWN)))
        self.assertIn("Close the board in KiCad", err)

    def test_open_without_kicad_python_it_runs_under_the_plugins_own(self):
        self.open_in_kicad()
        ran = mock.Mock(return_value=types.SimpleNamespace(returncode=0))
        with mock.patch.dict(sys.modules, {"kipy": None}), mock.patch.object(restack, "_plugins_python", lambda: "/env/python"):
            with mock.patch.object(restack.subprocess, "run", ran):
                self.assertEqual(self.run_()[0], 0)
            with mock.patch.dict(os.environ, {restack.AGAIN: "1"}):
                code, _, err = self.run_()
        self.assertEqual(ran.call_args.args[0][0], "/env/python")
        self.assertTrue(os.path.isfile(ran.call_args.args[0][1]))
        self.assertEqual(code, 1)
        self.assertIn("no kicad-python", err)


if __name__ == "__main__":
    unittest.main()
