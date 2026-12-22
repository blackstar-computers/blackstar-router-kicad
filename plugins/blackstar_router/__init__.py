"""Blackstar Router for KiCad: route the open board on router.blackstar.inc and bring the routed copper back.

The plugin's own code: client.py (the router's v1 contract as the plugin calls it) and settings.py (its settings file).
Neither imports KiCad or a window toolkit, so both are used and tested without either.
"""

VERSION = "0.2.1"
IDENTIFIER = "inc.blackstar.router"
