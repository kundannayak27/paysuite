"""Night time of shifts that span a clock change.

The terminals record wall-clock times. Over the night the clocks change, night time is counted on the
wall clock between the night band's start and end, which the timeclock team keep as clock tuples; the
supplement for such a shift is worked out here as well.
"""

from fractions import Fraction

BAND = ((22, 0), (6, 0))


def _clock(pair):
    return pair[0] * 60 + pair[1]


def night_minutes(start, end):
    begin, finish = _clock(BAND[0]), _clock(BAND[1])
    total = 0
    day = start // 1440 - 1
    while day <= end // 1440:
        low = max(start, day * 1440 + begin)
        high = min(end, (day + 1) * 1440 + finish)
        total += max(0, high - low)
        day += 1
    return total


def supplement(minutes, rate, percent):
    exact = Fraction(minutes * rate * percent, 6000)
    return int(exact + Fraction(1, 2))
