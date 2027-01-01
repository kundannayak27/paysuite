# YTD store, issue 1 -> issue 2.   July 2020.   (tm)
#
# The year-to-date store is a three column CSV that payroll reads at the start of each run and
# rewrites at the end:
#
#     staff,ytd_gross,ytd_pension
#
# Issue 1 held gross and pension as whole PENCE ("184233"). Issue 2 holds POUNDS with exactly two
# decimals ("1842.33"), because the bank file people wanted to be able to open it in a spreadsheet
# without dividing by 100. This converts one to the other.
#
# Integer arithmetic only. Do not "simplify" this to float(x) / 100; 1842.33 is not 184233 / 100 in
# binary and we found out in the test run.
#
# Safe to run twice? NO. A value that already has a decimal point is refused with an error rather
# than divided again -- see _convert().

from paysuite.migrations.rowtools import MigrationError, emit_csv, load, need_columns

MONEY_COLS = ("ytd_gross", "ytd_pension")
ISSUE1_HEADER = ["staff", "ytd_gross", "ytd_pension"]


class BadAmount(Exception):
    pass


def describe():
    return ("YTD store issue 1 -> 2: ytd_gross and ytd_pension change from whole pence ('184233') to "
            "pounds with two decimals ('1842.33'). Blank cells stay blank. Refuses to run on a store "
            "that already holds decimals, so a second run is an error, not a hundredth of the money.")


def _convert(text):
    """pence text -> pounds text. Raises BadAmount."""
    t = text.strip()
    if t == "":
        return ""
    sign = ""
    if t[0] == "-":
        sign = "-"
        t = t[1:]
    elif t[0] == "+":
        t = t[1:]
    if "." in t:
        raise BadAmount("already has a decimal point: %r" % text)
    if not t.isdigit():
        raise BadAmount("not a whole number of pence: %r" % text)
    pence = int(t)
    pounds, rest = divmod(pence, 100)
    if pence == 0:
        sign = ""
    return "%s%d.%02d" % (sign, pounds, rest)


def _revert(text):
    """pounds text -> pence text. Only used by undo()."""
    t = text.strip()
    if t == "":
        return ""
    sign = ""
    if t[0] == "-":
        sign = "-"
        t = t[1:]
    if "." not in t:
        raise BadAmount("no decimal point: %r" % text)
    whole, frac = t.split(".")
    if len(frac) != 2 or not (whole + frac).isdigit():
        raise BadAmount("not pounds and pence: %r" % text)
    return sign + str(int(whole + frac))


def _scan(rows):
    """(header, rows, was_text, list of problems). Problems are (row number, column, why)."""
    header, rs, was_text = load(rows)
    need_columns(header, ("staff",) + MONEY_COLS, "ytd store")
    probs = []
    for n, r in enumerate(rs, 1):
        for col in MONEY_COLS:
            try:
                _convert(str(r.get(col, "")))
            except BadAmount as exc:
                probs.append((n, col, str(exc)))
    return header, rs, was_text, probs


def plan(rows):
    header, rs, was_text, probs = _scan(rows)
    out = []
    bad = set((n, c) for n, c, _ in probs)
    for n, r in enumerate(rs, 1):
        for col in MONEY_COLS:
            if (n, col) in bad:
                continue
            old = str(r.get(col, ""))
            new = _convert(old)
            if new != old:
                out.append((n, col, old, new))
    for n, col, why in probs:
        out.append((n, col, "?", "ERROR", why))
    return out


def apply(rows):
    header, rs, was_text, probs = _scan(rows)
    if probs:
        n, col, why = probs[0]
        raise MigrationError("row %d %s: %s (%d problem(s) in all; nothing changed)" % (n, col, why, len(probs)))
    for r in rs:
        for col in MONEY_COLS:
            r[col] = _convert(str(r.get(col, "")))
    if was_text:
        return emit_csv(header, rs)
    return rs


def undo(rows):
    """Back to pence. For the disaster recovery runbook only; loses nothing (all amounts are exact)."""
    header, rs, was_text = load(rows)
    need_columns(header, ("staff",) + MONEY_COLS, "ytd store")
    for r in rs:
        for col in MONEY_COLS:
            r[col] = _revert(str(r.get(col, "")))
    if was_text:
        return emit_csv(header, rs)
    return rs


def total_pence(rows, col):
    """Sum of a money column in pence, whichever issue the store is in. Used to prove a run."""
    header, rs, was_text = load(rows)
    total = 0
    for r in rs:
        v = str(r.get(col, "")).strip()
        if v == "":
            continue
        if "." in v:
            total += int(_revert(v))
        else:
            total += int(v)
    return total


def proof(before, after):
    """(ok, lines): the column totals in pence must be the same before and after."""
    lines = []
    ok = True
    for col in MONEY_COLS:
        a = total_pence(before, col)
        b = total_pence(after, col)
        lines.append("%-12s before %d after %d %s" % (col, a, b, "" if a == b else "MISMATCH"))
        if a != b:
            ok = False
    return ok, lines


def looks_like_issue1(rows):
    """True when every non-blank money cell is a whole number. A store with no money in it at all is
    not issue 1 -- there is no way to tell, and the answer is False."""
    header, rs, was_text = load(rows)
    seen = False
    for r in rs:
        for col in MONEY_COLS:
            v = str(r.get(col, "")).strip().lstrip("+-")
            if v == "":
                continue
            seen = True
            if not v.isdigit():
                return False
    return seen


def preview(rows, limit=5):
    """A few before/after lines to paste into the change ticket."""
    header, rs, was_text, probs = _scan(rows)
    lines = []
    for r in rs[:limit]:
        try:
            lines.append("%-8s %12s -> %-12s  %10s -> %s" % (
                r["staff"], r["ytd_gross"], _convert(r["ytd_gross"]),
                r["ytd_pension"], _convert(r["ytd_pension"])))
        except BadAmount as exc:
            lines.append("%-8s %s" % (r["staff"], exc))
    return lines


# Odd things seen in the live store the week this was written, and what was decided:
#   * a staff number with trailing spaces: left as is (the reader trims)
#   * three rows with a negative gross (back-pay clawbacks): converted, sign kept
#   * ytd_pension "0" for part-year starters: becomes "0.00", not blank
#   * one row with a pension but no gross: converted as it stands; nobody could say what it was


# ---------------------------------------------------------------------------------------------------
# Things added the week after, when the first live store was converted and somebody had to prove it.

def fmt_pounds(pence):
    """Whole pence (an int) as issue 2 text."""
    return _convert(str(pence))


def pence_of(text):
    """Issue 2 (or issue 1) cell as an int of pence. Blank is 0."""
    t = text.strip()
    if t == "":
        return 0
    if "." in t:
        return int(_revert(t))
    return int(t)


def biggest(rows, col="ytd_gross", n=5):
    """The n largest values in a column (pence), with staff numbers. For eyeballing the conversion:
    a value that is a hundred times too big or too small shows up here first."""
    header, rs, was_text = load(rows)
    pairs = []
    for r in rs:
        v = str(r.get(col, "")).strip()
        if v == "":
            continue
        pairs.append((pence_of(v), r.get("staff", "")))
    pairs.sort(reverse=True)
    return pairs[:n]


def zero_rows(rows):
    """Staff with a gross of zero or blank. They are kept (a leaver can come back mid-year)."""
    header, rs, was_text = load(rows)
    out = []
    for r in rs:
        if pence_of(str(r.get("ytd_gross", ""))) == 0:
            out.append(r.get("staff", ""))
    return out


def column_widths(rows):
    """Longest value in each column, before or after: the bank file layout had a fixed width of 12
    for gross and the 2020 numbers made it onto the edge of that."""
    header, rs, was_text = load(rows)
    out = {}
    for col in header:
        out[col] = max([len(str(r.get(col, ""))) for r in rs] + [len(col)])
    return out


def ratio_check(rows):
    """Staff whose pension is more than 5% of gross. Pension is 5% over a threshold so it cannot
    exceed 5% of gross; one that does has pence and pounds mixed up between the two columns."""
    header, rs, was_text = load(rows)
    out = []
    for r in rs:
        g = pence_of(str(r.get("ytd_gross", "")))
        p = pence_of(str(r.get("ytd_pension", "")))
        if g > 0 and p * 20 > g:
            out.append(r.get("staff", ""))
    return out


def sample(rows, step=50):
    """Every step-th row, as (staff, gross before, gross after). The conversion was spot checked
    by hand against payslips for a sample like this."""
    header, rs, was_text = load(rows)
    out = []
    for i in range(0, len(rs), step):
        r = rs[i]
        try:
            out.append((r["staff"], r["ytd_gross"], _convert(str(r["ytd_gross"]))))
        except BadAmount:
            out.append((r["staff"], r["ytd_gross"], None))
    return out
