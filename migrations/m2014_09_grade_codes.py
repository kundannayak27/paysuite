# m2014_09_grade_codes.py
#
# Sept 2014 -- JRH
# The first terminals let site managers key the grade as free text and the longer spellings
# got into the stored shifts. Rewrite them to the two character codes the pay tables use.
# Run once against the shift archive, once against each open timesheet.
#
# This one predates rowtools and works on its own copy of the rows.

import copy

from paysuite.migrations import legacy_csv

TITLE = "grade spellings to two character codes (2014)"

# (as keyed, correct code)
RENAMES = [
    ("OP", "A1"),
    ("OPS", "A2"),
    ("OP2", "A2"),
    ("TCH", "B1"),
    ("TECH", "B1"),
    ("STCH", "B2"),
    ("STECH", "B2"),
    ("SPV", "S1"),
    ("TRN", "TR"),
    ("TRAINEE", "TR"),
]
LOOKUP = dict(RENAMES)

# These were seen in the archive and nobody could say what they were. Left alone; they fail
# validation and the site is asked.
# ("GEN", "??"), ("AGY", "??"), ("X", "??")
SEEN_UNKNOWN = ("GEN", "AGY", "X")

FIELD = "grade"


def describe():
    return ("Rewrites long and misspelt grade codes (OP, TECH, SPV, TRN ...) to the issue 1 two "
            "character codes. Grades already correct and grades we do not recognise are left as they "
            "are. Upper-cases and trims first. apply() returns (rows, count) -- not just the rows.")


def _norm(value):
    if value is None:
        return ""
    return str(value).strip().upper()


def _rows_of(data):
    """(header, rows, is_text)"""
    if isinstance(data, str):
        header, rows = legacy_csv.read_rows(data)
        return header, rows, True
    rows = [copy.copy(r) for r in data]
    header = list(rows[0].keys()) if rows else []
    return header, rows, False


def plan(rows):
    """List of (row number, column, old, new). Row numbers start at 1."""
    header, rows, is_text = _rows_of(rows)
    out = []
    n = 0
    for r in rows:
        n = n + 1
        old = r.get(FIELD)
        key = _norm(old)
        if key in LOOKUP:
            out.append((n, FIELD, old, LOOKUP[key]))
        elif key != "" and key != str(old):
            # only the case/blanks are wrong
            out.append((n, FIELD, old, key))
    return out


def apply(rows):
    """(rows, number of rows changed). Text in, text out."""
    header, rs, is_text = _rows_of(rows)
    changed = 0
    for r in rs:
        key = _norm(r.get(FIELD))
        if key in LOOKUP:
            r[FIELD] = LOOKUP[key]
            changed = changed + 1
        elif key != "" and key != r.get(FIELD):
            r[FIELD] = key
            changed = changed + 1
    if is_text:
        return legacy_csv.write_rows(header, rs), changed
    return rs, changed


def unknown_grades(rows):
    """Distinct grade values (after apply) that are not one of the pay table codes. For the follow-up."""
    from paysuite.tables import grades
    header, rs, is_text = _rows_of(rows)
    seen = {}
    for r in rs:
        key = _norm(r.get(FIELD))
        key = LOOKUP.get(key, key)
        if key and not grades.known_grade(key):
            seen[key] = seen.get(key, 0) + 1
    return seen


# ---------------------------------------------------------------------------------------------------
# Archive run. The shift archive is kept as one file per month, so the 2014 run was a loop over them.
# Kept for the audit trail: this is what was run, and the numbers it printed went in the ticket.

def run_archive(members):
    """members: list of (name, csv text). Returns (results, total) where results is a list of
    (name, new text, changed) and total is the number of rows changed in all."""
    results = []
    total = 0
    for name, text in members:
        new_text, changed = apply(text)
        results.append((name, new_text, changed))
        total = total + changed
    return results, total


def counts_by_grade(rows):
    """{grade as keyed: count} before migration. Useful to see which spellings were common."""
    header, rs, is_text = _rows_of(rows)
    out = {}
    for r in rs:
        key = _norm(r.get(FIELD))
        out[key] = out.get(key, 0) + 1
    return out


def spelling_report(rows):
    """Lines: spelling, count, goes to. Unknown spellings show '?'."""
    from paysuite.tables import grades
    lines = []
    counts = counts_by_grade(rows)
    keys = sorted(counts.keys())
    for key in keys:
        if key in LOOKUP:
            goes = LOOKUP[key]
        elif grades.known_grade(key):
            goes = key
        else:
            goes = "?"
        lines.append("%-10s %6d  %s" % (key or "(blank)", counts[key], goes))
    return lines


def check_header(rows):
    """True when a 'grade' column exists. The first extract of 2014 called it 'grd'; that one was
    fixed at source, so we only warn."""
    header, rs, is_text = _rows_of(rows)
    if FIELD in header:
        return True
    return False


def rename_table_lines():
    out = []
    for old, new in RENAMES:
        out.append("%-8s -> %s" % (old, new))
    return out


def by_employee(rows):
    """{employee: set of spellings} for people keyed under more than one spelling -- the site managers
    asked for this list so they could tell their supervisors off."""
    header, rs, is_text = _rows_of(rows)
    seen = {}
    for r in rs:
        who = (r.get("employee") or "").strip()
        seen.setdefault(who, set()).add(_norm(r.get(FIELD)))
    out = {}
    for who in seen:
        if len(seen[who]) > 1:
            out[who] = seen[who]
    return out


def would_collide(rows):
    """Rows whose long spelling and a correct code are both present for the same employee on the same
    clock-in day (a duplicate keyed under two spellings). Returns (employee, day) pairs.

    Never used in anger: the two shifts always had different ids so intake kept them.
    """
    header, rs, is_text = _rows_of(rows)
    seen = {}
    dup = []
    for r in rs:
        who = (r.get("employee") or "").strip()
        day = (r.get("clock_in") or "")[:10]
        key = (who, day)
        code = LOOKUP.get(_norm(r.get(FIELD)), _norm(r.get(FIELD)))
        if key in seen and seen[key] != code:
            dup.append(key)
        seen[key] = code
    return dup
