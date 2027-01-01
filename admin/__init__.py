"""paysuite.admin -- the payroll team's admin command line.

Written for the payroll office in 2018 and added to every year since.  Run it as

    python -m paysuite.admin.main [global options] <group> <command> [options]

Command groups live one per module (``cmd_*``).  Everything the tool keeps lives in a store directory
given with --root (or the config file); nothing is written at import time.
"""

VERSION = "2.7.1"
VERSION_DATE = "2023-03-14"
