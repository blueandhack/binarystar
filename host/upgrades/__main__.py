"""python3 host/upgrades <command>, as the systemd units run it (or python3 -m upgrades from host/)."""
import pathlib
import sys

# Run as a folder, Python puts host/upgrades/ itself first on the path, where a module could stand in for
# a standard one. Put host/ there instead: this package, and autoupdate.py and updates.py beside it.
sys.path[0] = str(pathlib.Path(__file__).resolve().parents[1])
from upgrades.cli import main  # noqa: E402

main()
