"""Buffered punch replay.

A terminal that loses its link keeps punches in memory and sends them when the link comes back, often
in overlapping batches (the collector asks for "everything since sequence N" and the terminal is generous
about N). So the same punch can arrive two or three times, late, and out of order. This module takes any
number of batches and gives back one clean stream.

Duplicates come in two sorts:

* same terminal, same sequence number, same content: a retransmission, silently dropped;
* same employee, same kind, within ``DOUBLE_TAP`` minutes, on any terminal: somebody swiping twice.
  The first is kept, the second is kept too but marked ``F_DUPLICATE`` so that pairing skips it.

A repeated sequence number with *different* content is not a duplicate: the counter wrapped, or the
terminal was reset and started again from 1. Those are kept and counted in ``resets``.
"""

from paysuite.core.dates import MINUTES_PER_DAY
from paysuite.timeclock import registry
from paysuite.timeclock.base import half_up_div
from paysuite.timeclock.punch import F_DRIFT, F_DUPLICATE, F_LATE, F_REPLAYED, Punch


DOUBLE_TAP = 2          # minutes
LATE_AFTER = 3 * 1440   # minutes between the punch and the batch that carried it

DEFAULT_MODULUS = 65536


class GapRange(object):
    __slots__ = ("terminal", "first", "last")

    def __init__(self, terminal, first, last):
        self.terminal = terminal
        self.first = first
        self.last = last

    def size(self):
        return self.last - self.first + 1

    def __repr__(self):
        return "GapRange(%s %d-%d)" % (self.terminal, self.first, self.last)


class ReplayStats(object):
    def __init__(self):
        self.received = 0
        self.retransmits = 0
        self.double_taps = 0
        self.resets = 0
        self.late = 0
        self.batches = 0

    def as_dict(self):
        return dict(self.__dict__)


class ReplayBuffer(object):
    def __init__(self, quirks_lookup=None, double_tap=DOUBLE_TAP, late_after=LATE_AFTER):
        self.quirks_lookup = quirks_lookup or (lambda ident: registry.NO_QUIRKS)
        self.double_tap = double_tap
        self.late_after = late_after
        self.stats = ReplayStats()
        self._seen = {}        # (terminal, seq) -> list of content keys
        self._punches = []
        self._seqs = {}        # terminal -> list of sequence numbers in arrival order
        self._batch_ids = []

    def _modulus(self, terminal, default):
        return registry.seq_modulus(self.quirks_lookup(terminal), default)

    def add_batch(self, punches, batch_id=None, received=None):
        """Feed one batch. ``received`` is the stamp of when the collector got it (enables lateness)."""
        self.stats.batches += 1
        self._batch_ids.append(batch_id)
        for p in punches:
            self.stats.received += 1
            content = (p.employee, p.stamp, p.kind)
            if p.seq is not None:
                key = (p.terminal, p.seq)
                prior = self._seen.get(key)
                if prior is not None:
                    if content in prior:
                        self.stats.retransmits += 1
                        continue
                    self.stats.resets += 1
                    prior.append(content)
                else:
                    self._seen[key] = [content]
                self._seqs.setdefault(p.terminal, []).append(p.seq)
            if received is not None and received - p.stamp > self.late_after:
                p.tag(F_LATE)
                self.stats.late += 1
            if batch_id is not None and p.batch is None:
                p.batch = batch_id
            self._punches.append(p)

    def _mark_double_taps(self, ordered):
        last = {}
        for p in ordered:
            key = (p.employee, p.kind)
            before = last.get(key)
            if before is not None and 0 <= p.stamp - before.stamp <= self.double_tap:
                p.tag(F_DUPLICATE)
                self.stats.double_taps += 1
                continue
            last[key] = p

    def drain(self):
        """All punches in time order (stable by terminal and sequence), double taps marked."""
        ordered = sorted(self._punches, key=Punch.sort_key)
        self._mark_double_taps(ordered)
        return ordered

    def usable(self):
        return [p for p in self.drain() if not p.has(F_DUPLICATE)]

    def gaps(self, default_modulus=DEFAULT_MODULUS):
        """Missing sequence ranges per terminal. Wrapped counters are followed round."""
        found = []
        for term, seqs in sorted(self._seqs.items()):
            mod = self._modulus(term, default_modulus)
            have = sorted(set(seqs))
            if len(have) < 2:
                continue
            # if both ends of the range are populated the counter probably wrapped, rotate to the biggest hole
            have = _rotate_for_wrap(have, mod)
            for a, b in zip(have, have[1:]):
                step = (b - a) % mod
                if step > 1:
                    found.append(GapRange(term, (a + 1) % mod, (b - 1) % mod))
        return found

    def missing_count(self, default_modulus=DEFAULT_MODULUS):
        return sum(g.size() for g in self.gaps(default_modulus))


def _rotate_for_wrap(have, mod):
    """If the sequence list straddles the wrap point, start the list after the biggest gap."""
    if have[0] > 16 or have[-1] < mod - 16:
        return have
    biggest = 0
    at = 0
    for idx in range(len(have)):
        nxt = have[(idx + 1) % len(have)]
        step = (nxt - have[idx]) % mod
        if step > biggest:
            biggest = step
            at = idx
    return have[at + 1:] + have[:at + 1]


def replay_in_order(punches):
    """Generator over punches in time order without any duplicate handling."""
    for p in sorted(punches, key=Punch.sort_key):
        yield p


def merge_batches_v1(batches):
    # the 2016 merge: concatenate and sort. No de-duplication, the terminals did not repeat then.
    merged = []
    for b in batches:
        merged.extend(b)
    merged.sort(key=Punch.sort_key)
    return merged


def mark_replayed(punches):
    for p in punches:
        p.tag(F_REPLAYED)
    return punches


def window(punches, first_stamp, last_stamp):
    """(inside, before, after) split of punches by a stamp range, last_stamp exclusive."""
    inside, before, after = [], [], []
    for p in punches:
        if p.stamp < first_stamp:
            before.append(p)
        elif p.stamp >= last_stamp:
            after.append(p)
        else:
            inside.append(p)
    return inside, before, after


# Clock drift correction.
# Clock drift correction.
# Terminal clocks wander (the cheap crystals in the Tallyclock units gain a few minutes a month). Whenever a
# terminal is synchronised it logs a pair: what it thought the time was and what the reference said. Between
# two such pairs we assume the error grew steadily; before the first or after the last we hold the nearest
# offset, but never for more than ``HOLD_DAYS`` and never more than ``MAX_FIX`` minutes either way, because a
# bigger gap is a dead battery or somebody changing the date by hand and not drift at all.


MAX_FIX = 20        # minutes
HOLD_DAYS = 14
IGNORE_UNDER = 1    # offsets of this many minutes or less are left alone


class SyncPoint(object):
    __slots__ = ("terminal", "term_stamp", "ref_stamp")

    def __init__(self, terminal, term_stamp, ref_stamp):
        self.terminal = terminal
        self.term_stamp = term_stamp
        self.ref_stamp = ref_stamp

    @property
    def offset(self):
        """Minutes to ADD to the terminal's time to get the true time."""
        return self.ref_stamp - self.term_stamp

    def __repr__(self):
        return "SyncPoint(%s %+d)" % (self.terminal, self.offset)


class DriftModel(object):
    """Offset as a function of terminal time, for one terminal."""

    def __init__(self, terminal, points):
        self.terminal = terminal
        self.points = sorted(points, key=lambda sp: sp.term_stamp)
        self.refused = 0

    def _neighbours(self, stamp):
        before = None
        after = None
        for sp in self.points:
            if sp.term_stamp <= stamp:
                before = sp
            else:
                after = sp
                break
        return before, after

    def offset_at(self, stamp):
        """Offset in whole minutes (half up) or None when there is nothing usable to go on."""
        if not self.points:
            return None
        before, after = self._neighbours(stamp)
        if before is not None and after is not None:
            span = after.term_stamp - before.term_stamp
            num = before.offset * span + (after.offset - before.offset) * (stamp - before.term_stamp)
            off = half_up_div(num, span)
        elif before is not None:
            if stamp - before.term_stamp > HOLD_DAYS * MINUTES_PER_DAY:
                return None
            off = before.offset
        else:
            if after.term_stamp - stamp > HOLD_DAYS * MINUTES_PER_DAY:
                return None
            off = after.offset
        if abs(off) > MAX_FIX:
            self.refused += 1
            return None
        return off

    def worst(self):
        if not self.points:
            return 0
        return max(abs(sp.offset) for sp in self.points)


class DriftBook(object):
    def __init__(self):
        self.models = {}
        self.points = []

    def add_points(self, points):
        for sp in points:
            self.points.append(sp)
        self.models = {}   # force a rebuild

    def _model(self, terminal):
        model = self.models.get(terminal)
        if model is None:
            model = DriftModel(terminal, [sp for sp in self.points if sp.terminal == terminal])
            self.models[terminal] = model
        return model

    def correct(self, punch):
        """Move one punch by its terminal's offset. Returns the minutes applied (0 when untouched)."""
        off = self._model(punch.terminal).offset_at(punch.stamp)
        if off is None or abs(off) <= IGNORE_UNDER:
            return 0
        punch.stamp += off
        punch.tag(F_DRIFT)
        return off

    def correct_all(self, punches):
        moved = 0
        for p in punches:
            if self.correct(p):
                moved += 1
        return moved

    def worst_by_terminal(self):
        ids = sorted(set(sp.terminal for sp in self.points))
        return dict((t, self._model(t).worst()) for t in ids)

    def refused_by_terminal(self):
        return dict((t, m.refused) for t, m in self.models.items() if m.refused)


def estimate_rate(points):
    """Drift in minutes per day from the first to the last point of one terminal, or None."""
    pts = sorted(points, key=lambda sp: sp.term_stamp)
    if len(pts) < 2:
        return None
    days = (pts[-1].term_stamp - pts[0].term_stamp) / float(MINUTES_PER_DAY)
    if days < 1:
        return None
    return (pts[-1].offset - pts[0].offset) / days


def correct_stamp(stamp, offset):
    # kept for the 2019 reconciliation script, which passes a fixed offset
    return stamp + offset


def sync_report(book):
    """Lines of text: one per terminal with its sync count, worst offset and drift rate."""
    out = []
    by_term = {}
    for sp in book.points:
        by_term.setdefault(sp.terminal, []).append(sp)
    for term in sorted(by_term):
        pts = by_term[term]
        rate = estimate_rate(pts)
        rate_text = "n/a" if rate is None else "%+.2f min/day" % rate
        refused = book.refused_by_terminal().get(term, 0)
        out.append("%-10s %2d syncs  worst %3d min  %s%s" % (
            term, len(pts), book.worst_by_terminal()[term], rate_text,
            "  (%d punches left uncorrected)" % refused if refused else ""))
    return out


def stale_terminals(book, now, older_than_days=30):
    """Terminals whose latest sync is older than the limit. A clock nobody has synchronised is drifting."""
    out = []
    latest = {}
    for sp in book.points:
        if sp.terminal not in latest or sp.term_stamp > latest[sp.terminal]:
            latest[sp.terminal] = sp.term_stamp
    for term in sorted(latest):
        if now - latest[term] > older_than_days * MINUTES_PER_DAY:
            out.append(term)
    return out
