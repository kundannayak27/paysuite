"""Timesheet format v5 -> v6 (February 2018).

v5 was the fixed width record the first clocking terminals wrote. v6 is the comma separated export
with a header line that the suite reads today. The terminals were not replaced until 2024, so for six
years v5 archives kept arriving from the sites that had not been cut over, and this was run on each.

(``intake.v5_import`` is the later, tidier converter that ``helpdesk convert`` uses. It was written
from this one. They differ in a few places -- see the notes at the bottom -- and the differences
matter for archives older than 2016.)

Input
-----
``rows`` is the file as lines of text: a list of strings, or one string with newlines, or a list of
dicts with the line under the key ``"line"``. Output is a list of v6 row dicts, or CSV text if text
went in.

Record layout, 80 columns, space padded (0-based slices):

    0:8    shift id          42:48  site
    8:15   staff number      48:52  cost centre
    15:18  grade             52:55  break minutes
    18:30  clock in          55:80  note, discarded
    30:42  clock out

Clock times are YYYYMMDDHHMM. Archives from before the 2016 firmware have only ten digits,
YYMMDDHHMM; a two digit year below 70 means 20yy.

A line starting with ``*`` is a control record. ``*HDR`` opens a file, ``*END`` closes it and carries
the count of detail records, which is checked.
"""

from paysuite.migrations.rowtools import MigrationError, TIMESHEET_FIELDS, emit_csv

NAME = "timesheet-v6"

SLICES = (
    ("shift_id", 0, 8),
    ("employee", 8, 15),
    ("grade", 15, 18),
    ("clock_in", 18, 30),
    ("clock_out", 30, 42),
    ("site", 42, 48),
    ("cost_centre", 48, 52),
    ("break_min", 52, 55),
)
MIN_LENGTH = 55

# Grade codes the v5 terminals could send. Same list as the 2016 grade migration; copied because
# this module must work on its own against an archive that never saw that migration.
V5_GRADES = {"T1": "TR", "T2": "TR", "N1": "NT", "SUP": "S1"}

# reader states
S_START, S_BODY, S_AFTER_END = range(3)


class V5Problem(object):
    """A line we could not convert, and why. Not an error: the line is simply not in the output."""

    def __init__(self, number, text, why):
        self.number = number
        self.text = text
        self.why = why

    def __repr__(self):
        return "V5Problem(%d, %r)" % (self.number, self.why)


class V5Reader(object):
    """Walks the lines of a v5 file and sorts them into detail records and problems.

    State machine, because the control records are the only way to tell a truncated file from a
    complete one:

        START --*HDR--> BODY --*END--> AFTER_END
        START --detail--> BODY            (files from before the header record existed)
        AFTER_END --detail--> problem "record after trailer"
    """

    def __init__(self):
        self.state = S_START
        self.records = []
        self.problems = []
        self.declared = None
        self.seen_header = False

    def feed(self, number, line):
        text = line.rstrip("\r\n")
        if not text.strip():
            return
        if text.startswith("*"):
            self._control(number, text)
            return
        if self.state == S_AFTER_END:
            self.problems.append(V5Problem(number, text, "record after trailer"))
            return
        if self.state == S_START:
            self.state = S_BODY
        rec = self._detail(number, text)
        if rec is not None:
            self.records.append(rec)

    def _control(self, number, text):
        tag = text[1:4].upper()
        if tag == "HDR":
            if self.state != S_START or self.seen_header:
                self.problems.append(V5Problem(number, text, "second header"))
                return
            self.seen_header = True
            self.state = S_BODY
        elif tag == "END":
            digits = text[4:].strip()
            if digits.isdigit():
                self.declared = int(digits)
            self.state = S_AFTER_END
        # anything else (*REM, *SITE ...) is a comment

    def _detail(self, number, text):
        if len(text) < MIN_LENGTH:
            self.problems.append(V5Problem(number, text, "record too short"))
            return None
        text = text.ljust(80)
        out = {"_line": number}
        for name, a, b in SLICES:
            out[name] = text[a:b].strip()
        return out

    def finish(self):
        if self.declared is not None and self.declared != len(self.records) + self._short_count():
            self.problems.append(V5Problem(0, "", "trailer says %d records, file has %d"
                                           % (self.declared, len(self.records) + self._short_count())))
        elif self.seen_header and self.state != S_AFTER_END:
            self.problems.append(V5Problem(0, "", "no trailer record (file truncated?)"))
        return self

    def _short_count(self):
        n = 0
        for p in self.problems:
            if p.why == "record too short":
                n += 1
        return n


# ---------------------------------------------------------------------------------------------------
def _lines(rows):
    if isinstance(rows, str):
        return rows.splitlines(), True
    lines = []
    for item in rows:
        if isinstance(item, dict):
            lines.append(item.get("line", ""))
        else:
            lines.append(item)
    return lines, False


def stamp_v6(compact):
    """'YYYY-MM-DD HH:MM' for a 12 or 10 digit stamp. Anything else is returned unchanged so that
    validation can complain about it with the right line number."""
    if not compact.isdigit():
        return compact
    if len(compact) == 10:
        yy = int(compact[0:2])
        century = "20" if yy < 70 else "19"
        compact = century + compact
    if len(compact) != 12:
        return compact
    return "%s-%s-%s %s:%s" % (compact[0:4], compact[4:6], compact[6:8], compact[8:10], compact[10:12])


def grade_v6(code):
    code = code.strip().upper()
    return V5_GRADES.get(code, code)


def break_v6(text):
    """Break minutes without the zero padding; blank is zero."""
    text = text.strip()
    if text == "":
        return "0"
    if text.isdigit():
        return str(int(text))
    return text


def convert_record(rec):
    row = {}
    for name in TIMESHEET_FIELDS:
        row[name] = rec[name]
    row["grade"] = grade_v6(rec["grade"])
    row["clock_in"] = stamp_v6(rec["clock_in"])
    row["clock_out"] = stamp_v6(rec["clock_out"])
    row["site"] = rec["site"].upper()
    row["break_min"] = break_v6(rec["break_min"])
    return row


def read(rows):
    """(reader, was_text) after feeding every line."""
    lines, was_text = _lines(rows)
    reader = V5Reader()
    for number, line in enumerate(lines, 1):
        reader.feed(number, line)
    return reader.finish(), was_text


# ---------------------------------------------------------------------------------------------------
def describe():
    return ("Converts v5 fixed width timesheet records to the v6 CSV layout. Stamps become YYYY-MM-DD "
            "HH:MM (10 digit pre-2016 stamps are widened), issue 2 grade codes are renamed, break "
            "minutes lose their padding, the note column is dropped. Control records are checked and "
            "not converted. Lines that cannot be converted are reported, never guessed at.")


def plan(rows):
    """One tuple per output row, then one per problem: ('row', line, shift_id, employee) and
    ('skip', line, why). The report printer knows both shapes."""
    reader, _ = read(rows)
    out = []
    for rec in reader.records:
        out.append(("row", rec["_line"], rec["shift_id"], rec["employee"]))
    for p in reader.problems:
        out.append(("skip", p.number, p.why))
    return out


def apply(rows):
    reader, was_text = read(rows)
    if not reader.records and reader.problems:
        raise MigrationError("nothing convertible: %s" % reader.problems[0].why)
    converted = [convert_record(r) for r in reader.records]
    if was_text:
        return emit_csv(list(TIMESHEET_FIELDS), converted)
    return converted


def problems(rows):
    reader, _ = read(rows)
    return list(reader.problems)


# ---------------------------------------------------------------------------------------------------
# How this differs from intake.v5_import (kept for the next person who finds an archive that
# converts differently depending on which one they used):
#
#   * 10 digit stamps: widened here, passed through there (and then rejected by validation).
#   * the trailer count is checked here, ignored there.
#   * grades: only the four terminal codes here, there it follows compat.issue2.
#   * here a duplicate shift id inside one file is reported; there, intake's merge deals with it.
# TODO(2018-03): duplicates are only reported by dup_ids() below, nothing calls it yet.

def dup_ids(rows):
    reader, _ = read(rows)
    seen = {}
    dup = []
    for rec in reader.records:
        sid = rec["shift_id"]
        if sid in seen:
            dup.append((sid, seen[sid], rec["_line"]))
        else:
            seen[sid] = rec["_line"]
    return dup


def line_count(rows):
    """Number of detail records in a v5 file (cheap; does not convert)."""
    reader, _ = read(rows)
    return len(reader.records)


def fixed_width(row):
    """Inverse of convert_record, for the one test archive we wanted to round trip. Stamps are
    written in the 12 digit form always."""
    def compact(stamp):
        return stamp.replace("-", "").replace(" ", "").replace(":", "")
    cells = [
        row["shift_id"].ljust(8)[:8],
        row["employee"].ljust(7)[:7],
        row["grade"].ljust(3)[:3],
        compact(row["clock_in"]).ljust(12)[:12],
        compact(row["clock_out"]).ljust(12)[:12],
        row["site"].ljust(6)[:6],
        row["cost_centre"].ljust(4)[:4],
        str(row["break_min"]).rjust(3, "0")[:3],
    ]
    return "".join(cells).ljust(80)


# ---------------------------------------------------------------------------------------------------
# Multi-file archives. The sites mailed in a month at a time, as one file with the *HDR / *END pair
# repeated. The reader above stops at the first trailer, so these are split first.

def split_files(lines):
    """List of line lists, one per *HDR ... *END block. Lines before the first *HDR (if any) are a
    file of their own. A final block with no *END is kept; the reader will flag it as truncated."""
    blocks = []
    current = []
    for line in lines:
        text = line.rstrip("\r\n")
        if text.upper().startswith("*HDR") and current:
            blocks.append(current)
            current = []
        current.append(line)
        if text.upper().startswith("*END"):
            blocks.append(current)
            current = []
    if current:
        blocks.append(current)
    return blocks


def convert_archive(lines):
    """Convert every file in an archive. Returns (rows, problems): rows is one list for all files,
    problems a list of (file number, V5Problem). File numbers start at 1."""
    all_rows = []
    all_problems = []
    for number, block in enumerate(split_files(lines), 1):
        reader, _ = read(block)
        for rec in reader.records:
            all_rows.append(convert_record(rec))
        for prob in reader.problems:
            all_problems.append((number, prob))
    return all_rows, all_problems


def problem_lines(problems):
    out = []
    for number, prob in problems:
        out.append("file %d line %d: %s" % (number, prob.number, prob.why))
    return out


# ---------------------------------------------------------------------------------------------------
# Spot checks used while the 2018 conversion was being tried out against the live archive.

def check_roundtrip(row):
    """True when a v6 row survives v6 -> v5 line -> v6. Breaks (correctly) for rows whose
    break is more than 999 or whose employee is longer than seven characters."""
    reader = V5Reader()
    reader.feed(1, fixed_width(row))
    if not reader.records:
        return False
    back = convert_record(reader.records[0])
    for name in TIMESHEET_FIELDS:
        if back[name] != row[name]:
            return False
    return True


def stamp_histogram(rows):
    """{'4 digit year': n} -- how many stamps were 12 digit, 10 digit, or other. The sites on the
    pre-2016 firmware were found by this."""
    lines, was_text = _lines(rows)
    out = {"12": 0, "10": 0, "other": 0}
    for line in lines:
        text = line.rstrip("\r\n")
        if not text.strip() or text.startswith("*") or len(text) < MIN_LENGTH:
            continue
        stamp = text.ljust(80)[18:30].strip()
        if stamp.isdigit() and len(stamp) == 12:
            out["12"] += 1
        elif stamp.isdigit() and len(stamp) == 10:
            out["10"] += 1
        else:
            out["other"] += 1
    return out


def sites_seen(rows):
    """Distinct sites in a v5 file, upper-cased, in order of first appearance."""
    reader, _ = read(rows)
    seen = []
    for rec in reader.records:
        site = rec["site"].upper()
        if site not in seen:
            seen.append(site)
    return seen


def span(rows):
    """(first clock-in, last clock-in) as v6 stamps over the detail records, or None for an empty
    file. Stamps that did not convert are ignored. String comparison is fine for v6 stamps."""
    reader, _ = read(rows)
    stamps = []
    for rec in reader.records:
        text = stamp_v6(rec["clock_in"])
        if len(text) == 16 and text[10] == " ":
            stamps.append(text)
    if not stamps:
        return None
    return min(stamps), max(stamps)
