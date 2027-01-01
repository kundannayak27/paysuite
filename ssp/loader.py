"""Reading the HR and payroll feeds that SSP needs.

All the feeds are comma separated text with an optional header line and '#' comment lines.  Nothing is
opened at import time; read_file() opens a path when asked.  Every parser returns (rows, errors) and
never raises on a bad data line -- a bad line becomes a LoadError and the run goes on, because HR
re-keys the lines in the next day's file.

Feeds
    absence    claim_id,employee,grade,first,last,reason,fit_ref,cost_centre,site
    hire       employee,hire_date[,leaving_date]
    paydays    employee,payday,gross,kind          (gross in pounds, e.g. 412.50)
    patterns   see patterns.parse_pattern_line
    fitnotes   see fitnotes.parse_fitnote_line
"""

from paysuite.ssp import fitnotes, patterns
from paysuite.ssp.dayutil import parse_day
from paysuite.ssp.earnings import PAY_KINDS, PayHistory
from paysuite.ssp.incapacity import Absence, ALL_REASONS
from paysuite.ssp.pence import parse_pounds
from paysuite.tables.cost_centres import COST_CENTRES
from paysuite.tables.grades import GRADE_RATES


class LoadError(object):
    __slots__ = ("feed", "line_no", "text", "why")

    def __init__(self, feed, line_no, text, why):
        self.feed = feed
        self.line_no = line_no
        self.text = text
        self.why = why

    def __str__(self):
        return "%s line %d: %s  [%s]" % (self.feed, self.line_no, self.why, self.text.strip()[:60])

    def __repr__(self):
        return "LoadError(%r, %d, %r)" % (self.feed, self.line_no, self.why)


def read_file(path):
    fh = open(path, "r")
    try:
        return fh.read().splitlines()
    finally:
        fh.close()


def _data_lines(lines):
    """Generator of (line_no, text) skipping blanks, comments and a header (first line starting with a
    letter other than E that contains a comma-separated list of names)."""
    n = 0
    for raw in lines:
        n += 1
        t = raw.strip()
        if not t or t.startswith("#"):
            continue
        if n == 1 and t.lower().startswith(("claim_id", "employee", "ref,")):
            continue
        yield n, raw


def valid_staff_number(text):
    """E + 4 to 6 digits."""
    if len(text) < 5 or len(text) > 7:
        return False
    if text[0] != "E":
        return False
    return text[1:].isdigit()


def parse_absences(lines):
    rows = []
    errors = []
    seen_ids = set()
    for n, raw in _data_lines(lines):
        parts = [p.strip() for p in raw.rstrip("\r\n").split(",")]
        if len(parts) < 6:
            errors.append(LoadError("absence", n, raw, "too few fields"))
            continue
        while len(parts) < 9:
            parts.append("")
        claim_id, emp, grade, first_t, last_t, reason, fit_ref, cc, site = parts[:9]
        if not valid_staff_number(emp):
            errors.append(LoadError("absence", n, raw, "bad staff number"))
            continue
        grade = grade.upper()
        if grade not in GRADE_RATES:
            errors.append(LoadError("absence", n, raw, "unknown grade %s" % grade))
            continue
        first = parse_day(first_t)
        if first is None:
            errors.append(LoadError("absence", n, raw, "bad first day"))
            continue
        last = None
        if last_t:
            last = parse_day(last_t)
            if last is None:
                errors.append(LoadError("absence", n, raw, "bad last day"))
                continue
            if last < first:
                errors.append(LoadError("absence", n, raw, "last day before first day"))
                continue
        reason = reason.upper()
        if reason not in ALL_REASONS:
            errors.append(LoadError("absence", n, raw, "unknown reason %s" % reason))
            continue
        if cc and cc not in COST_CENTRES:
            errors.append(LoadError("absence", n, raw, "cost centre %s not on the list" % cc))
            continue
        if claim_id in seen_ids:
            errors.append(LoadError("absence", n, raw, "duplicate claim id"))
            continue
        seen_ids.add(claim_id)
        rows.append(Absence(claim_id, emp, grade, first, last, reason, fit_ref, cc, site.upper(), n))
    return rows, errors


def parse_hires(lines):
    """({employee: (hire_day, leaving_day or None)}, errors)"""
    out = {}
    errors = []
    for n, raw in _data_lines(lines):
        parts = [p.strip() for p in raw.split(",")]
        if len(parts) < 2 or len(parts) > 3:
            errors.append(LoadError("hire", n, raw, "expected 2 or 3 fields"))
            continue
        hire = parse_day(parts[1])
        if hire is None:
            errors.append(LoadError("hire", n, raw, "bad hire date"))
            continue
        leaving = None
        if len(parts) == 3 and parts[2]:
            leaving = parse_day(parts[2])
            if leaving is None or leaving < hire:
                errors.append(LoadError("hire", n, raw, "bad leaving date"))
                continue
        out[parts[0]] = (hire, leaving)
    return out, errors


def parse_paydays(lines):
    hist = PayHistory()
    errors = []
    count = 0
    for n, raw in _data_lines(lines):
        parts = [p.strip() for p in raw.split(",")]
        if len(parts) not in (3, 4):
            errors.append(LoadError("paydays", n, raw, "expected 3 or 4 fields"))
            continue
        day = parse_day(parts[1])
        gross = parse_pounds(parts[2])
        kind = parts[3].upper() if len(parts) == 4 and parts[3] else "F"
        if day is None or gross is None or gross < 0:
            errors.append(LoadError("paydays", n, raw, "bad date or amount"))
            continue
        if kind not in PAY_KINDS:
            errors.append(LoadError("paydays", n, raw, "bad pay kind %s" % kind))
            continue
        hist.add(parts[0], day, gross, kind)
        count += 1
    return hist, errors, count


def parse_patterns(lines):
    book = patterns.PatternBook()
    errors = []
    for n, raw in _data_lines(lines):
        try:
            emp, from_day, pat = patterns.parse_pattern_line(raw)
        except patterns.PatternError as exc:
            errors.append(LoadError("patterns", n, raw, str(exc)))
            continue
        book.add(emp, from_day, pat)
    return book, errors


def parse_fitnotes(lines):
    book = fitnotes.FitNoteBook()
    errors = []
    for n, raw in _data_lines(lines):
        try:
            note = fitnotes.parse_fitnote_line(raw)
            book.add(note)
        except fitnotes.FitNoteError as exc:
            errors.append(LoadError("fitnotes", n, raw, str(exc)))
    return book, errors


class Feeds(object):
    """Everything loaded for a run, plus the combined error list."""

    def __init__(self):
        self.absences = []
        self.hires = {}
        self.history = PayHistory()
        self.patterns = patterns.PatternBook()
        self.fitnotes = fitnotes.FitNoteBook()
        self.errors = []

    def load_text(self, absence=(), hire=(), paydays=(), pats=(), notes=()):
        a, e = parse_absences(absence)
        self.absences.extend(a)
        self.errors.extend(e)
        h, e = parse_hires(hire)
        self.hires.update(h)
        self.errors.extend(e)
        hist, e, _n = parse_paydays(paydays)
        for emp in hist.employees():
            for r in hist.for_employee(emp):
                self.history.add_record(r)
        self.errors.extend(e)
        book, e = parse_patterns(pats)
        for emp in book.employees():
            for from_day, pat in book._by_emp[emp]:
                self.patterns.add(emp, from_day, pat)
        self.errors.extend(e)
        fb, e = parse_fitnotes(notes)
        for ref in sorted(fb.by_ref):
            self.fitnotes.add(fb.by_ref[ref])
        self.errors.extend(e)
        return self

    def load_files(self, absence_path=None, hire_path=None, paydays_path=None, patterns_path=None,
                   fitnotes_path=None):
        def grab(p):
            if p is None:
                return ()
            return read_file(p)
        return self.load_text(grab(absence_path), grab(hire_path), grab(paydays_path),
                              grab(patterns_path), grab(fitnotes_path))

    def hire_day(self, employee):
        row = self.hires.get(employee)
        return row[0] if row else None

    def leaving_day(self, employee):
        row = self.hires.get(employee)
        return row[1] if row else None

    def error_lines(self):
        return [str(e) for e in self.errors]
