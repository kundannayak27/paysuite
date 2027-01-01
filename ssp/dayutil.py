# dayutil.py -- date helpers for the SSP modules.
#
# Days are date ordinals (int), same as paysuite.core.dates.  We keep our own parse because the
# absence export carries plain dates, not minute stamps.
#
# 2014-06  first cut (MJT)
# 2016-02  added fmt_uk after the HR export changed to dd/mm/yyyy for a month
# 2019-11  parse_day tidied; has_key() kept because half the old modules still import it

import datetime

from paysuite.core.dates import day_text, weekday, week_commencing

DAY_NAMES = ["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"]
LONG_DAY_NAMES = ["Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday"]

# bit for each weekday, Monday = 1.  Used by patterns.py
WEEKDAY_BITS = [1, 2, 4, 8, 16, 32, 64]


def has_key(d, k):
    # was dict.has_key() in the py2 version; this shim let the old code move over untouched
    return k in d


def parse_day(text):
    """Ordinal for 'YYYY-MM-DD' (or dd/mm/yyyy, see HR export note), None if it is not a date."""
    if text is None:
        return None
    text = text.strip()
    if len(text) == 10 and text[4] == "-" and text[7] == "-":
        try:
            return datetime.date(int(text[0:4]), int(text[5:7]), int(text[8:10])).toordinal()
        except ValueError:
            return None
    if len(text) == 10 and text[2] == "/" and text[5] == "/":
        try:
            return datetime.date(int(text[6:10]), int(text[3:5]), int(text[0:2])).toordinal()
        except ValueError:
            return None
    return None


def fmt_day(day):
    return day_text(day)


def fmt_uk(day):
    """dd/mm/yyyy, for the letters."""
    d = datetime.date.fromordinal(day)
    return "%02d/%02d/%04d" % (d.day, d.month, d.year)


def fmt_long(day):
    d = datetime.date.fromordinal(day)
    return "%s %d %s %d" % (LONG_DAY_NAMES[d.weekday()], d.day, MONTH_NAMES[d.month - 1], d.year)


MONTH_NAMES = ["January", "February", "March", "April", "May", "June", "July", "August", "September",
               "October", "November", "December"]


def name_of(day):
    return DAY_NAMES[weekday(day)]


def year_month_day(day):
    d = datetime.date.fromordinal(day)
    return d.year, d.month, d.day


def make_day(year, month, dom):
    return datetime.date(year, month, dom).toordinal()


def span(first, last):
    """Inclusive number of calendar days; 0 if last is before first."""
    if last < first:
        return 0
    return last - first + 1


def days_in(first, last):
    """List of day ordinals first..last inclusive."""
    out = []
    d = first
    while d <= last:
        out.append(d)
        d += 1
    return out


def iter_days(first, last):
    d = first
    while d <= last:
        yield d
        d += 1


def monday_of(day):
    return week_commencing(day)


def sunday_of(day):
    return week_commencing(day) + 6


def weeks_between(a, b):
    """Whole pay weeks between the Mondays of a and b (b later than a gives positive)."""
    return (week_commencing(b) - week_commencing(a)) // 7


def add_months(day, months):
    """Same day-of-month `months` later; clipped to month end (3 yr rule only needs years)."""
    y, m, d = year_month_day(day)
    total = y * 12 + (m - 1) + months
    y2 = total // 12
    m2 = total % 12 + 1
    while True:
        try:
            return datetime.date(y2, m2, d).toordinal()
        except ValueError:
            d -= 1


def add_years(day, years):
    return add_months(day, years * 12)


def clip(day, lo, hi):
    if day < lo:
        return lo
    if day > hi:
        return hi
    return day


def overlap(a_first, a_last, b_first, b_last):
    """Number of days the two inclusive ranges share."""
    lo = max(a_first, b_first)
    hi = min(a_last, b_last)
    return span(lo, hi)


def sort_pair(a, b):
    if a <= b:
        return a, b
    return b, a


def _old_parse_ddmmyy(text):
    # two-digit years, from the 2014 HR feed.  Not used since the feed was changed in 2016.
    if len(text) != 8:
        return None
    try:
        return datetime.date(2000 + int(text[6:8]), int(text[3:5]), int(text[0:2])).toordinal()
    except ValueError:
        return None
