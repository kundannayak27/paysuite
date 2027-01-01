"""Reading the timesheet export file (PS-27 clause 4.1)."""

from paysuite import constants
from paysuite.intake import normalise


class TimesheetError(Exception):
    """The file cannot be processed at all."""

    def __init__(self, message):
        Exception.__init__(self, message)
        self.message = message


def read_raw(path):
    try:
        with open(path, "rb") as handle:
            return handle.read()
    except (IOError, OSError):
        raise TimesheetError("cannot read %s" % path)


def split_lines(raw):
    """Lines of the file, decoded as Latin-1, without line endings.

    A final newline does not start an extra line. Both LF and CRLF endings are accepted.
    """
    text = raw.decode("latin-1")
    lines = text.split("\n")
    if lines and lines[-1] == "":
        lines.pop()
    result = []
    for line in lines:
        if line.endswith("\r"):
            line = line[:-1]
        result.append(line)
    return result


def check_header(lines):
    if not lines or normalise.strip(lines[0]) != constants.TIMESHEET_HEADER:
        raise TimesheetError("bad header")


def load(path):
    """All lines of a timesheet, header first. Raises TimesheetError."""
    lines = split_lines(read_raw(path))
    check_header(lines)
    return lines


def numbered_body(lines):
    """(line number, text) for every line after the header. Line numbers start at 2."""
    return [(number, text) for number, text in enumerate(lines[1:], 2)]
