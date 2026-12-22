"""The commands: python3 host/upgrades [list|scan|run <id>|poll|token|install|uninstall]."""
import sys

from . import __doc__ as USAGE
from .listing import scan, show
from .runs import poll, run
from .units import install, save_token, uninstall

COMMANDS = {"list": show, "scan": lambda: scan() and None, "poll": poll, "token": save_token, "install": install,
            "uninstall": uninstall}


def main():
    cmd = sys.argv[1] if len(sys.argv) > 1 else "list"
    if cmd == "run":
        run(sys.argv[2] if len(sys.argv) > 2 else None)
    elif cmd in COMMANDS:
        COMMANDS[cmd]()
    else:
        sys.exit(USAGE)
