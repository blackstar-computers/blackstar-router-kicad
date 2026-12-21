"""The plugin's own settings, in the folder KiCad gives a plugin for its data (kept when the plugin is updated or removed):
the person's key if they pasted one (with the router it was pasted for), the visitor token the router gave, and the date of
the Terms they accepted here.

The router is router.blackstar.inc, fixed in the code. BLACKSTAR_ROUTER_HOST names another for testing the plugin, https or
this computer's own address only, and a key is sent only to the router it was pasted for.

Storage: a plain JSON file. On macOS and Linux it is readable by its owner only from the moment it is made (0600), written
whole and put in place in one step, in a folder only its owner can open (0700, when the plugin makes it). On Windows it is
as private as the profile folder it is in.
"""

from __future__ import annotations

import json
import os
import tempfile
from dataclasses import asdict, dataclass

from .client import ROUTER_HOST, Credentials, check_host

FILE = "settings.json"
HOST_VARIABLE = "BLACKSTAR_ROUTER_HOST"


def router_host() -> str:
    """The router this plugin talks to: router.blackstar.inc, or the testing address the environment names (checked)."""
    override = os.environ.get(HOST_VARIABLE)
    return check_host(override) if override else ROUTER_HOST


@dataclass
class Settings:
    key: str | None = None
    # the router the key was pasted for: it is sent to no other
    key_host: str | None = None
    visitor: str | None = None
    # the router the visitor token was given by
    visitor_host: str | None = None
    # The version of the Terms (the router's own, opaque) the person accepted in this plugin: asked again when it changes.
    accepted_terms: str | None = None

    def credentials(self, host: str) -> Credentials:
        """Who the plugin is to that router: the key only if it was pasted for it, the visitor token only if it gave it."""
        return Credentials(
            key=self.key if self.key and self.key_host == host else None,
            visitor=self.visitor if self.visitor and self.visitor_host == host else None,
        )

    def __repr__(self) -> str:
        return (
            f"Settings(key={'…' if self.key else None}, key_host={self.key_host!r}, visitor={'…' if self.visitor else None}, "
            f"visitor_host={self.visitor_host!r}, accepted_terms={self.accepted_terms!r})"
        )


class SettingsUnreadable(Exception):
    """The settings file is there and could not be read. Not "no settings": the plugin says so and writes nothing over it,
    so a key in it is never lost to a fresh file."""

    def __init__(self, path: str, reason: str):
        super().__init__(f"The plugin's settings at {path} could not be read ({reason}). Fix the file or remove it, then try again.")
        self.path = path


def load(folder: str) -> Settings:
    """The settings, or Settings() when there is no file yet. A file that is there and can't be read raises SettingsUnreadable."""
    path = os.path.join(folder, FILE)
    try:
        with open(path, encoding="utf-8") as f:
            text = f.read()
    except FileNotFoundError:
        return Settings()
    except (OSError, UnicodeDecodeError) as e:
        raise SettingsUnreadable(path, str(e)) from None
    try:
        data = json.loads(text)
    except ValueError as e:
        raise SettingsUnreadable(path, f"not JSON: {e}") from None
    if not isinstance(data, dict):
        raise SettingsUnreadable(path, "not a JSON object")
    known = Settings.__dataclass_fields__
    wrong = [k for k, v in data.items() if k in known and not (v is None or isinstance(v, str))]
    if wrong:
        raise SettingsUnreadable(path, f"{', '.join(wrong)} not text")
    return Settings(**{k: v for k, v in data.items() if k in known})


def save(folder: str, settings: Settings) -> None:
    """Writes the settings whole (a new file put in place), readable by its owner only. A file there that can't be read is never
    written over (SettingsUnreadable): it may hold a key."""
    load(folder)
    if not os.path.isdir(folder):
        os.makedirs(folder, mode=0o700, exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=folder, prefix=".settings-", suffix=".json")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            json.dump(asdict(settings), f, indent=2)
        os.replace(tmp, os.path.join(folder, FILE))
    except BaseException:
        try:
            os.unlink(tmp)
        except OSError:
            pass
        raise
