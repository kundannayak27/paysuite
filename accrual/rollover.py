"""Year-end balance rollover.

When a contract's leave year ends, whatever is left in the ledger has to go somewhere: carried into the
new year, lost, or paid out (when the person is leaving). The work is split in two so that payroll can
look before anything is posted:

    plan_rollover   works out the steps and posts nothing
    apply_plan      posts them

Entries for the old year are dated the last day of that year and tagged with its start; the carried-in
entry is dated the first day of the new year and tagged with the new year's start. Each step has a
reference built from the year end, so a rollover run twice posts once.
"""

from paysuite.accrual import carryover
from paysuite.accrual import constants as K
from paysuite.accrual import leaveyear, util
from paysuite.core import dates


class Step(object):
    __slots__ = ("staff", "kind", "minutes", "day", "year_start", "ref", "note")

    def __init__(self, staff, kind, minutes, day, year_start, ref, note=""):
        self.staff = staff
        self.kind = kind
        self.minutes = minutes
        self.day = day
        self.year_start = year_start
        self.ref = ref
        self.note = note

    def __repr__(self):
        return "Step(%s %s %d)" % (self.staff, self.kind, self.minutes)


class Plan(object):
    def __init__(self, year_end):
        self.year_end = year_end
        self.steps = []
        self.skipped = []          # (staff, reason)
        self.results = {}          # staff -> CarryResult, for the report

    def add(self, step):
        if step.minutes != 0 or step.kind == K.K_ADJUST:
            self.steps.append(step)

    def totals(self):
        """{kind: minutes} over the steps."""
        out = {}
        for step in self.steps:
            out[step.kind] = out.get(step.kind, 0) + step.minutes
        return out

    def staff(self):
        return sorted(set(s.staff for s in self.steps))


def ref_for(year_end):
    return "R" + dates.day_text(year_end)


def due_contracts(contracts, year_end):
    """Contracts whose leave year ends on ``year_end`` and which were live on that day."""
    for contract in contracts.all():
        if not contract.active_on(year_end):
            continue
        if leaveyear.containing(contract, year_end).end == year_end:
            yield contract


def leaving(contract, year_end):
    return contract.end_day is not None and contract.end_day <= year_end


def plan_rollover(book, contracts, year_end, extras=None, agreements=()):
    """Plan the year end for every contract that has one on ``year_end``.

    ``extras`` is {staff: (sick minutes, agreed days)}, as ``carryover.carry_all`` takes it;
    ``agreements`` are CarryAgreement records. Contracts with no ledger, or that were already rolled over,
    are listed in ``plan.skipped``.
    """
    extras = extras or {}
    plan = Plan(year_end)
    ref = ref_for(year_end)
    for contract in due_contracts(contracts, year_end):
        staff = contract.staff
        if not book.has(staff):
            plan.skipped.append((staff, "no ledger"))
            continue
        led = book.ledger(staff)
        year = leaveyear.containing(contract, year_end)
        if led.has_ref(K.K_CARRY_OUT, ref) or led.has_ref(K.K_PAYOUT, ref) or led.has_ref(K.K_EXPIRE, ref) \
                or led.has_ref(K.K_ADJUST, ref):
            plan.skipped.append((staff, "already rolled over"))
            continue
        balance = led.balance(upto=year_end, year_start=year.start)
        if balance == 0:
            plan.skipped.append((staff, "nothing to roll"))
            continue
        if leaving(contract, year_end):
            plan.add(Step(staff, K.K_PAYOUT, max(balance, 0), year_end, year.start, ref, "leaver"))
            if balance < 0:
                plan.add(Step(staff, K.K_ADJUST, -balance, year_end, year.start, ref, "overdrawn at leaving"))
            continue
        sick, agreed = extras.get(staff, (0, 0))
        if not agreed:
            agreed = carryover.agreed_days(agreements, staff, year.start)
        res = carryover.carry_forward(contract, balance, year_end, sick, agreed)
        plan.results[staff] = res
        _steps_for(plan, contract, year, res, ref)
    return plan


def _steps_for(plan, contract, year, res, ref):
    staff = contract.staff
    year_end = plan.year_end
    new_start = year_end + 1
    if res.balance < 0:
        # leave taken in advance: write the old year off to zero, start the new one in debit
        plan.add(Step(staff, K.K_ADJUST, -res.balance, year_end, year.start, ref, "overdrawn"))
        plan.add(Step(staff, K.K_ADJUST, res.balance, new_start, new_start, ref + "N", "overdrawn b/f"))
        return
    if res.carried:
        plan.add(Step(staff, K.K_CARRY_OUT, res.carried, year_end, year.start, ref, "carried"))
        plan.add(Step(staff, K.K_CARRY_IN, res.carried, new_start, new_start, ref + "N",
                      "to %s" % (dates.day_text(res.expiry) if res.expiry else "-")))
    if res.lost:
        rule = carryover.rule_for(contract)
        if rule.excess_lost:
            plan.add(Step(staff, K.K_EXPIRE, res.lost, year_end, year.start, ref, "not carried"))
        else:
            plan.add(Step(staff, K.K_PAYOUT, res.lost, year_end, year.start, ref, "excess paid"))


def apply_plan(book, plan):
    """Post the steps of a plan. Returns the number of entries posted."""
    count = 0
    for step in plan.steps:
        led = book.ledger(step.staff)
        if led.has_ref(step.kind, step.ref):
            continue
        if led.post(step.day, step.kind, step.minutes, step.year_start, step.ref, step.note):
            count += 1
    return count


def rollover(book, contracts, year_end, extras=None, agreements=()):
    plan = plan_rollover(book, contracts, year_end, extras, agreements)
    apply_plan(book, plan)
    return plan


def rollover_range(book, contracts, first_day, last_day, **kwargs):
    """Roll over every year end between the two days, oldest first. Yields the plans."""
    ends = set()
    for contract in contracts.all():
        lo = max(first_day, contract.start_day or first_day)
        for year in leaveyear.years_between(contract, lo, last_day):
            if first_day <= year.end <= last_day:
                ends.add(year.end)
    for end in sorted(ends):
        yield rollover(book, contracts, end, **kwargs)


# --- expiry of carried leave ----------------------------------------------------------------------------------

def carry_remaining(ledger, new_start, expiry):
    """Carried leave in the new year not used up by ``expiry``: carried in, less leave taken from the
    start of the year to that day, never below zero, less anything already expired."""
    carried = sum(e.minutes for e in ledger.entries(kind=K.K_CARRY_IN, year_start=new_start))
    taken = sum(e.minutes for e in ledger.entries(kind=K.K_TAKEN, year_start=new_start,
                                                  since=new_start, upto=expiry))
    gone = sum(e.minutes for e in ledger.entries(kind=K.K_EXPIRE, year_start=new_start))
    return max(0, carried - taken - gone)


def expire_carried(book, contracts, today):
    """Post an EXP entry for every carried balance whose time ran out before ``today``.

    Yields (staff, minutes expired). The date used is the expiry day itself.
    """
    for contract in contracts.all():
        if not book.has(contract.staff):
            continue
        led = book.ledger(contract.staff)
        rule = carryover.rule_for(contract)
        if rule.expiry_months <= 0:
            continue
        for new_start in led.year_starts():
            if not any(True for _ in led.entries(kind=K.K_CARRY_IN, year_start=new_start)):
                continue
            expiry = carryover.expiry_day(new_start - 1, rule.expiry_months)
            if expiry >= today:
                continue
            ref = "X" + dates.day_text(new_start)
            if led.has_ref(K.K_EXPIRE, ref):
                continue
            left = carry_remaining(led, new_start, expiry)
            if left:
                led.post(expiry, K.K_EXPIRE, left, new_start, ref, "carried leave expired")
                yield contract.staff, left


# --- reports ----------------------------------------------------------------------------------------------------

def plan_lines(plan):
    """Lines for the dry-run listing."""
    yield "ROLLOVER %s" % dates.day_text(plan.year_end)
    names = K.KIND_NAMES
    for step in plan.steps:
        yield "  %-8s %-11s %9s  %s" % (step.staff, names[step.kind], util.hm(step.minutes), step.note)
    for staff, why in plan.skipped:
        yield "  %-8s skipped: %s" % (staff, why)
    totals = plan.totals()
    for kind in sorted(totals):
        yield "  TOTAL %-11s %9s" % (names[kind], util.hm(totals[kind]))


def lost_minutes(plan):
    return plan.totals().get(K.K_EXPIRE, 0)


def carried_minutes(plan):
    return plan.totals().get(K.K_CARRY_OUT, 0)


def undo(book, year_end, staff=None):
    """Take back a rollover: reverse every entry whose reference is the year end's, for one person or
    for everybody. Reversal entries are posted dated the day after the year end; the originals stay.
    Returns the number of reversals posted.
    """
    ref = ref_for(year_end)
    count = 0
    for led in book.ledgers():
        if staff is not None and led.staff != staff:
            continue
        for entry in list(led.entries()):
            if entry.ref not in (ref, ref + "N"):
                continue
            if led.reverse(entry, year_end + 1, "rollover undone"):
                count += 1
    return count


def preview_balances(book, contracts, year_end):
    """(staff, balance, carried, lost) for each contract due, without posting anything. Convenient for
    the finance sign-off meeting."""
    plan = plan_rollover(book, contracts, year_end)
    for staff in plan.staff():
        res = plan.results.get(staff)
        if res is None:
            continue
        yield staff, res.balance, res.carried, res.lost
