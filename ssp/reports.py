"""SSP reports.  Every report function returns a list of text lines; ReportWriter.save() (or
write_lines) puts them in a file when somebody asks.

    weekly_ssp_report      one pay week: who got what
    period_report          one pay period from the ledger
    cost_centre_report     SSP and company sick pay by cost centre
    site_report            same by site
    long_term_report       chains over N weeks used, with a forecast of the day 28 weeks run out
    lel_review             who failed the LEL test, and who only just passed
    bradford_report        S*S*D scores over 52 weeks (HR asked for it in 2016)
    agency_report          agency staff whose entitlement we worked out but do not pay
    rate_change_report     claims running across an April rate change
    summary_block          the few numbers for the top of the month-end pack

Layout is fixed width, 78 columns, because the clerk prints to the old line printer.  Money is shown
as plain pounds and pence, no pound sign.
"""

from paysuite.core.dates import week_commencing
from paysuite.ssp import entitlement, incapacity, ledger as ledger_mod
from paysuite.ssp.dayutil import fmt_day, fmt_uk, add_years, iter_days
from paysuite.ssp.earnings import METHOD_NORMAL
from paysuite.ssp.linking import UNITS_PER_WEEK
from paysuite.ssp.patterns import PatternSource
from paysuite.ssp.pence import pounds, div_half_up
from paysuite.ssp.rates import MAX_WEEKS, weekly_rate, lel_weekly
from paysuite.tables.cost_centres import COST_CENTRES
from paysuite.tables.sites import SITE_NAMES

LINE = 78


def _rule(ch="-"):
    return ch * LINE


def _head(title, sub=None):
    out = [_rule("="), title.upper()]
    if sub:
        out.append(sub)
    out.append(_rule("="))
    return out


def _cols(values, widths, aligns):
    parts = []
    for v, w, a in zip(values, widths, aligns):
        v = str(v)
        if len(v) > w:
            v = v[:w]
        if a == "r":
            parts.append(v.rjust(w))
        else:
            parts.append(v.ljust(w))
    return " ".join(parts).rstrip()


# --- weekly -------------------------------------------------------------------------------------

def weekly_ssp_report(cases, week_start):
    """Everything payable in the pay week starting `week_start` (a Monday)."""
    monday = week_commencing(week_start)
    lines = _head("SSP pay week commencing %s" % fmt_uk(monday))
    widths = [7, 5, 5, 9, 9, 9, 12]
    aligns = ["l", "l", "r", "r", "r", "r", "l"]
    lines.append(_cols(["Emp", "Grade", "Days", "SSP", "Company", "Total", "Status"], widths, aligns))
    lines.append(_rule())
    tot_days = tot_ssp = tot_co = 0
    for c in sorted(cases, key=lambda x: x.employee):
        if c.agency:
            continue
        days = ssp = 0
        for m, d, p in c.weekly():
            if m == monday:
                days, ssp = d, p
        co = 0
        for cd in c.company_days:
            if week_commencing(cd.day) == monday:
                co += cd.company
        if not (days or co):
            continue
        lines.append(_cols([c.employee, c.grade or "-", days, pounds(ssp), pounds(co), pounds(ssp + co),
                            c.end_reason], widths, aligns))
        tot_days += days
        tot_ssp += ssp
        tot_co += co
    lines.append(_rule())
    lines.append(_cols(["TOTAL", "", tot_days, pounds(tot_ssp), pounds(tot_co), pounds(tot_ssp + tot_co),
                        ""], widths, aligns))
    return lines


def period_report(ledger, period_first):
    ssp, co = ledger.totals_for_period(period_first)
    lines = _head("SSP pay period %s" % ledger_mod.period_label(period_first))
    rows = {}
    for e in ledger.entries:
        if ledger_mod.period_start(e.week) != period_first:
            continue
        r = rows.setdefault(e.employee, [0, 0, 0])
        r[0] += e.days
        r[1] += e.ssp
        r[2] += e.company
    for emp in sorted(rows):
        r = rows[emp]
        lines.append("%-8s %4d days  SSP %10s  company %10s" % (emp, r[0], pounds(r[1]), pounds(r[2])))
    lines.append(_rule())
    lines.append("%-8s %4d days  SSP %10s  company %10s" % (
        "TOTAL", sum([r[0] for r in rows.values()]), pounds(ssp), pounds(co)))
    return lines


# --- by cost centre / site ---------------------------------------------------------------------------

def _group(cases, keyfunc):
    acc = {}
    for c in cases:
        if c.agency or c.kind != "CHAIN":
            continue
        k = keyfunc(c)
        row = acc.setdefault(k, [0, 0, 0, 0])
        row[0] += 1
        row[1] += c.paid_days
        row[2] += c.ssp_pence
        row[3] += c.company_pence
    return acc


def cost_centre_report(cases):
    acc = _group(cases, lambda c: c.cc or "(none)")
    lines = _head("SSP by cost centre")
    for k in sorted(acc):
        n, d, s, co = acc[k]
        name = COST_CENTRES.get(k, "not on the cost centre list")
        lines.append("%-6s %-28s %3d cases %5d days %10s %10s" % (k, name[:28], n, d, pounds(s), pounds(co)))
    return lines


def site_report(cases):
    acc = _group(cases, lambda c: c.site or "?")
    lines = _head("SSP by site")
    for k in sorted(acc):
        n, d, s, co = acc[k]
        lines.append("%-5s %-26s %3d cases %5d days %10s %10s" % (k, SITE_NAMES.get(k, "unknown site")[:26],
                                                                n, d, pounds(s), pounds(co)))
    return lines


# --- long term ------------------------------------------------------------------------------------

def long_term_report(cases, patterns, as_of, weeks=20):
    """Open chains with `weeks` or more of entitlement used, soonest to run out first."""
    src = patterns if hasattr(patterns, "pattern_on") and not hasattr(patterns, "has_pattern") else None
    if src is None:
        src = PatternSource(patterns)
    rows = []
    for c in cases:
        if c.kind != "CHAIN" or c.chain is None or c.agency:
            continue
        if c.chain.used_units < weeks * UNITS_PER_WEEK:
            continue
        gone = None
        if not c.chain.exhausted():
            gone = entitlement.exhaustion_date(c.chain, src, max(as_of, c.last_day))
        rows.append((gone is None and 10 ** 9 or gone, c, gone))
    rows.sort(key=lambda r: (r[0], r[1].employee))
    lines = _head("Long term sickness", "%d or more of %d weeks used, as of %s" % (weeks, MAX_WEEKS, fmt_uk(as_of)))
    if not rows:
        lines.append("(none)")
        return lines
    for _k, c, gone in rows:
        if c.chain.exhausted():
            tail = "exhausted %s" % fmt_uk(c.last_paid) if c.last_paid else "exhausted"
        elif gone is None:
            tail = "not within 400 days"
        else:
            tail = "runs out about %s" % fmt_uk(gone)
        lines.append("%-8s %-3s %s of %d weeks  %s" % (c.employee, c.grade or "-", entitlement.used_text(c.chain)[:4],
                                                   MAX_WEEKS, tail))
    return lines


# --- LEL ------------------------------------------------------------------------------------------

def lel_review(cases, margin_percent=10):
    """Cases that failed the LEL test, then the ones that passed by less than margin_percent."""
    failed = []
    close = []
    for c in cases:
        if c.awe is None:
            continue
        if not c.awe.passes:
            failed.append(c)
        elif c.awe.lel and (c.awe.awe - c.awe.lel) * 100 < margin_percent * c.awe.lel:
            close.append(c)
    lines = _head("Lower earnings limit review")
    lines.append("Failed the test (%d)" % len(failed))
    for c in failed:
        lines.append("  %-8s first day %s  AWE %9s  LEL %9s  short %9s  %s" % (
            c.employee, fmt_day(c.first_day), pounds(c.awe.awe), pounds(c.awe.lel), pounds(c.awe.shortfall),
            c.awe.method))
    lines.append("Passed by less than %d%% (%d)" % (margin_percent, len(close)))
    for c in close:
        lines.append("  %-8s first day %s  AWE %9s  LEL %9s  %s" % (
            c.employee, fmt_day(c.first_day), pounds(c.awe.awe), pounds(c.awe.lel), c.awe.method))
    estimated = [c for c in cases if c.awe is not None and c.awe.method != METHOD_NORMAL]
    if estimated:
        lines.append("AWE not from a full 8 weeks (%d)" % len(estimated))
        for c in estimated:
            lines.append("  %-8s %s" % (c.employee, c.awe.method))
    return lines


# --- Bradford -------------------------------------------------------------------------------------

def bradford_report(spell_map, as_of, window_days=364, threshold=125):
    """S*S*D for every employee over the window ending as_of.  Only scores at or above `threshold`."""
    first = as_of - window_days + 1
    rows = []
    for emp in sorted(spell_map):
        spells = spell_map[emp]
        score = incapacity.bradford(spells, first, as_of)
        if score >= threshold:
            rows.append((score, emp, incapacity.frequency_count(spells, first, as_of),
                         incapacity.days_lost(spells, first, as_of)))
    rows.sort(key=lambda r: (-r[0], r[1]))
    lines = _head("Bradford factor", "52 weeks to %s, scores of %d and over" % (fmt_uk(as_of), threshold))
    for score, emp, s, d in rows:
        lines.append("%-8s spells %2d  days %3d  score %6d" % (emp, s, d, score))
    if not rows:
        lines.append("(nobody over the threshold)")
    return lines


# --- agency, rate change ----------------------------------------------------------------------------

def agency_report(cases):
    lines = _head("Agency staff sickness (not paid by us)")
    n = 0
    for c in cases:
        if not c.agency:
            continue
        n += 1
        lines.append("%-8s %s  %3d days  entitlement used %.1f weeks" % (
            c.employee, fmt_day(c.first_day), c.total_days, c.weeks_used))
    if not n:
        lines.append("(none)")
    return lines


def rate_change_report(cases):
    lines = _head("Claims across a rate change")
    n = 0
    for c in cases:
        if not c.rate_changed:
            continue
        n += 1
        lines.append("%-8s %s..%s  %s -> %s a week" % (c.employee, fmt_day(c.first_day), fmt_day(c.last_day),
                                                      pounds(weekly_rate(c.first_day)),
                                                      pounds(weekly_rate(c.last_day))))
    if not n:
        lines.append("(none)")
    return lines


# --- summary ---------------------------------------------------------------------------------------

def summary_block(cases):
    chains = [c for c in cases if c.kind == "CHAIN"]
    shorts = [c for c in cases if c.kind == "SHORT"]
    ssp = sum([c.ssp_pence for c in chains if not c.agency])
    co = sum([c.company_pence for c in chains])
    days = sum([c.paid_days for c in chains if not c.agency])
    lines = []
    lines.append("Cases: %d (PIW %d, short %d)" % (len(cases), len(chains), len(shorts)))
    lines.append("SSP days: %d" % days)
    lines.append("SSP: %s" % pounds(ssp))
    lines.append("Company sick pay: %s" % pounds(co))
    lines.append("Needing review: %d" % len([c for c in cases if c.review]))
    avg = 0
    if days:
        avg = div_half_up(ssp, days)
    lines.append("Average SSP per paid day: %s" % pounds(avg))
    return lines


def lel_line_for(day):
    return "On %s the LEL is %s and SSP is %s a week" % (fmt_uk(day), pounds(lel_weekly(day)),
                                                        pounds(weekly_rate(day)))


# --- output ------------------------------------------------------------------------------------------

def write_lines(path, lines):
    fh = open(path, "w")
    try:
        for ln in lines:
            fh.write(ln.rstrip() + "\n")
    finally:
        fh.close()
    return len(lines)


class ReportWriter(object):
    """Collects reports and writes them together, with a page break between."""

    def __init__(self, title):
        self.title = title
        self.parts = []

    def add(self, lines):
        self.parts.append(list(lines))
        return self

    def lines(self):
        out = [self.title, ""]
        for i, p in enumerate(self.parts):
            if i:
                out.append("\f")
            out.extend(p)
        return out

    def save(self, path):
        return write_lines(path, self.lines())


def month_end_pack(cases, ledger, patterns, spell_map, as_of, period_first):
    w = ReportWriter("SSP month end %s" % fmt_uk(as_of))
    w.add(_head("Summary") + summary_block(cases))
    w.add(period_report(ledger, period_first))
    w.add(cost_centre_report(cases))
    w.add(site_report(cases))
    w.add(long_term_report(cases, patterns, as_of))
    w.add(lel_review(cases))
    w.add(bradford_report(spell_map, as_of))
    w.add(agency_report(cases))
    w.add(rate_change_report(cases))
    return w


def _count_days_in_status(cases, status):
    n = 0
    for c in cases:
        for r in c.results:
            if r.status == status:
                n += 1
    return n


def status_counts(cases):
    """{status: day count} over all the cases' day results."""
    out = {}
    for c in cases:
        for r in c.results:
            out[r.status] = out.get(r.status, 0) + 1
    return out


def daily_calendar(case, first=None, last=None):
    """One line per day for a case file: date, weekday, status, amount.  Long, for appeals only."""
    lines = []
    for r in case.results:
        if first is not None and r.day < first:
            continue
        if last is not None and r.day > last:
            continue
        lines.append("%s %s %-5s %8s" % (fmt_day(r.day), ["Mo", "Tu", "We", "Th", "Fr", "Sa", "Su"][
            (r.day - 1) % 7], r.status, pounds(r.amount) if r.amount else ""))
    return lines
