"""Holiday statements.

Three outputs, all as lists of text lines so the caller can print, mail or file them:

    statement_lines   one employee, one leave year: every movement with a running balance
    book_summary      everybody, one line each, as at a date
    csv_rows          the summary as rows for the finance spreadsheet

``write_statement_files`` is the only thing in here that touches the disk, and only when called.
"""

import os

from paysuite.accrual import constants as K
from paysuite.accrual import leaveyear, util
from paysuite.core import dates

RULE = "-" * 62


def days_text(minutes, day_minutes):
    """Leave as days to one decimal, '12.5d'. Anything under a tenth shows as 0.0d."""
    tenths = util.round_div(minutes * 10, day_minutes)
    sign = "-" if tenths < 0 else ""
    tenths = abs(tenths)
    return "%s%d.%dd" % (sign, tenths // 10, tenths % 10)


def amount(minutes, day_minutes, style="hours"):
    if style == "days":
        return days_text(minutes, day_minutes)
    return util.hm(minutes)


class Table(object):
    """Fixed-width text table. Columns are (heading, width, align) with align '<' or '>'."""

    def __init__(self, columns):
        self.columns = columns
        self.rows = []

    def add(self, *cells):
        self.rows.append(cells)

    def _fmt(self, cells):
        parts = []
        for (head, width, align), cell in zip(self.columns, cells):
            text = str(cell)
            if len(text) > width:
                text = text[:width]
            parts.append(("%" + ("-" if align == "<" else "") + str(width) + "s") % text)
        return " ".join(parts).rstrip()

    def lines(self):
        yield self._fmt([c[0] for c in self.columns])
        for cells in self.rows:
            yield self._fmt(cells)


def statement_lines(ledger, contract, year, style="hours"):
    """The statement of one leave year for one employee."""
    dm = contract.day_minutes
    yield "HOLIDAY STATEMENT  %s" % ledger.staff
    yield "LEAVE YEAR %s (%s)" % (leaveyear.label(year), leaveyear.short_label(year))
    yield "METHOD %s  CARRY %s" % (contract.method, contract.carry_rule)
    yield RULE
    table = Table([("DATE", 10, "<"), ("KIND", 12, "<"), ("MOVEMENT", 10, ">"), ("BALANCE", 10, ">"),
                   ("REF", 18, "<")])
    for entry, running in ledger.running(year.start):
        table.add(dates.day_text(entry.day), K.KIND_NAMES[entry.kind],
                  amount(entry.signed, dm, style), amount(running, dm, style), entry.ref)
    for line in table.lines():
        yield line
    yield RULE
    totals = ledger.by_year().get(year.start, {})
    for kind in (K.K_CARRY_IN, K.K_ACCRUE, K.K_BOUGHT, K.K_TAKEN, K.K_EXPIRE, K.K_PAYOUT, K.K_CARRY_OUT,
                 K.K_ADJUST):
        if kind in totals:
            yield "%-14s %10s" % (K.KIND_NAMES[kind], amount(totals[kind], dm, style))
    yield "%-14s %10s" % ("BALANCE", amount(ledger.balance(year_start=year.start), dm, style))


def entitlement_note(contract, year):
    """One line telling the employee what a full year's leave is, for the head of the statement."""
    full = contract.statutory_minutes()
    return "Statutory entitlement %s (%s)" % (util.hm(full), days_text(full, contract.day_minutes))


def book_summary(book, contracts, as_of, style="hours"):
    """One line per employee: contract method, accrued, taken, balance, in the leave year holding as_of."""
    yield "HOLIDAY BALANCES AS AT %s" % dates.day_text(as_of)
    table = Table([("EMPLOYEE", 8, "<"), ("METHOD", 7, "<"), ("ACCRUED", 9, ">"), ("TAKEN", 9, ">"),
                   ("BALANCE", 9, ">"), ("CARRY", 9, ">")])
    total_balance = 0
    for led in book.ledgers():
        contract = contracts.on(led.staff, as_of) or contracts.latest(led.staff)
        if contract is None:
            table.add(led.staff, "?", "", "", util.hm(led.balance(as_of)), "")
            total_balance += led.balance(as_of)
            continue
        year = leaveyear.containing(contract, as_of)
        dm = contract.day_minutes
        accrued = sum(e.minutes for e in led.entries(kind=K.K_ACCRUE, year_start=year.start, upto=as_of))
        taken = sum(e.minutes for e in led.entries(kind=K.K_TAKEN, year_start=year.start, upto=as_of))
        carry = sum(e.minutes for e in led.entries(kind=K.K_CARRY_IN, year_start=year.start, upto=as_of))
        bal = led.balance(as_of)
        total_balance += bal
        table.add(led.staff, contract.method, amount(accrued, dm, style), amount(taken, dm, style),
                  amount(bal, dm, style), amount(carry, dm, style))
    for line in table.lines():
        yield line
    yield "TOTAL BALANCE %s" % util.hm(total_balance)


def csv_rows(book, contracts, as_of):
    """Rows for the finance extract: staff, method, year start, accrued, taken, balance (minutes)."""
    yield ("staff", "method", "year_start", "accrued", "taken", "balance")
    for led in book.ledgers():
        contract = contracts.on(led.staff, as_of) or contracts.latest(led.staff)
        if contract is None:
            continue
        year = leaveyear.containing(contract, as_of)
        accrued = sum(e.minutes for e in led.entries(kind=K.K_ACCRUE, year_start=year.start, upto=as_of))
        taken = sum(e.minutes for e in led.entries(kind=K.K_TAKEN, year_start=year.start, upto=as_of))
        yield (led.staff, contract.method, dates.day_text(year.start), accrued, taken, led.balance(as_of))


def csv_text(rows):
    """Comma separated text for rows; no quoting is needed as none of the fields can hold a comma."""
    for row in rows:
        yield ",".join(str(cell) for cell in row)


def payslip_balance_line(ledger, contract, as_of):
    """The 'holiday left' line at the foot of a payslip."""
    year = leaveyear.containing(contract, as_of)
    bal = ledger.balance(as_of, year.start) + _carried_in(ledger, year, as_of)
    return "HOLIDAY LEFT %s (%s)" % (util.hm(bal), days_text(bal, contract.day_minutes))


def _carried_in(ledger, year, as_of):
    # carried-in entries are tagged with the new year, so they are already in balance(); this exists for
    # statements produced before 2021, whose CFI rows carried the old year's tag
    return sum(e.minutes for e in ledger.entries(kind=K.K_CARRY_IN, upto=as_of)
               if e.year_start < year.start and e.day >= year.start and e.day <= year.end)


def leave_pay_statement(staff, rows):
    """Lines for the holiday pay paid in a period. ``rows`` is (LeaveTaken, pence) pairs as
    ``reference.leave_pay_lines`` gives them."""
    yield "HOLIDAY PAY  %s" % staff
    total = 0
    minutes = 0
    for taken, pence in rows:
        yield "  %s  %7s  %9s" % (dates.day_text(taken.day), util.hm(taken.minutes), util.pence_text(pence))
        total += pence
        minutes += taken.minutes
    yield "  TOTAL       %7s  %9s" % (util.hm(minutes), util.pence_text(total))


def write_statement_files(directory, book, contracts, as_of, style="hours"):
    """Write one text file per employee, 'statement_<staff>.txt', into an existing directory.

    Returns the list of paths written. Employees with no contract are skipped.
    """
    written = []
    for led in book.ledgers():
        contract = contracts.on(led.staff, as_of) or contracts.latest(led.staff)
        if contract is None:
            continue
        year = leaveyear.containing(contract, as_of)
        path = os.path.join(directory, "statement_%s.txt" % led.staff)
        with open(path, "w") as handle:
            for line in statement_lines(led, contract, year, style):
                handle.write(line + "\n")
        written.append(path)
    return written


def year_end_lines(book, contracts, year_end):
    """Closing balances, with carried and lost amounts, as found in the entries dated ``year_end``."""
    yield "YEAR END %s" % dates.day_text(year_end)
    day = year_end
    for led in book.ledgers():
        out = sum(e.minutes for e in led.entries(kind=K.K_CARRY_OUT, since=day, upto=day))
        exp = sum(e.minutes for e in led.entries(kind=K.K_EXPIRE, since=day, upto=day))
        pay = sum(e.minutes for e in led.entries(kind=K.K_PAYOUT, since=day, upto=day))
        if out or exp or pay:
            yield "%-8s carried %8s  lost %8s  paid %8s" % (
                led.staff, util.hm(out), util.hm(exp), util.hm(pay))


# Pre-2022 layout of the balances report, kept for the audit that compares year ends.
def old_balance_line(staff, accrued, taken):
    return "%s %s %s %s" % (staff.ljust(8), util.decimal_hours(accrued).rjust(8),
                            util.decimal_hours(taken).rjust(8), util.decimal_hours(accrued - taken).rjust(8))


def ageing_lines(book, as_of):
    """Unused leave by age, one line per person per year, with a flag for leave over two years old."""
    from paysuite.accrual import ledger as ledger_mod
    yield "UNUSED HOLIDAY BY YEAR AS AT %s" % dates.day_text(as_of)
    for led in book.ledgers():
        for year_start, bal in ledger_mod.ageing(led, as_of):
            flag = "  OLD" if year_start < as_of - 730 else ""
            yield "%-8s %s %10s%s" % (led.staff, dates.day_text(year_start), util.hm(bal), flag)


def year_summary_lines(ledger, contract, style="hours"):
    """One line per leave year the ledger has entries for: carried in, accrued, taken, closing."""
    dm = contract.day_minutes
    yield "%-8s %-10s %9s %9s %9s %9s" % (ledger.staff, "YEAR", "B/F", "ACCRUED", "TAKEN", "BALANCE")
    for year_start in ledger.year_starts():
        totals = ledger.by_year().get(year_start, {})
        yield "%-8s %-10s %9s %9s %9s %9s" % (
            "", dates.day_text(year_start),
            amount(totals.get(K.K_CARRY_IN, 0), dm, style),
            amount(totals.get(K.K_ACCRUE, 0), dm, style),
            amount(totals.get(K.K_TAKEN, 0), dm, style),
            amount(ledger.balance(year_start=year_start), dm, style))


def leave_card(ledger, contract, year):
    """The short card pinned up in the depot: entitlement, taken, left."""
    dm = contract.day_minutes
    taken = ledger.total_of(K.K_TAKEN, year.start)
    left = ledger.balance(year_start=year.start)
    return ["%s  %s" % (ledger.staff, leaveyear.short_label(year)),
            "ENTITLED %s" % days_text(contract.statutory_minutes(), dm),
            "TAKEN    %s" % days_text(taken, dm),
            "LEFT     %s" % days_text(left, dm)]
