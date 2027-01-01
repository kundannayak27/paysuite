"""The control register: which controls exist, when each is due, and whether it was performed.

Table driven. ``CATALOGUE`` lists the controls; ``Register`` follows one control through a period
as a small state machine:

    DUE -> PERFORMED -> REVIEWED          (normal)
    DUE -> WAIVED                         (with a note, approver only)
    PERFORMED -> FAILED -> PERFORMED      (rework)

State changes are recorded as trail records of kind ``control.check`` so the register can be rebuilt
from the trail alone (``rebuild``). The due dates for each frequency are at the bottom of the file.
"""

from collections import namedtuple
from datetime import date

from paysuite.audit import periods
from paysuite.audit.constants import (
    EV_CHECK, ROLE_APPROVER, ROLE_AUDITOR, ROLE_CLERK, ROLE_SUPERVISOR, ROLE_TABLE_OWNER, clip,
)
from paysuite.audit.trail import append
from paysuite.core.dates import weekday

Control = namedtuple("Control", "ident title frequency performer reviewer blocking")

PER_RUN = "run"
MONTHLY = "month"
QUARTERLY = "quarter"
YEARLY = "year"

DUE = "due"
PERFORMED = "performed"
REVIEWED = "reviewed"
WAIVED = "waived"
FAILED = "failed"

CATALOGUE = (
    Control("C01", "Timesheet batch totals agree to clocking terminals", PER_RUN, ROLE_CLERK,
            ROLE_SUPERVISOR, True),
    Control("C02", "Rejected lines listed and cleared", PER_RUN, ROLE_CLERK, ROLE_SUPERVISOR, True),
    Control("C03", "Exceptions report signed off", PER_RUN, ROLE_SUPERVISOR, ROLE_APPROVER, True),
    Control("C04", "Run compared with previous run", PER_RUN, ROLE_SUPERVISOR, ROLE_APPROVER, True),
    Control("C05", "Deductions recomputed on a sample", PER_RUN, ROLE_CLERK, ROLE_APPROVER, False),
    Control("C06", "Payment file total agrees to register net", PER_RUN, ROLE_APPROVER, ROLE_AUDITOR,
            True),
    Control("C07", "Report archive sealed", PER_RUN, ROLE_APPROVER, ROLE_AUDITOR, False),
    Control("C08", "Rate and table changes agree to change log", MONTHLY, ROLE_TABLE_OWNER,
            ROLE_APPROVER, False),
    Control("C09", "Role holders reviewed for conflicts", QUARTERLY, ROLE_APPROVER, ROLE_AUDITOR, False),
    Control("C10", "Trail chain verified end to end", MONTHLY, ROLE_AUDITOR, ROLE_APPROVER, False),
    Control("C11", "Retention plan reviewed before any purge", YEARLY, ROLE_APPROVER, ROLE_AUDITOR, False),
    Control("C12", "Old sign-offs reviewed", QUARTERLY, ROLE_APPROVER, ROLE_AUDITOR, False),
)

# Valid moves in the state machine.
MOVES = {
    DUE: (PERFORMED, WAIVED),
    PERFORMED: (REVIEWED, FAILED),
    FAILED: (PERFORMED, WAIVED),
    REVIEWED: (),
    WAIVED: (),
}

Instance = namedtuple("Instance", "control period state actor stamp note")


class ControlError(Exception):
    pass


def by_ident(ident):
    for c in CATALOGUE:
        if c.ident == ident:
            return c
    return None


def due_for(kind):
    """Controls of one frequency."""
    return [c for c in CATALOGUE if c.frequency == kind]


def blocking_controls():
    return [c for c in CATALOGUE if c.blocking]


class Register(object):
    """The current state of each (control, period). Built up by ``apply`` or by ``rebuild``."""

    def __init__(self):
        self._items = {}
        self.history = []

    def state_of(self, ident, period):
        inst = self._items.get((ident, period))
        return inst.state if inst else DUE

    def instance(self, ident, period):
        return self._items.get((ident, period))

    def apply(self, ident, period, new_state, actor, role, stamp, note=""):
        """Move a control to a new state, checking the move and the person."""
        control = by_ident(ident)
        if control is None:
            raise ControlError("no control %s" % ident)
        here = self.state_of(ident, period)
        if new_state not in MOVES[here]:
            raise ControlError("%s %s: cannot go from %s to %s" % (ident, period, here, new_state))
        if new_state == PERFORMED and role != control.performer and role != ROLE_APPROVER:
            raise ControlError("%s must be performed by %s" % (ident, control.performer))
        if new_state in (REVIEWED, FAILED) and role != control.reviewer:
            raise ControlError("%s must be reviewed by %s" % (ident, control.reviewer))
        if new_state == WAIVED:
            if role != ROLE_APPROVER:
                raise ControlError("only an approver can waive a control")
            if len(note.strip()) < 10:
                raise ControlError("a waiver needs a note")
        if new_state == REVIEWED:
            prior = self._items.get((ident, period))
            if prior is not None and prior.actor == actor:
                raise ControlError("reviewer cannot be the performer")
        inst = Instance(control, period, new_state, actor, stamp, clip(note, 120))
        self._items[(ident, period)] = inst
        self.history.append(inst)
        return inst

    def outstanding(self, period, frequency=None):
        """Controls for the period not yet reviewed or waived."""
        out = []
        for c in CATALOGUE:
            if frequency is not None and c.frequency != frequency:
                continue
            if self.state_of(c.ident, period) not in (REVIEWED, WAIVED):
                out.append(c)
        return out

    def blockers(self, period):
        """Blocking per-run controls not yet done: a run may not close while this is non-empty."""
        return [c for c in self.outstanding(period, PER_RUN) if c.blocking]

    def failed(self):
        return sorted((k for k, v in self._items.items() if v.state == FAILED))

    def counts(self, period):
        out = {DUE: 0, PERFORMED: 0, REVIEWED: 0, WAIVED: 0, FAILED: 0}
        for c in CATALOGUE:
            out[self.state_of(c.ident, period)] += 1
        return out


def record(trail, register, ident, period, new_state, actor, role, stamp, note=""):
    """Apply a move and write it to the trail. Returns the new trail."""
    register.apply(ident, period, new_state, actor, role, stamp, note)
    return append(trail, stamp, actor, EV_CHECK, "control:%s/%s" % (ident, period),
                  "%s | %s | %s" % (new_state, role, note))


def rebuild(trail):
    """A Register rebuilt from ``control.check`` records. Moves that no longer validate are skipped
    and returned with the register (the 2020 trail has a few from before the state machine)."""
    reg = Register()
    skipped = []
    for rec in trail.records:
        if rec.kind != EV_CHECK or not rec.subject.startswith("control:"):
            continue
        ident, _, period = rec.subject[8:].partition("/")
        parts = [p.strip() for p in rec.detail.split("|")]
        if len(parts) < 2:
            skipped.append(rec.seq)
            continue
        try:
            reg.apply(ident, period, parts[0], rec.actor, parts[1], rec.stamp,
                      parts[2] if len(parts) > 2 else "")
        except ControlError:
            skipped.append(rec.seq)
    return reg, skipped


def can_close_run(register, period):
    blockers = register.blockers(period)
    return (not blockers), [c.ident for c in blockers]


def status_lines(register, period):
    lines = ["controls for %s" % period]
    for c in CATALOGUE:
        lines.append("  %s %-8s %-10s %s" % (c.ident, c.frequency, register.state_of(c.ident, period),
                                            c.title))
    return lines


def overdue(register, periods_seen, frequency):
    """Periods in ``periods_seen`` (oldest first) where every control of a frequency is still due,
    except the latest, which may legitimately still be open."""
    out = []
    for period in periods_seen[:-1]:
        if all(register.state_of(c.ident, period) == DUE for c in due_for(frequency)):
            out.append(period)
    return out


# the old (2018) checklist was a flat list of names; this maps them to catalogue idents
OLD_NAMES = {
    "batch totals": "C01",
    "rejects": "C02",
    "exceptions": "C03",
    "period compare": "C04",
    "bacs total": "C06",
    "archive": "C07",
}


def from_old_name(name):
    return OLD_NAMES.get(name.strip().lower())


# ---- due dates -------------------------------------------------------------------------------

MONDAY = 0
WEDNESDAY = 2
WEEKEND = (5, 6)


def is_working_day(day):
    return weekday(day) not in WEEKEND


def nth_working_day(year, month, n):
    """Day ordinal of the nth working day of a month (bank holidays are not considered here; the
    controller moves the date by hand when one falls in the way)."""
    day = date(year, month, 1).toordinal()
    count = 0
    while True:
        if is_working_day(day):
            count += 1
            if count == n:
                return day
        day += 1


def run_due(period):
    """Wednesday after the period's last Sunday."""
    _first, last = periods.bounds(period)
    return last + 3


def month_due(year, month):
    """The 5th working day of the month *after* ``month``."""
    if month == 12:
        return nth_working_day(year + 1, 1, 5)
    return nth_working_day(year, month + 1, 5)


def quarter_due(year, quarter):
    """10th working day of the month after the quarter ends (quarter 1..4)."""
    end_month = quarter * 3
    if end_month == 12:
        return nth_working_day(year + 1, 1, 10)
    return nth_working_day(year, end_month + 1, 10)


def year_due(year):
    """Last day of February after the year."""
    return date(year + 1, 3, 1).toordinal() - 1


def quarter_of(day):
    return (date.fromordinal(day).month - 1) // 3 + 1


def due_date(control, period=None, year=None, month=None, quarter=None):
    """Due date for a catalogue control. Which argument matters depends on its frequency."""
    if control.frequency == PER_RUN:
        return run_due(period)
    if control.frequency == MONTHLY:
        return month_due(year, month)
    if control.frequency == QUARTERLY:
        return quarter_due(year, quarter)
    if control.frequency == YEARLY:
        return year_due(year)
    raise ValueError("unknown frequency %r" % control.frequency)


def days_late(due, today):
    """Whole days past due; zero when on time or early."""
    return max(0, today - due)


def late_runs(register, labels, today):
    """Per-run controls that were not reviewed/waived by their due date: [(period, ident, days)]."""
    out = []
    for period in labels:
        due = run_due(period)
        if today <= due:
            continue
        for c in due_for(PER_RUN):
            if register.state_of(c.ident, period) not in (REVIEWED, WAIVED):
                out.append((period, c.ident, days_late(due, today)))
    return out


def schedule_for_year(year):
    """A flat list of (due day, text) for every non-run control in the year, in date order."""
    items = []
    for m in range(1, 13):
        for c in due_for(MONTHLY):
            items.append((month_due(year, m), "%s %s (%04d-%02d)" % (c.ident, c.title, year, m)))
    for q in range(1, 5):
        for c in due_for(QUARTERLY):
            items.append((quarter_due(year, q), "%s %s (%04d Q%d)" % (c.ident, c.title, year, q)))
    for c in due_for(YEARLY):
        items.append((year_due(year), "%s %s (%04d)" % (c.ident, c.title, year)))
    items.sort()
    return items
