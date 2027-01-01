"""Checks to run over migrated data before anyone relies on it.

Each check takes rows (list of dicts, or CSV text) and returns a list of ``Finding``. Nothing here
raises on bad data -- the point is to list it. A finding is a warning unless its ``level`` says
otherwise; the migrations' own tests only look at ``errors()``.

Rules restated from PS-27 issue 3 where a check needs them (staff number shape, the agency block, the
YTD layouts). They are written out again here on purpose: the checks must keep working on data
described by an older issue of the standard.
"""

import re

from paysuite.core import dates
from paysuite.migrations import rowtools
from paysuite.migrations.rowtools import clean
from paysuite.tables import cost_centres, grades, sites

ERROR = "error"
WARN = "warn"

STAFF_PATTERN = re.compile(r"^E[0-9]{4,6}$")
SITE_PATTERN = re.compile(r"^[A-Z0-9]{2,6}$")
POUNDS_PATTERN = re.compile(r"^-?[0-9]+\.[0-9]{2}$")
PENCE_PATTERN = re.compile(r"^-?[0-9]+$")


class Finding(object):
    def __init__(self, level, row, column, text):
        self.level = level
        self.row = row
        self.column = column
        self.text = text

    def __str__(self):
        where = "row %s" % self.row if self.row else "file"
        if self.column:
            where += " " + self.column
        return "%-5s %s: %s" % (self.level, where, self.text)

    __repr__ = __str__


def errors(findings):
    return [f for f in findings if f.level == ERROR]


def _rows(data):
    header, rows, _ = rowtools.load(data)
    return header, rows


# -- timesheets ------------------------------------------------------------------------------------
def staff_number_ok(value):
    return STAFF_PATTERN.match(value) is not None


def check_timesheet(data):
    """Field level checks of a v6 timesheet. Unknown sites are a warning (the registry lags the
    terminals, see tables.sites); everything else is an error."""
    header, rows = _rows(data)
    out = []
    missing = [c for c in rowtools.TIMESHEET_FIELDS if c not in header]
    if missing:
        return [Finding(ERROR, 0, None, "missing column(s): " + ", ".join(missing))]
    seen_ids = {}
    for n, row in enumerate(rows, 1):
        sid = clean(row["shift_id"])
        if sid == "":
            out.append(Finding(ERROR, n, "shift_id", "blank"))
        elif sid in seen_ids:
            out.append(Finding(WARN, n, "shift_id", "also on row %d" % seen_ids[sid]))
        else:
            seen_ids[sid] = n
        who = clean(row["employee"])
        if not staff_number_ok(who):
            out.append(Finding(ERROR, n, "employee", "%r is not E and 4-6 digits" % who))
        grade = clean(row["grade"])
        if not grades.known_grade(grade):
            out.append(Finding(ERROR, n, "grade", "%r is not a grade" % grade))
        a = dates.parse_stamp(clean(row["clock_in"]))
        b = dates.parse_stamp(clean(row["clock_out"]))
        if a is None:
            out.append(Finding(ERROR, n, "clock_in", "%r is not a time" % clean(row["clock_in"])))
        if b is None:
            out.append(Finding(ERROR, n, "clock_out", "%r is not a time" % clean(row["clock_out"])))
        if a is not None and b is not None and b <= a:
            out.append(Finding(ERROR, n, "clock_out", "not after clock_in"))
        site = clean(row["site"])
        if not SITE_PATTERN.match(site):
            out.append(Finding(ERROR, n, "site", "%r is not 2-6 letters or digits" % site))
        elif site not in sites.SITE_NAMES:
            out.append(Finding(WARN, n, "site", "%s is not in Annex B" % site))
        cc = clean(row["cost_centre"])
        if not cost_centres.is_valid(cc):
            level = ERROR
            text = "%r is not a cost centre" % cc
            if cc in cost_centres.CLOSED:
                text = "%s is closed (%s)" % (cc, cost_centres.CLOSED[cc])
            out.append(Finding(level, n, "cost_centre", text))
        brk = clean(row["break_min"])
        if not brk.isdigit():
            out.append(Finding(ERROR, n, "break_min", "%r is not whole minutes" % brk))
    return out


def check_agency_consistency(data):
    """Warn when one person is both agency and direct in the same file after the E973 move.

    Legitimate for a person converted part way through the file, but then the direct rows must come
    after every agency row. Anything else is a renumbering that went wrong.
    """
    header, rows = _rows(data)
    if "employee" not in header or "clock_in" not in header:
        return []
    by_person = {}
    for n, row in enumerate(rows, 1):
        by_person.setdefault(clean(row["employee"]), []).append((clean(row["clock_in"]), n))
    out = []
    # people are linked by the converted numbers only, so this needs the conversion list
    from paysuite.migrations import m2024_06_staff_blocks as blocks
    for old, (new, day) in blocks.CONVERSIONS.items():
        late_old = [n for stamp, n in by_person.get(old, []) if stamp[:10] >= day]
        early_new = [n for stamp, n in by_person.get(new, []) if stamp[:10] < day]
        for n in late_old:
            out.append(Finding(ERROR, n, "employee", "%s after %s: should be %s" % (old, day, new)))
        for n in early_new:
            out.append(Finding(WARN, n, "employee", "%s before its effective day %s" % (new, day)))
    return out


# -- ytd store -------------------------------------------------------------------------------------
def ytd_issue(data):
    """1, 2 or 3 for a store (see m2022_04_ytd_store_issue3.layout_of); 0 when it cannot be told."""
    from paysuite.migrations import m2022_04_ytd_store_issue3 as issue3
    return issue3.layout_of(data)


def check_ytd(data, issue=None):
    """Checks a store against the layout of its issue. ``issue`` defaults to what it looks like."""
    header, rows = _rows(data)
    if issue is None:
        issue = ytd_issue(data)
    out = []
    if issue not in (1, 2, 3):
        return [Finding(ERROR, 0, None, "cannot tell which issue this store is")]
    expect = ["staff", "ytd_gross", "ytd_pension"] + (["rest_premiums"] if issue == 3 else [])
    if header != expect:
        out.append(Finding(ERROR, 0, None, "header is %s, issue %d has %s"
                           % (",".join(header), issue, ",".join(expect))))
        return out
    pattern = PENCE_PATTERN if issue == 1 else POUNDS_PATTERN
    seen = {}
    for n, row in enumerate(rows, 1):
        who = clean(row["staff"])
        if not staff_number_ok(who):
            out.append(Finding(ERROR, n, "staff", "%r is not a staff number" % who))
        if who in seen:
            out.append(Finding(ERROR, n, "staff", "duplicate of row %d" % seen[who]))
        seen[who] = n
        for col in ("ytd_gross", "ytd_pension"):
            v = clean(row[col])
            if v and not pattern.match(v):
                what = "whole pence" if issue == 1 else "pounds and two decimals"
                out.append(Finding(ERROR, n, col, "%r is not %s" % (v, what)))
        if issue == 3:
            c = clean(row["rest_premiums"])
            if not c.isdigit():
                out.append(Finding(ERROR, n, "rest_premiums", "%r is not a whole count" % c))
            elif int(c) > 78:
                out.append(Finding(WARN, n, "rest_premiums", "%s is more than 3 a period for a year" % c))
        gross = clean(row["ytd_gross"])
        pension = clean(row["ytd_pension"])
        if gross and pension and pattern.match(gross) and pattern.match(pension):
            g = _pence(gross)
            p = _pence(pension)
            if g > 0 and p * 20 > g:
                # pension is 5% of pay over a threshold, so it can never reach 5% of gross
                out.append(Finding(WARN, n, "ytd_pension", "more than 5% of gross"))
    return out


def _pence(text):
    sign = -1 if text.startswith("-") else 1
    text = text.lstrip("-")
    if "." in text:
        whole, frac = text.split(".")
        return sign * (int(whole) * 100 + int(frac))
    return sign * int(text)


# -- comparing before and after ---------------------------------------------------------------------
def same_rows(before, after, ignore=()):
    """True when the two have the same number of rows and differ only in the ``ignore`` columns."""
    _, a = _rows(before)
    _, b = _rows(after)
    if len(a) != len(b):
        return False
    for x, y in zip(a, b):
        for key in set(x) | set(y):
            if key in ignore:
                continue
            if clean(x.get(key)) != clean(y.get(key)):
                return False
    return True


def changed_columns(before, after):
    """Sorted names of columns with any difference. Rows must line up (same count)."""
    header_a, a = _rows(before)
    header_b, b = _rows(after)
    if len(a) != len(b):
        raise rowtools.MigrationError("row counts differ: %d vs %d" % (len(a), len(b)))
    cols = set()
    for x, y in zip(a, b):
        for key in set(x) | set(y):
            if clean(x.get(key)) != clean(y.get(key)):
                cols.add(key)
    return sorted(cols)


def idempotent(module, data):
    """True when running the migration twice gives what running it once gives. Most are not and say
    so by raising on the second run; that counts as a no here, not as a failure."""
    try:
        once = module.apply(data)
        if isinstance(once, tuple):
            once = once[0]
        twice = module.apply(once)
        if isinstance(twice, tuple):
            twice = twice[0]
    except rowtools.MigrationError:
        return False
    return once == twice


def run_all(data, kind):
    """Every check that fits ``kind`` ('timesheet' or 'ytd')."""
    if kind == "timesheet":
        return check_timesheet(data) + check_agency_consistency(data)
    if kind == "ytd":
        return check_ytd(data)
    raise rowtools.MigrationError("unknown kind %r" % kind)


def report_lines(findings, limit=30):
    lines = [str(f) for f in findings[:limit]]
    if len(findings) > limit:
        lines.append("... and %d more" % (len(findings) - limit))
    if not findings:
        lines.append("no findings")
    return lines


# ---------------------------------------------------------------------------------------------------
# Whole file checks.

def duplicate_lines(data):
    """Row pairs (first, second) that are identical in every column. A migration never creates a
    duplicate, but running it over a file that was concatenated twice does not remove them."""
    header, rows = _rows(data)
    seen = {}
    out = []
    for n, row in enumerate(rows, 1):
        key = tuple(clean(row.get(h)) for h in header)
        if key in seen:
            out.append((seen[key], n))
        else:
            seen[key] = n
    return out


def blank_cells(data, columns=None):
    """(row, column) of every empty cell in the given columns (default: all)."""
    header, rows = _rows(data)
    names = header if columns is None else columns
    out = []
    for n, row in enumerate(rows, 1):
        for name in names:
            if clean(row.get(name)) == "":
                out.append((n, name))
    return out


def weeks_covered(data):
    """Number of distinct pay weeks (Monday start) a timesheet covers, from clock_in."""
    header, rows = _rows(data)
    weeks = set()
    for row in rows:
        stamp = dates.parse_stamp(clean(row.get("clock_in")))
        if stamp is not None:
            weeks.add(dates.week_commencing(dates.day_of(stamp)))
    return len(weeks)


def clock_window(data):
    """(first, last) clock-in text of a timesheet, or None when there is no readable time."""
    header, rows = _rows(data)
    seen = [clean(r.get("clock_in")) for r in rows if dates.parse_stamp(clean(r.get("clock_in"))) is not None]
    if not seen:
        return None
    return min(seen), max(seen)


def shifts_over(data, limit_minutes=960):
    """Rows whose clock-out minus clock-in is over the limit (the suite rejects shifts over 16 hours
    after the clock change adjustment; here the adjustment is ignored, so treat as a hint)."""
    header, rows = _rows(data)
    out = []
    for n, row in enumerate(rows, 1):
        a = dates.parse_stamp(clean(row.get("clock_in")))
        b = dates.parse_stamp(clean(row.get("clock_out")))
        if a is not None and b is not None and b - a > limit_minutes:
            out.append(n)
    return out


def overlaps(data):
    """Pairs of rows (earlier, later) for one employee whose shifts overlap in time."""
    header, rows = _rows(data)
    by_person = {}
    for n, row in enumerate(rows, 1):
        a = dates.parse_stamp(clean(row.get("clock_in")))
        b = dates.parse_stamp(clean(row.get("clock_out")))
        if a is None or b is None:
            continue
        by_person.setdefault(clean(row.get("employee")), []).append((a, b, n))
    out = []
    for who, spans in by_person.items():
        spans.sort()
        for i in range(1, len(spans)):
            if spans[i][0] < spans[i - 1][1]:
                out.append((spans[i - 1][2], spans[i][2]))
    return sorted(out)


def summary_counts(findings):
    """{'error': n, 'warn': n}"""
    out = {ERROR: 0, WARN: 0}
    for f in findings:
        out[f.level] = out.get(f.level, 0) + 1
    return out


def by_column(findings):
    """{column: count}; file level findings are under '(file)'."""
    out = {}
    for f in findings:
        key = f.column or "(file)"
        out[key] = out.get(key, 0) + 1
    return out
