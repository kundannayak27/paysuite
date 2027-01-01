"""The migration ledger: a plain record of what was applied to which store, and when.

The ledger is text, one entry per line, so it can live next to the data it describes (the ytd store
keeps one in ``ytd.ledger``) and be read by eye:

    2020-07-14|2020-07-ytd-issue2|1243|ran by TM, store ytd.csv
    2022-04-19|2022-04-ytd-issue3|1251|ran by AK

Fields are date, ident, rows, note. The note may contain anything except a newline. Lines starting
with ``#`` and blank lines are comments.

This module only parses and formats. Reading and writing the ledger file is up to the caller, which
is also why the migrations themselves never look at it: whether to refuse a second run is the
runner's call (``registry.run(..., applied=...)``).
"""

from paysuite.core import dates
from paysuite.migrations.rowtools import MigrationError

SEP = "|"


class Entry(object):
    __slots__ = ("day", "ident", "rows", "note")

    def __init__(self, day, ident, rows, note=""):
        self.day = day
        self.ident = ident
        self.rows = rows
        self.note = note

    def line(self):
        return SEP.join([self.day, self.ident, str(self.rows), self.note])

    def __repr__(self):
        return "Entry(%s %s %d)" % (self.day, self.ident, self.rows)


def _valid_day(text):
    return dates.parse_stamp(text + " 00:00") is not None


def parse(text):
    """List of Entry from ledger text. A malformed line is an error, with its number: a ledger that is
    silently half read is worse than none."""
    out = []
    for number, raw in enumerate(text.splitlines(), 1):
        line = raw.strip()
        if not line or line.startswith("#"):
            continue
        parts = line.split(SEP, 3)
        if len(parts) < 3:
            raise MigrationError("ledger line %d: expected date|ident|rows|note" % number)
        day, ident, rows = parts[0].strip(), parts[1].strip(), parts[2].strip()
        note = parts[3].strip() if len(parts) == 4 else ""
        if not _valid_day(day):
            raise MigrationError("ledger line %d: %r is not a date" % (number, day))
        if not rows.isdigit():
            raise MigrationError("ledger line %d: row count %r is not a number" % (number, rows))
        out.append(Entry(day, ident, int(rows), note))
    return out


def format_entries(entries):
    return "".join(e.line() + "\n" for e in entries)


def add(entries, day, ident, rows, note=""):
    """New list with one more entry. Refuses a note with a newline in it (it would corrupt the file)."""
    if "\n" in note or "\r" in note:
        raise MigrationError("ledger note may not contain a line break")
    if not _valid_day(day):
        raise MigrationError("%r is not a date" % day)
    return list(entries) + [Entry(day, ident, rows, note)]


def idents_in(source):
    """Set of idents applied, from ledger text, a list of Entry, or a list of idents."""
    if isinstance(source, str):
        source = parse(source)
    out = set()
    for item in source:
        out.add(item.ident if isinstance(item, Entry) else str(item))
    return out


def has(source, ident):
    return ident in idents_in(source)


def last(entries, ident):
    """Most recent entry for an ident (by date, then by position), or None."""
    best = None
    for e in entries:
        if e.ident == ident and (best is None or e.day >= best.day):
            best = e
    return best


def missing(entries, wanted):
    """Idents from ``wanted`` that have not been applied, keeping their order."""
    done = idents_in(entries)
    return [w for w in wanted if w not in done]


def out_of_order(entries, order):
    """Pairs (earlier ident, later ident) that were applied against the order in ``order``.

    Not necessarily wrong -- 2018 and 2019 were done in the other order at one site and it was fine --
    but it is the first thing to look at when a store gives odd numbers.
    """
    position = {}
    for i, ident in enumerate(order):
        position[ident] = i
    bad = []
    seen = []
    for e in entries:
        for earlier in seen:
            if earlier.ident in position and e.ident in position:
                if position[e.ident] < position[earlier.ident]:
                    bad.append((earlier.ident, e.ident))
        seen.append(e)
    return bad


def summary_lines(entries):
    lines = []
    for e in entries:
        lines.append("%s  %-22s %6d rows  %s" % (e.day, e.ident, e.rows, e.note))
    return lines


def by_ident(entries):
    """{ident: [Entry]} in file order."""
    out = {}
    for e in entries:
        out.setdefault(e.ident, []).append(e)
    return out


def twice(entries):
    """Idents applied more than once. Most migrations refuse that anyway; a few quietly accept it."""
    return sorted(i for i, es in by_ident(entries).items() if len(es) > 1)


def total_rows(entries):
    return sum(e.rows for e in entries)


def between(entries, first_day, last_day):
    """Entries dated from first_day to last_day inclusive (ISO text compares correctly)."""
    return [e for e in entries if first_day <= e.day <= last_day]


def latest_day(entries):
    if not entries:
        return None
    return max(e.day for e in entries)
