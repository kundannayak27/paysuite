"""Small helpers shared by the accrual modules."""

from datetime import date

from paysuite.core import dates

MINUTES_PER_HOUR = 60


def round_div(numerator, denominator):
    """Integer division rounded to nearest, halves away from zero (so -5/2 is -3, 5/2 is 3)."""
    if denominator <= 0:
        raise ValueError("denominator must be positive")
    if numerator < 0:
        return -((2 * -numerator + denominator) // (2 * denominator))
    return (2 * numerator + denominator) // (2 * denominator)


def ceil_div(numerator, denominator):
    return -((-numerator) // denominator)


def clamp(value, low, high):
    return max(low, min(high, value))


def is_leap(year):
    return year % 4 == 0 and (year % 100 != 0 or year % 400 == 0)


def day_from_text(text):
    """Day ordinal for 'YYYY-MM-DD'. Raises ValueError for anything else."""
    text = text.strip()
    if len(text) != 10:
        raise ValueError("bad date %r" % (text,))
    return date(int(text[0:4]), int(text[5:7]), int(text[8:10])).toordinal()


def maybe_day(text):
    """Like ``day_from_text`` but gives None for blank or bad text."""
    if not text or not text.strip():
        return None
    try:
        return day_from_text(text)
    except ValueError:
        return None


def year_of(day):
    return date.fromordinal(day).year


def month_day(day):
    d = date.fromordinal(day)
    return d.month, d.day


def make_day(year, month, dom):
    """Day ordinal, with 29 February moved to 28 February in a common year."""
    if month == 2 and dom == 29 and not is_leap(year):
        dom = 28
    return date(year, month, dom).toordinal()


def add_months(day, months):
    """The same day of the month ``months`` later; end of month clipped (31 Jan + 1 -> 28/29 Feb)."""
    d = date.fromordinal(day)
    index = d.year * 12 + (d.month - 1) + months
    year, month = divmod(index, 12)
    month += 1
    dom = d.day
    while True:
        try:
            return date(year, month, dom).toordinal()
        except ValueError:
            dom -= 1


def days_between(first, last):
    """Number of days from ``first`` to ``last`` inclusive; 0 when last is before first."""
    return max(0, last - first + 1)


def hm(minutes):
    """'7:30' style text; negative amounts keep the sign in front."""
    sign = "-" if minutes < 0 else ""
    hours, mins = divmod(abs(minutes), MINUTES_PER_HOUR)
    return "%s%d:%02d" % (sign, hours, mins)


def decimal_hours(minutes):
    """Two-decimal hours, half up, from minutes: 450 -> '7.50'."""
    sign = "-" if minutes < 0 else ""
    hundredths = round_div(abs(minutes) * 100, MINUTES_PER_HOUR)
    return "%s%d.%02d" % (sign, hundredths // 100, hundredths % 100)


def day_label(day):
    return dates.day_text(day)


def chunks(seq, size):
    for i in range(0, len(seq), size):
        yield seq[i:i + size]


def first(iterable, default=None):
    for item in iterable:
        return item
    return default


def pence_text(pence):
    sign = "-" if pence < 0 else ""
    whole, frac = divmod(abs(pence), 100)
    return "%s%d.%02d" % (sign, whole, frac)
