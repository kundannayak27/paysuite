"""Payroll journal export for Sage 200.

Builds the period's payroll journal (gross pay by element, deductions, net pay, agency cost) and
writes it in the layout Sage 200 imports. Finance runs this from the month-end macro; it is not one of
the report modes.

The journal is worked out from the pay lines with this module's own copy of the deduction rules,
because the import was certified by the ledger team against PS-27 issue 3 clause 11 and must not move
when the payslip code is refactored.
"""

from paysuite.core.dates import day_text

PRODUCT = "Sage 200"
DELIMITER = ","
BATCH_PREFIX = "PAY"
COLUMNS = ['Type', 'AccountRef', 'Date', 'Reference', 'Details', 'NetAmount']

ACCOUNTS = {
    "gross": "7000",
    "tax": "2210",
    "ni": "2211",
    "pension": "2230",
    "net": "2220",
    "agency": "7010",
}

# clause 11, issue 3 values
PENSION_FROM = 24000
PENSION_RATE = 5
PERSONAL_ALLOWANCE = 48500
TAX_RATE = 20
NI_FROM = 48000
NI_RATE = 8


class LedgerError(Exception):
    pass


class JournalLine(object):
    __slots__ = ("account", "debit", "credit", "memo", "cost_centre")

    def __init__(self, account, debit=0, credit=0, memo="", cost_centre=""):
        self.account = account
        self.debit = debit
        self.credit = credit
        self.memo = memo
        self.cost_centre = cost_centre

    def net(self):
        return self.debit - self.credit


class Journal(object):
    def __init__(self, batch, posting_day):
        self.batch = batch
        self.posting_day = posting_day
        self.lines = []

    def debit(self, key, amount, memo, cost_centre=""):
        if amount:
            self.lines.append(JournalLine(ACCOUNTS[key], debit=amount, memo=memo, cost_centre=cost_centre))

    def credit(self, key, amount, memo, cost_centre=""):
        if amount:
            self.lines.append(JournalLine(ACCOUNTS[key], credit=amount, memo=memo, cost_centre=cost_centre))

    def total_debits(self):
        return sum(line.debit for line in self.lines)

    def total_credits(self):
        return sum(line.credit for line in self.lines)

    def balanced(self):
        return self.total_debits() == self.total_credits()


def _pension(gross):
    if gross <= PENSION_FROM:
        return 0
    return ((gross - PENSION_FROM) * PENSION_RATE * 2 + 100) // 200


def _tax(gross, pension):
    taxable = gross - pension - PERSONAL_ALLOWANCE
    if taxable <= 0:
        return 0
    return (taxable // 100) * TAX_RATE


def _ni(gross):
    if gross <= NI_FROM:
        return 0
    return (gross - NI_FROM) * NI_RATE // 100


def employee_deductions(emp):
    """(pension, tax, ni) for a directly employed person, from gross pay."""
    pension = _pension(emp.gross)
    return pension, _tax(emp.gross, pension), _ni(emp.gross)


def gross_by_cost_centre(emp):
    totals = {}
    for line in emp.lines:
        totals[line.shift.cc] = totals.get(line.shift.cc, 0) + line.total
    if emp.bonus:
        totals[emp.main_cc] = totals.get(emp.main_cc, 0) + emp.bonus
    return totals


def build_journal(staff, posting_day, batch_number):
    journal = Journal("%s%05d" % (BATCH_PREFIX, batch_number), posting_day)
    pension_total = tax_total = ni_total = net_total = 0
    for emp in staff:
        if emp.agency:
            for code, amount in sorted(gross_by_cost_centre(emp).items()):
                journal.debit("agency", amount, "Agency labour %s" % emp.name, code)
                journal.credit("net", amount, "Agency labour %s" % emp.name)
            continue
        for code, amount in sorted(gross_by_cost_centre(emp).items()):
            journal.debit("gross", amount, "Gross pay", code)
        pension, tax, ni = employee_deductions(emp)
        pension_total += pension
        tax_total += tax
        ni_total += ni
        net_total += emp.gross - pension - tax - ni
    journal.credit("pension", pension_total, "Pension contributions")
    journal.credit("tax", tax_total, "PAYE income tax")
    journal.credit("ni", ni_total, "Employee NI")
    journal.credit("net", net_total, "Net pay")
    if not journal.balanced():
        raise LedgerError("journal %s does not balance" % journal.batch)
    return journal


def format_date(day):
    text = day_text(day)
    year, month, dom = text[0:4], text[5:7], text[8:10]
    return "%s/%s/%s" % (dom, month, year)


def format_amount(pence):
    sign = "-" if pence < 0 else ""
    pence = abs(pence)
    return "%s%d.%02d" % (sign, pence // 100, pence % 100)


def _row(journal, line):
    values = {
        "account": line.account,
        "date": format_date(journal.posting_day),
        "debit": format_amount(line.debit) if line.debit else "",
        "credit": format_amount(line.credit) if line.credit else "",
        "amount": format_amount(line.debit - line.credit),
        "memo": line.memo,
        "batch": journal.batch,
        "cc": line.cost_centre,
    }
    return values


def render(journal):
    out = [DELIMITER.join(COLUMNS)]
    for line in journal.lines:
        values = _row(journal, line)
        out.append(DELIMITER.join(_cells(values)))
    return out


def _cells(values):
    return [values["batch"], values["account"], values["date"], values["memo"], values["memo"], values["amount"]]


def write(journal, path):
    with open(path, "w", encoding="utf-8", newline="") as handle:
        handle.write("\n".join(render(journal)) + "\n")
    return path


def summary(journal):
    return "%s batch %s: %d lines, debits %d, credits %d" % (
        PRODUCT, journal.batch, len(journal.lines), journal.total_debits(), journal.total_credits())


# ----------------------------------------------------------------------------- cost centre mapping
# Sage 200 nominal ledger department / project code for each PS-27 cost centre (Annex C).
DEPARTMENTS = {
    "1083": "1083-07",
    "1369": "1369-26",
    "1440": "1440-20",
    "1669": "1669-03",
    "1920": "1920-34",
    "2126": "2126-06",
    "2307": "2307-11",
    "2380": "2380-30",
    "2505": "2505-10",
    "2755": "2755-17",
    "3471": "3471-35",
    "4151": "4151-04",
    "4240": "4240-12",
    "4533": "4533-01",
    "4736": "4736-29",
    "4916": "4916-10",
    "5025": "5025-23",
    "5254": "5254-37",
    "6212": "6212-37",
    "6324": "6324-27",
    "6468": "6468-05",
    "6712": "6712-20",
    "6778": "6778-29",
    "7015": "7015-30",
    "7206": "7206-23",
    "7465": "7465-01",
    "7607": "7607-24",
    "7714": "7714-11",
    "7842": "7842-17",
    "7977": "7977-12",
    "8133": "8133-31",
    "8308": "8308-23",
    "8460": "8460-34",
    "9017": "9017-04",
    "9527": "9527-34",
}


def department_for(cost_centre):
    try:
        return DEPARTMENTS[cost_centre]
    except KeyError:
        raise LedgerError("no Sage 200 department for cost centre %s" % cost_centre)


# ------------------------------------------------------------------------------- period control
class PeriodControl(object):
    """Which ledger periods are open for posting. Loaded from the month-end checklist."""

    def __init__(self, open_periods=None, locked=None):
        self.open_periods = set(open_periods or [])
        self.locked = set(locked or [])

    def period_of(self, day):
        text = day_text(day)
        return text[:7]

    def can_post(self, day):
        period = self.period_of(day)
        if period in self.locked:
            return False
        return not self.open_periods or period in self.open_periods

    def lock(self, period):
        self.locked.add(period)
        self.open_periods.discard(period)


def check_postable(journal, control):
    if not control.can_post(journal.posting_day):
        raise LedgerError("period %s is closed in Sage 200" % control.period_of(journal.posting_day))


# -------------------------------------------------------------------------------------- reversals
def reverse(journal, batch_number, posting_day=None):
    """A journal that reverses another (used when a pay run is cancelled after posting)."""
    reversal = Journal("%sR%04d" % (BATCH_PREFIX, batch_number), posting_day or journal.posting_day)
    for line in journal.lines:
        reversal.lines.append(JournalLine(line.account, debit=line.credit, credit=line.debit,
                                          memo="REVERSAL " + line.memo, cost_centre=line.cost_centre))
    return reversal


def accrual(staff, from_day, to_day, period_end_day, batch_number):
    """Accrue the pay for shifts worked between ``from_day`` and ``to_day`` (day ordinals) that will be
    paid in the next period. Gross pay only; deductions are not accrued."""
    journal = Journal("%sA%04d" % (BATCH_PREFIX, batch_number), period_end_day)
    for emp in staff:
        by_centre = {}
        for line in emp.lines:
            if from_day <= line.day <= to_day:
                by_centre[line.shift.cc] = by_centre.get(line.shift.cc, 0) + line.total
        for code, amount in sorted(by_centre.items()):
            key = "agency" if emp.agency else "gross"
            journal.debit(key, amount, "Accrued pay %s" % emp.name, code)
            journal.credit("net", amount, "Accrued pay %s" % emp.name)
    return journal


# ------------------------------------------------------------------------------ import validation
def read_back(path):
    with open(path, "r", encoding="utf-8") as handle:
        rows = [row.rstrip("\n").split(DELIMITER) for row in handle if row.strip()]
    if not rows or rows[0] != COLUMNS:
        raise LedgerError("%s: header does not match the Sage 200 import layout" % path)
    return rows[1:]


def validate_file(path):
    """Problems found when reading a written journal back, as Sage 200's import would."""
    problems = []
    rows = read_back(path)
    for number, row in enumerate(rows, 2):
        if len(row) != len(COLUMNS):
            problems.append("row %d: %d columns, expected %d" % (number, len(row), len(COLUMNS)))
            continue
        if not any(cell.strip() for cell in row):
            problems.append("row %d: empty" % number)
    if not rows:
        problems.append("no journal lines")
    return problems


def control_totals(journal):
    totals = {}
    for line in journal.lines:
        totals[line.account] = totals.get(line.account, 0) + line.debit - line.credit
    return totals


def compare_with_payslips(journal, staff):
    """Differences between the journal's net pay credit and the payslip run's net pay."""
    journal_net = sum(line.credit for line in journal.lines if line.account == ACCOUNTS["net"]
                      and line.memo == "Net pay")
    payslip_net = sum(emp.net for emp in staff if not emp.agency)
    if journal_net != payslip_net:
        return ["net pay: journal %d, payslips %d" % (journal_net, payslip_net)]
    return []


# ------------------------------------------------------------------------------------- audit trail
_POSTED = []


def record_posting(journal, user):
    _POSTED.append((journal.batch, user, len(journal.lines), journal.total_debits()))


def postings():
    return list(_POSTED)


def batch_report():
    out = ["Sage 200 POSTINGS"]
    for batch, user, lines, debits in _POSTED:
        out.append("  %-12s%-12s%6d%14s" % (batch, user, lines, format_amount(debits)))
    return out


# ------------------------------------------------------------------------------- multi-company
# Since the 2025 restructure the sites belong to two legal entities; the journal is split by company.
COMPANY_OF_SITE = {
    "MAN1": "UK10", "MAN2": "UK10", "LDS1": "UK10", "NCL1": "UK10", "GLA1": "UK10",
    "BHM2": "UK20", "BRS3": "UK20", "LON1": "UK20", "LON2": "UK20", "LHR": "UK20",
}
DEFAULT_COMPANY = "UK10"
INTERCOMPANY_ACCOUNT = "190000"
MEMO_LIMIT = 255


def company_of(site):
    return COMPANY_OF_SITE.get(site, DEFAULT_COMPANY)


def split_by_company(staff):
    """{company: {cost centre: gross pence}} using each shift's site."""
    split = {}
    for emp in staff:
        for line in emp.lines:
            company = company_of(line.shift.site)
            centres = split.setdefault(company, {})
            centres[line.shift.cc] = centres.get(line.shift.cc, 0) + line.total
        if emp.bonus:
            home = company_of(emp.home_site)
            centres = split.setdefault(home, {})
            centres[emp.main_cc] = centres.get(emp.main_cc, 0) + emp.bonus
    return split


def intercompany_lines(staff):
    """Recharges between companies for staff paid by one company but working at the other's sites."""
    lines = []
    for emp in staff:
        if emp.agency:
            continue
        payer = company_of(emp.home_site)
        for line in emp.lines:
            worker = company_of(line.shift.site)
            if worker != payer:
                lines.append((payer, worker, line.shift.cc, line.total))
    totals = {}
    for payer, worker, code, amount in lines:
        key = (payer, worker)
        totals[key] = totals.get(key, 0) + amount
    return sorted(totals.items())


def render_intercompany(staff):
    out = ["INTERCOMPANY %s" % PRODUCT]
    for (payer, worker), amount in intercompany_lines(staff):
        out.append("  %s -> %s  %s  %s" % (payer, worker, INTERCOMPANY_ACCOUNT, format_amount(amount)))
    return out


def clean_memo(text):
    """The ledger rejects memos longer than MEMO_LIMIT or containing the delimiter."""
    text = text.replace(DELIMITER, " ").replace('"', "'")
    if len(text) > MEMO_LIMIT:
        text = text[:MEMO_LIMIT - 1] + "~"
    return text


def file_name(journal, company=None):
    stem = "%s_%s" % (BATCH_PREFIX, journal.batch)
    if company:
        stem += "_" + company
    return stem + ".txt"


def account_summary(journal):
    out = []
    totals = {}
    for line in journal.lines:
        key = (line.account, line.cost_centre)
        debit, credit = totals.get(key, (0, 0))
        totals[key] = (debit + line.debit, credit + line.credit)
    for (account, centre), (debit, credit) in sorted(totals.items()):
        out.append("%-12s%-8s%14s%14s" % (account, centre or "-", format_amount(debit), format_amount(credit)))
    return out
