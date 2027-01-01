"""Inbox handling: which files came from which terminal, which ones we have already seen.

The collector drops files into a folder and nobody has ever promised it a naming scheme, so this module
recognises the four we have met so far and a fallback. Names are only a hint; the vendor module has the
last word on what is inside. File hashes stop a file that was copied into the inbox twice (it happens on
Mondays) from being processed twice.
"""

import hashlib
import os
import re

from paysuite.timeclock.base import make_stamp
from paysuite.timeclock.punch import BRK_E, BRK_S, IN, OUT, Punch, normalise_staff_number
from paysuite.timeclock.registry import (VENDOR_CHRONO, VENDOR_KRONOR, VENDOR_PDQ, VENDOR_TALLY,
                                          default_registry)


# (regex, vendor, how to read the groups) -- first match wins
NAME_PATTERNS = [
    (re.compile(r"^(K\d{3})_(\d{8})_(\d{4})\.bin$", re.I), VENDOR_KRONOR),
    (re.compile(r"^(T\d{2})-(\d{6})(?:_(\d{4}))?\.(?:txt|dmp)$", re.I), VENDOR_TALLY),
    (re.compile(r"^(pdq-?\d+)_(\d{4}-\d{2}-\d{2})\.log$", re.I), VENDOR_PDQ),
    (re.compile(r"^cw_(.+?)_(\d{8})T(\d{4})Z?\.xml$", re.I), VENDOR_CHRONO),
]


class FileInfo(object):
    __slots__ = ("name", "vendor", "terminal", "day", "hhmm", "size", "digest")

    def __init__(self, name, vendor=None, terminal=None, day=None, hhmm=None, size=0, digest=None):
        self.name = name
        self.vendor = vendor
        self.terminal = terminal
        self.day = day
        self.hhmm = hhmm
        self.size = size
        self.digest = digest

    def __repr__(self):
        return "FileInfo(%s %s %s)" % (self.name, self.vendor, self.day)


def _iso_day(text):
    """ISO date from 'YYYYMMDD', 'YYMMDD' or 'YYYY-MM-DD'; None when it is none of those."""
    t = text.replace("-", "")
    if len(t) == 6 and t.isdigit():
        t = "20" + t
    if len(t) != 8 or not t.isdigit():
        return None
    return "%s-%s-%s" % (t[:4], t[4:6], t[6:])


def _terminal_id(vendor, text):
    t = text.upper()
    if vendor == VENDOR_PDQ and "-" not in t:
        t = "PDQ-" + t[3:]
    if vendor == VENDOR_CHRONO:
        t = "CW-" + t
    return t


def parse_filename(name):
    base = os.path.basename(name)
    for rx, vendor in NAME_PATTERNS:
        m = rx.match(base)
        if m:
            groups = m.groups()
            return FileInfo(name, vendor, _terminal_id(vendor, groups[0]), _iso_day(groups[1]),
                            groups[2] if len(groups) > 2 else None)
    return FileInfo(name)


def digest_of(data):
    if isinstance(data, str):
        data = data.encode("utf-8")
    return hashlib.sha1(data).hexdigest()


class Manifest(object):
    """Remembers what has been processed. ``save`` and ``load`` use plain text, one hash and name per line."""

    def __init__(self):
        self.seen = {}

    def check(self, info):
        """True if the file is new, False if its contents were already processed under any name."""
        if info.digest in self.seen:
            return False
        self.seen[info.digest] = info.name
        return True

    def forget(self, digest):
        self.seen.pop(digest, None)

    def save(self, path):
        with open(path, "w") as fh:
            for digest in sorted(self.seen):
                fh.write("%s %s\n" % (digest, self.seen[digest]))

    @classmethod
    def load(cls, path):
        man = cls()
        try:
            with open(path) as fh:
                for line in fh:
                    bits = line.rstrip("\n").split(" ", 1)
                    if len(bits) == 2:
                        man.seen[bits[0]] = bits[1]
        except IOError:
            pass
        return man


def describe_sources(sources):
    """FileInfo for every (name, data) pair, with size and hash filled in."""
    infos = []
    for name, data in sources:
        info = parse_filename(name)
        info.size = len(data)
        info.digest = digest_of(data)
        infos.append(info)
    return infos


def new_sources(sources, manifest):
    """Sources not seen before, in processing order (by day and time in the name, then name)."""
    fresh = []
    for (name, data), info in zip(sources, describe_sources(sources)):
        if manifest.check(info):
            fresh.append((info, name, data))
    fresh.sort(key=lambda t: (t[0].day or "", t[0].hhmm or "", t[1]))
    return [(name, data) for _info, name, data in fresh]


def scan_dir(path):
    """(name, bytes) for every regular file in a folder, sorted by name. Explicit call only."""
    out = []
    for entry in sorted(os.listdir(path)):
        full = os.path.join(path, entry)
        if os.path.isfile(full) and not entry.startswith("."):
            with open(full, "rb") as fh:
                out.append((full, fh.read()))
    return out


def missing_files(infos, day_iso, registry=None):
    """Terminal ids that were live on ``day_iso`` but sent no file stamped that day."""
    registry = registry or default_registry()
    got = set(i.terminal for i in infos if i.day == day_iso and i.terminal)
    out = []
    for term in registry.active_on(day_iso):
        if term.ident not in got:
            out.append(term.ident)
    return out


def unrecognised(infos):
    return [i.name for i in infos if i.vendor is None]


# The old CSV clocking export.
# The old CSV clocking export (pre-2015, the Kronor "KClock for Windows" tool).
# 
# Retired when the terminals went binary, but HR keeps sending us a file from the archive now and then to
# settle a dispute, so it still parses. Format::
# 
#     badge,date,time,dir
#     10442,04/11/2013,06:12,I
#     10442,04/11/2013,14:31,O
# 
# Dates are day/month/year in the UK build of the tool and month/day/year in the one the Dublin office used,
# so ``parse_csv`` takes ``us_dates`` and, left to guess, goes by whether any date in the file has a first
# part above 12.


DIRS = {"I": IN, "IN": IN, "O": OUT, "OUT": OUT, "BS": BRK_S, "BE": BRK_E}


def guess_us_dates(rows):
    """True when the file looks month-first: some date has a middle part above 12 and a first part not."""
    first_big = False
    second_big = False
    for _badge, date_text, _time, _dir in rows:
        parts = date_text.split("/")
        if len(parts) != 3 or not (parts[0].isdigit() and parts[1].isdigit()):
            continue
        if int(parts[0]) > 12:
            first_big = True
        if int(parts[1]) > 12:
            second_big = True
    return second_big and not first_big


def _split_rows(text):
    rows = []
    bad = []
    for n, line in enumerate(text.splitlines(), 1):
        line = line.strip()
        if not line or line.lower().startswith("badge"):
            continue
        bits = [b.strip() for b in line.split(",")]
        if len(bits) != 4:
            bad.append((n, "expected 4 columns"))
            continue
        rows.append(tuple(bits) + (n,))
    return rows, bad


def parse_csv(text, terminal="LEGACY", us_dates=None):
    """(punches, bad lines). Terminal id is whatever the caller says; the file does not carry it."""
    rows5, bad = _split_rows(text)
    rows4 = [r[:4] for r in rows5]
    if us_dates is None:
        us_dates = guess_us_dates(rows4)
    punches = []
    for badge, date_text, time_text, direction, number in rows5:
        emp = normalise_staff_number(badge)
        kind = DIRS.get(direction.upper())
        parts = date_text.split("/")
        hm = time_text.split(":")
        if emp is None or kind is None or len(parts) != 3 or len(hm) != 2:
            bad.append((number, "unreadable row"))
            continue
        try:
            a, b, y = [int(x) for x in parts]
            month, day = (a, b) if us_dates else (b, a)
            if y < 100:
                y += 2000
            stamp = make_stamp(y, month, day, int(hm[0]), int(hm[1]))
        except ValueError:
            bad.append((number, "bad date or time"))
            continue
        punches.append(Punch(terminal, number, emp, stamp, kind, "CSV"))
    return punches, sorted(bad)
