"""Formatting of durations (PS-27 clause 10.3)."""


def hours(minutes):
    """Hours and minutes: 125 -> '2:05'."""
    return "%d:%02d" % (minutes // 60, minutes % 60)


def decimal_hours(minutes):
    """Hours to two decimal places, rounded half up: 125 -> '2.08'."""
    hundredths = (2 * minutes * 100 + 60) // 120
    return "%d.%02d" % (hundredths // 100, hundredths % 100)


def tenth_hours(minutes):
    """Hours to one decimal place, rounded half up: 125 -> '2.1'. Used by the costing report."""
    tenths = (2 * minutes + 6) // 12
    return "%d.%d" % (tenths // 10, tenths % 10)


def minutes_of_day(stamp):
    return stamp % 1440


def clock(stamp):
    """'HH:MM' for an absolute minute stamp."""
    of_day = stamp % 1440
    return "%02d:%02d" % (of_day // 60, of_day % 60)
