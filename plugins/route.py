"""The toolbar button's entry point: KiCad runs this file in the plugin's own environment when the button is pressed."""

import importlib
import os
import sys

# (the plugin writes no file of its own but its settings: not even Python's compiled copies of its modules into its folder)
sys.dont_write_bytecode = True
# (GTK 3 otherwise draws a scroll bar only while a pane is being scrolled: the window's list of a project's many net classes
# then gave no sign of the rows under it. For this process alone, and only where nothing set it already)
os.environ.setdefault("GTK_OVERLAY_SCROLLING", "0")
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

try:
    importlib.import_module("wx")
except ImportError as e:
    # (said where KiCad shows a plugin's output: its status bar, and from KiCad 11 on the bell at the end of it, in a box that shows some
    # 70 letters of a line. The window cannot say it: it is wxPython that draws the window)
    if sys.platform == "linux":
        how = "Install your system's package, then press the button again.\nUbuntu and Debian: sudo apt install python3-wxgtk4.0"
    else:
        how = "In Preferences → Plugins, choose KiCad's own Python interpreter,\nthen press the button again."
    print(f"Blackstar Router needs wxPython for its window.\n{how}\n({e})", end="", file=sys.stderr)
    sys.exit(1)


def run():
    from blackstar_router.app import main

    main()


run()
