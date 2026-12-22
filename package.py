"""The plugin's package for KiCad's Plugin and Content Manager, made from this folder's files alone (never from git's history):
a zip whose root holds metadata.json, plugins/ (what KiCad installs and runs: plugin.json, route.py, stackup.py, requirements.txt, the
blackstar_router package and its toolbar icons) and resources/icon.png (the manager's 64x64 icon), as
https://dev-docs.kicad.org/en/addons/ lays a plugin out. The zip's metadata.json carries no download_* keys (the manager's rule);
the copy for a repository, with the zip's size, SHA-256 and the address it will be served from, is written beside it.

    python package.py [--out DIR] [--url URL]

The same files make the same bytes: every entry's time is fixed and the entries are in name order. Standard library only.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import sys
import zipfile

HERE = os.path.dirname(os.path.abspath(__file__))
# (1980-01-01, the earliest time a zip can hold: the package's bytes depend on its files alone)
FIXED_TIME = (1980, 1, 1, 0, 0, 0)
# What the package carries from plugins/: KiCad's plugin declaration, its entry points and dependency list, the code, the icons.
CARRIED = re.compile(
    r"^(plugin\.json|route\.py|stackup\.py|requirements\.txt|__init__\.py|blackstar_router/[a-z_]+\.py"
    r"|icons/route-(light|dark)-(16|24|32|48|64)\.png)$"
)
# The manager's rules for the metadata (https://go.kicad.org/pcm/schemas/v2).
IDENTIFIER = re.compile(r"^[a-zA-Z][-a-zA-Z0-9.]{0,98}[a-zA-Z0-9]$")
VERSION = re.compile(r"^\d{1,4}(\.\d{1,4}(\.\d{1,6})?)?$")
KICAD_VERSION = re.compile(r"^\d{1,2}(\.\d{1,2}(\.\d{1,2})?)?$")
REQUIRED = ("name", "description", "description_full", "identifier", "type", "author", "license", "resources", "versions")


class PackageError(Exception):
    pass


def _bytes(path: str) -> bytes:
    with open(path, "rb") as f:
        return f.read()


def _text(*parts: str) -> str:
    """A file of this folder, by its path's parts, as text: a checkout with Windows' line endings reads as any other."""
    with open(os.path.join(HERE, *parts), encoding="utf-8") as f:
        return f.read()


def plugin_version() -> str:
    m = re.search(r'^VERSION = "([^"]+)"$', _text("plugins", "blackstar_router", "__init__.py"), re.M)
    if not m:
        raise PackageError("plugins/blackstar_router/__init__.py names no VERSION")
    return m.group(1)


def metadata() -> dict:
    """metadata.json, checked against the manager's rules and against the plugin's own version and identifier."""
    meta = json.loads(_text("metadata.json"))
    missing = [k for k in REQUIRED if k not in meta]
    if missing:
        raise PackageError(f"metadata.json lacks {', '.join(missing)}")
    if not IDENTIFIER.match(meta["identifier"]):
        raise PackageError(f"metadata.json's identifier {meta['identifier']!r} is not one the manager takes")
    declared = json.loads(_text("plugins", "plugin.json"))["identifier"]
    if declared != meta["identifier"]:
        raise PackageError(f"metadata.json's identifier {meta['identifier']!r} is not plugin.json's {declared!r}")
    if len(meta["versions"]) != 1:
        raise PackageError("metadata.json lists one version, the one this folder makes")
    v = meta["versions"][0]
    if v.get("version") != plugin_version() or not VERSION.match(v["version"]):
        raise PackageError(f"metadata.json's version {v.get('version')!r} is not the plugin's VERSION {plugin_version()!r}")
    for k in ("kicad_version", "kicad_version_max"):
        if k in v and not KICAD_VERSION.match(v[k]):
            raise PackageError(f"metadata.json's {k} {v[k]!r} is not a KiCad version")
    if v.get("runtime") != "ipc":
        raise PackageError("the plugin runs on KiCad's IPC API: metadata.json's version says runtime \"ipc\"")
    if any(k.startswith("download_") or k == "install_size" for k in v):
        raise PackageError("metadata.json in the package carries no download_* or install_size (the manager's rule)")
    return meta


def entries() -> list[tuple[str, bytes]]:
    """The package's entries, (name in the zip, bytes), in name order."""
    meta = metadata()
    out = [("metadata.json", (json.dumps(meta, indent=2, ensure_ascii=False) + "\n").encode("utf-8"))]
    plugins = os.path.join(HERE, "plugins")
    carried, unknown = [], []
    for root, dirs, files in os.walk(plugins):
        dirs[:] = sorted(d for d in dirs if d != "__pycache__")
        for f in sorted(files):
            rel = os.path.relpath(os.path.join(root, f), plugins).replace(os.sep, "/")
            if CARRIED.match(rel):
                carried.append(rel)
            elif not rel.endswith((".pyc", ".pyo")) and not f.startswith("."):
                unknown.append(rel)
    if unknown:
        # (never left out without a word: a module the plugin needs would be missing from the installed plugin)
        raise PackageError(f"plugins/ holds files the package doesn't name ({', '.join(unknown)}): add them to CARRIED or remove them")
    for rel in ("plugin.json", "route.py", "stackup.py", "requirements.txt", "blackstar_router/__init__.py", "blackstar_router/app.py"):
        if rel not in carried:
            raise PackageError(f"plugins/{rel} is missing")
    for rel in carried:
        out.append((f"plugins/{rel}", _bytes(os.path.join(plugins, rel))))
    icon = _bytes(os.path.join(HERE, "resources", "icon.png"))
    if icon[:8] != b"\x89PNG\r\n\x1a\n" or int.from_bytes(icon[16:20], "big") != 64 or int.from_bytes(icon[20:24], "big") != 64:
        raise PackageError("resources/icon.png is the manager's icon: a 64x64 PNG")
    out.append(("resources/icon.png", icon))
    return sorted(out)


def build(out_dir: str, url: str | None) -> tuple[str, str]:
    """Writes the zip and the repository's copy of the metadata; returns their paths."""
    os.makedirs(out_dir, exist_ok=True)
    version = plugin_version()
    path = os.path.join(out_dir, f"blackstar-router-kicad-{version}.zip")
    files = entries()
    with zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED, compresslevel=9) as z:
        for name, data in files:
            info = zipfile.ZipInfo(name, FIXED_TIME)
            info.compress_type = zipfile.ZIP_DEFLATED
            info.external_attr = 0o644 << 16
            z.writestr(info, data)
    data = _bytes(path)
    repo = json.loads(dict(files)["metadata.json"])
    v = repo["versions"][0]
    v["download_sha256"] = hashlib.sha256(data).hexdigest()
    v["download_size"] = len(data)
    # (all of it unpacked, metadata.json too: the official repository's check compares it with the zip)
    v["install_size"] = sum(len(b) for _, b in files)
    if url:
        v["download_url"] = url
    repo_path = os.path.join(out_dir, f"metadata-{version}.json")
    with open(repo_path, "w", encoding="utf-8") as f:
        json.dump(repo, f, indent=2, ensure_ascii=False)
        f.write("\n")
    return path, repo_path


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="Build the plugin's package for KiCad's Plugin and Content Manager.")
    ap.add_argument("--out", default=os.path.join(HERE, "dist"), help="where the zip and the repository's metadata go")
    ap.add_argument("--url", default=None, help="the address the zip will be served from (the repository copy's download_url)")
    a = ap.parse_args(argv)
    try:
        path, repo_path = build(a.out, a.url)
    except PackageError as e:
        print(f"package.py: {e}", file=sys.stderr)
        return 1
    print(path)
    print(repo_path)
    return 0


if __name__ == "__main__":
    sys.exit(main())
