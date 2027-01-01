"""Glue between the pay engine's records and the accrual code.

The engine hands over a list of ``EmployeePay`` for one pay period. Here those become: contracts for
people HR have not sent one for, weekly pay records for the reference period, accrual results, ledger
postings and the rolled-up holiday element. ``run_period`` does the lot and returns a ``RunResult``.

Agency staff accrue with their agency and are left out of the accrual run (they still appear in the
rolled-up rows when their contract says so).
"""

from paysuite.accrual import constants as K
from paysuite.accrual import leaveyear, methods, reference, rolledup, util, weeks
from paysuite.accrual.contracts import Contract
from paysuite.core import dates
from paysuite.tables import cost_centres, grades, sites

PERIOD_DAYS = 14
INCLUDE_AGENCY = False


class RunResult(object):
    """Everything one period run produced."""

    def __init__(self, first_day, last_day):
        self.first_day = first_day
        self.last_day = last_day
        self.results = []         # AccrualResult
        self.rolled = []          # (staff, base, element)
        self.lieu = {}            # staff -> distinct public holidays worked
        self.defaulted = []       # staff given a default contract
        self.posted = 0
        self.skipped = []         # (staff, why)

    def total_accrued(self):
        return sum(r.minutes for r in self.results)

    def total_rolled(self):
        return sum(item[2] for item in self.rolled)

    def lines(self):
        yield "HOLIDAY RUN %s TO %s" % (dates.day_text(self.first_day), dates.day_text(self.last_day))
        yield "ACCRUED  %d entries  %s" % (len(self.results), util.hm(self.total_accrued()))
        yield "ROLLED UP %d people  %s" % (len(self.rolled), util.pence_text(self.total_rolled()))
        if self.defaulted:
            yield "DEFAULT CONTRACTS %s" % " ".join(self.defaulted)
        for staff, why in self.skipped:
            yield "SKIPPED %s %s" % (staff, why)


# --- period and hours ------------------------------------------------------------------------------------------

def period_bounds(staff_pay):
    """(first day, last day) of the pay period: two pay weeks from the Monday of the earliest shift.

    None when nobody worked."""
    first = None
    for emp in staff_pay:
        for line in emp.lines:
            day = weeks.line_day(line)
            if first is None or day < first:
                first = day
    if first is None:
        return None
    wc = dates.week_commencing(first)
    return wc, wc + PERIOD_DAYS - 1


def worked_minutes(emp):
    return sum(line.paid for line in emp.lines)


def worked_by_day(emp):
    return weeks.minutes_by_day(emp.lines)


def first_line_day(emp):
    return min((weeks.line_day(line) for line in emp.lines), default=None)


# --- contracts for people with none -------------------------------------------------------------------------------

def default_contract(emp, first_day):
    """What we assume for someone HR have not sent a contract for.

    Direct staff accrue 12.07% on a calendar year and may carry the statutory additional leave; agency
    staff accrue nothing here and carry nothing. The grade, home site and cost centre come from the
    pay engine's record when it has them, and only when they are on the tables.
    """
    contract = Contract(emp.name, K.METHOD_PCT_HOURS, None)
    contract.agency = bool(emp.agency)
    if contract.agency:
        contract.method = K.METHOD_NONE
        contract.carry_rule = K.CARRY_NONE
    grade = (emp.grade or "").upper()
    if grade in grades.GRADE_RATES:
        contract.grade = grade
    site = (emp.home_site or "").upper()
    if site:
        contract.site = site
    if emp.main_cc in cost_centres.COST_CENTRES:
        contract.cc = emp.main_cc
    contract.note = "default"
    return contract


def ensure_contracts(staff_pay, book, first_day):
    """Add a default contract to ``book`` for each employee without one. Returns the staff numbers."""
    added = []
    for emp in staff_pay:
        if emp.name in book:
            continue
        book.add(default_contract(emp, first_day))
        added.append(emp.name)
    return added


def location_allowance(contract):
    """Pence an hour of location allowance for the contract's site (0 for unknown sites).

    Not part of holiday pay in itself; the pay lines already carry the allowance paid, and this is
    only used by ``estimate_week`` when a person has no history."""
    if contract is None or contract.site is None:
        return 0
    return sites.LOCATION_ALLOWANCE.get(contract.site, 0)


def estimate_week(contract):
    """A week's pay at the contract rate plus the site allowance, for people with no history at all."""
    base = reference.fallback_week_pence(contract)
    extra = util.round_div(location_allowance(contract) * contract.week_minutes, 60)
    return base + extra


# --- history -------------------------------------------------------------------------------------------------------------

def history_index(staff, live, history):
    """WeekIndex for one person from live pay weeks ({wc: WeekRecord}) and a history reader's rows.

    Where the same week is in both, the records are merged (a late correction arrives as history)."""
    hist = weeks.from_rows(history.get(staff, ())) if history else {}
    merged = weeks.merge_maps(hist, live.get(staff, {}) if live else {})
    return weeks.WeekIndex(merged.values())


def reference_for_staff(staff_pay, contracts, history, staff, leave_start):
    """Reference period result for one employee on the list, for leave starting on ``leave_start``."""
    live = weeks.staff_weeks(staff_pay)
    index = history_index(staff, live, history)
    return reference.reference_for(staff, index, leave_start, contracts.on(staff, leave_start))


# --- the run ----------------------------------------------------------------------------------------------------------------

def lieu_days_for(emp):
    return methods.lieu_days(emp.lines)


def run_period(staff_pay, contracts, book, so_far=None, post_day=None):
    """Accrue for every employee in ``staff_pay``, post to ``book`` and work out rolled-up elements.

    ``so_far`` is the dict {staff: {LeaveYear: minutes}} that carries what has been accrued in each leave
    year from one period run to the next (the annualised method and the caps need it); pass the same dict
    each period. ``post_day`` defaults to the last day of the period.
    """
    bounds = period_bounds(staff_pay)
    if bounds is None:
        return RunResult(0, 0)
    first, last = bounds
    run = RunResult(first, last)
    run.defaulted = ensure_contracts(staff_pay, contracts, first)
    if so_far is None:
        so_far = {}
    day = last if post_day is None else post_day
    for emp in staff_pay:
        contract = contracts.on(emp.name, last) or contracts.latest(emp.name)
        if contract is None or not contract.active_on(last):
            run.skipped.append((emp.name, "no contract in force"))
            continue
        if emp.agency and not INCLUDE_AGENCY:
            run.skipped.append((emp.name, "agency"))
            continue
        run.lieu[emp.name] = lieu_days_for(emp)
        if rolledup.eligible(contract):
            base, element = rolledup.rolled_per_period(emp.lines, contract.rolled_bp)
            run.rolled.append((emp.name, base, element))
            continue
        mine = so_far.setdefault(emp.name, {})
        got = list(methods.accrue_period(contract, first, last, worked_minutes(emp),
                                         worked_by_day(emp), mine))
        run.results.extend(got)
        run.posted += book.post_accruals(got, day)
    return run


def flat_rate_check(run, staff_pay, contracts):
    """Yield (staff, ours, flat) where our PCT accrual differs from a flat 12.07% of the period's minutes.

    A difference is expected only when a period crosses a leave year boundary (the minutes are split
    in two and each half is rounded) or when a cap bit. Used to eyeball a run before it is posted."""
    by_staff = {}
    for res in run.results:
        by_staff[res.staff] = by_staff.get(res.staff, 0) + res.minutes
    for emp in staff_pay:
        contract = contracts.on(emp.name, run.last_day)
        if contract is None or contract.method != K.METHOD_PCT_HOURS or emp.name not in by_staff:
            continue
        flat = util.round_div(worked_minutes(emp) * K.ACCRUAL_BP, 10000)
        if flat != by_staff[emp.name]:
            yield emp.name, by_staff[emp.name], flat


def balances_after(book, contracts, staff_pay, as_of):
    """Yield (staff, balance minutes, balance in whole days) for staff on the list, in staff order."""
    for emp in sorted(staff_pay, key=lambda e: e.staff_number):
        if not book.has(emp.name):
            continue
        contract = contracts.on(emp.name, as_of) or contracts.latest(emp.name)
        day_minutes = contract.day_minutes if contract is not None else K.DEFAULT_DAY_MINUTES
        bal = book.ledger(emp.name).balance(as_of)
        yield emp.name, bal, bal // day_minutes


def leave_year_of(contracts, staff, day):
    contract = contracts.on(staff, day) or contracts.latest(staff)
    if contract is None:
        return None
    return leaveyear.containing(contract, day)


# --- leave taken -------------------------------------------------------------------------------------------------------

class BookingResult(object):
    """What happened to a batch of leave requests for one person."""

    def __init__(self, staff):
        self.staff = staff
        self.posted = 0
        self.from_carry = 0
        self.from_current = 0
        self.short = 0           # minutes nobody had the balance for
        self.notes = []


def book_leave(book, contracts, staff, taken, today=None):
    """Post leave taken (LeaveTaken blocks) to the ledger, using carried leave first.

    Each block goes into the leave year its day falls in. Carried leave is used before the current year's
    while it is still inside its expiry; whatever neither covers is posted anyway (the ledger goes
    overdrawn and the audit picks it up) and counted in ``short``.
    """
    from paysuite.accrual import carryover, ledger as ledger_mod
    res = BookingResult(staff)
    led = book.ledger(staff)
    by_year = {}
    for item in taken:
        contract = contracts.on(staff, item.day) or contracts.latest(staff)
        if contract is None:
            res.notes.append("no contract for %s" % dates.day_text(item.day))
            continue
        year = leaveyear.containing(contract, item.day)
        by_year.setdefault((year.start, contract), []).append(item)
    for (year_start, contract), items in sorted(by_year.items(), key=lambda kv: kv[0][0]):
        carried = led.total_of(K.K_CARRY_IN, year_start)
        rule = carryover.rule_for(contract)
        expiry = carryover.expiry_day(year_start - 1, rule.expiry_months) if carried else None
        pot = carryover.CarryPot(carried, expiry)
        current = led.total_of(K.K_ACCRUE, year_start) - led.total_of(K.K_TAKEN, year_start)
        by_item = dict((it.day, it) for it in items)
        for day, from_pot, from_cur, short in carryover.allocate_taken(
                [(it.day, it.minutes) for it in items], pot, current):
            item = by_item[day]
            ref = "T%s" % dates.day_text(day)
            if led.has_ref(K.K_TAKEN, ref):
                continue
            led.post(day, K.K_TAKEN, item.minutes, year_start, ref, item.note)
            res.posted += 1
            res.from_carry += from_pot
            res.from_current += from_cur
            res.short += short
            current -= from_cur
    if res.short:
        res.notes.append("%s more taken than held" % util.hm(res.short))
    return res


def priced_leave(staff_pay, contracts, history, staff, taken, how="week"):
    """Yield (LeaveTaken, pence) for leave blocks, priced from the live pay weeks plus history."""
    live = weeks.staff_weeks(staff_pay)
    index = history_index(staff, live, history)
    first = min((t.day for t in taken), default=None)
    if first is None:
        return
    contract = contracts.on(staff, first) or contracts.latest(staff)
    for item, pence in reference.leave_pay_lines(staff, index, contract, taken, how):
        yield item, pence


def payslip_lines(emp, contracts, book, as_of):
    """Extra lines for the payslip of someone on accrual: leave left; or the rolled-up element."""
    contract = contracts.on(emp.name, as_of) or contracts.latest(emp.name)
    if contract is None:
        return []
    if rolledup.eligible(contract):
        base, element = rolledup.rolled_per_period(emp.lines, contract.rolled_bp)
        return [rolledup.payslip_text(element, contract.rolled_bp)] if element else []
    if not book.has(emp.name):
        return []
    from paysuite.accrual import statements
    return [statements.payslip_balance_line(book.ledger(emp.name), contract, as_of)]
