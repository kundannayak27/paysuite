"""Tax year arithmetic.  The SSP rate tables are keyed by tax year label ('2016-17').

A tax year runs 6 April to 5 April.  SSP weekly rates change on the Monday-ish of the new year but
HMRC's tables are dated by tax year so we simply key by the year the day falls in (a rate change
part way through a week is paid at the new rate from 6 April -- see entitlement.day_rate).
"""

from paysuite.ssp.dayutil import make_day, year_month_day, days_in

TAX_YEAR_START_MONTH = 4
TAX_YEAR_START_DAY = 6

FIRST_SUPPORTED = 2010   # tax year 2010-11
LAST_SUPPORTED = 2030    # label arithmetic only; rates have to be there for pay


def start_year_of(day):
    y, m, d = year_month_day(day)
    if (m, d) < (TAX_YEAR_START_MONTH, TAX_YEAR_START_DAY):
        return y - 1
    return y


def label_for_year(start_year):
    return "%d-%02d" % (start_year, (start_year + 1) % 100)


def label_of(day):
    return label_for_year(start_year_of(day))


def year_of_label(label):
    """2016 for '2016-17'; ValueError for rubbish."""
    if len(label) != 7 or label[4] != "-":
        raise ValueError("bad tax year label %r" % (label,))
    start = int(label[:4])
    if label != label_for_year(start):
        raise ValueError("bad tax year label %r" % (label,))
    return start


def first_day(start_year):
    return make_day(start_year, TAX_YEAR_START_MONTH, TAX_YEAR_START_DAY)


def last_day(start_year):
    return first_day(start_year + 1) - 1


def bounds_of(day):
    sy = start_year_of(day)
    return first_day(sy), last_day(sy)


def week_number(day):
    """Tax week number (week 1 starts 6 April, weeks are 7 days from there)."""
    sy = start_year_of(day)
    return (day - first_day(sy)) // 7 + 1


def month_number(day):
    """Tax month (1..12) -- months run 6th to 5th."""
    y, m, d = year_month_day(day)
    tm = m - TAX_YEAR_START_MONTH + 1
    if d < TAX_YEAR_START_DAY:
        tm -= 1
    if tm <= 0:
        tm += 12
    return tm


def years_touched(first, last):
    """Tax year start years touched by an inclusive day range, in order."""
    out = []
    y = start_year_of(first)
    stop = start_year_of(last)
    while y <= stop:
        out.append(y)
        y += 1
    return out


def split_by_year(first, last):
    """[(label, first, last)] pieces of a range, one per tax year."""
    pieces = []
    for sy in years_touched(first, last):
        lo = max(first, first_day(sy))
        hi = min(last, last_day(sy))
        pieces.append((label_for_year(sy), lo, hi))
    return pieces


def same_year(a, b):
    return start_year_of(a) == start_year_of(b)


def days_of_year(start_year):
    return days_in(first_day(start_year), last_day(start_year))


def is_leap_label(label):
    sy = year_of_label(label)
    return (sy + 1) % 4 == 0 and ((sy + 1) % 100 != 0 or (sy + 1) % 400 == 0)


# --- old interface -------------------------------------------------------------------------------

def taxyear(day):
    # DEPRECATED: returns the label as an int pair; use label_of
    sy = start_year_of(day)
    return (sy, sy + 1)
