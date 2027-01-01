# legacy_v1.py -- the 2014 SSP calculator, as it was before the chain/entitlement rewrite.
#
# STILL CALLED BY: the month-end job on the old payroll server (mejob.cmd) via month_end_v1().
# Do not delete until that job is moved over (PAY-1502, parked).  New code should use casework.
#
# Known differences from the new code, all deliberate, see PAY-1233 / PAY-1178 / PAY-1305:
#   * the daily rate is rounded down, not up (the new code rounds up, one penny a day more on 3 day weeks)
#   * linking uses next.first - prev.last <= 56 (new code counts the days between, so 56 links)
#   * no covid waiting day exception
#   * the weekly cap is not applied, so a 7 day pattern can pay a penny over the weekly rate
#   * company sick pay is not layered on; HR did that on a spreadsheet then
#
# Written py2-style on purpose when it was ported: tuples everywhere, string dates, module globals.

import warnings

from paysuite.ssp.dayutil import parse_day, has_key, fmt_day, iter_days
from paysuite.ssp.rates import SSP_WEEKLY, LEL_WEEKLY, MAX_WEEKS, WAITING_DAYS
from paysuite.ssp.taxyear import label_of

warnings.simplefilter("default")

_LAST_ERROR = ""
_CALLS = 0

OLD_STATUS_TEXT = {
    0: "OK",
    1: "bad date",
    2: "last before first",
    3: "no rate for tax year",
    4: "days per week out of range",
    5: "below LEL",
}


def last_error():
    return _LAST_ERROR


def _set_error(msg):
    global _LAST_ERROR
    _LAST_ERROR = msg
    return None


def old_rate(day):
    """Weekly rate for a day ordinal, floor of the 2014 table.  None if the year is missing."""
    label = label_of(day)
    if has_key(SSP_WEEKLY, label):
        return SSP_WEEKLY[label]
    return None


def old_lel(day):
    label = label_of(day)
    if has_key(LEL_WEEKLY, label):
        return LEL_WEEKLY[label]
    return None


def old_daily_rate(weekly, days_per_week):
    # PAY-1233: this is the line that was wrong.  Kept as it was for reconciling old months.
    return weekly // days_per_week


def calc_ssp_v1(emp, grade, first_text, last_text, days_per_week, awe_pence, prior_paid_days,
                prior_waiting, prior_weeks_x10, linked, first_week_days, verbose):
    """Returns (status, waiting_days, paid_days, pence, weeks_used_x10).

    emp                 staff number (only used in the verbose line)
    grade               grade code (only used in the verbose line)
    first_text/last_text  'YYYY-MM-DD'
    days_per_week       qualifying days a week, 1..7 (fixed pattern assumed)
    awe_pence           average weekly earnings already worked out by the clerk
    prior_paid_days     SSP days already paid on earlier linked PIWs
    prior_waiting       waiting days already served on earlier linked PIWs
    prior_weeks_x10     weeks of entitlement used before, times ten
    linked              1 if this PIW links to an earlier one
    first_week_days     qualifying days in the first (part) week, 0 to take it as days_per_week
    verbose             1 to print the line (the job redirects stdout to the log)
    """
    global _CALLS
    _CALLS = _CALLS + 1
    warnings.warn("calc_ssp_v1 is the 2014 calculator; use casework.assess_employee", DeprecationWarning,
                  stacklevel=2)
    first = parse_day(first_text)
    last = parse_day(last_text)
    if first is None or last is None:
        _set_error("bad date for %s" % emp)
        return (1, 0, 0, 0, prior_weeks_x10)
    if last < first:
        _set_error("%s: last day before first" % emp)
        return (2, 0, 0, 0, prior_weeks_x10)
    if days_per_week < 1 or days_per_week > 7:
        _set_error("%s: days per week %d" % (emp, days_per_week))
        return (4, 0, 0, 0, prior_weeks_x10)
    if old_rate(first) is None or old_rate(last) is None:
        _set_error("%s: no rate for the tax year" % emp)
        return (3, 0, 0, 0, prior_weeks_x10)
    lel = old_lel(first)
    if lel is not None and awe_pence < lel:
        if verbose:
            print("SSP %s %s below LEL (%d < %d)" % (emp, grade, awe_pence, lel))
        return (5, 0, 0, 0, prior_weeks_x10)

    waiting_left = WAITING_DAYS - prior_waiting
    if not linked:
        waiting_left = WAITING_DAYS
    if waiting_left < 0:
        waiting_left = 0
    max_days = MAX_WEEKS * days_per_week
    paid_before = prior_paid_days
    if not linked:
        paid_before = 0

    waited = 0
    paid = 0
    pence = 0
    day = first
    qdays_seen = 0
    # a Mon-Fri pattern is assumed unless the clerk keyed something else; weekday 5,6 are Sat, Sun
    work_mask = _mask_for(days_per_week)
    while day <= last:
        wd = (day - 1) % 7
        if work_mask[wd]:
            qdays_seen = qdays_seen + 1
            n = days_per_week
            if first_week_days and day < first + 7 and qdays_seen <= first_week_days:
                n = first_week_days
            if waiting_left > 0:
                waiting_left = waiting_left - 1
                waited = waited + 1
            elif paid_before + paid >= max_days:
                pass
            else:
                weekly = old_rate(day)
                pence = pence + old_daily_rate(weekly, n)
                paid = paid + 1
        day = day + 1

    used_x10 = prior_weeks_x10 + (paid * 10) // days_per_week
    if verbose:
        print("SSP %s %s %s..%s waited %d paid %d pence %d" % (emp, grade, first_text, last_text, waited,
                                                                paid, pence))
    return (0, waited, paid, pence, used_x10)


def _mask_for(days_per_week):
    # 5 -> Mon..Fri; 6 -> Mon..Sat; 7 -> all; fewer -> first n days of the week
    out = [0] * 7
    for i in range(min(days_per_week, 7)):
        out[i] = 1
    return out


def month_end_v1(rows, verbose=0):
    """rows: list of tuples (emp, grade, first, last, dpw, awe, linked, prior_paid, prior_wait, prior_wx10).
    Returns (list of result tuples, total pence).  Same shape the old job expects."""
    results = []
    total = 0
    for row in rows:
        emp, grade, first, last, dpw, awe, linked, pp, pw, pwx = row
        res = calc_ssp_v1(emp, grade, first, last, dpw, awe, pp, pw, pwx, linked, 0, verbose)
        results.append((emp,) + res)
        if res[0] == 0:
            total = total + res[3]
    return results, total


def format_v1_line(result):
    """One line for the old log format: emp status text waited paid pence."""
    emp, status, waited, paid, pence, wx10 = result
    return "%-7s %-22s W%d P%-3d %9d %4.1f" % (emp, OLD_STATUS_TEXT.get(status, "?"), waited, paid, pence,
                                              wx10 / 10.0)


def call_count():
    return _CALLS


def compare_with_new(case, v1_result):
    """Difference (new pence - old pence) for a casework.Case against a calc_ssp_v1 result tuple.
    Used when a clerk asks why a month moved after the rewrite; nonzero is normal for 3 and 6 day
    weeks (see the header)."""
    return case.ssp_pence - v1_result[3]


def week_count_v1(first_text, last_text):
    # number of Mondays between two dates inclusive; used by the old accruals sheet
    first = parse_day(first_text)
    last = parse_day(last_text)
    if first is None or last is None or last < first:
        return 0
    n = 0
    for d in iter_days(first, last):
        if (d - 1) % 7 == 0:
            n = n + 1
    return n


def explain_v1(result_row):
    emp, status, waited, paid, pence, wx10 = result_row
    if status != 0:
        return "%s: not calculated (%s)" % (emp, OLD_STATUS_TEXT.get(status, "?"))
    return "%s: %d waiting day(s), %d paid day(s), %d pence, %.1f weeks used" % (emp, waited, paid, pence,
                                                                                wx10 / 10.0)


def _dump_state():
    # debugging helper from the old server; prints module globals
    return "calls=%d last_error=%r first=%s" % (_CALLS, _LAST_ERROR, fmt_day(parse_day("2014-04-06")))
