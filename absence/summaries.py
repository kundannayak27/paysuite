"""Summaries for managers, and the absence figures the pay run asks for.

``pay_period_effects`` is the only function payroll calls. It returns, per employee, the paid absence
for the two pay weeks starting on a given Monday, as plain tuples:

    (employee, type code, element code, hours100, percent, pence)

Absence is paid at the grade's basic rate (no location allowance, no supplements). Agency staff have
no paid absence at all. Pence are rounded half up per line.

The summaries are text; each ``*_lines`` function returns a list of strings.
"""

from paysuite.absence import abs_types, bank_holidays, bradford, entitlement, states
from paysuite.absence.notices import days_text, hours_text, plural, table
from paysuite.core.dates import day_text, week_commencing, weekday
from paysuite.tables import grades

# First Monday of a pay period in the 2019 calendar. The real anchor lives in core.periods; this copy
# is only for the standalone summary pages. If the two ever disagree the pay run wins.
PERIOD_ANCHOR = 737066     # date(2019, 1, 7).toordinal()
PERIOD_DAYS = 14


def pay_period_for(day, anchor=PERIOD_ANCHOR):
    """(first, last) day ordinals of the two-week pay period containing ``day``."""
    offset = (day - anchor) % PERIOD_DAYS
    first = day - offset
    return first, first + PERIOD_DAYS - 1


def _round_half_up(numerator, denominator):
    q, r = divmod(numerator, denominator)
    if r * 2 >= denominator:
        q += 1
    return q


def _pay_for(hours100, rate_pence, pct):
    """Pence for ``hours100`` hundredths of an hour at ``rate_pence`` per hour and ``pct`` per cent."""
    return _round_half_up(hours100 * rate_pence * pct, 100 * 100)


def _spell_day_counter(ledger, number):
    """For each sickness request of the employee, the number of qualifying days used up before it.

    Adjacent requests (only rest days between) continue the same spell, so the waiting days are not
    served twice.
    """
    emp = ledger.employee(number)
    prior = {}
    running = 0
    prev_last = None
    reqs = [r for r in ledger.requests
            if r.employee == number and r.type_code == abs_types.SICK and r.state in states.OFF_STATES]
    for req in sorted(reqs, key=lambda r: (r.first, r.last)):
        joined = prev_last is not None and not any(
            emp.pattern.works_on(d) for d in range(prev_last + 1, req.first))
        if not joined:
            running = 0
        prior[req.rid] = running
        running += req.working_days // 100 + (1 if req.working_days % 100 else 0)
        prev_last = req.last
    return prior


def pay_period_effects(ledger, period_start):
    """Paid absence for the period beginning on Monday ``period_start``. Sorted by employee, type."""
    first = period_start
    last = period_start + PERIOD_DAYS - 1
    out = []
    for number in sorted(ledger.employees):
        emp = ledger.employees[number]
        if emp.agency:
            continue
        rate = grades.GRADE_RATES.get(emp.grade)
        if rate is None:
            continue
        region = bank_holidays.region_for_site(emp.site)
        prior_days = _spell_day_counter(ledger, number)
        totals = {}
        for req in sorted(ledger.requests, key=lambda r: (r.first, r.rid)):
            if req.employee != number or req.state not in states.OFF_STATES:
                continue
            if req.last < first or req.first > last:
                continue
            t = req.type
            spell_day = prior_days.get(req.rid, 0)
            for d in range(req.first, req.last + 1):
                if not emp.pattern.works_on(d) or bank_holidays.is_bank_holiday(d, region):
                    continue
                spell_day += 1
                if d < first or d > last:
                    continue
                full = emp.pattern.hours_on(d)
                part = states.FULL_DAY
                if d == req.first:
                    part = req.part_first
                elif d == req.last:
                    part = req.part_last
                hrs = full * states.DAY_PART_FRACTION[part] // 100
                pct = t.pay_percent(spell_day) if t.paid else 0
                key = (t.code, pct)
                totals[key] = totals.get(key, 0) + hrs
        for (code, pct), hrs in sorted(totals.items()):
            if hrs == 0:
                continue
            out.append((number, code, abs_types.get_type(code).element, hrs, pct, _pay_for(hrs, rate, pct)))
    return out


def period_total_pence(effects):
    return sum(row[5] for row in effects)


# ---------------------------------------------------------------------------------------------
# manager pages
# ---------------------------------------------------------------------------------------------

def team_rows(ledger, manager_number, first, last):
    """One row per direct report: totals of days off by group between ``first`` and ``last``.

    Columns: number, name, annual leave days100, sickness days100, other days100, pending count.
    """
    rows = []
    for emp in ledger.reports_of(manager_number):
        al = sick = other = pend = 0
        region = bank_holidays.region_for_site(emp.site)
        for req in ledger.requests:
            if req.employee != emp.number or req.last < first or req.first > last:
                continue
            if req.state in (states.SUBMITTED, states.QUERIED):
                pend += 1
                continue
            if req.state not in states.OFF_STATES:
                continue
            days100 = 0
            for d in range(max(req.first, first), min(req.last, last) + 1):
                if emp.pattern.works_on(d) and not bank_holidays.is_bank_holiday(d, region):
                    days100 += 100
            if req.type_code == abs_types.AL:
                al += days100
            elif req.type_code == abs_types.SICK:
                sick += days100
            else:
                other += days100
        rows.append((emp.number, emp.name, al, sick, other, pend))
    return rows


def manager_lines(ledger, manager_number, first, last, on_day=None):
    """The page a line manager sees: team table with Bradford and balance columns."""
    on_day = on_day if on_day is not None else last
    mgr = ledger.employee(manager_number)
    head = "Absence summary for %s: %s to %s" % (mgr.name if mgr else manager_number,
                                                 day_text(first), day_text(last))
    rows = []
    for num, name, al, sick, other, pend in team_rows(ledger, manager_number, first, last):
        pts = bradford.score(ledger, num, on_day)
        bal = entitlement.balance(ledger, num, entitlement.leave_year_of(on_day))
        rows.append((num, name, days_text(al), days_text(sick), days_text(other), pend, pts,
                     hours_text(bal["left"])))
    lines = [head]
    lines.extend(table(rows, (7, 16, 5, 5, 5, 4, 5, 8), ("Staff", "Name", "AL", "Sick", "Other", "Pend", "BF", "Left h")))
    flagged = [r for r in rows if bradford.level_code(r[6]) != "NONE"]
    if flagged:
        lines.append("")
        lines.append("Bradford levels reached: " + ", ".join("%s (%s)" % (r[0], bradford.level_code(r[6])) for r in flagged))
    return lines


def type_totals(ledger, first, last, site=None):
    """Person-days (whole days) off in the range per absence type: dict code -> hundredths of a day."""
    out = {}
    for req in ledger.requests:
        if req.state not in states.OFF_STATES or req.last < first or req.first > last:
            continue
        emp = ledger.employee(req.employee)
        if site is not None and emp.site != site:
            continue
        region = bank_holidays.region_for_site(emp.site)
        for d in range(max(req.first, first), min(req.last, last) + 1):
            if emp.pattern.works_on(d) and not bank_holidays.is_bank_holiday(d, region):
                out[req.type_code] = out.get(req.type_code, 0) + 100
    return out


def site_lines(ledger, site, first, last):
    totals = type_totals(ledger, first, last, site)
    staff = len(ledger.staff_at_site(site))
    lines = ["%s: %s, %s to %s" % (site, plural(staff, "member of staff", "staff"), day_text(first), day_text(last))]
    for code in abs_types.all_codes():
        if code in totals:
            lines.append("  %-5s %8s days" % (code, days_text(totals[code])))
    if not totals:
        lines.append("  no absence recorded")
    return lines


def sickness_rate(ledger, site, first, last):
    """Sickness days lost as per cent of contracted days at the site, one decimal. 0.0 when no staff."""
    lost = type_totals(ledger, first, last, site).get(abs_types.SICK, 0)
    contracted = 0
    for emp in ledger.staff_at_site(site):
        d = first
        region = bank_holidays.region_for_site(emp.site)
        while d <= last:
            if emp.pattern.works_on(d) and not bank_holidays.is_bank_holiday(d, region):
                contracted += 100
            d += 1
    if contracted == 0:
        return 0.0
    return round(lost * 100.0 / contracted, 1)


def monday_listing(ledger, first, last):
    """Mondays are when sickness starts most often; counts of sickness requests starting per weekday."""
    counts = [0] * 7
    for req in ledger.requests:
        if req.type_code == abs_types.SICK and first <= req.first <= last and req.state in states.OFF_STATES:
            counts[weekday(req.first)] += 1
    return counts


def weekly_totals(ledger, first, last, site=None):
    """List of (monday, person-days off) for each pay week touching the range."""
    out = {}
    for req in ledger.requests:
        if req.state not in states.OFF_STATES:
            continue
        emp = ledger.employee(req.employee)
        if site is not None and emp.site != site:
            continue
        for d in range(max(req.first, first), min(req.last, last) + 1):
            if emp.pattern.works_on(d):
                wc = week_commencing(d)
                out[wc] = out.get(wc, 0) + 1
    return sorted(out.items())
