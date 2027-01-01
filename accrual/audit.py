"""Consistency checks on contracts, ledgers and runs.

Run by hand before a year end or when a payslip query comes in. Each check is a generator that yields
``Finding`` records; nothing is changed. ``run_all`` strings the checks together and ``report_lines``
prints them, worst first.
"""

from paysuite.accrual import carryover, contracts as contract_mod, leaveyear, methods, rolledup, util
from paysuite.accrual import constants as K
from paysuite.core import dates

LEVEL_ERROR = "ERROR"
LEVEL_WARN = "WARN"
LEVEL_INFO = "INFO"

_RANK = {LEVEL_ERROR: 0, LEVEL_WARN: 1, LEVEL_INFO: 2}


class Finding(object):
    __slots__ = ("level", "staff", "code", "text")

    def __init__(self, level, staff, code, text):
        self.level = level
        self.staff = staff
        self.code = code
        self.text = text

    def sort_key(self):
        staff_no = int(self.staff[1:]) if self.staff and self.staff[1:].isdigit() else 0
        return (_RANK[self.level], staff_no, self.code)

    def __repr__(self):
        return "Finding(%s %s %s)" % (self.level, self.staff, self.code)


# --- contracts ---------------------------------------------------------------------------------------------------

def contract_findings(book):
    for contract in book.all():
        for text in contract_mod.problems(contract):
            yield Finding(LEVEL_ERROR, contract.staff, "C01", text)
        for text in carryover.policy_warnings(contract):
            yield Finding(LEVEL_WARN, contract.staff, "C02", text)
        for text in rolledup.rate_warnings(contract):
            yield Finding(LEVEL_WARN, contract.staff, "C03", text)
        if contract.start_day is None:
            yield Finding(LEVEL_INFO, contract.staff, "C04", "no start date")
    for left, right in contract_mod.overlaps(book):
        yield Finding(LEVEL_ERROR, left.staff, "C05", "contracts overlap at %s" % dates.day_text(
            right.start_day))


# --- ledgers -----------------------------------------------------------------------------------------------------------

def ledger_findings(ledger_book, contracts, as_of):
    for led in ledger_book.ledgers():
        contract = contracts.on(led.staff, as_of) or contracts.latest(led.staff)
        if contract is None:
            yield Finding(LEVEL_ERROR, led.staff, "L01", "ledger but no contract")
            continue
        for finding in _one_ledger(led, contract, as_of):
            yield finding


def _one_ledger(led, contract, as_of):
    staff = led.staff
    accrued_any = any(True for _ in led.entries(kind=K.K_ACCRUE))
    if contract.rolled_up and accrued_any:
        yield Finding(LEVEL_ERROR, staff, "L02", "rolled-up contract has accrued leave")
    if contract.agency and accrued_any:
        yield Finding(LEVEL_WARN, staff, "L03", "agency worker accruing with us")
    cap = K.STATUTORY_CAP_DAYS * contract.day_minutes
    for year_start in led.year_starts():
        accrued = led.total_of(K.K_ACCRUE, year_start)
        if accrued > cap:
            yield Finding(LEVEL_ERROR, staff, "L04", "year %s accrued %s, over the cap of %s" % (
                util.day_label(year_start), util.hm(accrued), util.hm(cap)))
        balance = led.balance(year_start=year_start)
        if balance < 0 and year_start + 365 < as_of:
            yield Finding(LEVEL_WARN, staff, "L05", "year %s still overdrawn by %s" % (
                util.day_label(year_start), util.hm(-balance)))
    out_total = led.total_of(K.K_CARRY_OUT)
    in_total = led.total_of(K.K_CARRY_IN)
    if out_total != in_total:
        yield Finding(LEVEL_ERROR, staff, "L06", "carried out %s but carried in %s" % (
            util.hm(out_total), util.hm(in_total)))
    for entry in led.entries(kind=K.K_TAKEN):
        if not contract.active_on(entry.day) and contract.end_day is not None:
            yield Finding(LEVEL_WARN, staff, "L07", "leave taken %s after the contract ended" %
                          dates.day_text(entry.day))
    expected = methods.entitlement_for_year(contract, leaveyear.containing(contract, as_of))
    if contract.method == K.METHOD_PRO_RATA and expected:
        year = leaveyear.containing(contract, as_of)
        got = led.total_of(K.K_ACCRUE, year.start)
        if abs(got - expected) > contract.day_minutes // 2 and as_of >= year.end:
            yield Finding(LEVEL_INFO, staff, "L08", "year accrued %s against %s expected" % (
                util.hm(got), util.hm(expected)))


# --- runs and year ends ---------------------------------------------------------------------------------------------------

def run_findings(run):
    for res in run.results:
        if res.capped:
            yield Finding(LEVEL_INFO, res.staff, "R01", "accrual capped (%s)" % "; ".join(res.notes))
        if res.worked == 0 and res.minutes:
            yield Finding(LEVEL_INFO, res.staff, "R02", "accrued %s with no hours worked" % util.hm(res.minutes))
    for staff in run.defaulted:
        yield Finding(LEVEL_WARN, staff, "R03", "no contract from HR; default used")
    for staff, why in run.skipped:
        if why != "agency":
            yield Finding(LEVEL_WARN, staff, "R04", "left out of the run: %s" % why)


def reference_findings(result):
    if result.fallback:
        yield Finding(LEVEL_WARN, result.staff, "H01", "holiday pay at contract rate, no history")
    elif result.short:
        yield Finding(LEVEL_INFO, result.staff, "H02", "reference period %d of %d weeks" % (
            result.n, result.limit))
    if len(result.skipped) >= 10:
        yield Finding(LEVEL_INFO, result.staff, "H03", "%d unpaid weeks skipped" % len(result.skipped))


def year_end_findings(ledger_book, contracts, year_end):
    """Contracts with a year end on ``year_end`` whose ledger shows no rollover entries."""
    ref = "R" + dates.day_text(year_end)
    for contract in contracts.all():
        if not contract.active_on(year_end):
            continue
        if leaveyear.containing(contract, year_end).end != year_end:
            continue
        if not ledger_book.has(contract.staff):
            continue
        led = ledger_book.ledger(contract.staff)
        done = any(led.has_ref(kind, ref) for kind in (K.K_CARRY_OUT, K.K_EXPIRE, K.K_PAYOUT, K.K_ADJUST))
        year = leaveyear.containing(contract, year_end)
        if not done and led.balance(upto=year_end, year_start=year.start) != 0:
            yield Finding(LEVEL_ERROR, contract.staff, "Y01", "year end %s not rolled over" %
                          dates.day_text(year_end))


# --- putting it together ------------------------------------------------------------------------------------------------

def run_all(contracts, ledger_book, as_of, run=None, year_end=None):
    found = list(contract_findings(contracts))
    found.extend(ledger_findings(ledger_book, contracts, as_of))
    if run is not None:
        found.extend(run_findings(run))
    if year_end is not None:
        found.extend(year_end_findings(ledger_book, contracts, year_end))
    found.sort(key=Finding.sort_key)
    return found


def summarise(findings):
    """{level: count}"""
    out = {LEVEL_ERROR: 0, LEVEL_WARN: 0, LEVEL_INFO: 0}
    for item in findings:
        out[item.level] += 1
    return out


def report_lines(findings):
    yield "HOLIDAY AUDIT"
    for item in sorted(findings, key=Finding.sort_key):
        yield "%-5s %-8s %s  %s" % (item.level, item.staff, item.code, item.text)
    counts = summarise(findings)
    yield "ERRORS %d  WARNINGS %d  NOTES %d" % (counts[LEVEL_ERROR], counts[LEVEL_WARN], counts[LEVEL_INFO])


def worst(findings):
    """Exit code style: 2 for any error, 1 for warnings only, 0 otherwise."""
    counts = summarise(findings)
    if counts[LEVEL_ERROR]:
        return 2
    if counts[LEVEL_WARN]:
        return 1
    return 0
