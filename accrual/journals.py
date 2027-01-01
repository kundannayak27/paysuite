"""Adjustment journals.

Finance holds a provision for untaken holiday (account 2210). Every movement of leave in the ledger
that is not an ordinary accrual or leave taken goes to finance as a journal: a header, double-entry
lines in pence, and the ledger moves that go with it. A journal must balance to the penny before it can
be posted; ``Journal.post`` refuses otherwise.

Valuation is at the employee's basic hourly rate with the 12% employer on-cost loaded; where the
contract does not name a grade the A1 rate is used.
"""

from paysuite.accrual import constants as K
from paysuite.accrual import util
from paysuite.core import dates
from paysuite.tables import cost_centres, grades

KIND_ACCRUAL = "ACCRUAL"
KIND_CORRECTION = "CORRECTION"
KIND_PAYOUT = "PAYOUT"
KIND_TRANSFER = "TRANSFER"
KIND_REVERSAL = "REVERSAL"

DEFAULT_CC = "8133"        # site administration, for staff with no cost centre on the contract


class JournalError(Exception):
    pass


class JournalLine(object):
    __slots__ = ("account", "cc", "debit", "credit", "staff", "narrative")

    def __init__(self, account, cc, debit, credit, staff="", narrative=""):
        self.account = account
        self.cc = cc
        self.debit = debit
        self.credit = credit
        self.staff = staff
        self.narrative = narrative

    def text(self):
        return "L|%s|%s|%d|%d|%s|%s" % (self.account, self.cc, self.debit, self.credit, self.staff,
                                          self.narrative.replace("|", "/"))


class Move(object):
    """A change to a ledger that goes with the journal."""

    __slots__ = ("staff", "kind", "minutes", "year_start")

    def __init__(self, staff, kind, minutes, year_start):
        self.staff = staff
        self.kind = kind
        self.minutes = minutes
        self.year_start = year_start


class Journal(object):
    def __init__(self, number, day, kind, narrative=""):
        self.number = number
        self.day = day
        self.kind = kind
        self.narrative = narrative
        self.lines = []
        self.moves = []
        self.posted = False

    def debit(self, account, cc, pence, staff="", narrative=""):
        if pence:
            self.lines.append(JournalLine(account, cc, pence, 0, staff, narrative))

    def credit(self, account, cc, pence, staff="", narrative=""):
        if pence:
            self.lines.append(JournalLine(account, cc, 0, pence, staff, narrative))

    def move(self, staff, kind, minutes, year_start):
        self.moves.append(Move(staff, kind, minutes, year_start))

    @property
    def total_debit(self):
        return sum(line.debit for line in self.lines)

    @property
    def total_credit(self):
        return sum(line.credit for line in self.lines)

    def is_balanced(self):
        return self.total_debit == self.total_credit

    def check(self):
        """List of problems with the journal; empty when it can be posted."""
        out = []
        if not self.lines:
            out.append("no lines")
        if not self.is_balanced():
            out.append("out of balance by %s" % util.pence_text(self.total_debit - self.total_credit))
        for line in self.lines:
            if line.cc not in cost_centres.COST_CENTRES:
                out.append("cost centre %s not on the list" % line.cc)
            if line.debit and line.credit:
                out.append("line with both sides")
            if line.debit < 0 or line.credit < 0:
                out.append("negative amount")
        return sorted(set(out))

    def post(self, book):
        """Post the moves to the ledger book. Returns the number of entries posted."""
        problems = self.check()
        if problems:
            raise JournalError("%s: %s" % (self.number, "; ".join(problems)))
        if self.posted:
            raise JournalError("%s already posted" % self.number)
        count = 0
        for mv in self.moves:
            led = book.ledger(mv.staff)
            if led.post(self.day, mv.kind, mv.minutes, mv.year_start, "J" + self.number, self.narrative):
                count += 1
        self.posted = True
        return count

    def __repr__(self):
        return "Journal(%s %s %d lines)" % (self.number, self.kind, len(self.lines))


class Sequence(object):
    """Hands out journal numbers, HJ000001 upwards."""

    def __init__(self, last=0, prefix="HJ"):
        self.last = last
        self.prefix = prefix

    def take(self):
        self.last += 1
        return "%s%06d" % (self.prefix, self.last)


# --- valuation -----------------------------------------------------------------------------------------------

def hourly_rate(contract):
    rate = contract.hourly_pence() if contract is not None else None
    return rate if rate is not None else grades.GRADE_RATES["A1"]


def provision_pence(minutes, rate_pence, on_cost=K.ON_COST_PERCENT):
    """Value of ``minutes`` of leave at an hourly rate with the on-cost added; sign follows minutes."""
    return util.round_div(minutes * rate_pence * (100 + on_cost), 60 * 100)


def cost_centre(contract):
    cc = contract.cc if contract is not None else None
    return cc if cc in cost_centres.COST_CENTRES else DEFAULT_CC


# --- the builders ------------------------------------------------------------------------------------------------

def from_accruals(number, day, results, contracts):
    """Month-end provision journal for AccrualResults: Dr expense, Cr provision, per cost centre.

    The ledger already has the accruals, so this journal has no moves.
    """
    jnl = Journal(number, day, KIND_ACCRUAL, "holiday accrual to %s" % dates.day_text(day))
    for res in results:
        if res.minutes == 0:
            continue
        contract = contracts.on(res.staff, res.last)
        value = provision_pence(res.minutes, hourly_rate(contract))
        cc = cost_centre(contract)
        jnl.debit(K.ACCOUNT_EXPENSE, cc, value, res.staff)
        jnl.credit(K.ACCOUNT_PROVISION, cc, value, res.staff)
    return squash(jnl)


def correction(number, day, staff, minutes, year_start, contract, why):
    """Put right a balance: positive minutes add leave, negative take it away."""
    jnl = Journal(number, day, KIND_CORRECTION, why)
    value = provision_pence(abs(minutes), hourly_rate(contract))
    cc = cost_centre(contract)
    if minutes >= 0:
        jnl.debit(K.ACCOUNT_EXPENSE, cc, value, staff, why)
        jnl.credit(K.ACCOUNT_PROVISION, cc, value, staff, why)
    else:
        jnl.debit(K.ACCOUNT_PROVISION, cc, value, staff, why)
        jnl.credit(K.ACCOUNT_EXPENSE, cc, value, staff, why)
    jnl.move(staff, K.K_ADJUST, minutes, year_start)
    return jnl


def payout(number, day, staff, minutes, year_start, contract, pay_pence=None):
    """Leave paid out on leaving. ``pay_pence`` is the gross actually paid (from the reference period);
    when it is not given the provision value is used. Any difference goes to expense."""
    jnl = Journal(number, day, KIND_PAYOUT, "holiday paid on leaving")
    cc = cost_centre(contract)
    held = provision_pence(minutes, hourly_rate(contract))
    paid = held if pay_pence is None else pay_pence
    jnl.debit(K.ACCOUNT_PROVISION, cc, held, staff)
    if paid > held:
        jnl.debit(K.ACCOUNT_EXPENSE, cc, paid - held, staff, "paid above provision")
    elif paid < held:
        jnl.credit(K.ACCOUNT_EXPENSE, cc, held - paid, staff, "paid below provision")
    jnl.credit(K.ACCOUNT_PAYOUT, cc, paid, staff)
    jnl.move(staff, K.K_PAYOUT, minutes, year_start)
    return jnl


def transfer(number, day, from_staff, to_staff, minutes, year_start, contracts):
    """Move leave from one employee to another (a booking made on the wrong person)."""
    jnl = Journal(number, day, KIND_TRANSFER, "transfer %s to %s" % (from_staff, to_staff))
    a = contracts.on(from_staff, day)
    b = contracts.on(to_staff, day)
    value_a = provision_pence(minutes, hourly_rate(a))
    value_b = provision_pence(minutes, hourly_rate(b))
    jnl.debit(K.ACCOUNT_PROVISION, cost_centre(a), value_a, from_staff)
    jnl.credit(K.ACCOUNT_PROVISION, cost_centre(b), value_b, to_staff)
    diff = value_b - value_a
    if diff > 0:
        jnl.debit(K.ACCOUNT_EXPENSE, cost_centre(b), diff, to_staff, "rate difference")
    elif diff < 0:
        jnl.credit(K.ACCOUNT_EXPENSE, cost_centre(b), -diff, to_staff, "rate difference")
    jnl.move(from_staff, K.K_ADJUST, -minutes, year_start)
    jnl.move(to_staff, K.K_ADJUST, minutes, year_start)
    return jnl


def reversal(number, day, original):
    """The mirror image of a journal: debits and credits swapped, ledger moves negated."""
    jnl = Journal(number, day, KIND_REVERSAL, "reversal of %s" % original.number)
    for line in original.lines:
        jnl.lines.append(JournalLine(line.account, line.cc, line.credit, line.debit, line.staff,
                                     "rev " + line.narrative))
    for mv in original.moves:
        # a PAY entry is put back with a positive ADJ; ADJ itself is negated
        if mv.kind == K.K_ADJUST:
            jnl.move(mv.staff, K.K_ADJUST, -mv.minutes, mv.year_start)
        else:
            jnl.move(mv.staff, K.K_ADJUST, mv.minutes, mv.year_start)
    return jnl


# --- tidying and reading --------------------------------------------------------------------------------------------

def squash(jnl):
    """Merge lines with the same account, cost centre and side, dropping the staff number.

    Month-end journals would otherwise have one pair of lines per employee."""
    merged = {}
    order = []
    for line in jnl.lines:
        key = (line.account, line.cc, line.debit > 0)
        if key not in merged:
            merged[key] = JournalLine(line.account, line.cc, 0, 0)
            order.append(key)
        merged[key].debit += line.debit
        merged[key].credit += line.credit
    jnl.lines = [merged[k] for k in sorted(order)]
    return jnl


def consolidate(journals):
    """Yield (account, cost centre, debit, credit) summed over journals, sorted."""
    totals = {}
    for jnl in journals:
        for line in jnl.lines:
            d, c = totals.get((line.account, line.cc), (0, 0))
            totals[(line.account, line.cc)] = (d + line.debit, c + line.credit)
    for key in sorted(totals):
        yield key[0], key[1], totals[key][0], totals[key][1]


def render(jnl):
    yield "JOURNAL %s  %s  %s" % (jnl.number, dates.day_text(jnl.day), jnl.kind)
    if jnl.narrative:
        yield "  %s" % jnl.narrative
    yield "  %-6s %-5s %12s %12s" % ("ACCT", "CC", "DEBIT", "CREDIT")
    for line in jnl.lines:
        yield "  %-6s %-5s %12s %12s" % (line.account, line.cc,
                                         util.pence_text(line.debit) if line.debit else "",
                                         util.pence_text(line.credit) if line.credit else "")
    yield "  %-12s %12s %12s" % ("TOTAL", util.pence_text(jnl.total_debit), util.pence_text(jnl.total_credit))


def dump(jnl):
    """Text form of a journal (the finance upload format)."""
    yield "J|%s|%s|%s|%s" % (jnl.number, dates.day_text(jnl.day), jnl.kind, jnl.narrative.replace("|", "/"))
    for line in jnl.lines:
        yield line.text()
    for mv in jnl.moves:
        yield "M|%s|%s|%d|%s" % (mv.staff, mv.kind, mv.minutes, dates.day_text(mv.year_start))


def parse(lines):
    """Journals from text written by ``dump``. Raises JournalError on a line it cannot read."""
    out = []
    current = None
    for number, text in enumerate(lines, 1):
        text = text.rstrip("\n")
        if not text:
            continue
        parts = text.split("|")
        try:
            if parts[0] == "J":
                current = Journal(parts[1], util.day_from_text(parts[2]), parts[3], parts[4])
                out.append(current)
            elif parts[0] == "L" and current is not None:
                current.lines.append(JournalLine(parts[1], parts[2], int(parts[3]), int(parts[4]),
                                                 parts[5], parts[6]))
            elif parts[0] == "M" and current is not None:
                current.move(parts[1], parts[2], int(parts[3]), util.day_from_text(parts[4]))
            else:
                raise JournalError("line %d: unexpected record" % number)
        except (IndexError, ValueError):
            raise JournalError("line %d: cannot read %r" % (number, text))
    return out


def write_file(path, journals):
    """Write journals to a file in the upload format. Only runs when called."""
    with open(path, "w") as handle:
        for jnl in journals:
            for line in dump(jnl):
                handle.write(line + "\n")
    return len(journals)


def month_end(sequence, day, results, contracts, book=None):
    """The month-end set of journals: the provision journal for ``results`` and, when a ledger book is
    given, a correction journal for each person whose ledger went below zero in the month (leave taken
    in advance is written off against expense rather than left as a negative provision)."""
    out = [from_accruals(sequence.take(), day, results, contracts)]
    if book is None:
        return out
    for led in book.ledgers():
        bal = led.balance(upto=day)
        if bal >= 0:
            continue
        contract = contracts.on(led.staff, day) or contracts.latest(led.staff)
        years = led.year_starts()
        year_start = years[-1] if years else day
        jnl = correction(sequence.take(), day, led.staff, -bal, year_start, contract,
                         "leave taken in advance")
        out.append(jnl)
    return out


def summary_lines(journals):
    """One line per journal plus a trailer: number, kind, total, balanced?"""
    count = 0
    grand = 0
    for jnl in journals:
        count += 1
        grand += jnl.total_debit
        yield "%s %-10s %12s %s" % (jnl.number, jnl.kind, util.pence_text(jnl.total_debit),
                                    "ok" if jnl.is_balanced() else "OUT")
    yield "%d journals, %s" % (count, util.pence_text(grand))
