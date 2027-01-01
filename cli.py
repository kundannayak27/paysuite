#!/usr/bin/env python3
"""paysuite command line: ``python3 cli.py <mode> <timesheet.csv>``.

Modes: register, payslip, costing, exceptions, export. The report goes to standard output.

Exit status: 0 when the report has nothing to flag, 1 when lines were rejected (or, for the
exceptions report, when anything was listed), 2 when the file could not be processed at all.
"""

import os
import sys

if __package__ in (None, ""):
    sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from paysuite import constants, settings  # noqa: E402
from paysuite.core import pipeline  # noqa: E402
from paysuite.intake.reader import TimesheetError  # noqa: E402

USAGE = "usage: paysuite <register|payslip|costing|exceptions|export> <timesheet.csv>\n"


def main(argv):
    if len(argv) != 3:
        sys.stderr.write(USAGE)
        return constants.EXIT_USAGE
    mode, path = argv[1], argv[2]
    if mode not in constants.MODES:
        sys.stderr.write("paysuite: unknown mode %s\n" % mode)
        return constants.EXIT_USAGE
    settings.use_profile()
    try:
        lines, status = pipeline.run_file(mode, path)
    except TimesheetError as err:
        sys.stderr.write("paysuite: %s\n" % err.message)
        return constants.EXIT_USAGE
    sys.stdout.flush()
    sys.stdout.buffer.write(("\n".join(lines) + "\n").encode("latin-1"))
    sys.stdout.buffer.flush()
    return status


if __name__ == "__main__":
    sys.exit(main(sys.argv))
