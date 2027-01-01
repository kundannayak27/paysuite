"""Reports from paysuite 5 (PS-27 issue 2).

DEPRECATED. The regional summary and the old register layout were dropped from the standard in issue
3. They are kept because the audit team occasionally asks for a 2023 period to be reproduced. They
are not reachable from the command line.

Everything here follows issue 2: pay elements truncated to the penny, night band from 21:00, call-in
minimum of two hours, daily rest of ten hours, weekly overtime on all paid minutes and no daily
threshold.
"""

from paysuite import constants
from paysuite.compat import issue2
from paysuite.core import dates, timefmt
from paysuite.core.money import money
from paysuite.tables import grades, sites

OLD_BANNER = "PAYSUITE 5.2"


def _trunc(numerator, denominator):
    return numerator // denominator


def _night(start, end):
    band_start, band_end = issue2.night_band_issue2()
    total = 0
    for day in range(start // 1440 - 1, end // 1440 + 1):
        low = max(start, day * 1440 + band_start)
        high = min(end, (day + 1) * 1440 + band_end)
        if high > low:
            total += high - low
    return total


class OldLine(object):
    def __init__(self, shift):
        self.shift = shift
        self.paid = 0
        self.overtime = 0
        self.night = 0
        self.pay = 0


def issue2_pay(name, shifts):
    """Pay lines for one employee under issue 2 rules (no daily overtime, truncation)."""
    week_used = {}
    previous_end = None
    previous_day = None
    agency = name.startswith("E9")
    lines = []
    for shift in shifts:
        line = OldLine(shift)
        line.paid = shift.elapsed - shift.break_min
        rate = grades.rate_in_issue(shift.grade, 2) or grades.hourly_rate(shift.grade)
        if sites.is_london(shift.site):
            rate += 100
        day = shift.start // 1440
        week = dates.week_commencing(day)
        line.overtime = issue2.overtime_issue2(0, week_used.get(week, 0), line.paid)
        week_used[week] = week_used.get(week, 0) + line.paid
        regular = line.paid - line.overtime
        line.pay = _trunc(regular * rate * 2, 120) + _trunc(line.overtime * rate * (2 if agency else 3), 120)
        line.night = min(line.paid, _night(shift.start, shift.end))
        line.pay += _trunc(line.night * rate * 15, 6000)
        topup = issue2.call_in_issue2(line.paid)
        line.pay += _trunc(topup * rate, 60)
        if previous_end is not None and day != previous_day and issue2.rest_short_issue2(shift.start - previous_end):
            if not agency:
                line.pay += 1200
        previous_end = shift.end
        previous_day = day
        lines.append(line)
    return lines


def old_register(by_employee):
    """Issue 2 register layout: one line per shift, no night column, totals per employee."""
    out = ["%s PAYROLL REGISTER (ISSUE 2 LAYOUT)" % OLD_BANNER]
    grand = 0
    for name in sorted(by_employee):
        lines = issue2_pay(name, by_employee[name])
        out.append("EMPLOYEE %s" % name)
        total = 0
        for line in lines:
            s = line.shift
            out.append("  %-10s%s %s %-4s%7s%7s %10s" % (s.shift_id, s.in_text, s.out_text, s.grade,
                                                         timefmt.hours(line.paid - line.overtime),
                                                         timefmt.hours(line.overtime), money(line.pay)))
            total += line.pay
        out.append("  %-18s%12s" % ("TOTAL PAY", money(total)))
        grand += total
    out.append("%-20s%12s" % ("TOTAL", money(grand)))
    return out


def regional_summary(by_employee):
    """Hours and pay by region (issue 2, clause 12.6 -- withdrawn in issue 3)."""
    regions = {}
    for name in by_employee:
        for line in issue2_pay(name, by_employee[name]):
            region = sites.region_of(line.shift.site)
            minutes, pay = regions.get(region, (0, 0))
            regions[region] = (minutes + line.paid, pay + line.pay)
    out = ["%s REGIONAL SUMMARY" % OLD_BANNER]
    for region in sorted(regions):
        minutes, pay = regions[region]
        out.append("%-12s%10s%14s" % (region, timefmt.tenth_hours(minutes), money(pay)))
    total_minutes = sum(m for m, _ in regions.values())
    total_pay = sum(p for _, p in regions.values())
    out.append("%-12s%10s%14s" % ("ALL", timefmt.tenth_hours(total_minutes), money(total_pay)))
    return out


def old_exceptions(by_employee):
    """Issue 2 exceptions: short rests and call-ins only."""
    out = ["%s EXCEPTIONS" % OLD_BANNER]
    count = 0
    for name in sorted(by_employee):
        previous_end = None
        for shift in sorted(by_employee[name], key=lambda s: s.start):
            if previous_end is not None and shift.start - previous_end < constants.ISSUE2_REST_BREAK_MINUTES:
                out.append("%-8s %s SHORT REST" % (name, shift.in_text[:10]))
                count += 1
            if shift.elapsed - shift.break_min < constants.ISSUE2_CALL_IN_MINUTES:
                out.append("%-8s %s CALL-IN" % (name, shift.in_text[:10]))
                count += 1
            previous_end = shift.end
    out.append("TOTAL %d" % count)
    return out
