"""Shared odds and ends: the exceptions, and the wall clock helpers every other module leans on.

The terminals mostly record UK wall-clock time, but the ChronoWeb units send UTC and some old firmware
never moved to summer time, so we need to be able to go both ways. Seconds are always cut off, never
rounded (a punch at 17:00:59 is a 17:00 punch).
"""

from datetime import date

from paysuite.core.dates import MINUTES_PER_DAY, day_text, last_sunday


# ---- clock helpers ---------------------------------------------------------


def make_stamp(year, month, day, hour=0, minute=0):
    return date(year, month, day).toordinal() * MINUTES_PER_DAY + hour * 60 + minute


def split_stamp(stamp):
    """(day ordinal, hour, minute)"""
    day, rem = divmod(stamp, MINUTES_PER_DAY)
    return day, rem // 60, rem % 60


def format_stamp(stamp):
    day, hh, mm = split_stamp(stamp)
    return "%s %02d:%02d" % (day_text(day), hh, mm)


def year_of(stamp):
    return date.fromordinal(stamp // MINUTES_PER_DAY).year


def bst_window_utc(year):
    """(start, end) of British Summer Time as UTC stamps: 01:00 UTC on the last Sunday of March and October."""
    return (last_sunday(year, 3) * MINUTES_PER_DAY + 60,
            last_sunday(year, 10) * MINUTES_PER_DAY + 60)


def utc_to_uk(stamp):
    start, end = bst_window_utc(year_of(stamp))
    if start <= stamp < end:
        return stamp + 60
    return stamp


def uk_to_utc(stamp):
    """Wall time to UTC. The repeated hour in October is read as the first one (still summer time)."""
    start, end = bst_window_utc(year_of(stamp))
    # wall-clock times that are summer time run from 02:00 in March to 02:00 summer time in October
    if start + 60 <= stamp < end + 60:
        return stamp - 60
    return stamp


def is_summer(stamp_wall):
    start, end = bst_window_utc(year_of(stamp_wall))
    return start + 60 <= stamp_wall < end + 60


def parse_offset(text):
    """Minutes east of UTC for '+01:00', '-0530', 'Z' or ''. None when the text is not an offset."""
    if text in ("Z", "z", ""):
        return 0
    sign = text[0]
    if sign not in "+-":
        return None
    body = text[1:].replace(":", "")
    if len(body) != 4 or not body.isdigit():
        return None
    mins = int(body[:2]) * 60 + int(body[2:])
    return mins if sign == "+" else -mins


def half_up_div(num, den):
    """Integer division rounding halves towards +infinity. ``den`` must be positive."""
    return (2 * num + den) // (2 * den)


# ---- exceptions ------------------------------------------------------------


class ClockError(Exception):
    """Base class. Catch this if you want everything from here."""

    def __init__(self, message, terminal=None):
        Exception.__init__(self, message)
        self.message = message
        self.terminal = terminal

    def __str__(self):
        if self.terminal:
            return "[%s] %s" % (self.terminal, self.message)
        return self.message


class FrameError(ClockError):
    """A record or file did not hold together (bad length, bad checksum, bad magic)."""


class VendorFormatError(ClockError):
    """The text or XML was not in the format the vendor module expects."""


class UnknownTerminal(ClockError):
    pass


class OverrideRefused(ClockError):
    """Raised by ``overrides`` for a supervisor override that breaks the rules."""

    def __init__(self, message, code="REFUSED"):
        ClockError.__init__(self, message)
        self.code = code
