"""Cost centre 2300 (Picking) splits into 2126 (ambient) and 2307 (chilled).  Nov 2019.

Finance opened the chilled chambers at three sites and wanted the picking hours costed separately
from the first Monday in November. Everything booked to 2300 from 2019-11-04 on is rewritten; hours
before that date stay on 2300, which finance kept open for the closing balances.

How a 2300 row is assigned (first rule that fits wins -- order matters, so do not tidy it):

  1. site in CHILLED_SITES                       -> 2307
  2. site in AMBIENT_ONLY_SITES                  -> 2126
  3. site in MIXED_SITES and grade is NT or TR   -> 2126   (night and trainee picking is all ambient)
  4. site in MIXED_SITES and the shift is a night start (clock-in 20:00-05:59) -> 2126
  5. site in MIXED_SITES                         -> 2307   (finance: "days are chilled")
  6. anything else                               -> unresolved, left on 2300, reported

Rule 5 is the one finance may change their mind on; it is written as data on purpose.
"""

from paysuite.core import dates

OLD = "2300"
AMBIENT = "2126"
CHILLED = "2307"
FIRST_DAY = "2019-11-04"

CHILLED_SITES = frozenset(["BHM2", "BRS3"])
AMBIENT_ONLY_SITES = frozenset(["MAN1", "LDS1", "GLA1", "NCL1"])
MIXED_SITES = frozenset(["MAN2", "LON1", "LON2"])

AMBIENT_GRADES = frozenset(["NT", "TR"])

# (name, test, answer) tests get (row, clock-in hour) and say yes or no. Walked in order.
RULES = (
    ("chilled-site", lambda r, h: r["site"] in CHILLED_SITES, CHILLED),
    ("ambient-site", lambda r, h: r["site"] in AMBIENT_ONLY_SITES, AMBIENT),
    ("mixed-night-grade", lambda r, h: r["site"] in MIXED_SITES and r["grade"] in AMBIENT_GRADES, AMBIENT),
    ("mixed-night-start", lambda r, h: r["site"] in MIXED_SITES and (h >= 20 or h < 6), AMBIENT),
    ("mixed-day", lambda r, h: r["site"] in MIXED_SITES, CHILLED),
)


def describe():
    return ("Splits cost centre 2300 (Picking) into 2126 (ambient) and 2307 (chilled) for shifts from "
            "2019-11-04: chilled sites -> 2307, ambient sites -> 2126, mixed sites by grade and start "
            "time. Rows that match no rule stay on 2300 and are reported. Earlier rows are untouched.")


def _view(row):
    """What the rules need from a row, tidied. Hour is None when clock-in cannot be read."""
    cin = str(row.get("clock_in", "")).strip()
    stamp = dates.parse_stamp(cin)
    day = None
    hour = None
    if stamp is not None:
        day = dates.day_text(dates.day_of(stamp))
        hour = int(cin[11:13])
    return {
        "site": str(row.get("site", "")).strip().upper(),
        "grade": str(row.get("grade", "")).strip().upper(),
        "cc": str(row.get("cost_centre", "")).strip(),
        "day": day,
        "hour": hour,
    }


def classify(row):
    """(new code, rule name) for a row. new code is None if the row is not affected or cannot be
    decided; the rule name then says which ('not-2300', 'before', 'no-time', 'none')."""
    v = _view(row)
    if v["cc"] != OLD:
        return None, "not-2300"
    if v["day"] is None:
        return None, "no-time"
    if v["day"] < FIRST_DAY:
        return None, "before"
    for name, test, answer in RULES:
        if test(v, v["hour"]):
            return answer, name
    return None, "none"


def _rows(data):
    if isinstance(data, str):
        lines = [l for l in data.splitlines() if l.strip()]
        head = [h.strip() for h in lines[0].split(",")]
        out = []
        for l in lines[1:]:
            cells = l.split(",")
            cells.extend([""] * (len(head) - len(cells)))
            out.append(dict(zip(head, cells)))
        return head, out, True
    return None, [dict(r) for r in data], False


def plan(rows):
    _, rs, _ = _rows(rows)
    found = []
    for i, row in enumerate(rs):
        new, why = classify(row)
        if new is not None:
            found.append({"row": i + 1, "field": "cost_centre", "old": OLD, "new": new, "note": why})
        elif why in ("none", "no-time"):
            found.append({"row": i + 1, "field": "cost_centre", "old": OLD, "new": None,
                          "note": "unresolved: " + why})
    return found


def apply(rows):
    head, rs, as_text = _rows(rows)
    for row in rs:
        new, why = classify(row)
        if new is not None:
            row["cost_centre"] = new
    if as_text:
        lines = [",".join(head)]
        for row in rs:
            lines.append(",".join(str(row.get(h, "")) for h in head))
        return "\n".join(lines) + "\n"
    return rs


def tally(rows):
    """{rule name: count} over the 2300 rows, for the finance sign-off sheet."""
    _, rs, _ = _rows(rows)
    out = {}
    for row in rs:
        new, why = classify(row)
        out[why] = out.get(why, 0) + 1
    out.pop("not-2300", None)
    return out


def hours_by_target(rows):
    """Paid-ish hours (clock-out minus clock-in minus break) that would land on each new code.

    Rough: ignores the clock change adjustment and the minimum break rule, finance only wanted the
    split to within a few percent to check the cost model.
    """
    _, rs, _ = _rows(rows)
    out = {}
    for row in rs:
        new, why = classify(row)
        if new is None:
            continue
        a = dates.parse_stamp(str(row.get("clock_in", "")).strip())
        b = dates.parse_stamp(str(row.get("clock_out", "")).strip())
        if a is None or b is None or b <= a:
            continue
        try:
            brk = int(str(row.get("break_min", "0")).strip() or "0")
        except ValueError:
            brk = 0
        out[new] = out.get(new, 0) + max(0, b - a - brk)
    return {k: round(v / 60.0, 2) for k, v in out.items()}


# The rollback finance asked for in 2020, when the chilled rule was disputed. Never needed.
# 2307 and 2126 rows were never booked directly before November 2019, so every such row from
# FIRST_DAY onwards can be put back on 2300. Rows booked directly afterwards would be lost, which is
# why nobody wanted to run it.
def undo(rows):
    head, rs, as_text = _rows(rows)
    for row in rs:
        cc = str(row.get("cost_centre", "")).strip()
        cin = str(row.get("clock_in", ""))[:10]
        if cc in (AMBIENT, CHILLED) and cin >= FIRST_DAY:
            row["cost_centre"] = OLD
    if as_text:
        lines = [",".join(head)]
        for row in rs:
            lines.append(",".join(str(row.get(h, "")) for h in head))
        return "\n".join(lines) + "\n"
    return rs


# ---------------------------------------------------------------------------------------------------
# Sign-off sheet for finance. Everything below was written for the November 2019 close and is only
# reporting; it does not change what the migration does.

def sheet_lines(rows):
    """Text lines: per site, how many 2300 rows went where. Sites are sorted; 'unresolved' last."""
    _, rs, _ = _rows(rows)
    table = {}
    for row in rs:
        new, why = classify(row)
        if why in ("not-2300", "before"):
            continue
        site = str(row.get("site", "")).strip().upper() or "(blank)"
        target = new if new is not None else "unresolved"
        inner = table.setdefault(site, {})
        inner[target] = inner.get(target, 0) + 1
    lines = ["%-8s %8s %8s %10s" % ("site", AMBIENT, CHILLED, "unresolved")]
    for site in sorted(table):
        inner = table[site]
        lines.append("%-8s %8d %8d %10d" % (site, inner.get(AMBIENT, 0), inner.get(CHILLED, 0),
                                             inner.get("unresolved", 0)))
    return lines


def unresolved_sites(rows):
    """Sites that have 2300 rows after the effective day matching no rule. Finance has to rule on
    each of these or add them to one of the site sets at the top."""
    _, rs, _ = _rows(rows)
    out = set()
    for row in rs:
        new, why = classify(row)
        if why == "none":
            out.add(str(row.get("site", "")).strip().upper())
    return sorted(out)


def rows_before(rows):
    """Number of 2300 rows older than the effective day (they stay on 2300)."""
    _, rs, _ = _rows(rows)
    n = 0
    for row in rs:
        new, why = classify(row)
        if why == "before":
            n += 1
    return n


def night_share(rows):
    """Share (0..1) of mixed-site 2300 rows that went ambient through the night rules. Finance
    wanted to know how much rule 5 was carrying. 0.0 when there are no mixed-site rows."""
    _, rs, _ = _rows(rows)
    total = 0
    night = 0
    for row in rs:
        new, why = classify(row)
        if why in ("mixed-night-grade", "mixed-night-start", "mixed-day"):
            total += 1
            if why != "mixed-day":
                night += 1
    if not total:
        return 0.0
    return night / float(total)


def apply_with_rules(rows, extra_rules):
    """Run with additional (name, test, answer) rules placed BEFORE the built in ones. For trying a
    finance suggestion without editing the module. The module's RULES are not changed."""
    global RULES
    saved = RULES
    RULES = tuple(extra_rules) + tuple(saved)
    try:
        return apply(rows)
    finally:
        RULES = saved


def sites_in_rules():
    """All site codes the rule sets mention, sorted. A site outside this list falls through to
    'none'."""
    return sorted(CHILLED_SITES | AMBIENT_ONLY_SITES | MIXED_SITES)
