"""Date and time handling (PS-27 clauses 4.2 and 5).

Times are held as *minute stamps*: the number of minutes since 0001-01-01 00:00, i.e.
``date.toordinal() * 1440 + hour * 60 + minute``. Days are held as date ordinals.
"""

from datetime import date

STAMP_LENGTH = 16
MINUTES_PER_DAY = 1440


def _digits(text):
    return text != "" and all("0" <= ch <= "9" for ch in text)


def parse_stamp(text):
    """Minute stamp for 'YYYY-MM-DD HH:MM', or None when the text is not a valid time (clause 4.2.4)."""
    if len(text) != STAMP_LENGTH:
        return None
    if text[4] != "-" or text[7] != "-" or text[10] != " " or text[13] != ":":
        return None
    parts = (text[0:4], text[5:7], text[8:10], text[11:13], text[14:16])
    for part in parts:
        if not _digits(part):
            return None
    year, month, day, hour, minute = [int(part) for part in parts]
    if year < 2000 or year > 2099:
        return None
    if hour > 23 or minute > 59:
        return None
    try:
        when = date(year, month, day)
    except ValueError:
        return None
    return when.toordinal() * MINUTES_PER_DAY + hour * 60 + minute


def day_of(stamp):
    return stamp // MINUTES_PER_DAY


def day_text(day):
    """ISO date for a day ordinal."""
    return date.fromordinal(day).isoformat()


def compact_day(day):
    """YYYYMMDD for a day ordinal (BACS header)."""
    return day_text(day).replace("-", "")


def weekday(day):
    """Monday is 0 and Sunday is 6."""
    return date.fromordinal(day).weekday()


def week_commencing(day):
    """First day of the pay week containing ``day``. The only pay-week calculation in paysuite.

    Clause 5.2: the pay week runs Monday 00:00 to Sunday 24:00.
    """
    return day - weekday(day)


def last_sunday(year, month):
    """Day ordinal of the last Sunday of a month."""
    if month == 12:
        end = date(year + 1, 1, 1).toordinal() - 1
    else:
        end = date(year, month + 1, 1).toordinal() - 1
    return end - (date.fromordinal(end).weekday() - 6) % 7


def clock_change_adjustment(start, end):
    """Minutes to add to (end - start) for a shift spanning a clock change (clause 4.2.6).

    The clocks go forward at 01:00 GMT on the last Sunday of March and back at 02:00 BST on the last
    Sunday of October; the terminals record wall-clock time, so a shift over the spring change shows an
    hour more than was worked and one over the autumn change an hour less. Both changes are taken at
    02:00 wall-clock time on the terminals.
    """
    year = date.fromordinal(start // MINUTES_PER_DAY).year
    adjust = 0
    spring = last_sunday(year, 3) * MINUTES_PER_DAY + 120
    autumn = last_sunday(year, 10) * MINUTES_PER_DAY + 120
    if start < spring <= end:
        adjust -= 60
    if start < autumn <= end:
        adjust += 60
    return adjust


def same_week(day_a, day_b):
    return week_commencing(day_a) == week_commencing(day_b)
