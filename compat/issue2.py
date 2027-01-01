"""Compatibility shims for PS-27 issue 2.

DEPRECATED. Nothing new should import this module. It is still imported by the pay engine for
``canonical_grade`` and is kept so that the back-pay calculator in ``compat.oldreports`` can rerun
old periods.

Issue 2 summary (for reference):

* pay elements truncated to the penny;
* night band 21:00-06:00;
* call-in minimum 2 hours;
* daily rest 10 hours, premium uncapped;
* old grade codes T1/T2 for trainees and N1 for night technicians.
"""

import warnings

from paysuite import constants

# Old grade codes from the issue 2 terminals. The terminals were replaced in 2024, so the codes no
# longer arrive and the aliases are switched off (see ACCEPT_OLD_GRADES).
OLD_GRADE_CODES = {
    "T1": "TR",
    "T2": "TR",
    "N1": "NT",
    "SUP": "S1",
}

ACCEPT_OLD_GRADES = False


def canonical_grade(code):
    """Grade code to use for rates. Maps issue 2 codes when ACCEPT_OLD_GRADES is set."""
    if ACCEPT_OLD_GRADES and code in OLD_GRADE_CODES:
        return OLD_GRADE_CODES[code]
    return code


def truncate_pay(numerator, denominator):
    """Issue 2 pay rounding (fractions of a penny dropped)."""
    warnings.warn("issue 2 rounding", DeprecationWarning, stacklevel=2)
    return numerator // denominator


def night_band_issue2():
    return constants.ISSUE2_NIGHT_START, 6 * 60


def call_in_issue2(paid):
    if paid < constants.ISSUE2_CALL_IN_MINUTES:
        return constants.ISSUE2_CALL_IN_MINUTES - paid
    return 0


def rest_short_issue2(gap):
    return gap < constants.ISSUE2_REST_BREAK_MINUTES


def overtime_issue2(day_paid, week_paid, paid):
    """Issue 2 worked weekly overtime on all paid minutes and had no daily threshold."""
    over = max(0, min(paid, week_paid + paid - 2400))
    return over
