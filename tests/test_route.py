"""Guards: the button pressed where wxPython is missing or can't load (KiCad 11 brings none; a wheel on a Linux without the libraries it
wants) says what to install, in KiCad's own place for a plugin's words.

Breaks if: a wxPython that is there but fails to load ends in a traceback, or a line of the message outgrows the box KiCad 11 shows it
in, some 70 letters wide with no wrapping."""

from __future__ import annotations

import os
import subprocess
import sys
import tempfile
import unittest

ROUTE = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "plugins", "route.py")


class NoWindowToolkit(unittest.TestCase):
    def test_a_wxpython_that_cant_load_is_said_with_what_to_do(self):
        with tempfile.TemporaryDirectory() as d:
            with open(os.path.join(d, "wx.py"), "w") as f:
                f.write('raise ImportError("libSDL2-2.0.so.0: cannot open shared object file: No such file or directory")\n')
            for platform, does in (("linux", "python3-wxgtk4.0"), ("win32", "KiCad's own Python interpreter")):
                code = f"import runpy, sys; sys.platform = {platform!r}; runpy.run_path({ROUTE!r}, run_name='__main__')"
                r = subprocess.run([sys.executable, "-X", "utf8", "-c", code], cwd=d, env={**os.environ, "PYTHONPATH": d}, capture_output=True, encoding="utf-8")
                self.assertEqual((r.returncode, r.stdout), (1, ""), r.stderr)
                lines = r.stderr.splitlines()
                self.assertEqual(lines[0], "Blackstar Router needs wxPython for its window.")
                self.assertIn(does, r.stderr)
                self.assertIn("libSDL2", lines[-1])
                self.assertNotIn("Traceback", r.stderr)
                self.assertLessEqual(max(map(len, lines[:-1])), 70)


if __name__ == "__main__":
    unittest.main()
