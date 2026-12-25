"""Guards: which of the project's files leave the computer beside the board (project.py).

Breaks if: a link, a folder, a file outside the board's own folder, a file of another kind or an over-size one is read and
sent, or the board's own .kicad_pro and .kicad_dru are not.
"""

from __future__ import annotations

import os
import tempfile
import unittest
from unittest import mock

from plugins.blackstar_router import project


class ProjectFilesTest(unittest.TestCase):
    def test_only_the_boards_own_regular_files(self):
        with tempfile.TemporaryDirectory() as d, tempfile.TemporaryDirectory() as elsewhere:
            with open(os.path.join(d, "b.kicad_pro"), "wb") as f:
                f.write(b"{}")
            with open(os.path.join(d, "b.kicad_dru"), "wb") as f:
                f.write(b"(version 1)")
            with open(os.path.join(elsewhere, "secret.kicad_dru"), "wb") as f:
                f.write(b"not this")
            with open(os.path.join(d, "notes.txt"), "wb") as f:
                f.write(b"not this")
            os.mkdir(os.path.join(d, "dir.kicad_pro"))
            self.assertEqual(project.read(d, "b.kicad_pro"), b"{}")
            self.assertEqual(project.read(d, "b.kicad_dru"), b"(version 1)")
            self.assertIsNone(project.read(d, "notes.txt"))
            self.assertIsNone(project.read(d, "missing.kicad_pro"))
            self.assertIsNone(project.read(d, "dir.kicad_pro"))
            self.assertIsNone(project.read(d, os.path.join("..", os.path.basename(elsewhere), "secret.kicad_dru")))
            if hasattr(os, "symlink"):
                try:
                    os.symlink(os.path.join(elsewhere, "secret.kicad_dru"), os.path.join(d, "link.kicad_dru"))
                except OSError:
                    pass
                else:
                    self.assertIsNone(project.read(d, "link.kicad_dru"))
            with mock.patch.object(project, "MAX_BYTES", 1):
                self.assertIsNone(project.read(d, "b.kicad_pro"))



class Said(unittest.TestCase):
    """Guards: a rules file that is there and isn't sent is told apart from one that isn't there, and the notice names the files
    that are sent. Breaks if a link or an oversize .kicad_dru goes back to looking missing, and the board is routed under
    default rules while the notice says its rules were sent."""

    def test_a_link_or_a_large_file_is_said_not_missing(self):
        from plugins.blackstar_router import words

        with tempfile.TemporaryDirectory() as d:
            self.assertEqual(project.look(d, "b.kicad_pro"), (None, None))
            with open(os.path.join(d, "big.kicad_dru"), "wb") as f:
                f.truncate(project.MAX_BYTES + 1)
            self.assertEqual(project.look(d, "big.kicad_dru"), (None, project.TOO_LARGE))
            if hasattr(os, "symlink"):
                try:
                    os.symlink(os.path.join(d, "big.kicad_dru"), os.path.join(d, "b.kicad_dru"))
                except OSError:
                    return
                self.assertEqual(project.look(d, "b.kicad_dru"), (None, project.LINK))
        lines = words.sends("b.kicad_pcb", [".kicad_pro"], [("b.kicad_dru", project.LINK)])
        self.assertIn("with its .kicad_pro.", lines[0])
        self.assertIn("b.kicad_dru isn't sent: it is a link to another file", lines[1])
        self.assertIn("no project file", words.sends("b.kicad_pcb", [], [])[0])
        self.assertIn("save it in KiCad first", words.sends("b.kicad_pcb", [], [])[0])
        self.assertNotIn("save it", words.sends("b.kicad_pcb", [".kicad_pro"], [])[0])


if __name__ == "__main__":
    unittest.main()
