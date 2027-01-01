"""PS-27 issue 2 implementation (paysuite 5.2): The pay engine: works out every pay element of every shift of one employee (PS-27 clauses 5 to 11).

DEPRECATED -- kept for re-running issue 2 periods (back pay, audit requests). Imported by
``compat.v2`` so that ``paysuite.compat.v2.run_issue2`` keeps working. Do not change: the outputs must
match the archived issue 2 reports.

Originally calc.engine.
"""


from paysuite import settings
from paysuite.calc import agency as agency_rules
from paysuite.calc import extended, shiftpay
from paysuite.compat.v2 import attendance, deductions, holiday
from paysuite.compat.v2.overtime import OvertimeTracker
from paysuite.compat.v2.rest import RestTracker
from paysuite.compat import issue2, migrated
from paysuite.core import dates, ytd_store
from paysuite.core.records import EmployeePay, PayLine
from paysuite.premiums import allowances
from paysuite.compat.v2 import callin, night
from paysuite.tables import grades


def paid_minutes(shift):
    """Paid minutes and whether the minimum break was imposed (clause 5.4)."""
    if extended.is_extended(shift):
        return extended.paid_minutes(shift)
    cfg = settings.SETTINGS
    deducted = shift.break_min
    no_break = shift.elapsed > cfg.min_break_after and deducted < cfg.min_break
    if no_break:
        deducted = cfg.min_break
    return shift.elapsed - deducted, no_break


def shift_rate(shift, paid_before):
    """Hourly rate in pence for a shift: grade rate (trainee rule applied) plus location allowance."""
    cfg = settings.SETTINGS
    grade = issue2.canonical_grade(shift.grade)
    base = grades.hourly_rate(grade)
    if grade == grades.TRAINEE_GRADE and paid_before >= cfg.trainee_limit:
        base = grades.hourly_rate(grades.TRAINEE_GRADUATES_TO)
    return base + allowances.location_allowance(shift.site)


class EmployeeCalculator(object):
    def __init__(self, name):
        self.name = name
        self.agency = agency_rules.is_agency(name)
        self.migrated = migrated.is_migrated(name)
        self.overtime = migrated.MigratedOvertime() if self.migrated else OvertimeTracker()
        self.streak = attendance.StreakCounter()
        self.rest = RestTracker(self.agency, ytd_store.rest_premiums_to_date(name))
        self.paid_so_far = 0

    def pay_shift(self, shift):
        line = PayLine(shift)
        line.paid, line.no_break = paid_minutes(shift)
        rate = shift_rate(shift, self.paid_so_far)
        line.day = dates.day_of(shift.start)
        self.streak.add(line.day)
        overtime = self.overtime.add_shift(line.day, line.paid)
        line.seventh = self.streak.is_seventh()
        if line.seventh:
            overtime = line.paid
        if grades.is_exempt(shift.grade):
            overtime = 0
        line.overtime = overtime
        line.regular = line.paid - overtime
        kind = holiday.holiday_kind(shift.start_day_text)
        if kind is None:
            if self.migrated:
                migrated.normal_day_pay(line, rate, self.agency)
            else:
                shiftpay.normal_day_pay(line, rate, self.agency)
        else:
            holiday.holiday_pay(line, rate, kind)
        night.apply(line, rate)
        line.allowance = allowances.flat_allowances(shift, line.paid)
        callin.apply(line, rate)
        line.rest_pay = self.rest.premium(shift.start, line.day)
        self.rest.record(shift.end, line.day)
        self.paid_so_far += line.paid
        return line


def _busiest(totals):
    """Key with the most minutes; ties go to the smallest key."""
    return min(totals, key=lambda k: (-totals[k], k))


def pay_employee(name, shifts):
    """EmployeePay for one employee's merged shifts (time order)."""
    calc = EmployeeCalculator(name)
    emp = EmployeePay(name, calc.agency)
    for shift in shifts:
        emp.lines.append(calc.pay_shift(shift))
    emp.bonus = attendance.attendance_bonus(emp.lines, emp.agency)
    emp.gross = sum(line.total for line in emp.lines) + emp.bonus
    if agency_rules.has_deductions(emp.agency):
        deductions.apply(emp)
    by_cc = {}
    by_site = {}
    for line in emp.lines:
        by_cc[line.shift.cc] = by_cc.get(line.shift.cc, 0) + line.paid
        by_site[line.shift.site] = by_site.get(line.shift.site, 0) + line.paid
    emp.main_cc = _busiest(by_cc)
    emp.home_site = _busiest(by_site)
    emp.grade = emp.lines[-1].shift.grade
    return emp
