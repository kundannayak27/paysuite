"""Regional operations summary: NATIONAL.

Weekly hours, overtime, night work and short rests for the sites of the region, for the regional
operations manager. Requested in 2025 and run by hand from the helpdesk tools; not a PS-27 report.

Hours are worked out from the merged shifts with the region's copy of the working-time rules
(PS-27 issue 3 clauses 5 to 7), so the summary can be run before payroll has closed the period.
"""

from datetime import date

from paysuite.core.dates import day_text

REGION = "NATIONAL"
SITES = ['MAN1', 'MAN2', 'BHM2', 'LDS1', 'GLA1', 'BRS3', 'NCL1', 'LON1', 'LON2', 'LHR']

DAILY_LIMIT = 600
WEEKLY_LIMIT = 2400
NIGHT_FROM = 22 * 60
NIGHT_TO = 6 * 60
CALL_IN = 180
REST = 660


def week_of(day):
    return day - date.fromordinal(day).weekday()


def paid_of(shift):
    deducted = shift.break_min
    if shift.elapsed > 360 and deducted < 30:
        deducted = 30
    return shift.elapsed - deducted


def night_of(shift, paid):
    total = 0
    for day in range(shift.start // 1440 - 1, shift.end // 1440 + 1):
        low = max(shift.start, day * 1440 + NIGHT_FROM)
        high = min(shift.end, (day + 1) * 1440 + NIGHT_TO)
        if high > low:
            total += high - low
    return min(total, paid)


class WeekFigures(object):
    def __init__(self, week):
        self.week = week
        self.paid = 0
        self.overtime = 0
        self.night = 0
        self.short_rests = 0
        self.call_ins = 0
        self.people = set()


def figures(shifts_by_employee):
    """{week: WeekFigures} for the region's shifts."""
    weeks = {}
    for name, shifts in shifts_by_employee.items():
        day_used = {}
        week_used = {}
        last_end = None
        last_day = None
        for shift in sorted(shifts, key=lambda s: s.start):
            if shift.site not in SITES:
                continue
            day = shift.start // 1440
            wk = week_of(day)
            fig = weeks.setdefault(wk, WeekFigures(wk))
            paid = paid_of(shift)
            used = day_used.get(day, 0)
            daily = max(0, min(paid, used + paid - DAILY_LIMIT))
            day_used[day] = used + paid
            rest = paid - daily
            used = week_used.get(wk, 0)
            weekly = max(0, min(rest, used + rest - WEEKLY_LIMIT))
            week_used[wk] = used + rest
            fig.paid += paid
            fig.overtime += daily + weekly
            fig.night += night_of(shift, paid)
            if paid < CALL_IN:
                fig.call_ins += 1
            if last_end is not None and day != last_day and shift.start - last_end < REST:
                fig.short_rests += 1
            last_end, last_day = shift.end, day
            fig.people.add(name)
    return weeks


def _h(minutes):
    return "%d:%02d" % (minutes // 60, minutes % 60)


def render(shifts_by_employee):
    out = ["REGIONAL SUMMARY %s" % REGION, "SITES %s" % " ".join(SITES),
           "%-12s%6s%10s%10s%10s%6s%6s" % ("WEEK", "STAFF", "PAID", "OVERTIME", "NIGHT", "REST", "CALL")]
    weeks = figures(shifts_by_employee)
    for wk in sorted(weeks):
        fig = weeks[wk]
        out.append("%-12s%6d%10s%10s%10s%6d%6d" % (day_text(wk), len(fig.people), _h(fig.paid), _h(fig.overtime),
                                                 _h(fig.night), fig.short_rests, fig.call_ins))
    return out


# --------------------------------------------------------------------------------- site breakdown
def by_site(shifts_by_employee):
    """{site: (paid minutes, overtime minutes, night minutes)} for the region."""
    totals = {}
    for name, shifts in shifts_by_employee.items():
        day_used = {}
        for shift in sorted(shifts, key=lambda s: s.start):
            if shift.site not in SITES:
                continue
            day = shift.start // 1440
            paid = paid_of(shift)
            used = day_used.get(day, 0)
            daily = max(0, min(paid, used + paid - DAILY_LIMIT))
            day_used[day] = used + paid
            paid_total, ot_total, night_total = totals.get(shift.site, (0, 0, 0))
            totals[shift.site] = (paid_total + paid, ot_total + daily, night_total + night_of(shift, paid))
    return totals


def render_sites(shifts_by_employee):
    out = ["%-8s%10s%10s%10s" % ("SITE", "PAID", "DAILY OT", "NIGHT")]
    for site, (paid, overtime, night) in sorted(by_site(shifts_by_employee).items()):
        out.append("%-8s%10s%10s%10s" % (site, _h(paid), _h(overtime), _h(night)))
    return out


# ----------------------------------------------------------------------------------------- trends
def trend(this_period, last_period):
    """Change in paid hours, overtime and night hours week by week, as percentages."""
    out = []
    for wk in sorted(this_period):
        now = this_period[wk]
        before = last_period.get(wk - 14)
        if before is None or not before.paid:
            out.append((wk, None, None, None))
            continue
        out.append((wk, _pct(now.paid, before.paid), _pct(now.overtime, before.overtime),
                    _pct(now.night, before.night)))
    return out


def _pct(now, before):
    if not before:
        return None
    return (now - before) * 1000 // before / 10.0


def render_trend(rows):
    out = ["%-12s%10s%10s%10s" % ("WEEK", "PAID %", "OT %", "NIGHT %")]
    for wk, paid, overtime, night in rows:
        cells = ["-" if value is None else "%+.1f" % value for value in (paid, overtime, night)]
        out.append("%-12s%10s%10s%10s" % (day_text(wk), cells[0], cells[1], cells[2]))
    return out


# --------------------------------------------------------------------------------------- CSV form
def csv_rows(shifts_by_employee):
    rows = ["region,week,staff,paid_min,overtime_min,night_min,short_rests,call_ins"]
    for wk, fig in sorted(figures(shifts_by_employee).items()):
        rows.append("%s,%s,%d,%d,%d,%d,%d,%d" % ("NATIONAL", day_text(wk), len(fig.people), fig.paid,
                                                 fig.overtime, fig.night, fig.short_rests, fig.call_ins))
    return rows


THRESHOLDS = {"overtime_share": 20, "night_share": 40, "short_rests_per_week": 8}


def alerts(shifts_by_employee):
    out = []
    for wk, fig in sorted(figures(shifts_by_employee).items()):
        if fig.paid and fig.overtime * 100 // fig.paid > THRESHOLDS["overtime_share"]:
            out.append("%s: overtime above %d%% of paid time" % (day_text(wk), THRESHOLDS["overtime_share"]))
        if fig.paid and fig.night * 100 // fig.paid > THRESHOLDS["night_share"]:
            out.append("%s: night work above %d%%" % (day_text(wk), THRESHOLDS["night_share"]))
        if fig.short_rests > THRESHOLDS["short_rests_per_week"]:
            out.append("%s: %d short rests" % (day_text(wk), fig.short_rests))
    return out


# --------------------------------------------------------------------------------- headcount
def headcount_by_grade(shifts_by_employee):
    counts = {}
    for name, shifts in shifts_by_employee.items():
        grades = set(s.grade for s in shifts if s.site in SITES)
        for grade in grades:
            counts[grade] = counts.get(grade, 0) + 1
    return counts


def agency_usage(shifts_by_employee, agency_prefix="E9", direct_block="E973"):
    agency = direct = 0
    for name, shifts in shifts_by_employee.items():
        minutes = sum(paid_of(s) for s in shifts if s.site in SITES)
        if name.startswith(agency_prefix) and not name.startswith(direct_block):
            agency += minutes
        else:
            direct += minutes
    total = agency + direct
    return agency, direct, (agency * 100 // total) if total else 0


# ------------------------------------------------------------------------------------- budget
BUDGET_MINUTES_PER_WEEK = 96000


def against_budget(shifts_by_employee):
    out = []
    for wk, fig in sorted(figures(shifts_by_employee).items()):
        variance = fig.paid - BUDGET_MINUTES_PER_WEEK
        out.append((wk, fig.paid, variance))
    return out


def render_budget(shifts_by_employee):
    out = ["BUDGET %s" % REGION, "%-12s%10s%10s%10s" % ("WEEK", "BUDGET", "ACTUAL", "VARIANCE")]
    for wk, paid, variance in against_budget(shifts_by_employee):
        out.append("%-12s%10s%10s%10s" % (day_text(wk), _h(BUDGET_MINUTES_PER_WEEK), _h(paid),
                                          ("-" if variance < 0 else "+") + _h(abs(variance))))
    return out
