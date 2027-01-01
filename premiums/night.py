"""Night supplement (PS-27 clause 7.1). All night-time logic of the suite is in this module.

Night work is paid time between 21:00 and 06:00. Every paid minute of a shift that falls in the night
band earns a supplement of ``night_percent`` per cent of the shift's hourly rate (grades in Annex A,
table A.3 have their own percentage). A shift's night minutes are capped at its paid minutes, since
the break is assumed to be taken in the night band.
"""

from decimal import ROUND_HALF_UP, Decimal

from paysuite import settings, sitecfg
from paysuite.core import dates
from paysuite.tables import grades

_BAND_START = 22 * 60
_BAND_END = 6 * 60


def _pence(numerator, denominator):
    amount = Decimal(numerator) / Decimal(denominator)
    return int(amount.quantize(Decimal(1), rounding=ROUND_HALF_UP))


def band_minutes(start, end, band_start=_BAND_START, band_end=_BAND_END):
    """Minutes of [start, end) inside the night band, for every night the interval touches."""
    total = 0
    first = start // 1440 - 1
    last = end // 1440
    for day in range(first, last + 1):
        low = max(start, day * 1440 + band_start)
        high = min(end, (day + 1) * 1440 + band_end)
        if high > low:
            total += high - low
    return total


def night_minutes(shift, paid):
    band_start, band_end = sitecfg.night_band(shift.site, _BAND_START, _BAND_END)
    return min(paid, band_minutes(shift.start, shift.end, band_start, band_end))


def night_supplement(minutes, rate, grade):
    percent = grades.night_percent(grade, settings.SETTINGS.night_percent)
    return _pence(minutes * rate * percent, 6000)


def apply(line, rate):
    shift = line.shift
    if dates.clock_change_adjustment(shift.start, shift.end):
        from paysuite.timeclock import dst_night
        line.night = min(line.paid, dst_night.night_minutes(shift.start, shift.end))
        percent = grades.night_percent(shift.grade, settings.SETTINGS.night_percent)
        line.night_pay = dst_night.supplement(line.night, rate, percent)
        return line
    return _apply_standard(line, rate)


def _apply_standard(line, rate):
    line.night = night_minutes(line.shift, line.paid)
    line.night_pay = night_supplement(line.night, rate, line.shift.grade)
    return line
