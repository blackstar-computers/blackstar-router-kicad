"""Guards the package KiCad's Plugin and Content Manager installs (package.py): metadata.json at the zip's root without download_*
keys, the plugin directly in plugins/ (plugin.json, route.py, requirements.txt, the code, the toolbar icons), the manager's 64x64
icon in resources/, nothing else (no tests, no caches, no git), the same bytes from the same files, and the metadata's version
the plugin's own.

Breaks if: a file the plugin needs is left out of the zip, or one it doesn't (a test, a cache, a settings file) goes in; the
version in metadata.json drifts from the plugin's VERSION; or a download_* key goes into the zip's metadata.json, which the
manager refuses.
"""

from __future__ import annotations

import hashlib
import importlib.util
import json
import os
import shutil
import tempfile
import unittest
import zipfile
from unittest import mock

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
_spec = importlib.util.spec_from_file_location("package", os.path.join(HERE, "package.py"))
package = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(package)
_bytes = package._bytes


class Package(unittest.TestCase):
    def build(self, url=None):
        d = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, d, True)
        return package.build(d, url)

    def test_the_layout_the_manager_installs(self):
        path, repo = self.build("https://example.invalid/p.zip")
        with zipfile.ZipFile(path) as z:
            names = z.namelist()
            meta = json.loads(z.read("metadata.json"))
        self.assertEqual(names[0], "metadata.json")
        for needed in ("plugins/plugin.json", "plugins/route.py", "plugins/requirements.txt", "plugins/blackstar_router/app.py", "resources/icon.png"):
            self.assertIn(needed, names)
        self.assertTrue(all(n == "metadata.json" or n.startswith(("plugins/", "resources/")) for n in names), names)
        self.assertFalse([n for n in names if "__pycache__" in n or n.endswith(".pyc") or "/tests/" in n or ".git" in n])
        v = meta["versions"][0]
        self.assertFalse([k for k in v if k.startswith("download_") or k == "install_size"])
        self.assertEqual(v["version"], package.plugin_version())
        self.assertEqual(v["runtime"], "ipc")
        theirs = json.loads(_bytes(repo))["versions"][0]
        self.assertEqual(theirs["download_sha256"], hashlib.sha256(_bytes(path)).hexdigest())
        self.assertEqual(theirs["download_size"], os.path.getsize(path))
        with zipfile.ZipFile(path) as z:
            self.assertEqual(theirs["install_size"], sum(i.file_size for i in z.infolist()))
        self.assertEqual(theirs["download_url"], "https://example.invalid/p.zip")

    def test_a_file_the_package_doesnt_name_fails_the_build(self):
        stray = os.path.join(HERE, "plugins", "blackstar_router", "Stray2.py")
        with open(stray, "w"):
            pass
        self.addCleanup(os.remove, stray)
        with self.assertRaisesRegex(package.PackageError, "doesn't name .*blackstar_router/Stray2.py"):
            package.entries()

    def test_the_version_is_read_from_a_checkout_with_windows_line_endings(self):
        # (git on Windows checks text files out with \r\n: the version was once read as bytes, and no line ended where it was looked for)
        d = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, d, True)
        os.makedirs(os.path.join(d, "plugins", "blackstar_router"))
        text = package._text("plugins", "blackstar_router", "__init__.py")
        with open(os.path.join(d, "plugins", "blackstar_router", "__init__.py"), "wb") as f:
            f.write(text.replace("\n", "\r\n").encode("utf-8"))
        version = package.plugin_version()
        with mock.patch.object(package, "HERE", d):
            self.assertEqual(package.plugin_version(), version)

    def test_the_same_files_make_the_same_bytes(self):
        a, _ = self.build()
        b, _ = self.build()
        self.assertEqual(_bytes(a), _bytes(b))


if __name__ == "__main__":
    unittest.main()
