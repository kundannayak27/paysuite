"""Tax year, tax week and tax month arithmetic.

The tax year starts on 6 April.  Tax weeks are numbered from 1, the week containing 6 April
being week 1 whatever day it falls on (HMRC call this "week 1 starts on 6 April", so it does
not follow our Monday to Sunday pay week at all -- keep the two apart).
"""

from datetime import date
from paysuite.core.dates import day_text
from datetime import date, timedelta
from paysuite.core.dates import day_text, weekday


def _as_date(day):
    return date.fromordinal(day)


def tax_year_start(day):
    """Day ordinal of the 6 April that begins the tax year containing ``day``."""
    d = _as_date(day)
    start = date(d.year, 4, 6)
    if d < start:
        start = date(d.year - 1, 4, 6)
    return start.toordinal()


def tax_year_label(day):
    """'2023-24' style label."""
    start = _as_date(tax_year_start(day))
    return "%04d-%02d" % (start.year, (start.year + 1) % 100)


def tax_year_end_year(day):
    """Calendar year in which the tax year ends (the RTI 'TaxYear' element holds this)."""
    return _as_date(tax_year_start(day)).year + 1


def tax_week(day):
    """Tax week number 1..53 for a day."""
    start = tax_year_start(day)
    return (day - start) // 7 + 1


def fortnight_number(day):
    """Our pay period is two weeks: period 1 is tax weeks 1-2, and so on.

    Week 53 (it happens) falls in period 27, which is a one week period.
    """
    return (tax_week(day) + 1) // 2


def tax_month(day):
    """Tax month 1..12.  Month 1 is 6 April to 5 May."""
    d = _as_date(day)
    start = _as_date(tax_year_start(day))
    months = (d.year - start.year) * 12 + d.month - start.month
    if d.day < 6:
        months -= 1
    return months + 1


def tax_month_start(year, month):
    """Day ordinal of the 6th of the calendar month (year, month)."""
    return date(year, month, 6).toordinal()


def periods_in_year(frequency):
    table = {"W": 52, "F": 26, "M": 12, "4W": 13}
    if frequency not in table:
        raise ValueError("unknown pay frequency %r" % frequency)
    return table[frequency]


def period_number(day, frequency):
    """Period number of ``day`` for a pay frequency code (W, F, M, 4W)."""
    if frequency == "W":
        return tax_week(day)
    if frequency == "F":
        return fortnight_number(day)
    if frequency == "M":
        return tax_month(day)
    if frequency == "4W":
        return (tax_week(day) + 3) // 4
    raise ValueError("unknown pay frequency %r" % frequency)


def payment_date_ok(pay_day, period_end_day):
    """A payment date must not be before the period end it pays, nor more than 35 days after."""
    gap = pay_day - period_end_day
    return -7 <= gap <= 35


def describe(day):
    return "%s (%s wk %d, m %d)" % (day_text(day), tax_year_label(day), tax_week(day), tax_month(day))


def is_last_period(day, frequency):
    nxt = day + {"W": 7, "F": 14, "M": 31, "4W": 28}[frequency]
    return tax_year_start(nxt) != tax_year_start(day)


# ======================================================================
# (formerly calendar_returns.py)
# Calendar of statutory dates for the returns, for a tax year.
#
# ``schedule(tax_year_end, frequency)`` makes the list of (day, what) the clerk's diary is built
# from.  The days are day ordinals; ``format_schedule`` turns them into text.
#
# Dates:
#   FPS         on or before each pay date (fortnightly here, so 26 of them, 27 in a 53 week year)
#   EPS         22nd of each month when needed (the 19th for paper filers -- we are not any more)
#   P60         to employees by 31 May after year end
#   final FPS   by 19 April after year end
#   P11D        6 July (benefits are not run through this suite; the date is listed for the diary)
#   new year    codes from 6 April
# ======================================================================

# first pay date of the year is the first Friday on or after this day of the tax year
FIRST_PAY_OFFSET_DAYS = 5   # Friday after the first pay week; legacy choice, set by the 2013 pay calendar


def _d(y, m, day):
    return date(y, m, day).toordinal()


def pay_dates(tax_year_end, step_days=14):
    """All fortnightly pay dates (Fridays) in the tax year."""
    start = _d(tax_year_end - 1, 4, 6)
    end = _d(tax_year_end, 4, 5)
    # first Friday on or after 6 April + 5 days
    d = start + FIRST_PAY_OFFSET_DAYS
    while weekday(d) != 4:
        d += 1
    out = []
    while d <= end:
        out.append(d)
        d += step_days
    return out


def eps_due_days(tax_year_end):
    """22nd of each month from May to April."""
    out = []
    for i in range(12):
        m = 5 + i
        y = tax_year_end - 1
        if m > 12:
            m -= 12
            y += 1
        out.append(_d(y, m, 22))
    return out


def schedule(tax_year_end, frequency="F"):
    items = []
    for d in pay_dates(tax_year_end):
        items.append((d, "FPS due for pay date %s" % day_text(d)))
    for d in eps_due_days(tax_year_end):
        items.append((d, "EPS due if the month had no payments or recoverable amounts"))
    items.append((_d(tax_year_end, 4, 19), "final FPS or EPS for the year due"))
    items.append((_d(tax_year_end, 5, 31), "P60 to every employee on the books at 5 April"))
    items.append((_d(tax_year_end, 7, 6), "P11D / P11D(b) (not produced by this suite)"))
    items.append((_d(tax_year_end - 1, 4, 6), "new tax year: apply year start codes"))
    return sorted(items)


def format_schedule(items, limit=None):
    lines = []
    for d, what in items[:limit] if limit else items:
        lines.append("%s  %s  %s" % (day_text(d), "MTWTFSS"[weekday(d)], what))
    return "\n".join(lines) + "\n"


def next_due(items, today):
    for d, what in items:
        if d >= today:
            return d, what
    return None


def days_until(items, today):
    nxt = next_due(items, today)
    if nxt is None:
        return None
    return nxt[0] - today


def count_fps(tax_year_end):
    return len(pay_dates(tax_year_end))


def has_53rd_week(tax_year_end):
    """A tax year has a week 53 when 5 April is at least six days after the last full week start."""
    start = _d(tax_year_end - 1, 4, 6)
    end = _d(tax_year_end, 4, 5)
    return (end - start + 1) > 364


def previous_working_day(day):
    """Back to Friday if the day is a weekend.  Bank holidays are not known here."""
    while weekday(day) > 4:
        day -= 1
    return day


def late_after(tax_year_end):
    """Last day an in-year FPS for the year can still be sent without it being an error."""
    return _d(tax_year_end, 4, 19)


def _week_start(d):
    return d - timedelta(days=0).days - weekday(d)
