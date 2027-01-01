"""Clock stamp repair, March 2021.

A firmware update on the replacement terminals at three sites (late February 2021) wrote clock times
in a shape the reader rejects. Intake threw the shifts out as "bad clock time", the site managers
phoned, and this was written to put the stored rows right so that the late February periods could be
re-run without asking sixty people to re-key.

Shapes seen, and what they become (all to ``YYYY-MM-DD HH:MM``):

    2021-02-23T06:02         ISO with a T                            -> 2021-02-23 06:02
    2021-02-23 06:02:41      seconds on the end                      -> 2021-02-23 06:02   (seconds dropped,
                                                                        not rounded: matches the terminals)
    2021-02-23 6:02          one digit hour                          -> 2021-02-23 06:02
    23/02/2021 06:02         day first, from a spreadsheet upload    -> 2021-02-23 06:02
    2021-02-23 24:00         end of day                              -> 2021-02-24 00:00

Anything else is left alone and listed. Only the two clock columns are looked at.

Day-first dates where both the first and the second number could be a month (e.g. 03/04/2021) are
read as day/month and the plan marks them 'assumed day first'. Every upload we have seen was UK.
"""

from datetime import date, timedelta

from paysuite.core import dates
from paysuite.migrations.rowtools import Change, dump, load, need_columns

CLOCK_COLUMNS = ("clock_in", "clock_out")


def describe():
    return ("Rewrites clock times written in the wrong shape (ISO T separator, seconds, one digit hour, "
            "day-first dates, 24:00) as YYYY-MM-DD HH:MM in clock_in and clock_out. Times that are "
            "already right, and times that fit no known shape, are left as they are.")


def _ok(text):
    return dates.parse_stamp(text) is not None


def _digits(s):
    return s != "" and s.isdigit()


def _fmt(d, hh, mm):
    return "%04d-%02d-%02d %02d:%02d" % (d.year, d.month, d.day, hh, mm)


def _split_clock(clock):
    """(hour, minute) from 'H:MM', 'HH:MM' or 'HH:MM:SS'; None if it is not one of those."""
    bits = clock.split(":")
    if len(bits) not in (2, 3):
        return None
    if not all(_digits(b) for b in bits):
        return None
    if len(bits[1]) != 2 or (len(bits) == 3 and len(bits[2]) != 2):
        return None
    return int(bits[0]), int(bits[1])


def _iso_date(text):
    parts = text.split("-")
    if len(parts) != 3 or not all(_digits(p) for p in parts):
        return None
    if len(parts[0]) != 4 or len(parts[1]) != 2 or len(parts[2]) != 2:
        return None
    try:
        return date(int(parts[0]), int(parts[1]), int(parts[2]))
    except ValueError:
        return None


def _uk_date(text):
    parts = text.split("/")
    if len(parts) != 3 or not all(_digits(p) for p in parts):
        return None, False
    if len(parts[2]) != 4:
        return None, False
    day, month, year = int(parts[0]), int(parts[1]), int(parts[2])
    try:
        return date(year, month, day), (day <= 12 and month <= 12 and day != month)
    except ValueError:
        return None, False


def _finish(d, hh, mm):
    """Day, hour and minute to text, carrying 24:00 into the next day."""
    if hh == 24 and mm == 0:
        d = d + timedelta(days=1)
        hh = 0
    if hh > 23 or mm > 59:
        return None
    return _fmt(d, hh, mm)


def repair(text):
    """(new text, note) for one clock cell. new text is None when no known shape fits, and the same
    string with note 'ok' when it was fine already."""
    t = text.strip()
    if _ok(t):
        return t, "ok"
    if "T" in t and " " not in t:
        t = t.replace("T", " ", 1)
        note = "T separator"
    else:
        note = ""
    if "/" in t:
        pieces = t.split(" ")
        if len(pieces) != 2:
            return None, "unreadable"
        d, ambiguous = _uk_date(pieces[0])
        clock = _split_clock(pieces[1])
        if d is None or clock is None:
            return None, "unreadable"
        out = _finish(d, clock[0], clock[1])
        if out is None:
            return None, "unreadable"
        return out, "assumed day first" if ambiguous else "day first"
    pieces = t.split(" ")
    if len(pieces) != 2:
        return None, "unreadable"
    d = _iso_date(pieces[0])
    clock = _split_clock(pieces[1])
    if d is None or clock is None:
        return None, "unreadable"
    out = _finish(d, clock[0], clock[1])
    if out is None:
        return None, "unreadable"
    if not note:
        if len(pieces[1].split(":")) == 3:
            note = "seconds dropped"
        elif clock[0] == 24:
            note = "24:00"
        else:
            note = "hour padded"
    return out, note


def _scan(rows):
    header, data, was_text = load(rows)
    need_columns(header, CLOCK_COLUMNS)
    found = []
    for n, row in enumerate(data, 1):
        for col in CLOCK_COLUMNS:
            old = str(row.get(col, ""))
            new, note = repair(old)
            if note == "ok":
                continue
            found.append((n, col, old, new, note))
    return header, data, was_text, found


def plan(rows):
    header, data, was_text, found = _scan(rows)
    return [Change(n, col, old, new, note) for n, col, old, new, note in found]


def apply(rows):
    header, data, was_text, found = _scan(rows)
    for n, col, old, new, note in found:
        if new is not None:
            data[n - 1][col] = new
    return dump(header, data, was_text)


def shapes(rows):
    """{note: count}: how many cells of each kind of problem there are. 'unreadable' cells are the
    ones that will still fail validation afterwards."""
    header, data, was_text, found = _scan(rows)
    out = {}
    for n, col, old, new, note in found:
        out[note] = out.get(note, 0) + 1
    return out


def still_bad(rows):
    """Cells (row, column, text) that are not valid times after apply()."""
    header, data, was_text = load(apply(rows))
    bad = []
    for n, row in enumerate(data, 1):
        for col in CLOCK_COLUMNS:
            if not _ok(str(row.get(col, "")).strip()):
                bad.append((n, col, row.get(col, "")))
    return bad


# A shift that ran past midnight shows up with clock_out 24:00 on the day it began, not 00:00 on the
# next one, on the old terminal model. Fixed above. A shift that starts at 24:00 does not exist.
# TODO: the same firmware also wrote break_min as '0.5' on a handful of rows; ignored, intake rejects it.


# ---------------------------------------------------------------------------------------------------
# Reporting for the three sites' managers.

def affected_shifts(rows):
    """Row numbers with at least one repaired cell."""
    header, data, was_text, found = _scan(rows)
    seen = []
    for n, col, old, new, note in found:
        if n not in seen:
            seen.append(n)
    return seen


def by_site(rows):
    """{site: repaired cells}. The three sites should be the only ones; others mean the firmware
    went wider than we were told."""
    header, data, was_text, found = _scan(rows)
    out = {}
    for n, col, old, new, note in found:
        site = str(data[n - 1].get("site", "")).strip().upper()
        out[site] = out.get(site, 0) + 1
    return out


def first_last(rows):
    """(first day, last day) of the repaired shifts, as ISO text, or None. The window should be late
    February to the day the firmware was backed out."""
    header, data, was_text, found = _scan(rows)
    days = []
    for n, col, old, new, note in found:
        if new is not None:
            days.append(new[:10])
    if not days:
        return None
    return min(days), max(days)


def duration_ok(rows):
    """Shifts whose repaired clock_out is after clock_in and within 16 hours. A day-first date read
    the wrong way round shows up as a 'shift' of weeks or negative length."""
    header, data = load(apply(rows))[:2]
    bad = []
    for n, row in enumerate(data, 1):
        a = dates.parse_stamp(str(row.get("clock_in", "")).strip())
        b = dates.parse_stamp(str(row.get("clock_out", "")).strip())
        if a is None or b is None:
            continue
        if b <= a or b - a > 16 * 60:
            bad.append(n)
    return bad


def ambiguous(rows):
    """Cells repaired with the day-first assumption where the other reading was possible."""
    header, data, was_text, found = _scan(rows)
    return [(n, col, old) for n, col, old, new, note in found if note == "assumed day first"]


def lines_for_site_managers(rows):
    """One line per repaired cell, for the e-mail. Plain text, no codes."""
    header, data, was_text, found = _scan(rows)
    out = []
    for n, col, old, new, note in found:
        who = str(data[n - 1].get("employee", "")).strip()
        shift = str(data[n - 1].get("shift_id", "")).strip()
        if new is None:
            out.append("%s (%s): %s '%s' could not be read" % (shift, who, col, old))
        else:
            out.append("%s (%s): %s '%s' -> '%s'" % (shift, who, col, old, new))
    return out
