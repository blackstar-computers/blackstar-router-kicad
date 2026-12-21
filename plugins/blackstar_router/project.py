"""The project's files the plugin sends beside the board, so the route and its check keep the board's own rules: the
.kicad_pro and .kicad_dru named as the board is, read from the board's own folder alone, regular files only (no link is
followed), each capped. Anything else in the folder is never read.
"""

from __future__ import annotations

import os
import stat
from typing import Optional

SUFFIXES = (".kicad_pro", ".kicad_dru")
MAX_BYTES = 4 * 1024 * 1024


LINK = "a link to another file"
NOT_A_FILE = "not a plain file"
TOO_LARGE = f"larger than {MAX_BYTES // (1024 * 1024)} MB"
UNREADABLE = "not readable"


def look(folder: str, name: str) -> tuple[Optional[bytes], Optional[str]]:
    """`name` in `folder`: (its bytes, None); (None, None) where there is no such file, or the name isn't one of SUFFIXES or a
    plain name; (None, why) where it is there and isn't sent: a link (never followed), not a regular file, over MAX_BYTES, or
    unreadable. The window says the why, since the board is then routed without those rules."""
    if not name.endswith(SUFFIXES) or name != os.path.basename(name) or name in (".", "..") or (os.altsep and os.altsep in name):
        return None, None
    path = os.path.join(folder, name)
    try:
        st = os.lstat(path)
    except FileNotFoundError:
        return None, None
    except OSError:
        return None, UNREADABLE
    if stat.S_ISLNK(st.st_mode):
        return None, LINK
    if not stat.S_ISREG(st.st_mode):
        return None, NOT_A_FILE
    if st.st_size > MAX_BYTES:
        return None, TOO_LARGE
    flags = os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0) | getattr(os, "O_BINARY", 0)
    try:
        fd = os.open(path, flags)
    except OSError:
        return None, UNREADABLE
    with os.fdopen(fd, "rb") as f:
        if not stat.S_ISREG(os.fstat(f.fileno()).st_mode):
            return None, NOT_A_FILE
        data = f.read(MAX_BYTES + 1)
    return (data, None) if len(data) <= MAX_BYTES else (None, TOO_LARGE)


def read(folder: str, name: str) -> Optional[bytes]:
    """`name` in `folder`: its bytes, or None where it isn't sent (look says why)."""
    return look(folder, name)[0]
