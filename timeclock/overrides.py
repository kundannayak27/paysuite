"""Supervisor overrides.

Supervisors correct the terminals' data on a paper form; payroll keys the forms into a file, one line
each::

    OVR|E10442|ADD OUT|2024-11-04 14:00|-|E2001|forgot to clock out
    OVR|E10442|MOVE|2024-11-04 06:12|2024-11-04 06:00|E2001|early start, terminal was down
    OVR|E10442|VOID|2024-11-04 06:12|-|E2001|swiped for someone else
    OVR|E10442|BREAK|2024-11-04 12:00|45|E2001|long lunch

(``ADD`` is followed by the kind: IN, OUT, BS or BE. ``BREAK`` sets the break minutes of the shift
covering the time.) Rules: the supervisor must be on the supervisors list, cannot approve their own
time, must give a reason, and a punch cannot be moved more than 4 hours without the line saying
``*2`` in the reason (second signature). Refused lines are reported, never applied.
"""

from paysuite.core.dates import parse_stamp
from paysuite.timeclock.base import OverrideRefused
from paysuite.timeclock.punch import BRK_E, BRK_S, IN, OUT, F_OVERRIDE, Punch, normalise_staff_number

MAX_MOVE = 4 * 60
MAX_BREAK = 120

ACTION_ADD = "ADD"
ACTION_MOVE = "MOVE"
ACTION_VOID = "VOID"
ACTION_BREAK = "BREAK"

KIND_WORDS = {"IN": IN, "OUT": OUT, "BS": BRK_S, "BE": BRK_E}

# staff numbers allowed to sign overrides when no list is supplied (S1 grade at the time of writing)
DEFAULT_SUPERVISORS = frozenset(["E2001", "E2002", "E2010", "E30114", "E30115"])


class Override(object):
    __slots__ = ("employee", "action", "kind", "target", "new", "minutes", "supervisor", "reason", "line")

    def __init__(self, employee, action, target, supervisor, reason, kind=None, new=None, minutes=None,
                 line=0):
        self.employee = employee
        self.action = action
        self.kind = kind
        self.target = target
        self.new = new
        self.minutes = minutes
        self.supervisor = supervisor
        self.reason = reason
        self.line = line

    @property
    def second_signature(self):
        return "*2" in self.reason

    def __repr__(self):
        return "Override(%s %s %s)" % (self.employee, self.action, self.target)


class Outcome(object):
    """What happened to one override. ``applied`` False means ``why`` says what stopped it."""

    def __init__(self, override, applied, why=""):
        self.override = override
        self.applied = applied
        self.why = why

    def __repr__(self):
        return "Outcome(%s, %s %s)" % (self.override, self.applied, self.why)


def parse_line(line, number=0):
    """Override from one text line. Raises OverrideRefused (code 'FORMAT') when it cannot be read."""
    parts = [p.strip() for p in line.split("|")]
    if len(parts) != 7 or parts[0] != "OVR":
        raise OverrideRefused("line %d: expected 7 fields starting OVR" % number, "FORMAT")
    _tag, emp, action, target, extra, sup, reason = parts
    employee = normalise_staff_number(emp)
    supervisor = normalise_staff_number(sup)
    if employee is None or supervisor is None:
        raise OverrideRefused("line %d: bad staff number" % number, "FORMAT")
    words = action.upper().split()
    stamp = parse_stamp(target)
    if stamp is None:
        raise OverrideRefused("line %d: bad time %r" % (number, target), "FORMAT")
    if words[0] == ACTION_ADD and len(words) == 2 and words[1] in KIND_WORDS:
        return Override(employee, ACTION_ADD, stamp, supervisor, reason, kind=KIND_WORDS[words[1]],
                        line=number)
    if action.upper() == ACTION_MOVE:
        new = parse_stamp(extra)
        if new is None:
            raise OverrideRefused("line %d: bad new time %r" % (number, extra), "FORMAT")
        return Override(employee, ACTION_MOVE, stamp, supervisor, reason, new=new, line=number)
    if action.upper() == ACTION_VOID:
        return Override(employee, ACTION_VOID, stamp, supervisor, reason, line=number)
    if action.upper() == ACTION_BREAK:
        if not extra.isdigit():
            raise OverrideRefused("line %d: break minutes %r" % (number, extra), "FORMAT")
        return Override(employee, ACTION_BREAK, stamp, supervisor, reason, minutes=int(extra), line=number)
    raise OverrideRefused("line %d: unknown action %r" % (number, action), "FORMAT")


def parse_text(text):
    """(overrides, outcomes for the lines that could not be read)."""
    found, refused = [], []
    for n, line in enumerate(text.splitlines(), 1):
        if not line.strip() or line.lstrip().startswith("#"):
            continue
        try:
            found.append(parse_line(line.strip(), n))
        except OverrideRefused as exc:
            refused.append(Outcome(None, False, exc.message))
    return found, refused


def check_rules(ov, supervisors):
    """Raise OverrideRefused if the override breaks a rule. Otherwise return None."""
    if ov.supervisor not in supervisors:
        raise OverrideRefused("%s is not on the supervisors list" % ov.supervisor, "AUTHORITY")
    if ov.supervisor == ov.employee:
        raise OverrideRefused("supervisor cannot approve their own time", "SELF")
    if not ov.reason or ov.reason == "-":
        raise OverrideRefused("no reason given", "REASON")
    if ov.action == ACTION_MOVE and abs(ov.new - ov.target) > MAX_MOVE and not ov.second_signature:
        raise OverrideRefused("move of more than %d h needs a second signature" % (MAX_MOVE // 60), "SIZE")
    if ov.action == ACTION_BREAK and ov.minutes > MAX_BREAK:
        raise OverrideRefused("break of %d min is over the limit" % ov.minutes, "SIZE")


def apply_to_punches(punches, overrides, supervisors=None):
    """Apply ADD / MOVE / VOID overrides to a punch list. Returns (new list, outcomes).

    BREAK overrides are not applied here; see ``apply_breaks``.
    """
    sups = DEFAULT_SUPERVISORS if supervisors is None else supervisors
    work = list(punches)
    outcomes = []
    for ov in sorted(overrides, key=lambda o: o.line):
        if ov.action == ACTION_BREAK:
            continue
        try:
            check_rules(ov, sups)
        except OverrideRefused as exc:
            outcomes.append(Outcome(ov, False, exc.message))
            continue
        if ov.action == ACTION_ADD:
            p = Punch("OVERRIDE", None, ov.employee, ov.target, ov.kind, "OVR", flags=[F_OVERRIDE],
                      note="by %s: %s" % (ov.supervisor, ov.reason))
            work.append(p)
            outcomes.append(Outcome(ov, True))
            continue
        hit = _find(work, ov)
        if hit is None:
            outcomes.append(Outcome(ov, False, "no punch for %s at that time" % ov.employee))
        elif ov.action == ACTION_VOID:
            work.remove(hit)
            outcomes.append(Outcome(ov, True))
        else:
            hit.stamp = ov.new
            hit.tag(F_OVERRIDE)
            hit.note = "moved by %s: %s" % (ov.supervisor, ov.reason)
            outcomes.append(Outcome(ov, True))
    return work, outcomes


def _find(punches, ov):
    for p in punches:
        if p.employee == ov.employee and p.stamp == ov.target:
            return p
    return None


def apply_breaks(pairs, overrides, supervisors=None):
    """Apply BREAK overrides to the pair that covers the stated time."""
    sups = DEFAULT_SUPERVISORS if supervisors is None else supervisors
    outcomes = []
    for ov in overrides:
        if ov.action != ACTION_BREAK:
            continue
        try:
            check_rules(ov, sups)
        except OverrideRefused as exc:
            outcomes.append(Outcome(ov, False, exc.message))
            continue
        hit = None
        for pr in pairs:
            if pr.employee != ov.employee or pr.in_stamp is None:
                continue
            end = pr.out_stamp if pr.out_stamp is not None else pr.in_stamp + 1440
            if pr.in_stamp <= ov.target <= end:
                hit = pr
                break
        if hit is None:
            outcomes.append(Outcome(ov, False, "no shift covers that time"))
        else:
            hit.break_override = ov.minutes
            hit.flags.add(F_OVERRIDE)
            outcomes.append(Outcome(ov, True))
    return outcomes


def load_supervisors(text):
    """Set of staff numbers from a file with one per line (# comments allowed)."""
    found = set()
    for line in text.splitlines():
        line = line.split("#", 1)[0].strip()
        emp = normalise_staff_number(line) if line else None
        if emp:
            found.add(emp)
    return frozenset(found)


def summary(outcomes):
    done = len([o for o in outcomes if o.applied])
    return "%d applied, %d refused" % (done, len(outcomes) - done)
