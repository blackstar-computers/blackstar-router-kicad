"""The board's stackup from a command, for an agent or a script: prints it as JSON, or sets it (blackstar_router/restack.py)."""

import os
import sys

# (as route.py: nothing is written into the plugin's folder)
sys.dont_write_bytecode = True
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))


def run():
    from blackstar_router.restack import main

    sys.exit(main())


if __name__ == "__main__":
    run()
