"""Contribution file for Scottish Widows.

Each pay period the employer sends the provider one record per member: pensionable pay, the member's
contribution (PS-27 clause 11.2) and the employer's contribution (5% of the same band).
The member contribution is worked out here again from gross pay, as the provider's file specification
requires; it must agree with the payslip.
"""

from paysuite.core.dates import day_text

PROVIDER = "Scottish Widows"
SCHEME_REF = "SWD-PS27"
LOWER_LIMIT = 24000          # per pay period, pence
MEMBER_RATE = 5
EMPLOYER_RATE = 5
FILE_STYLE = "fixed"


class MemberRecord(object):
    def __init__(self, staff_number, pensionable, member, employer):
        self.staff_number = staff_number
        self.pensionable = pensionable
        self.member = member
        self.employer = employer


def band_pay(gross):
    if gross <= LOWER_LIMIT:
        return 0
    return gross - LOWER_LIMIT


def contribution(pay, rate):
    return (pay * rate * 2 + 100) // 200


def member_records(staff):
    records = []
    for emp in staff:
        if emp.agency:
            continue
        pay = band_pay(emp.gross)
        records.append(MemberRecord(emp.name, pay, contribution(pay, MEMBER_RATE), contribution(pay, EMPLOYER_RATE)))
    return records


def _amount(pence):
    return "%d.%02d" % (pence // 100, pence % 100)


def render(records, period_end):
    end = day_text(period_end)
    if FILE_STYLE == "csv":
        out = ["scheme,period_end,member,pensionable_pay,member_contribution,employer_contribution"]
        for rec in records:
            out.append(",".join([SCHEME_REF, end, rec.staff_number, _amount(rec.pensionable), _amount(rec.member),
                                 _amount(rec.employer)]))
        out.append("TOTAL,%s,%d,%s,%s,%s" % (end, len(records), _amount(sum(r.pensionable for r in records)),
                                             _amount(sum(r.member for r in records)),
                                             _amount(sum(r.employer for r in records))))
        return out
    out = ["H%-12s%s" % (SCHEME_REF, end.replace("-", ""))]
    for rec in records:
        out.append("D%-8s%010d%08d%08d" % (rec.staff_number, rec.pensionable, rec.member, rec.employer))
    out.append("T%06d%010d" % (len(records), sum(r.member + r.employer for r in records)))
    return out


def check_against_payslips(staff, records):
    """Staff numbers whose member contribution differs from the payslip's pension deduction."""
    by_name = dict((emp.name, emp) for emp in staff)
    return [rec.staff_number for rec in records if by_name[rec.staff_number].pension != rec.member]


def write(path, staff, period_end):
    with open(path, "w", encoding="ascii", newline="") as handle:
        handle.write("\n".join(render(member_records(staff), period_end)) + "\n")


# ------------------------------------------------------------------------- automatic enrolment
# Assessment of each worker for automatic enrolment, per pay period (fortnightly thresholds, pence).
EARNINGS_TRIGGER = 38500
LOWER_QUALIFYING = 24000
STATE_PENSION_AGE = 67
MIN_AGE = 22
POSTPONEMENT_DAYS = 0

ELIGIBLE = "eligible jobholder"
NON_ELIGIBLE = "non-eligible jobholder"
ENTITLED = "entitled worker"


def assess(age, gross):
    if age < 16 or age >= 75:
        return None
    if gross > EARNINGS_TRIGGER and MIN_AGE <= age < STATE_PENSION_AGE:
        return ELIGIBLE
    if gross > LOWER_QUALIFYING:
        return NON_ELIGIBLE
    return ENTITLED


class Membership(object):
    def __init__(self, staff_number, enrolled_on=None, opted_out_on=None, postponed_until=None):
        self.staff_number = staff_number
        self.enrolled_on = enrolled_on
        self.opted_out_on = opted_out_on
        self.postponed_until = postponed_until

    def active(self, day):
        if self.enrolled_on is None or day < self.enrolled_on:
            return False
        if self.opted_out_on is not None and day >= self.opted_out_on:
            return False
        return True


def enrolment_actions(staff, ages, memberships, day):
    """[(staff number, action)] for the period's assessment."""
    actions = []
    for emp in staff:
        if emp.agency:
            continue
        age = ages.get(emp.name)
        if age is None:
            actions.append((emp.name, "missing date of birth"))
            continue
        category = assess(age, emp.gross)
        member = memberships.get(emp.name)
        if category == ELIGIBLE and (member is None or member.enrolled_on is None):
            if member is not None and member.postponed_until is not None and day < member.postponed_until:
                continue
            actions.append((emp.name, "enrol"))
        elif category == NON_ELIGIBLE and member is None:
            actions.append((emp.name, "send opt-in notice"))
        elif category == ENTITLED and member is None:
            actions.append((emp.name, "send joining notice"))
    return actions


def opt_out_refund(contributions, opted_out_within_month):
    """Refund of member contributions when the member opts out within the opt-out month."""
    if not opted_out_within_month:
        return 0
    return sum(contributions)


def re_enrolment_due(member, day, cycle_days=1095):
    if member.opted_out_on is None:
        return False
    return day - member.opted_out_on >= cycle_days


def validate_file(lines):
    problems = []
    if not lines:
        return ["empty file"]
    if FILE_STYLE == "csv":
        for number, row in enumerate(lines[1:-1], 2):
            if row.count(",") != 5:
                problems.append("line %d: wrong number of fields" % number)
    else:
        if not lines[0].startswith("H") or not lines[-1].startswith("T"):
            problems.append("missing header or trailer record")
        for number, row in enumerate(lines[1:-1], 2):
            if not row.startswith("D") or len(row) != 35:
                problems.append("line %d: bad detail record" % number)
    return problems


# ----------------------------------------------------------------------------- salary sacrifice
SACRIFICE_NI_SAVING_PERCENT = 8


def sacrifice_view(emp):
    """What the member would save in NI if their contribution were made by salary sacrifice."""
    member = contribution(band_pay(emp.gross), MEMBER_RATE)
    return member, member * SACRIFICE_NI_SAVING_PERCENT // 100


# --------------------------------------------------------------------------- contribution history
class History(object):
    def __init__(self):
        self.rows = []

    def add(self, period_end, records):
        for rec in records:
            self.rows.append((period_end, rec.staff_number, rec.member, rec.employer))

    def member_total(self, staff_number):
        return sum(m + e for _, number, m, e in self.rows if number == staff_number)

    def periods(self):
        return sorted(set(row[0] for row in self.rows))


_SEQUENCE = [0]


def next_file_sequence():
    _SEQUENCE[0] += 1
    return _SEQUENCE[0]


def file_name(period_end):
    return "%s_%s_%04d.txt" % (SCHEME_REF, day_text(period_end).replace("-", ""), next_file_sequence())
