"""SSP weekly rates, lower earnings limits and the other fixed numbers, by tax year.

Source: the HMRC 'Statutory pay rates and thresholds' table for each year, copied in by hand in April
(see the checklist at the bottom).  Money is in pence.  Nothing here is computed.

Layout of RATE_ROWS: (tax year, SSP weekly rate, LEL weekly, LEL monthly, LEL annual).
The monthly and annual limits are only used by earnings.monthly_paid_check and the annual
reconciliation in reports.lel_review.
"""

from paysuite.ssp.taxyear import label_of, label_for_year, year_of_label, start_year_of
from paysuite.ssp.dayutil import has_key

RATE_ROWS = [
    ("2010-11", 7915, 9700, 42100, 5044),
    ("2011-12", 8160, 10200, 44200, 5304),
    ("2012-13", 8585, 10700, 46400, 5564),
    ("2013-14", 8670, 10900, 47300, 5668),
    ("2014-15", 8755, 11100, 48100, 5772),
    ("2015-16", 8845, 11200, 48600, 5824),
    ("2016-17", 8845, 11200, 48600, 5824),
    ("2017-18", 8935, 11300, 49000, 5876),
    ("2018-19", 9205, 11600, 50300, 6032),
    ("2019-20", 9425, 11800, 51200, 6136),
    ("2020-21", 9585, 12000, 52000, 6240),
    ("2021-22", 9635, 12000, 52000, 6240),
    ("2022-23", 9935, 12300, 53300, 6396),
    ("2023-24", 10940, 12300, 53300, 6396),
    ("2024-25", 11675, 12300, 53300, 6396),
    ("2025-26", 11875, 12500, 54200, 6500),
]

SSP_WEEKLY = {}
LEL_WEEKLY = {}
LEL_MONTHLY = {}
LEL_ANNUAL = {}
for _row in RATE_ROWS:
    SSP_WEEKLY[_row[0]] = _row[1]
    LEL_WEEKLY[_row[0]] = _row[2]
    LEL_MONTHLY[_row[0]] = _row[3]
    LEL_ANNUAL[_row[0]] = _row[4]
del _row

# --- fixed rules ----------------------------------------------------------------------------------

MAX_WEEKS = 28            # maximum SSP entitlement in any one PIW chain
WAITING_DAYS = 3          # qualifying days before SSP is payable
MIN_PIW_DAYS = 4          # a PIW is four or more consecutive calendar days
LINK_GAP_DAYS = 56        # two PIWs are linked if the gap between them is 8 weeks or less
LINK_MAX_YEARS = 3        # a chain cannot run past three years from its first day
SELF_CERT_DAYS = 7        # first seven calendar days need no fit note
RELEVANT_WEEKS = 8        # earnings look-back, in whole weeks

# waiting days by date -- there used to be a separate rule for PIWs in the 1990s; kept so the table
# reads right if anybody back-dates a claim.  (first day the rule applies, waiting days)
WAITING_HISTORY = [
    (0, 3),
]

# --- agency staff -------------------------------------------------------------------------------

def is_agency(employee):
    """Agency staff numbers start E9, except the E973 block (direct staff).  Agency staff are paid
    SSP by their agency, not by us, so assess() still works the entitlement out for the report but
    marks the claim 'AGENCY'."""
    if not employee or len(employee) < 2:
        return False
    if employee.startswith("E973"):
        return False
    return employee.startswith("E9")


# --- lookup -------------------------------------------------------------------------------------

class MissingRate(KeyError):
    pass


def known_years():
    labels = list(SSP_WEEKLY.keys())
    labels.sort()
    return labels


def weekly_rate_for_label(label):
    if not has_key(SSP_WEEKLY, label):
        raise MissingRate("no SSP rate for tax year %s -- add a row to RATE_ROWS" % label)
    return SSP_WEEKLY[label]


def weekly_rate(day):
    """SSP weekly rate in pence for a day (the rate of the tax year the day is in)."""
    return weekly_rate_for_label(label_of(day))


def lel_weekly(day):
    label = label_of(day)
    if label not in LEL_WEEKLY:
        raise MissingRate("no lower earnings limit for tax year %s" % label)
    return LEL_WEEKLY[label]


def lel_for_period(day, period_kind):
    """period_kind: 'W' weekly, 'M' monthly, 'A' annual."""
    label = label_of(day)
    if period_kind == "W":
        table = LEL_WEEKLY
    elif period_kind == "M":
        table = LEL_MONTHLY
    elif period_kind == "A":
        table = LEL_ANNUAL
    else:
        raise ValueError("period kind %r" % (period_kind,))
    if label not in table:
        raise MissingRate("no LEL (%s) for %s" % (period_kind, label))
    return table[label]


def rate_change_between(day_a, day_b):
    """True when the SSP rate differs between the two days -- drives the 'rate changed during
    this claim' line on the statement."""
    try:
        return weekly_rate(day_a) != weekly_rate(day_b)
    except MissingRate:
        return False


def uprating_percent(label):
    """Rise on the previous year, in hundredths of a percent (integer).  None for the first row."""
    sy = year_of_label(label)
    prev = label_for_year(sy - 1)
    if prev not in SSP_WEEKLY or label not in SSP_WEEKLY:
        return None
    a = SSP_WEEKLY[prev]
    b = SSP_WEEKLY[label]
    return (b - a) * 10000 // a


def max_entitlement_pence(day, qualifying_days_per_week):
    """Most SSP payable in a chain at the rate current on `day` -- an estimate for the reports, it
    ignores rate changes during the chain."""
    return weekly_rate(day) * MAX_WEEKS


def latest_year_with_rate():
    labels = known_years()
    return labels[-1]


def check_covers(first_day, last_day):
    """Raise MissingRate if any day in the range falls in a year we have no row for."""
    y = start_year_of(first_day)
    stop = start_year_of(last_day)
    while y <= stop:
        label = label_for_year(y)
        if label not in SSP_WEEKLY:
            raise MissingRate("tax year %s not in RATE_ROWS" % label)
        y += 1


# April checklist (kept here so it is next to the table):
#   1. add the new row to RATE_ROWS, SSP weekly and the three LEL columns
#   2. re-run reports.lel_review for the open claims
#   3. tell HR the statement wording for mid-claim rate changes is in forms.RATE_CHANGE_NOTE
