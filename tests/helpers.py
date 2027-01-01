"""Shared helpers for the paysuite tests.

Run the suite from /app:

    cd /app && python3 -m unittest discover -s paysuite/tests -t .
"""

import os
import sys
import tempfile

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

from paysuite import constants, settings  # noqa: E402
from paysuite.core import pipeline  # noqa: E402
from paysuite.intake import reader  # noqa: E402

HERE = os.path.dirname(os.path.abspath(__file__))
DATA = os.path.join(HERE, "data")
EXPECTED = os.path.join(DATA, "expected")
CLI = os.path.join(os.path.dirname(HERE), "cli.py")
HEADER = constants.TIMESHEET_HEADER

_counter = [0]


def setup_settings():
    settings.reset()
    settings.use_profile()


def shift(employee, start, end, grade="A1", site="MAN1", cc="2126", brk=0, sid=None):
    """One timesheet line. ``start``/``end`` are 'YYYY-MM-DD HH:MM'."""
    if sid is None:
        _counter[0] += 1
        sid = "T%06d" % _counter[0]
    return ",".join([sid, employee, grade, start, end, site, cc, str(brk)])


def timesheet(rows):
    return "\n".join([HEADER] + list(rows)) + "\n"


def run_text(mode, text):
    """(output text, exit status) for a timesheet given as text, run in-process."""
    setup_settings()
    lines = reader.split_lines(text.encode("latin-1"))
    reader.check_header(lines)
    out, status = pipeline.produce(mode, lines)
    return "\n".join(out) + "\n", status


def run_file(mode, path):
    setup_settings()
    out, status = pipeline.run_file(mode, path)
    return "\n".join(out) + "\n", status


def staff_for(text, batch=False):
    """EmployeePay objects for a timesheet given as text."""
    setup_settings()
    lines = reader.split_lines(text.encode("latin-1"))
    by_employee, rejected = pipeline.accept_lines("costing" if batch else "register", lines)
    return pipeline.build_staff(by_employee, rejected), rejected


def write_temp(text, name=None):
    if name is None:
        handle, path = tempfile.mkstemp(suffix=".csv")
        os.close(handle)
    else:
        path = os.path.join(tempfile.gettempdir(), name)
    with open(path, "wb") as out:
        out.write(text.encode("latin-1"))
    return path


def data_files():
    return sorted(os.path.join(DATA, name) for name in os.listdir(DATA) if name.endswith(".csv"))


def expected_path(csv_path, mode):
    stem = os.path.splitext(os.path.basename(csv_path))[0]
    return os.path.join(EXPECTED, "%s.%s.txt" % (stem, mode))


def read_bytes(path):
    with open(path, "rb") as handle:
        return handle.read()
