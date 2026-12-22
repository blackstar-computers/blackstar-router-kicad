"""The toolbar button's entry point: KiCad runs this file in the plugin's own environment when the button is pressed."""

import importlib.util
import os
import sys

# (the plugin writes no file of its own but its settings: not even Python's compiled copies of its modules into its folder)
sys.dont_write_bytecode = True
# (GTK 3 otherwise draws a scroll bar only while a pane is being scrolled: the window's list of a project's many net classes
# then gave no sign of the rows under it. For this process alone, and only where nothing set it already)
os.environ.setdefault("GTK_OVERLAY_SCROLLING", "0")
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

if importlib.util.find_spec("wx") is None:
    # (KiCad's own Python brings wxPython, which the window needs; said where KiCad shows a plugin's output:
    # its status bar)
    print(
        "Blackstar Router needs wxPython, which KiCad's own Python brings. "
        "In Preferences → Plugins, choose KiCad's own Python interpreter, then press the button again.",
        file=sys.stderr,
    )
    sys.exit(1)


def run():
    from blackstar_router.app import main

    main()


run()
