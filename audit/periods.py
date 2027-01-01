"""Pay period labels used by the audit files.

A period is two pay weeks (Monday to the second Sunday after). Labels look like ``2023-P07``. The
numbering is anchored on the first Monday of the tax-year-ish "audit year" -- we use the first Monday
on or after 1 January, because that is what the 2017 spreadsheet did and every archive path since
depends on it. Period 26 can run into the next January; a period with a 27th number is possible in
some years and is labelled P27.
"""

from datetime import date

from paysuite.core.dates import day_text, week_commencing

PERIOD_DAYS = 14


def _first_monday(year):
    jan1 = date(year, 1, 1).toordinal()
    return week_commencing(jan1) if week_commencing(jan1) == jan1 else week_commencing(jan1) + 7


def label_for(day):
    """Label of the period containing a day ordinal."""
    year = date.fromordinal(day).year
    start = _first_monday(year)
    if day < start:
        year -= 1
        start = _first_monday(year)
    else:
        # the day might belong to a period that began in the previous audit year and runs past the new
        # year's first Monday -- it cannot, because first Mondays are whole weeks apart; but a day
        # after the *next* year's first Monday belongs to that year
        nxt = _first_monday(year + 1)
        if day >= nxt:
            year += 1
            start = nxt
    number = (day - start) // PERIOD_DAYS + 1
    return "%04d-P%02d" % (year, number)


def parse_label(label):
    """(year, number) or None."""
    if len(label) != 8 or label[4:6] != "-P":
        return None
    year_text, num_text = label[:4], label[6:]
    if not (year_text.isdigit() and num_text.isdigit()):
        return None
    number = int(num_text)
    if number < 1 or number > 27:
        return None
    return int(year_text), number


def bounds(label):
    """(first day, last day) ordinals of a period."""
    parsed = parse_label(label)
    if parsed is None:
        raise ValueError("bad period label %r" % label)
    year, number = parsed
    start = _first_monday(year) + (number - 1) * PERIOD_DAYS
    return start, start + PERIOD_DAYS - 1


def bounds_text(label):
    first, last = bounds(label)
    return day_text(first), day_text(last)


def next_label(label):
    year, number = parse_label(label)
    first, last = bounds(label)
    return label_for(last + 1)


def previous_label(label):
    first, _last = bounds(label)
    return label_for(first - 1)


def labels_between(first_label, last_label):
    out = []
    here = first_label
    guard = 0
    while guard < 100:
        out.append(here)
        if here == last_label:
            break
        here = next_label(here)
        guard += 1
    return out


def sort_key(label):
    parsed = parse_label(label)
    return parsed if parsed is not None else (9999, 99)


def contains(label, day):
    first, last = bounds(label)
    return first <= day <= last


def age_in_days(label, today):
    """Days from the end of a period to ``today`` (a day ordinal). Negative while the period is open."""
    _first, last = bounds(label)
    return today - last


def age_in_months(label, today):
    """Whole calendar months from the period's last day to today; used by the retention rules."""
    _first, last = bounds(label)
    then = date.fromordinal(last)
    now = date.fromordinal(today)
    months = (now.year - then.year) * 12 + (now.month - then.month)
    if now.day < then.day:
        months -= 1
    return months
