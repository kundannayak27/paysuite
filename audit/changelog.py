"""Change log for rates and tables.

Every edit to a grade rate, an allowance or a cost centre goes in as a ``Change``. The log is a plain
list; it can be turned into trail records (``to_trail``) so that the hash chain covers it, and
compared with the live tables (``drift``) to catch edits that bypassed the log.

Rates are pence per hour, as everywhere else.
"""

import os
from collections import namedtuple

from paysuite.audit.constants import EV_RATE_CHANGE, EV_TABLE_CHANGE, clip
from paysuite.audit.hashing import sha256_text
from paysuite.audit.trail import append
from paysuite.core.dates import parse_stamp
from paysuite.tables import cost_centres, grades, sites

Change = namedtuple("Change", "stamp actor table key old new reason ticket")

TABLE_GRADES = "grades"
TABLE_SITES = "sites"
TABLE_CC = "cost_centres"
TABLE_OTHER = "other"

KNOWN_TABLES = (TABLE_GRADES, TABLE_SITES, TABLE_CC, TABLE_OTHER)

ABSENT = "-"      # written where there was no old or no new value (an insert or a delete)


class ChangeError(Exception):
    pass


def make_change(stamp, actor, table, key, old, new, reason="", ticket=""):
    if parse_stamp(stamp) is None:
        raise ChangeError("bad stamp %r" % stamp)
    if table not in KNOWN_TABLES:
        raise ChangeError("unknown table %r" % table)
    old_text = ABSENT if old is None else str(old)
    new_text = ABSENT if new is None else str(new)
    if old_text == new_text:
        raise ChangeError("%s %s: old and new are the same" % (table, key))
    return Change(stamp, actor, table, str(key), old_text, new_text, clip(reason, 100), ticket)


def is_insert(change):
    return change.old == ABSENT


def is_delete(change):
    return change.new == ABSENT


def pence_delta(change):
    """New minus old, for numeric changes; None when either side is not a whole number."""
    try:
        return int(change.new) - int(change.old)
    except ValueError:
        return None


def percent_delta(change):
    """Percentage movement to one decimal place (half up), or None."""
    try:
        old = int(change.old)
        new = int(change.new)
    except ValueError:
        return None
    if old == 0:
        return None
    tenths = ((new - old) * 1000 * 2 + old) // (2 * old)
    return tenths / 10.0


# ---- log operations ----------------------------------------------------------------------------------

def add(log, change):
    """New log list with the change added. Changes must arrive in stamp order."""
    if log and parse_stamp(change.stamp) < parse_stamp(log[-1].stamp):
        raise ChangeError("change is dated before the last one in the log")
    return list(log) + [change]


def for_key(log, table, key):
    return [c for c in log if c.table == table and c.key == str(key)]


def value_at(log, table, key, stamp, default=None):
    """The value a key had at ``stamp`` according to the log, or ``default`` if never recorded."""
    when = parse_stamp(stamp)
    value = default
    for c in for_key(log, table, key):
        if parse_stamp(c.stamp) > when:
            break
        value = None if c.new == ABSENT else c.new
    return value


def between(log, since, until):
    lo = parse_stamp(since)
    hi = parse_stamp(until)
    return [c for c in log if lo <= parse_stamp(c.stamp) <= hi]


def by_actor(log):
    out = {}
    for c in log:
        out.setdefault(c.actor, []).append(c)
    return out


def missing_reason(log):
    """Changes with no reason text or no ticket. Auditors ask for this one every year."""
    return [c for c in log if not c.reason.strip() or not c.ticket.strip()]


def to_trail(trail, log):
    """Append each change to a trail as a record. Returns the new trail."""
    for c in log:
        kind = EV_RATE_CHANGE if c.table == TABLE_GRADES else EV_TABLE_CHANGE
        detail = "%s -> %s | %s | %s" % (c.old, c.new, c.reason, c.ticket)
        # '|' is escaped by the trail writer, so reasons with bars survive the round trip
        trail = append(trail, c.stamp, c.actor, kind, "%s:%s" % (c.table, c.key), detail)
    return trail


def from_trail(trail):
    """Rebuild Change tuples from trail records written by ``to_trail``."""
    out = []
    for rec in trail.records:
        if rec.kind not in (EV_RATE_CHANGE, EV_TABLE_CHANGE):
            continue
        table, _, key = rec.subject.partition(":")
        parts = [p.strip() for p in rec.detail.split("|")]
        while len(parts) < 3:
            parts.append("")
        values = parts[0].split(" -> ")
        old = values[0] if values else ABSENT
        new = values[1] if len(values) > 1 else ABSENT
        out.append(Change(rec.stamp, rec.actor, table, key, old, new, parts[1], parts[2]))
    return out


# ---- comparing the log with the live tables ----------------------------------------------------------

def live_values(table):
    """Current table contents as {key: text}."""
    if table == TABLE_GRADES:
        return dict((k, str(v)) for k, v in grades.GRADE_RATES.items())
    if table == TABLE_SITES:
        return dict((k, str(v)) for k, v in sites.LOCATION_ALLOWANCE.items())
    if table == TABLE_CC:
        return dict(cost_centres.COST_CENTRES)
    raise ChangeError("no live values for %r" % table)


def replay(log, table, base):
    """Apply the log's changes for one table to a starting dict; returns the result."""
    state = dict(base)
    for c in log:
        if c.table != table:
            continue
        if c.new == ABSENT:
            state.pop(c.key, None)
        else:
            state[c.key] = c.new
    return state


Drift = namedtuple("Drift", "table key logged live")


def drift(log, table, base, live=None):
    """Keys where base-plus-log disagrees with the live table.

    ``base`` is the table as it stood when the log began. A drift means somebody edited the table
    without writing a change, or the log is missing entries.
    """
    expect = replay(log, table, base)
    actual = live if live is not None else live_values(table)
    found = []
    for key in sorted(set(expect) | set(actual)):
        a = expect.get(key)
        b = actual.get(key)
        if a != b:
            found.append(Drift(table, key, a, b))
    return found


def rate_history(log, grade):
    """[(stamp, pence)] for one grade, from the log."""
    out = []
    for c in for_key(log, TABLE_GRADES, grade):
        if c.new != ABSENT:
            out.append((c.stamp, int(c.new)))
    return out


def rate_on(log, grade, stamp, fallback):
    """Hourly rate on a date; ``fallback`` when the log has nothing earlier."""
    value = value_at(log, TABLE_GRADES, grade, stamp)
    return int(value) if value is not None else fallback


def largest_moves(log, count=5):
    """The biggest percentage rises and falls among rate changes."""
    moves = []
    for c in log:
        if c.table == TABLE_GRADES:
            pct = percent_delta(c)
            if pct is not None:
                moves.append((abs(pct), pct, c))
    moves.sort(key=lambda m: m[0], reverse=True)
    return [(pct, c) for _a, pct, c in moves[:count]]


def render(log):
    lines = []
    for c in log:
        lines.append("%s %-8s %-12s %-8s %6s -> %-6s %s %s" % (
            c.stamp, c.actor, c.table, c.key, c.old, c.new, c.ticket, c.reason))
    return lines


def summarise(log):
    counts = {}
    for c in log:
        counts[c.table] = counts.get(c.table, 0) + 1
    parts = ["%s %d" % (t, n) for t, n in sorted(counts.items())]
    return "%d changes (%s)" % (len(log), ", ".join(parts) if parts else "none")


def seed_log_from_history(stamp, actor="import"):
    """Turn the old rate history table into changes, one per grade per issue step.

    Issue numbers are not dates, so every change gets the same ``stamp`` and a reason naming the
    issue. Only used once, when the log was started in 2019.
    """
    out = []
    issues = sorted(grades.RATE_HISTORY)
    for before, after in zip(issues, issues[1:]):
        old_rates = grades.RATE_HISTORY[before]
        new_rates = grades.RATE_HISTORY[after]
        for grade in sorted(new_rates):
            if old_rates.get(grade) != new_rates[grade]:
                out.append(Change(stamp, actor, TABLE_GRADES, grade, str(old_rates.get(grade, ABSENT)),
                                  str(new_rates[grade]), "issue %d to %d" % (before, after), "import"))
    return out


# ---- table snapshots -------------------------------------------------------------------------

Snap = namedtuple("Snap", "stamp name digest rows")

SNAP_NAMES = ("grades", "sites", "cost_centres", "night")


def _snap_table(name):
    if name == "grades":
        return sorted((k, str(v)) for k, v in grades.GRADE_RATES.items())
    if name == "sites":
        return sorted((k, str(v)) for k, v in sites.LOCATION_ALLOWANCE.items())
    if name == "cost_centres":
        return sorted(cost_centres.COST_CENTRES.items())
    if name == "night":
        return sorted((k, str(v)) for k, v in grades.NIGHT_GRADE_PERCENT.items())
    raise KeyError(name)


def digest_rows(rows):
    return sha256_text("\n".join("%s=%s" % (k, v) for k, v in rows))


def take_snap(stamp, name):
    rows = _snap_table(name)
    return Snap(stamp, name, digest_rows(rows), tuple(rows))


def take_all_snaps(stamp):
    return [take_snap(stamp, n) for n in SNAP_NAMES]


def snap_differences(old, new):
    """[(key, old value, new value)] between two snapshots of one table; None marks absence."""
    a = dict(old.rows)
    b = dict(new.rows)
    out = []
    for key in sorted(set(a) | set(b)):
        if a.get(key) != b.get(key):
            out.append((key, a.get(key), b.get(key)))
    return out


def snap_changed(old, new):
    return old.digest != new.digest


def snaps_to_text(snaps):
    lines = []
    for s in snaps:
        lines.append("@ %s %s %s" % (s.stamp, s.name, s.digest))
        for k, v in s.rows:
            lines.append("%s\t%s" % (k, v))
    return "\n".join(lines) + "\n"


def snaps_from_text(text):
    snaps = []
    cur = None
    for raw in text.splitlines():
        if raw.startswith("@ "):
            if cur is not None:
                snaps.append(cur)
            _at, stamp_d, stamp_t, name, digest = raw.split(" ")
            cur = [stamp_d + " " + stamp_t, name, digest, []]
        elif raw.strip() and cur is not None:
            key, _, value = raw.partition("\t")
            cur[3].append((key, value))
    if cur is not None:
        snaps.append(cur)
    return [Snap(s[0], s[1], s[2], tuple(s[3])) for s in snaps]


def save_snaps(folder, snaps, filename="tables.snap"):
    path = os.path.join(folder, filename)
    with open(path, "w", encoding="utf-8") as handle:
        handle.write(snaps_to_text(snaps))
    return path


def verify_snap(snap):
    """Does the stored digest still match the stored rows?"""
    return digest_rows(snap.rows) == snap.digest


def snap_compare_with_live(snap):
    """Differences between a stored snapshot and the live table now."""
    return snap_differences(snap, take_snap(snap.stamp, snap.name))
