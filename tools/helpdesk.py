#!/usr/bin/env python3
"""Helpdesk and housekeeping commands.

    python3 tools/helpdesk.py explain TIMESHEET STAFF_NUMBER   breakdown of one employee's pay
    python3 tools/helpdesk.py convert OLD.dat NEW.csv           paysuite 5 fixed-width -> CSV export
    python3 tools/helpdesk.py clauses [CLAUSE]                  where each clause is implemented
"""

import os
import sys

if __package__ in (None, ""):
    sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))

from paysuite import settings  # noqa: E402
from paysuite.calc import explain  # noqa: E402
from paysuite.core import rules_catalogue  # noqa: E402
from paysuite.intake import merge, reader, v5_import, validate  # noqa: E402
from paysuite.intake.normalise import upper  # noqa: E402


def cmd_explain(args):
    if len(args) != 2:
        sys.stderr.write("usage: helpdesk.py explain TIMESHEET STAFF_NUMBER\n")
        return 2
    settings.use_profile()
    try:
        lines = reader.load(args[0])
    except reader.TimesheetError as err:
        sys.stderr.write("helpdesk: %s\n" % err.message)
        return 2
    by_employee, rejected = validate.validate(lines)
    name = upper(args[1])
    if name not in by_employee:
        sys.stderr.write("helpdesk: no accepted shifts for %s\n" % name)
        return 1
    shifts = merge.merge_punches(by_employee[name], rejected)
    for line in explain.explain_employee(name, shifts):
        print(line)
    return 0


def cmd_convert(args):
    if len(args) != 2:
        sys.stderr.write("usage: helpdesk.py convert SOURCE TARGET\n")
        return 2
    report = v5_import.convert_file(args[0], args[1])
    for line in report.lines():
        print(line)
    return 1 if report.skipped else 0


def cmd_clauses(args):
    if args:
        found = rules_catalogue.lookup(args[0])
        if not found:
            print("no entry for clause %s" % args[0])
            return 1
        for clause, title, module, function in found:
            print("%-7s %-40s %s.%s" % (clause, title, module, function))
        return 0
    for line in rules_catalogue.format_catalogue():
        print(line)
    return 0


COMMANDS = {"explain": cmd_explain, "convert": cmd_convert, "clauses": cmd_clauses}


def main(argv):
    if len(argv) < 2 or argv[1] not in COMMANDS:
        sys.stderr.write(__doc__)
        return 2
    return COMMANDS[argv[1]](argv[2:])


if __name__ == "__main__":
    sys.exit(main(sys.argv))
