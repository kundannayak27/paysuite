"""The function reports from before the framework existed (2016-2019).

These are still run: Leeds and Glasgow have them on their month end checklist and nobody has
had the heart to tell them the class based packs say the same thing. Do not tidy them. They
use module level counters and a global line width on purpose -- see ``set_width``.

Changes
-------
2016-03  R.Haldane   first version, agency list and grade hours
2016-11  R.Haldane   regional summary
2017-06  R.Haldane   site overtime (hours only, no money)
2018-02  D.Okafor    money columns added; pence -> pounds via ``_p``
2019-01  D.Okafor    cost centre listing, uses tables.cost_centres
2019-09  D.Okafor    'compat' switch for the issue 2 grade names, now a no-op
"""

from paysuite.core import dates
from paysuite.tables import cost_centres, grades, sites

_WIDTH = 78
_LINES_PRINTED = 0
_COMPAT = False          # was: print the issue 2 grade names. Not used since 2020.


def set_width(w):
    global _WIDTH
    _WIDTH = w


def _count(n=1):
    global _LINES_PRINTED
    _LINES_PRINTED = _LINES_PRINTED + n


def lines_printed():
    return _LINES_PRINTED


def _p(pence):
    """pence -> 'pounds.pence' text, no commas (the 2018 layout had none)."""
    if pence < 0:
        return "-%d.%02d" % (-pence // 100, -pence % 100)
    return "%d.%02d" % (pence // 100, pence % 100)


def _h(mins):
    """minutes -> hours with two decimals, truncated (NOT rounded; the old reports truncated)."""
    return "%d.%02d" % (mins // 60, (mins % 60) * 100 // 60)


def _title(text):
    t = []
    t.append("=" * _WIDTH)
    t.append(text)
    t.append("=" * _WIDTH)
    _count(3)
    return t


def agency_list(staff):
    """List of agency workers with hours and gross. 2016 layout."""
    out = _title("AGENCY WORKERS")
    out.append("%-8s %-5s %8s %12s" % ("NUMBER", "GRADE", "HOURS", "GROSS"))
    n = 0
    th = 0
    tg = 0
    for e in staff:
        if not e.agency:
            continue
        hrs = 0
        for l in e.lines:
            hrs = hrs + l.paid
        out.append("%-8s %-5s %8s %12s" % (e.name, e.grade or "?", _h(hrs), _p(e.gross)))
        _count()
        n = n + 1
        th = th + hrs
        tg = tg + e.gross
    out.append("-" * _WIDTH)
    out.append("%-14s %8s %12s   (%d workers)" % ("TOTAL", _h(th), _p(tg), n))
    _count(2)
    return out


def grade_hours(staff):
    """Hours by grade, regular and overtime. Only grades seen are listed, in table order."""
    seen = {}
    for e in staff:
        for l in e.lines:
            g = l.shift.grade
            if g not in seen:
                seen[g] = [0, 0, 0]
            seen[g][0] = seen[g][0] + l.regular
            seen[g][1] = seen[g][1] + l.overtime
            seen[g][2] = seen[g][2] + l.paid
    out = _title("HOURS BY GRADE")
    out.append("%-5s %-20s %10s %10s %10s" % ("GRADE", "DESCRIPTION", "REGULAR", "OVERTIME", "PAID"))
    order = sorted(grades.GRADE_RATES.keys())
    for g in order + sorted([k for k in seen if k not in grades.GRADE_RATES]):
        if g not in seen:
            continue
        r = seen[g]
        out.append("%-5s %-20s %10s %10s %10s" % (g, grades.describe(g), _h(r[0]), _h(r[1]), _h(r[2])))
        _count()
    return out


def regional_summary(staff):
    """By region from the site table. Sites not in the table fall into OTHER."""
    reg = {}
    for e in staff:
        for l in e.lines:
            r = sites.region_of(l.shift.site)
            if r not in reg:
                reg[r] = {"shifts": 0, "paid": 0, "pay": 0, "ppl": {}}
            reg[r]["shifts"] += 1
            reg[r]["paid"] += l.paid
            reg[r]["pay"] += l.total
            reg[r]["ppl"][e.name] = 1
    out = _title("REGIONAL SUMMARY")
    out.append("%-12s %7s %7s %10s %13s" % ("REGION", "PEOPLE", "SHIFTS", "HOURS", "PAY"))
    keys = sorted(reg.keys())
    gp = 0
    for k in keys:
        d = reg[k]
        out.append("%-12s %7d %7d %10s %13s" % (k, len(d["ppl"]), d["shifts"], _h(d["paid"]), _p(d["pay"])))
        gp += d["pay"]
        _count()
    out.append("%-12s %7s %7s %10s %13s" % ("ALL", "", "", "", _p(gp)))
    return out


def site_overtime(staff, money=True):
    """Overtime by site. money=False gives the 2017 hours-only layout."""
    t = {}
    for e in staff:
        for l in e.lines:
            s = l.shift.site
            if s not in t:
                t[s] = [0, 0, 0]
            t[s][0] += l.paid
            t[s][1] += l.overtime
            t[s][2] += l.extra
    out = _title("SITE OVERTIME")
    if money:
        out.append("%-6s %10s %10s %12s" % ("SITE", "PAID", "OVERTIME", "PREMIUM"))
    else:
        out.append("%-6s %10s %10s" % ("SITE", "PAID", "OVERTIME"))
    for s in sorted(t):
        if money:
            out.append("%-6s %10s %10s %12s" % (s, _h(t[s][0]), _h(t[s][1]), _p(t[s][2])))
        else:
            out.append("%-6s %10s %10s" % (s, _h(t[s][0]), _h(t[s][1])))
        _count()
    return out


def cc_listing(staff):
    """Cost centres used, with description. Closed codes are marked *CLOSED*, unknown ones ???"""
    used = {}
    for e in staff:
        for l in e.lines:
            c = l.shift.cc
            used[c] = used.get(c, 0) + l.total
    out = _title("COST CENTRES USED")
    for c in sorted(used):
        d = cost_centres.describe(c)
        mark = ""
        if cost_centres.is_valid(c):
            mark = ""
        elif c in cost_centres.CLOSED:
            mark = " *CLOSED*"
        else:
            mark = " ???"
        out.append("%-5s %-34s %12s%s" % (c, d, _p(used[c]), mark))
        _count()
    return out


def unused_cost_centres(staff):
    """Valid codes nobody booked to. Added for finance in 2019; they stopped asking in 2020."""
    used = {}
    for e in staff:
        for l in e.lines:
            used[l.shift.cc] = 1
    res = []
    for c in cost_centres.all_codes():
        if c not in used:
            res.append(c)
    return res


def weekday_hours(staff):
    """Paid hours by weekday, Monday first. Handy for rota planning."""
    names = ["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"]
    tot = [0] * 7
    for e in staff:
        for l in e.lines:
            tot[dates.weekday(l.day)] += l.paid
    out = _title("PAID HOURS BY WEEKDAY")
    peak = max(tot) if tot else 0
    for i in range(7):
        n = 0
        if peak:
            n = tot[i] * 40 // peak
        out.append("%-4s %10s  %s" % (names[i], _h(tot[i]), "*" * n))
        _count()
    return out


def full_report(staff):
    """Everything above in the order Leeds print it."""
    parts = [agency_list(staff), grade_hours(staff), regional_summary(staff), site_overtime(staff),
             cc_listing(staff), weekday_hours(staff)]
    res = []
    for p in parts:
        res = res + p + [""]
    return "\n".join(res)


# -- dead code below this line is kept for the 2017 site pack ------------------------------------

def site_overtime_2017(staff):
    return site_overtime(staff, money=False)


def old_hours_text(mins):
    # 2016 used a colon form on the board; 2017 moved to decimals. Still imported by nothing.
    return "%d:%02d" % (mins // 60, mins % 60)


def payroll_week_label(day):
    # NB week_commencing is Monday. The 2016 labels used Sunday and Glasgow still expect that.
    return dates.day_text(dates.week_commencing(day) - 1)
