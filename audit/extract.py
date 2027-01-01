"""Auditor extracts.

The external auditors want flat CSV files they can load into their own tools: one row per pay line,
one per employee, one per sign-off, one per change. Column names and order are fixed by the 2019
engagement letter; add columns only at the end.

Nothing here touches the disk unless ``write_extract`` is called. The ``rows_*`` functions return lists
of lists (first row the header) so that they can be checked without files.
"""

import csv
import io
import os
from collections import namedtuple

from paysuite.audit.hashing import sha256_text
from paysuite.core.dates import day_text, parse_stamp, day_of

EMPLOYEE_HEADER = ["staff_no", "agency", "grade", "home_site", "main_cc", "lines", "paid_hours",
                   "gross", "bonus", "pension", "tax", "ni", "net"]
LINE_HEADER = ["staff_no", "shift_id", "work_date", "in", "out", "site", "cost_centre", "grade",
               "paid_min", "regular_min", "overtime_min", "night_min", "holiday", "seventh", "basic",
               "extra", "night_pay", "allowance", "callin_pay", "rest_pay", "line_total"]
SIGNOFF_HEADER = ["ident", "run", "code", "staff_no", "amount", "actor", "role", "stamp", "reason",
                  "voids"]
CHANGE_HEADER = ["stamp", "actor", "table", "key", "old", "new", "reason", "ticket"]
TRAIL_HEADER = ["seq", "stamp", "actor", "kind", "subject", "detail", "digest"]


def money_text(pence):
    sign = "-" if pence < 0 else ""
    pence = abs(pence)
    return "%s%d.%02d" % (sign, pence // 100, pence % 100)


def hours_text(minutes):
    """Minutes as decimal hours to two places, truncated (auditors reperform it the same way)."""
    return "%d.%02d" % (minutes // 60, (minutes % 60) * 100 // 60)


def flag(value):
    return "Y" if value else "N"


# ---- row builders --------------------------------------------------------------------------------------

def rows_employees(run):
    rows = [EMPLOYEE_HEADER]
    for name in sorted(run):
        emp = run[name]
        paid = sum(l.paid for l in emp.lines)
        rows.append([name, flag(emp.agency), emp.grade or "", emp.home_site or "", emp.main_cc or "",
                     len(emp.lines), hours_text(paid), money_text(emp.gross), money_text(emp.bonus),
                     money_text(emp.pension), money_text(emp.tax), money_text(emp.ni),
                     money_text(emp.net)])
    return rows


def rows_lines(run, only_staff=None):
    rows = [LINE_HEADER]
    for name in sorted(run):
        if only_staff is not None and name not in only_staff:
            continue
        for line in sorted(run[name].lines, key=lambda l: l.shift.sort_key()):
            sh = line.shift
            rows.append([name, sh.shift_id, day_text(line.day) if line.day else sh.in_text[:10],
                         sh.in_text, sh.out_text, sh.site, sh.cc, sh.grade, line.paid, line.regular,
                         line.overtime, line.night, flag(line.holiday), flag(line.seventh),
                         money_text(line.basic), money_text(line.extra), money_text(line.night_pay),
                         money_text(line.allowance), money_text(line.callin_pay),
                         money_text(line.rest_pay), money_text(line.total)])
    return rows


def rows_signoffs(ledger):
    rows = [SIGNOFF_HEADER]
    for s in ledger:
        rows.append([s.ident, s.run, s.code, s.employee, money_text(s.amount), s.actor, s.role,
                     s.stamp, s.reason, s.voids])
    return rows


def rows_changes(log):
    rows = [CHANGE_HEADER]
    for c in log:
        rows.append([c.stamp, c.actor, c.table, c.key, c.old, c.new, c.reason, c.ticket])
    return rows


def rows_trail(trail, since=None, until=None):
    lo = parse_stamp(since) if since else None
    hi = parse_stamp(until) if until else None
    rows = [TRAIL_HEADER]
    for rec in trail.records:
        when = parse_stamp(rec.stamp)
        if lo is not None and when < lo:
            continue
        if hi is not None and when > hi:
            continue
        rows.append([rec.seq, rec.stamp, rec.actor, rec.kind, rec.subject, rec.detail, rec.digest])
    return rows


# ---- CSV text and files ------------------------------------------------------------------------------

def to_csv(rows):
    """CSV text, CRLF line ends (the auditors' loader insists), every field quoted only if it must be."""
    buf = io.StringIO()
    writer = csv.writer(buf, lineterminator="\r\n")
    for row in rows:
        writer.writerow(row)
    return buf.getvalue()


def from_csv(text):
    return [row for row in csv.reader(io.StringIO(text))]


def control_total(rows, column):
    """Sum of a money column, in pence, for the control line at the end of a file."""
    head = rows[0]
    idx = head.index(column)
    total = 0
    for row in rows[1:]:
        text = str(row[idx])
        if not text:
            continue
        neg = text.startswith("-")
        whole, _, frac = text.lstrip("-").partition(".")
        pence = int(whole) * 100 + int((frac + "00")[:2])
        total += -pence if neg else pence
    return total


def with_control_line(rows, column):
    """Rows plus a final ``#TOTAL`` row carrying the record count and the column total."""
    out = [list(r) for r in rows]
    foot = ["#TOTAL", len(rows) - 1] + [""] * (len(rows[0]) - 2)
    idx = rows[0].index(column)
    if idx >= 2:
        foot[idx] = money_text(control_total(rows, column))
    out.append(foot)
    return out


def write_extract(folder, name, rows, trail=None, actor="extract", stamp=None):
    """Write ``<folder>/<name>.csv`` and a ``<name>.csv.sha`` beside it. Returns (path, digest).

    When a trail and a stamp are given, the issue is recorded in it and the new trail is returned as a
    third element; otherwise the third element is None.
    """
    text = to_csv(rows)
    digest = sha256_text(text)
    path = os.path.join(folder, name + ".csv")
    with open(path, "w", encoding="utf-8", newline="") as handle:
        handle.write(text)
    with open(path + ".sha", "w", encoding="utf-8") as handle:
        handle.write("%s  %s.csv\n" % (digest, name))
    new_trail = None
    if trail is not None and stamp is not None:
        from paysuite.audit.constants import EV_EXTRACT
        from paysuite.audit.trail import append
        new_trail = append(trail, stamp, actor, EV_EXTRACT, "extract:%s" % name,
                           "%d rows sha %s" % (len(rows) - 1, digest[:12]))
    return path, digest, new_trail


def check_extract(path):
    """True when a written extract still matches its ``.sha`` file."""
    sha_path = path + ".sha"
    if not (os.path.exists(path) and os.path.exists(sha_path)):
        return False
    with open(path, encoding="utf-8", newline="") as handle:
        text = handle.read()
    with open(sha_path, encoding="utf-8") as handle:
        stated = handle.read().split()[0]
    return sha256_text(text) == stated


# ---- filtering and reconciling -----------------------------------------------------------------------

def employees_over(run, pence):
    """Staff with gross over a figure; the auditors pick their 'high value' sample from this."""
    return sorted(n for n, e in run.items() if e.gross > pence)


def lines_on_day(run, day):
    out = []
    for name in sorted(run):
        for line in run[name].lines:
            if day_of(parse_stamp(line.shift.in_text)) == day:
                out.append((name, line))
    return out


def reconcile(run):
    """Do the extract totals tie back to the run? Returns a list of problem strings.

    The employee file's gross must equal the sum of the line file's totals plus bonuses.
    """
    emp_rows = rows_employees(run)
    line_rows = rows_lines(run)
    problems = []
    emp_gross = control_total(emp_rows, "gross")
    emp_bonus = control_total(emp_rows, "bonus")
    line_total = control_total(line_rows, "line_total")
    if emp_gross != line_total + emp_bonus:
        problems.append("gross %s != lines %s + bonus %s" % (
            money_text(emp_gross), money_text(line_total), money_text(emp_bonus)))
    if len(emp_rows) - 1 != len(run):
        problems.append("employee rows do not match the run")
    return problems


def column(rows, name):
    idx = rows[0].index(name)
    return [r[idx] for r in rows[1:]]


def distinct_count(rows, name):
    return len(set(column(rows, name)))


# ---- the standard pack ---------------------------------------------------------------------------------

PACK_FILES = ("employees", "lines", "signoffs", "changes", "trail")


def build_pack(run, ledger, log, trail):
    """{file name: rows} for the standard auditor pack."""
    return {
        "employees": with_control_line(rows_employees(run), "gross"),
        "lines": with_control_line(rows_lines(run), "line_total"),
        "signoffs": rows_signoffs(ledger),
        "changes": rows_changes(log),
        "trail": rows_trail(trail),
    }


def write_pack(folder, pack, period):
    """Write every file in the pack as ``<period>-<name>.csv``. Returns {name: digest}."""
    out = {}
    for key in PACK_FILES:
        if key in pack:
            _path, digest, _t = write_extract(folder, "%s-%s" % (period, key), pack[key])
            out[key] = digest
    return out


def pack_summary(pack):
    return ["%-10s %6d rows" % (k, len(v) - 1) for k, v in sorted(pack.items())]


# 2019 layout: single file, no header, fixed order. Auditors' old macro still reads it.
def old_flat_line(name, emp):
    return "%s,%s,%d,%d,%d,%d,%d" % (name, "A" if emp.agency else "D", emp.gross, emp.pension, emp.tax,
                                      emp.ni, emp.net)


# ---- samples for the auditors ----------------------------------------------------------------

Pick = namedtuple("Pick", "score item stratum")


def score(seed, item):
    """First 8 hex digits of sha256(seed|item) as an integer."""
    return int(sha256_text("%s|%s" % (seed, item))[:8], 16)


def lowest(seed, items, count):
    """The ``count`` items with the lowest scores, in score order."""
    ranked = sorted(((score(seed, i), i) for i in items))
    return [i for _s, i in ranked[:count]]


def stratified(seed, groups, per_group):
    """``groups`` is {stratum: [items]}. Returns a list of Pick, strata in name order."""
    picks = []
    for stratum in sorted(groups):
        ranked = sorted(((score(seed, i), i) for i in groups[stratum]))
        for s, i in ranked[:per_group]:
            picks.append(Pick(s, i, stratum))
    return picks


def by_value_band(run, bands):
    """Group staff numbers of a run by gross band. ``bands`` is an ascending list of pence limits;
    the last group is everything above the final limit."""
    groups = {}
    for name, emp in run.items():
        label = None
        for limit in bands:
            if emp.gross <= limit:
                label = "<=%d" % limit
                break
        if label is None:
            label = ">%d" % bands[-1]
        groups.setdefault(label, []).append(name)
    return groups


def by_site(run):
    """Staff numbers grouped by the site of their first line (home site if there are no lines)."""
    groups = {}
    for name, emp in run.items():
        if emp.lines:
            site = sorted(emp.lines, key=lambda l: l.shift.sort_key())[0].shift.site
        else:
            site = emp.home_site or "?"
        groups.setdefault(site, []).append(name)
    return groups


def sample_size(population, confidence=95, tolerable_pct=5):
    """Rule-of-thumb attribute sample size used by the old audit manual.

    Table lookup, not statistics: the manual gave 45/60/78 for 90/95/99 confidence at 5% tolerable
    deviation and scaled by 5/tolerable for other tolerances. Never more than the population.
    """
    base = {90: 45, 95: 60, 99: 78}.get(confidence)
    if base is None:
        raise ValueError("confidence must be 90, 95 or 99")
    size = (base * 5 + tolerable_pct - 1) // tolerable_pct
    return min(size, population)


def line_population(run, staff):
    """(staff, shift id) pairs for the chosen staff, sorted, so a line sample can be drawn."""
    out = []
    for name in sorted(staff):
        for line in run[name].lines:
            out.append("%s/%s" % (name, line.shift.shift_id))
    return sorted(out)


def draw(seed, run, per_employee_lines=2, employees=25):
    """A whole standard sample: employees by value band, then lines for each. Returns a dict."""
    groups = by_value_band(run, [50000, 100000, 150000])
    per_group = max(1, employees // max(1, len(groups)))
    picks = stratified(seed, groups, per_group)
    staff = [p.item for p in picks]
    lines = []
    for name in sorted(staff):
        pool = ["%s/%s" % (name, l.shift.shift_id) for l in run[name].lines]
        lines.extend(lowest("%s:%s" % (seed, name), pool, per_employee_lines))
    return {"seed": seed, "staff": sorted(staff), "lines": sorted(lines),
            "strata": dict((p.item, p.stratum) for p in picks)}


def overlap(first, second):
    """Items in both samples (the auditors want to know how much two seeds overlap)."""
    return sorted(set(first) & set(second))
