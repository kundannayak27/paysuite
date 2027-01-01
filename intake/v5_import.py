"""Importer for the paysuite 5 fixed-width timesheet format.

The old clocking terminals (replaced in 2024) wrote fixed-width records instead of CSV. Sites that
still have archives in that format convert them with ``tools/helpdesk.py convert`` before running them
through paysuite. The CSV this produces goes through the normal validation; nothing here decides
whether a shift is accepted.

Record layout (all fields space padded, 80 characters):

    cols  1-8   shift id
    cols  9-15  staff number
    cols 16-18  grade (issue 2 codes allowed: T1, T2, N1, SUP)
    cols 19-30  clock in, YYYYMMDDHHMM
    cols 31-42  clock out, YYYYMMDDHHMM
    cols 43-48  site
    cols 49-52  cost centre
    cols 53-55  break minutes
    cols 56-80  free text (supervisor's note), ignored
"""

from paysuite import constants
from paysuite.compat import issue2

RECORD_LENGTH = 80
LAYOUT = (
    ("shift_id", 0, 8),
    ("employee", 8, 15),
    ("grade", 15, 18),
    ("clock_in", 18, 30),
    ("clock_out", 30, 42),
    ("site", 42, 48),
    ("cost_centre", 48, 52),
    ("break_min", 52, 55),
    ("note", 55, 80),
)


class V5Record(object):
    def __init__(self, number, values):
        self.number = number
        self.values = values

    def get(self, name):
        return self.values.get(name, "")


class ConversionReport(object):
    def __init__(self):
        self.converted = 0
        self.skipped = []

    def skip(self, number, why):
        self.skipped.append((number, why))

    def lines(self):
        out = ["converted %d record(s)" % self.converted]
        for number, why in self.skipped:
            out.append("  record %d skipped: %s" % (number, why))
        return out


def parse_record(number, text):
    if len(text) < 55:
        return None
    text = text.ljust(RECORD_LENGTH)
    values = {}
    for name, first, last in LAYOUT:
        values[name] = text[first:last].strip()
    return V5Record(number, values)


def _stamp(compact):
    """'YYYYMMDDHHMM' -> 'YYYY-MM-DD HH:MM'. Anything else is passed through for validation to reject."""
    if len(compact) != 12 or not compact.isdigit():
        return compact
    return "%s-%s-%s %s:%s" % (compact[0:4], compact[4:6], compact[6:8], compact[8:10], compact[10:12])


def _grade(code):
    code = code.upper()
    if code in issue2.OLD_GRADE_CODES:
        return issue2.OLD_GRADE_CODES[code]
    return code


def to_csv_line(record):
    fields = [
        record.get("shift_id"),
        record.get("employee"),
        _grade(record.get("grade")),
        _stamp(record.get("clock_in")),
        _stamp(record.get("clock_out")),
        record.get("site"),
        record.get("cost_centre"),
        record.get("break_min").lstrip("0") or "0",
    ]
    return ",".join(fields)


def convert(text_lines):
    """(csv text, ConversionReport) for the lines of a v5 file."""
    report = ConversionReport()
    out = [constants.TIMESHEET_HEADER]
    for number, text in enumerate(text_lines, 1):
        if not text.strip():
            continue
        if text.startswith("*"):
            # comment / trailer records
            continue
        record = parse_record(number, text.rstrip("\r\n"))
        if record is None:
            report.skip(number, "record too short")
            continue
        out.append(to_csv_line(record))
        report.converted += 1
    return "\n".join(out) + "\n", report


def convert_file(source, target):
    with open(source, "r", encoding="latin-1") as handle:
        lines = handle.readlines()
    csv_text, report = convert(lines)
    with open(target, "w", encoding="latin-1", newline="") as handle:
        handle.write(csv_text)
    return report
