"""Punch pairing: a small state machine per employee.

States are OFF (not at work), ON (clocked in) and BREAK. The transition table maps (state, kind) to a
handler; handlers return the new state. Anything the table cannot make sense of is kept as a problem on
the pair rather than dropped, so the missing-punch stage can see it.

Shifts that run past midnight need nothing special: the machine is per employee, not per day.
"""

from paysuite.core.dates import weekday
from paysuite.timeclock.base import format_stamp
from paysuite.timeclock.punch import BRK_E, BRK_S, F_DUPLICATE, IN, OUT, Punch


OFF = "OFF"
ON = "ON"
BREAK = "BREAK"

MAX_SHIFT = 20 * 60     # an open shift older than this is assumed to have lost its OUT

# problem codes
P_NO_OUT = "NO_OUT"
P_NO_IN = "NO_IN"
P_DOUBLE_IN = "DOUBLE_IN"
P_STRAY_BREAK = "STRAY_BREAK"
P_OPEN_BREAK = "OPEN_BREAK"
P_STALE = "STALE"
P_BREAK_AS_IN = "BREAK_AS_IN"


class Pair(object):
    """One shift as the terminals saw it. Either end may be missing."""

    def __init__(self, employee, site, terminal):
        self.employee = employee
        self.site = site
        self.terminal = terminal
        self.in_punch = None
        self.out_punch = None
        self.breaks = []            # list of [start, end]; end None while open
        self.problems = []          # list of (code, text)
        self.flags = set()
        self.in_stamp_override = None
        self.out_stamp_override = None
        self.break_override = None  # minutes, set by a supervisor

    @property
    def in_stamp(self):
        if self.in_stamp_override is not None:
            return self.in_stamp_override
        return None if self.in_punch is None else self.in_punch.stamp

    @property
    def out_stamp(self):
        if self.out_stamp_override is not None:
            return self.out_stamp_override
        return None if self.out_punch is None else self.out_punch.stamp

    @property
    def complete(self):
        return self.in_stamp is not None and self.out_stamp is not None

    def elapsed(self):
        if not self.complete:
            return None
        return self.out_stamp - self.in_stamp

    def break_minutes(self):
        if self.break_override is not None:
            return self.break_override
        return sum(b[1] - b[0] for b in self.breaks if b[1] is not None and b[1] >= b[0])

    def has_problem(self, code):
        return any(c == code for c, _t in self.problems)

    def problem(self, code, text):
        self.problems.append((code, text))

    def codes(self):
        return [c for c, _t in self.problems]

    def day(self):
        """Day ordinal the shift counts against (the day it started)."""
        stamp = self.in_stamp if self.in_stamp is not None else self.out_stamp
        return stamp // 1440

    def __repr__(self):
        a = "?" if self.in_stamp is None else format_stamp(self.in_stamp)
        b = "?" if self.out_stamp is None else format_stamp(self.out_stamp)
        return "Pair(%s %s -> %s)" % (self.employee, a, b)


class _Slot(object):
    """Per employee working state."""

    def __init__(self):
        self.state = OFF
        self.pair = None


class PairingMachine(object):
    def __init__(self, site_of=None, max_shift=MAX_SHIFT):
        self.site_of = site_of or (lambda terminal: None)
        self.max_shift = max_shift
        self.slots = {}
        self.done = []
        self.skipped = []   # duplicates we did not feed
        self.strays = []    # break punches with no shift to belong to
        self.table = {
            (OFF, IN): self._open,
            (OFF, OUT): self._orphan_out,
            (OFF, BRK_S): self._stray,
            (OFF, BRK_E): self._stray,
            (ON, IN): self._double_in,
            (ON, OUT): self._close,
            (ON, BRK_S): self._break_start,
            (ON, BRK_E): self._stray_in_shift,
            (BREAK, IN): self._back_from_break_with_in,
            (BREAK, OUT): self._close_in_break,
            (BREAK, BRK_S): self._ignore,
            (BREAK, BRK_E): self._break_end,
        }

    # -- feeding ----------------------------------------------------------------------------------
    def feed(self, punch):
        if punch.has(F_DUPLICATE):
            self.skipped.append(punch)
            return
        slot = self.slots.get(punch.employee)
        if slot is None:
            slot = self.slots[punch.employee] = _Slot()
        self._expire(slot, punch)
        handler = self.table[(slot.state, punch.kind)]
        slot.state = handler(slot, punch)

    def feed_all(self, punches):
        for p in sorted(punches, key=Punch.sort_key):
            self.feed(p)
        return self

    def finish(self):
        """Close everything still open. Returns the list of all pairs sorted by employee and time."""
        for emp in sorted(self.slots):
            slot = self.slots[emp]
            if slot.pair is not None:
                pair = slot.pair
                if slot.state == BREAK:
                    pair.problem(P_OPEN_BREAK, "break still open at end of data")
                pair.problem(P_NO_OUT, "no clock-out found")
                self.done.append(pair)
                slot.pair = None
                slot.state = OFF
        self.done.sort(key=lambda pr: (pr.employee, pr.day(), pr.in_stamp if pr.in_stamp else pr.out_stamp))
        return self.done

    # -- handlers ---------------------------------------------------------------------------------
    def _new_pair(self, punch):
        pair = Pair(punch.employee, self.site_of(punch.terminal), punch.terminal)
        pair.flags |= set(f for f in punch.flags if f != F_DUPLICATE)
        return pair

    def _expire(self, slot, punch):
        """Close an open shift that is too old to still be running."""
        if slot.pair is None or slot.pair.in_stamp is None:
            return
        if punch.stamp - slot.pair.in_stamp > self.max_shift:
            pair = slot.pair
            pair.problem(P_STALE, "open for more than %d h when %s arrived" % (
                self.max_shift // 60, format_stamp(punch.stamp)))
            pair.problem(P_NO_OUT, "no clock-out found")
            self.done.append(pair)
            slot.pair = None
            slot.state = OFF

    def _open(self, slot, p):
        slot.pair = self._new_pair(p)
        slot.pair.in_punch = p
        return ON

    def _orphan_out(self, slot, p):
        pair = self._new_pair(p)
        pair.out_punch = p
        pair.problem(P_NO_IN, "clock-out with no clock-in before it")
        self.done.append(pair)
        return OFF

    def _stray(self, slot, p):
        # a break key with nobody clocked in. There is no shift to hang it on, so it goes on a side list
        # that the exception report reads.
        self.strays.append((p, "%s while not clocked in at %s" % (p.kind, format_stamp(p.stamp))))
        return OFF

    def _stray_in_shift(self, slot, p):
        slot.pair.problem(P_STRAY_BREAK, "break end without a start at %s" % format_stamp(p.stamp))
        return ON

    def _double_in(self, slot, p):
        old = slot.pair
        old.problem(P_DOUBLE_IN, "second clock-in at %s before any clock-out" % format_stamp(p.stamp))
        old.problem(P_NO_OUT, "no clock-out found")
        self.done.append(old)
        slot.pair = self._new_pair(p)
        slot.pair.in_punch = p
        return ON

    def _close(self, slot, p):
        slot.pair.out_punch = p
        if slot.pair.site is None:
            slot.pair.site = self.site_of(p.terminal)
        slot.pair.flags |= set(f for f in p.flags if f != F_DUPLICATE)
        self.done.append(slot.pair)
        slot.pair = None
        return OFF

    def _break_start(self, slot, p):
        slot.pair.breaks.append([p.stamp, None])
        return BREAK

    def _break_end(self, slot, p):
        slot.pair.breaks[-1][1] = p.stamp
        return ON

    def _ignore(self, slot, p):
        return BREAK

    def _back_from_break_with_in(self, slot, p):
        # somebody swiped in instead of pressing break end; take it as the end of the break
        slot.pair.breaks[-1][1] = p.stamp
        slot.pair.problem(P_BREAK_AS_IN, "clock-in used to end a break at %s" % format_stamp(p.stamp))
        return ON

    def _close_in_break(self, slot, p):
        pair = slot.pair
        pair.problem(P_OPEN_BREAK, "clocked out during a break started at %s" % format_stamp(pair.breaks[-1][0]))
        pair.breaks.pop()
        return self._close(slot, p)


def pair_punches(punches, site_of=None):
    """All pairs for a list of punches (any order)."""
    return PairingMachine(site_of).feed_all(punches).finish()


def split_by_completeness(pairs):
    good = [p for p in pairs if p.complete and not p.problems]
    rest = [p for p in pairs if not (p.complete and not p.problems)]
    return good, rest


def pairs_overlapping(pairs):
    """(a, b) pairs of the same employee whose times overlap. Should be empty after a clean run."""
    out = []
    by_emp = {}
    for pr in pairs:
        if pr.complete:
            by_emp.setdefault(pr.employee, []).append(pr)
    for lst in by_emp.values():
        lst.sort(key=lambda pr: pr.in_stamp)
        for a, b in zip(lst, lst[1:]):
            if b.in_stamp < a.out_stamp:
                out.append((a, b))
    return out


def problem_counts(pairs):
    """{code: number of pairs carrying it}"""
    out = {}
    for pr in pairs:
        for code in set(pr.codes()):
            out[code] = out.get(code, 0) + 1
    return out


def worst_employees(pairs, top=10):
    """Employees with the most problem pairs: [(employee, count)], worst first."""
    per = {}
    for pr in pairs:
        if pr.problems:
            per[pr.employee] = per.get(pr.employee, 0) + 1
    return sorted(per.items(), key=lambda kv: (-kv[1], kv[0]))[:top]


def shifts_per_day(pairs):
    """{(employee, day): count}; more than 2 in a day is usually a terminal fault, not a person."""
    out = {}
    for pr in pairs:
        key = (pr.employee, pr.day())
        out[key] = out.get(key, 0) + 1
    return out


# Missing punches.
# Missing punches.
# 
# A pair with only one end is a problem somebody has to deal with. The order we try is:
# 
# 1. the employee's rota (``Schedule``): clock-out at the scheduled end, or clock-in at the scheduled start;
# 2. their typical shift length from the last few complete shifts (``TypicalLengths``);
# 3. give up and put the pair on the exceptions list for a supervisor.
# 
# Anything estimated is marked, never presented as a real punch. We do not estimate across more than
# ``MAX_ESTIMATE`` minutes: a 14 hour guess is a mistake in waiting.


MAX_ESTIMATE = 12 * 60
MIN_SHIFT = 10              # complete pairs shorter than this are treated as a bounce, not a shift
HISTORY_DEPTH = 5

DAY_NAMES = ["MON", "TUE", "WED", "THU", "FRI", "SAT", "SUN"]

# resolution codes
R_COMPLETE = "COMPLETE"
R_SCHEDULE = "SCHEDULE"
R_HISTORY = "HISTORY"
R_UNRESOLVED = "UNRESOLVED"
R_BOUNCE = "BOUNCE"


def parse_hhmm(text):
    """Minutes since midnight for '06:00' / '0600', or None."""
    t = text.strip().replace(":", "")
    if len(t) != 4 or not t.isdigit():
        return None
    h, m = int(t[:2]), int(t[2:])
    if h > 24 or m > 59 or (h == 24 and m):
        return None
    return h * 60 + m


def parse_days(text):
    """Weekday numbers for 'MON-FRI', 'SAT', 'MON,WED,FRI'. Wraps (FRI-MON is FRI SAT SUN MON)."""
    out = []
    for part in text.upper().split(","):
        part = part.strip()
        if "-" in part:
            a, b = part.split("-", 1)
            if a not in DAY_NAMES or b not in DAY_NAMES:
                return None
            i = DAY_NAMES.index(a)
            j = DAY_NAMES.index(b)
            while True:
                out.append(i)
                if i == j:
                    break
                i = (i + 1) % 7
        elif part in DAY_NAMES:
            out.append(DAY_NAMES.index(part))
        else:
            return None
    return out


class Schedule(object):
    """Rota as the timeclock sees it: employee -> weekday -> (start minute, end minute)."""

    def __init__(self):
        self.table = {}

    def set(self, employee, days, start, end):
        row = self.table.setdefault(employee, {})
        for d in days:
            row[d] = (start, end)

    def lookup(self, employee, day):
        row = self.table.get(employee)
        if row is None:
            return None
        return row.get(weekday(day))

    @classmethod
    def from_text(cls, text):
        """Lines of 'E10442 MON-FRI 06:00-14:00'. Returns (schedule, list of bad line numbers)."""
        sched = cls()
        bad = []
        for n, line in enumerate(text.splitlines(), 1):
            line = line.split("#", 1)[0].strip()
            if not line:
                continue
            bits = line.split()
            if len(bits) != 3 or "-" not in bits[2]:
                bad.append(n)
                continue
            days = parse_days(bits[1])
            s, e = bits[2].split("-", 1)
            start, end = parse_hhmm(s), parse_hhmm(e)
            if days is None or start is None or end is None:
                bad.append(n)
                continue
            sched.set(bits[0], days, start, end)
        return sched, bad


class TypicalLengths(object):
    """Rolling record of recent shift lengths per employee."""

    def __init__(self, depth=HISTORY_DEPTH):
        self.depth = depth
        self.lengths = {}

    def learn(self, pairs):
        for pr in sorted((p for p in pairs if p.complete and not p.problems), key=lambda p: p.in_stamp):
            lst = self.lengths.setdefault(pr.employee, [])
            lst.append(pr.elapsed())
            del lst[:-self.depth]

    def typical(self, employee):
        lst = self.lengths.get(employee)
        if not lst or len(lst) < 3:
            return None
        mid = sorted(lst)[len(lst) // 2]
        # to the nearest quarter hour, halves up
        return ((mid + 7) // 15) * 15


class Resolution(object):
    __slots__ = ("pair", "code", "detail")

    def __init__(self, pair, code, detail=""):
        self.pair = pair
        self.code = code
        self.detail = detail

    def __repr__(self):
        return "Resolution(%s %s)" % (self.pair.employee, self.code)


def _scheduled_out(pair, schedule):
    """Scheduled end for the shift that started at the pair's in stamp, as a stamp. None if no rota entry."""
    day = pair.in_stamp // 1440
    entry = schedule.lookup(pair.employee, day)
    if entry is None:
        return None
    start, end = entry
    out = day * 1440 + end
    if end <= start:
        out += 1440
    return out


def _scheduled_in(pair, schedule):
    """Scheduled start for the shift this clock-out ends. Tries the out day, then the day before (nights)."""
    day = pair.out_stamp // 1440
    for back in (0, 1):
        entry = schedule.lookup(pair.employee, day - back)
        if entry is None:
            continue
        start, end = entry
        cand = (day - back) * 1440 + start
        if cand < pair.out_stamp and pair.out_stamp - cand <= MAX_ESTIMATE:
            return cand
    return None


def resolve(pair, schedule=None, typical=None):
    """Try to fill the missing end of one pair. Returns a Resolution; the pair is changed in place."""
    if pair.complete:
        if pair.elapsed() < MIN_SHIFT and not pair.problems:
            return Resolution(pair, R_BOUNCE, "only %d min between in and out" % pair.elapsed())
        return Resolution(pair, R_COMPLETE)
    if pair.in_stamp is not None:
        want_out = None
        why = R_SCHEDULE
        if schedule is not None:
            want_out = _scheduled_out(pair, schedule)
            if want_out is not None and want_out <= pair.in_stamp:
                want_out = None
        if want_out is None and typical is not None:
            length = typical.typical(pair.employee)
            if length:
                want_out = pair.in_stamp + length
                why = R_HISTORY
        if want_out is None or want_out - pair.in_stamp > MAX_ESTIMATE:
            return Resolution(pair, R_UNRESOLVED, "no clock-out and nothing to estimate it from")
        pair.out_stamp_override = want_out
        pair.flags.add("EST_OUT")
        return Resolution(pair, why, "clock-out estimated as %s" % format_stamp(want_out))
    if pair.out_stamp is not None:
        want_in = None
        if schedule is not None:
            want_in = _scheduled_in(pair, schedule)
        if want_in is None:
            return Resolution(pair, R_UNRESOLVED, "no clock-in and no rota entry")
        pair.in_stamp_override = want_in
        pair.flags.add("EST_IN")
        return Resolution(pair, R_SCHEDULE, "clock-in estimated as %s" % format_stamp(want_in))
    return Resolution(pair, R_UNRESOLVED, "pair has no punches at all")


def resolve_all(pairs, schedule=None, typical=None):
    """Resolve every pair. Returns (usable pairs, exceptions as Resolution list, bounces)."""
    if typical is not None:
        typical.learn(pairs)
    usable, exceptions, bounces = [], [], []
    for pr in pairs:
        res = resolve(pr, schedule, typical)
        if res.code == R_BOUNCE:
            bounces.append(res)
        elif res.code == R_UNRESOLVED:
            exceptions.append(res)
        else:
            if pr.has_problem(P_NO_OUT) or pr.has_problem(P_NO_IN):
                # estimated: keep the problem text so the report can say so
                pass
            usable.append(pr)
    return usable, exceptions, bounces


def unresolved_report(exceptions):
    """Lines of text for the supervisor: one per pair that could not be resolved."""
    lines = []
    for res in sorted(exceptions, key=lambda r: (r.pair.employee, r.pair.day())):
        pr = res.pair
        lines.append("%s  %s  %s  (%s)" % (pr.employee, format_stamp(pr.in_stamp or pr.out_stamp),
                                           res.detail, ",".join(pr.codes()) or "-"))
    return lines
