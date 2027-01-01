"""Rolled-up holiday pay.

A handful of contracts written before 2009 (and most agency contracts) pay holiday "rolled up": a
percentage is added to every payment instead of leave being accrued and paid when taken. The
percentage is 12.07 for most of them. It must be shown separately on the payslip; a rate quoted as
"included in the hourly rate" does not meet the regulations and HR are slowly converting those.

Two ways of reading the percentage exist in the contracts:

    top        12.07% is added on top of the pay it is calculated on
    inclusive  the quoted pay already contains it; 12.07/112.07 of it is the holiday element

Money is pence, rounding half up. Nothing here touches the ledger: rolled-up staff accrue nothing.
"""

from paysuite.accrual import constants as K
from paysuite.accrual import util, weeks
from paysuite.core import dates

MODE_TOP = "top"
MODE_INCLUSIVE = "inclusive"


def eligible(contract):
    return bool(contract.rolled_up) and contract.method in (K.METHOD_NONE, K.METHOD_PCT_HOURS)


def rolled_amount(pay_pence, bp=K.ACCRUAL_BP, mode=MODE_TOP):
    """The holiday element for ``pay_pence`` of pay."""
    if pay_pence <= 0:
        return 0
    if mode == MODE_INCLUSIVE:
        return util.round_div(pay_pence * bp, 10000 + bp)
    return util.round_div(pay_pence * bp, 10000)


def split_payment(total_pence, bp=K.ACCRUAL_BP, mode=MODE_TOP):
    """(pay, holiday element) for a payment. With ``top`` the total is pay plus element; with
    ``inclusive`` the total is split into the two."""
    element = rolled_amount(total_pence, bp, mode)
    if mode == MODE_INCLUSIVE:
        return total_pence - element, element
    return total_pence, element


def line_base(line):
    """Pence of a pay line the percentage applies to: everything except the call-in and rest premiums."""
    return weeks.line_pence(line, K.REFERENCE_ELEMENTS)


def rolled_per_line(lines, bp=K.ACCRUAL_BP, mode=MODE_TOP):
    """Yield (shift id, day text, base pence, element) for each line, each rounded on its own."""
    for line in lines:
        base = line_base(line)
        yield line.shift.shift_id, line.shift.start_day_text, base, rolled_amount(base, bp, mode)


def rolled_per_period(lines, bp=K.ACCRUAL_BP, mode=MODE_TOP):
    """The element for the whole period at once. Rounded once, so it can differ from the sum of the
    per-line figures by a few pence; payroll pay the per-period figure."""
    base = sum(line_base(line) for line in lines)
    return base, rolled_amount(base, bp, mode)


def rounding_difference(lines, bp=K.ACCRUAL_BP, mode=MODE_TOP):
    """Per-line total minus per-period total, in pence (usually 0, sometimes plus or minus a few)."""
    each = sum(item[3] for item in rolled_per_line(lines, bp, mode))
    _base, once = rolled_per_period(lines, bp, mode)
    return each - once


def for_employee(emp, contract):
    """Holiday element due on an EmployeePay for a rolled-up contract; 0 for anyone else."""
    if contract is None or not eligible(contract):
        return 0
    return rolled_per_period(emp.lines, contract.rolled_bp)[1]


def element_rows(staff_pay, contracts):
    """Yield (staff, base, element) for everyone on a rolled-up contract.

    ``contracts`` is a ContractBook; someone without a contract is skipped, as is anyone whose
    contract in force on the first day worked is not rolled up.
    """
    for emp in staff_pay:
        if not emp.lines:
            continue
        first = min(weeks.line_day(line) for line in emp.lines)
        contract = contracts.on(emp.name, first)
        if contract is None or not eligible(contract):
            continue
        base, element = rolled_per_period(emp.lines, contract.rolled_bp)
        yield emp.name, base, element


# --- checks ----------------------------------------------------------------------------------------------------

def rate_warnings(contract):
    """Reasons a rolled-up rate would be challenged."""
    out = []
    if not contract.rolled_up:
        return out
    if contract.rolled_bp < K.ACCRUAL_BP:
        out.append("rolled-up rate %d.%02d%% is below 12.07%%" % divmod(contract.rolled_bp, 100))
    if contract.rolled_bp > 2 * K.ACCRUAL_BP:
        out.append("rolled-up rate looks wrong")
    if contract.note and "INCL" in contract.note.upper():
        out.append("holiday pay quoted as included in the rate; show it separately")
    if contract.agency:
        out.append("agency contract: holiday paid by the agency")
    return out


def audit(contract, lines, paid_element):
    """Compare what was paid as holiday element with what the contract says was due.

    Returns (due, paid, difference) with difference = paid - due. Positive means overpaid.
    """
    base, due = rolled_per_period(lines, contract.rolled_bp)
    return due, paid_element, paid_element - due


# --- converting to accrual -------------------------------------------------------------------------------------------

class Transition(object):
    """Record of a rolled-up contract being converted to accrued leave."""

    __slots__ = ("staff", "day", "old_bp", "opening", "notes")

    def __init__(self, staff, day, old_bp):
        self.staff = staff
        self.day = day
        self.old_bp = old_bp
        self.opening = 0
        self.notes = []

    def __repr__(self):
        return "Transition(%s on %s)" % (self.staff, dates.day_text(self.day))


def convert_to_accrual(contract, day, method=K.METHOD_PCT_HOURS, opening=0):
    """Switch a rolled-up contract to accrual from ``day``.

    The contract is changed in place: method, rolled flag and carry rule. Anything already paid in the
    rolled-up element is not touched; the opening balance is normally zero, but HR can give one if
    leave is owed from before the change.
    """
    tr = Transition(contract.staff, day, contract.rolled_bp)
    contract.rolled_up = False
    contract.method = method
    contract.rolled_bp = K.ACCRUAL_BP
    if contract.carry_rule == K.CARRY_NONE and not contract.agency:
        contract.carry_rule = K.CARRY_STATUTORY
    tr.opening = opening
    if opening:
        tr.notes.append("opening balance %s" % util.hm(opening))
    return tr


def payslip_text(element, bp=K.ACCRUAL_BP):
    """The line shown on the payslip for the holiday element."""
    return "HOLIDAY PAY (ROLLED UP %d.%02d%%) %10s" % (bp // 100, bp % 100, util.pence_text(element))


def totals_by_rate(rows, contracts, day):
    """Group (staff, base, element) rows by the rolled-up rate; {bp: (people, base, element)}."""
    out = {}
    for staff, base, element in rows:
        contract = contracts.on(staff, day)
        bp = contract.rolled_bp if contract is not None else K.ACCRUAL_BP
        people, tb, te = out.get(bp, (0, 0, 0))
        out[bp] = (people + 1, tb + base, te + element)
    return out


# A 2013 spreadsheet worked the element on gross pay including the element itself, which comes to the
# same thing as the inclusive mode. Left as an alias because two old reports still import it.
def gross_up(pay_pence, bp=K.ACCRUAL_BP):
    return rolled_amount(pay_pence, bp, MODE_INCLUSIVE)
