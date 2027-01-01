"""Tax code handling (simplified).

A tax code is parsed into a small record: the number, the suffix letter and the basis.  We do
not carry the full set of Scottish and Welsh prefixes through the rate bands -- the suite taxes
at one rate (20% over the period threshold, whole pounds, see ``suite_period_tax``) -- but the
code itself still has to be carried on the submission correctly, so the parser is strict.

Basis:
    cumulative   tax is worked on year to date pay, the normal case
    week1month1  emergency basis; each period stands alone, no catch-up (the 'W1' / 'M1' marker)
"""

from paysuite.returns.periods import periods_in_year
from datetime import date
from paysuite.core.dates import day_text


SUITE_TAX_THRESHOLD = 48500      # pence per pay period: 485.00
SUITE_TAX_RATE_PERCENT = 20
EMERGENCY_CODE = "1257L"
EMERGENCY_NUMBER = 1257

LETTER_SUFFIXES = ("L", "M", "N", "T", "P", "V", "Y")
FLAT_CODES = ("BR", "D0", "D1", "NT", "0T")
SCOTTISH_PREFIX = "S"
WELSH_PREFIX = "C"


class TaxCode(object):
    __slots__ = ("raw", "prefix", "number", "suffix", "basis", "flat")

    def __init__(self, raw, prefix, number, suffix, basis, flat):
        self.raw = raw
        self.prefix = prefix
        self.number = number
        self.suffix = suffix
        self.basis = basis
        self.flat = flat

    @property
    def cumulative(self):
        return self.basis == "cumulative"

    def code_text(self):
        """The code as it goes on the submission: without the basis marker."""
        if self.flat is not None:
            return self.prefix + self.flat
        return "%s%d%s" % (self.prefix, self.number, self.suffix)

    def __repr__(self):
        return "TaxCode(%s %s)" % (self.code_text(), self.basis)


def parse_code(raw):
    """Parse a code such as '1257L', 'S1257L', 'BR', '1257L W1', 'K475 M1'.

    Raises ValueError when the text cannot be a code.
    """
    if raw is None:
        raise ValueError("no tax code")
    text = raw.strip().upper()
    if not text:
        raise ValueError("empty tax code")
    basis = "cumulative"
    words = text.split()
    if len(words) == 2:
        marker = words[1]
        if marker in ("W1", "M1", "X"):
            basis = "week1month1"
        else:
            raise ValueError("bad basis marker %r" % marker)
        text = words[0]
    elif len(words) > 2:
        raise ValueError("too many parts in tax code")
    elif text.endswith("W1") or text.endswith("M1"):
        # '1257LW1' written without a space, seen on old P6 notices
        if len(text) > 4 and text[-3] != "0":
            basis = "week1month1"
            text = text[:-2]
    prefix = ""
    body = text
    if body[:1] in (SCOTTISH_PREFIX, WELSH_PREFIX) and body[1:] != "":
        if body[1:] in FLAT_CODES or body[1].isdigit() or body[1] == "K":
            prefix = body[0]
            body = body[1:]
    if body in FLAT_CODES:
        return TaxCode(raw, prefix, 0, "", basis, body)
    k_code = False
    if body.startswith("K"):
        k_code = True
        body = body[1:]
    digits = ""
    for ch in body:
        if ch.isdigit():
            digits += ch
        else:
            break
    suffix = body[len(digits):]
    if not digits or len(digits) > 4:
        raise ValueError("bad tax code number in %r" % raw)
    if k_code:
        if suffix != "":
            raise ValueError("K code takes no letter")
        return TaxCode(raw, prefix + "K", int(digits), "", basis, None)
    if suffix not in LETTER_SUFFIXES:
        raise ValueError("bad tax code letter in %r" % raw)
    return TaxCode(raw, prefix, int(digits), suffix, basis, None)


def allowance_pence(code):
    """Annual free pay in pence implied by a code.  K codes are negative (extra pay to tax)."""
    if code.flat is not None:
        return 0
    base = code.number * 1000 + 900   # the code number is tenths of the allowance, plus 9
    if code.prefix.endswith("K"):
        return -(code.number * 1000 + 900) * 100 // 100
    return base * 100 // 100


def free_pay_for_period(code, frequency, period_no, annual_pence_override=None):
    """Free pay in pence for one period (cumulative: up to and including ``period_no``).

    Worked as in the old P11 tables: annual allowance, divided by the number of periods, with
    the rounding left until the cumulative figure is taken so that periods add up to the year.
    """
    n = periods_in_year(frequency)
    annual = allowance_pence(code) if annual_pence_override is None else annual_pence_override
    if code.cumulative:
        return (annual * period_no + n // 2) // n
    return (annual + n // 2) // n


def week1_basis_flag(code):
    """The 'Week1Month1' element is written only for emergency-basis codes."""
    return not code.cumulative


def suite_period_tax(taxable_gross):
    """Tax for one period by the suite's rule: 20% of whole pounds over 485.00.

    Pay is in pence; the excess is dropped to whole pounds before the rate is applied (the
    rule that is on every payslip).
    """
    excess = taxable_gross - SUITE_TAX_THRESHOLD
    if excess <= 0:
        return 0
    pounds = excess // 100
    return pounds * SUITE_TAX_RATE_PERCENT


def coded_cumulative_tax(code, frequency, period_no, ytd_taxable, rate_percent=20):
    """Tax due to date for a cumulative code (simplified: one rate).

    Returns pence, never negative -- a refund is dealt with by the payroll, not here.
    """
    if code.flat is not None:
        if code.flat == "NT":
            return 0
        if code.flat == "0T":
            return ytd_taxable // 100 * rate_percent
        if code.flat == "BR":
            return ytd_taxable // 100 * rate_percent
        if code.flat == "D0":
            return ytd_taxable // 100 * 40
        return ytd_taxable // 100 * 45
    free = free_pay_for_period(code, frequency, period_no)
    if code.prefix.endswith("K"):
        free = -free if free > 0 else free
    taxable = ytd_taxable - free
    if taxable <= 0:
        return 0
    return taxable // 100 * rate_percent


def tax_this_period(code, frequency, period_no, ytd_taxable_before, this_taxable, tax_paid_before):
    """Tax for the period under the code's basis.

    Cumulative: tax on the year to date less tax already paid.  Week1/Month1: this period on its
    own against one period's free pay.
    """
    if code.cumulative:
        due = coded_cumulative_tax(code, frequency, period_no, ytd_taxable_before + this_taxable)
        return due - tax_paid_before
    n = periods_in_year(frequency)
    annual = allowance_pence(code)
    free = (annual + n // 2) // n
    taxable = this_taxable - free
    if taxable <= 0:
        return 0
    return taxable // 100 * 20


def describe(code):
    if code.flat:
        return "flat rate code %s" % code.flat
    kind = "cumulative" if code.cumulative else "week 1 / month 1"
    return "%s, %s" % (code.code_text(), kind)


def default_code_for_starter(statement):
    """Starter statement letter (A, B, C) -> code and basis.

    A: first job this tax year, no benefits: emergency code, cumulative.
    B: only job now but had other pay this year: emergency, week1/month1 not used (B is cumulative on BR).
    C: has other job or pension: BR.
    """
    st = (statement or "").strip().upper()
    if st == "A":
        return parse_code(EMERGENCY_CODE)
    if st == "B":
        return parse_code(EMERGENCY_CODE + " W1")
    if st == "C":
        return parse_code("BR")
    raise ValueError("unknown starter statement %r" % statement)


def same_code(a, b):
    return a.code_text() == b.code_text() and a.basis == b.basis


def code_changed(old_raw, new_raw):
    """True when a P9 style change should be flagged on the next submission."""
    if old_raw is None:
        return new_raw is not None
    return not same_code(parse_code(old_raw), parse_code(new_raw))


# ======================================================================
# (formerly nicats.py)
# National Insurance category letters.
#
# The suite itself charges one flat NI rule, but the submission must carry the right letter for
# each person.  The letter depends on age at the pay date and a few markers on the master:
#
#     A   standard
#     B   married women's reduced rate (frozen to existing claimants; kept for old records)
#     C   state pension age reached, no employee NI
#     H   apprentice under 25
#     M   under 21
#     Z   under 21, deferred (not used here)
#     X   not liable (under 16)
#     J   deferred (second job); needs a certificate
#
# ``category_for`` works from a birth date text (ISO) and returns the letter.  Age is whole years
# at the pay date.  State pension age is held as a flat 66, which is not right for everyone born
# before 1960 -- see the TODO in ``state_pension_age``.
# ======================================================================

TABLE = [
    # (max age exclusive, letter, applies to)
    (16, "X", "any"),
    (21, "M", "any"),
]

APPRENTICE_GRADES = ("TR",)
PENSION_AGE = 66
REDUCED_RATE_FLAG = "B"


def age_on(birth_text, day):
    """Whole years of age on ``day`` (ordinal)."""
    y, m, d = (int(x) for x in birth_text.split("-"))
    on = date.fromordinal(day)
    years = on.year - y
    if (on.month, on.day) < (m, d):
        years -= 1
    return years


def state_pension_age(birth_text):
    # TODO: ages 60-66 for women born before 1953 and the staged rise to 66, 67: needs the table
    return PENSION_AGE


def category_for(birth_text, pay_day, grade=None, deferred=False, reduced_rate=False):
    """NI letter for a person on a pay date."""
    if deferred:
        return "J"
    if not birth_text:
        return "A"
    age = age_on(birth_text, pay_day)
    if age >= state_pension_age(birth_text):
        return "C"
    if grade in APPRENTICE_GRADES and age < 25:
        return "H"
    for limit, letter, _ in TABLE:
        if age < limit:
            return letter
    if reduced_rate:
        return REDUCED_RATE_FLAG
    return "A"


def assign(master, pay_day, grade_of=None):
    """Set ni_letter on every EmployeeRecord in a master.  Returns {letter: count}."""
    counts = {}
    for staff, rec in master.items():
        grade = grade_of(staff) if grade_of else None
        rec.ni_letter = category_for(rec.birth_date, pay_day, grade)
        counts[rec.ni_letter] = counts.get(rec.ni_letter, 0) + 1
    return counts


def birthday_in_period(birth_text, start_day, end_day):
    """True when an employee has a birthday in the period (a letter may change mid-period)."""
    if not birth_text:
        return False
    _, m, d = (int(x) for x in birth_text.split("-"))
    for year in (date.fromordinal(start_day).year, date.fromordinal(end_day).year):
        try:
            bd = date(year, m, d).toordinal()
        except ValueError:
            bd = date(year, 3, 1).toordinal()    # 29 February: counted as 1 March
        if start_day <= bd <= end_day:
            return True
    return False


def letter_changes(master, start_day, end_day):
    """Staff whose category differs between the start and end of the period."""
    changed = []
    for staff, rec in sorted(master.items()):
        a = category_for(rec.birth_date, start_day)
        b = category_for(rec.birth_date, end_day)
        if a != b:
            changed.append((staff, a, b, day_text(end_day)))
    return changed
