"""Explain-my-pay breakdowns for the payroll helpdesk.

When somebody queries their payslip the helpdesk runs ``tools/helpdesk.py explain`` on the timesheet and
reads out this breakdown: for every shift, how the paid minutes were arrived at and what each element
paid. The breakdown is worked out here step by step, the way the helpdesk explains it, rather than
taken from the pay engine, so that every intermediate figure can be shown.

It is not used by any report. If the helpdesk breakdown and the payslip disagree, the payslip is right
and this module needs fixing.
"""

from paysuite import settings
from paysuite.calc import agency as agency_rules
from paysuite.core import calendar_uk, dates, timefmt
from paysuite.core.money import money
from paysuite.tables import grades, sites


class Step(object):
    """One line of an explanation."""

    def __init__(self, label, minutes=None, amount=None, note=""):
        self.label = label
        self.minutes = minutes
        self.amount = amount
        self.note = note

    def text(self):
        parts = ["    %-24s" % self.label]
        parts.append("%8s" % ("" if self.minutes is None else timefmt.hours(self.minutes)))
        parts.append("%12s" % ("" if self.amount is None else money(self.amount)))
        if self.note:
            parts.append("  " + self.note)
        return "".join(parts)


class ShiftExplanation(object):
    def __init__(self, shift):
        self.shift = shift
        self.steps = []
        self.total = 0

    def add(self, label, minutes=None, amount=None, note=""):
        self.steps.append(Step(label, minutes, amount, note))
        if amount:
            self.total += amount

    def lines(self):
        s = self.shift
        out = ["  SHIFT %s  %s - %s  %s at %s (cc %s)" % (s.shift_id, s.in_text, s.out_text, s.grade, s.site, s.cc)]
        out.extend(step.text() for step in self.steps)
        out.append("    %-24s%8s%12s" % ("SHIFT TOTAL", "", money(self.total)))
        return out


def _half_up(numerator, denominator):
    return (2 * numerator + denominator) // (2 * denominator)


def _night_band_minutes(start, end):
    cfg = settings.SETTINGS
    total = 0
    for day in range(start // 1440 - 1, end // 1440 + 1):
        low = max(start, day * 1440 + cfg.night_start)
        high = min(end, (day + 1) * 1440 + cfg.night_end)
        if high > low:
            total += high - low
    return total


class Explainer(object):
    """Walks one employee's shifts in time order, keeping the same running totals as the engine."""

    def __init__(self, name):
        self.name = name
        self.agency = agency_rules.is_agency(name)
        self.day_used = {}
        self.week_used = {}
        self.last_day = None
        self.streak = 0
        self.previous_end = None
        self.previous_day = None
        self.rest_paid = 0
        self.paid_so_far = 0
        self.shifts = []
        self.days = set()

    def _overtime(self, day, paid):
        cfg = settings.SETTINGS
        used = self.day_used.get(day, 0)
        daily = max(0, min(paid, used + paid - cfg.daily_ot_limit))
        self.day_used[day] = used + paid
        rest = paid - daily
        week = dates.week_commencing(day)
        used = self.week_used.get(week, 0)
        weekly = max(0, min(rest, used + rest - cfg.weekly_ot_limit))
        self.week_used[week] = used + rest
        return daily, weekly

    def _streak(self, day):
        if self.last_day is not None and day == self.last_day:
            pass
        elif self.last_day is not None and day == self.last_day + 1:
            self.streak += 1
        else:
            self.streak = 1
        self.last_day = day
        return self.streak

    def explain(self, shift):
        cfg = settings.SETTINGS
        ex = ShiftExplanation(shift)
        elapsed = shift.elapsed
        ex.add("ELAPSED", elapsed, note="clock-out less clock-in, clock changes allowed for")
        deducted = shift.break_min
        if elapsed > cfg.min_break_after and deducted < cfg.min_break:
            ex.add("BREAK (MINIMUM)", cfg.min_break, note="break recorded %d min, minimum imposed" % deducted)
            deducted = cfg.min_break
        else:
            ex.add("BREAK", deducted)
        paid = elapsed - deducted
        ex.add("PAID", paid)
        grade = shift.grade
        base = grades.hourly_rate(grade)
        note = "grade %s" % grade
        if grade == grades.TRAINEE_GRADE and self.paid_so_far >= cfg.trainee_limit:
            base = grades.hourly_rate(grades.TRAINEE_GRADUATES_TO)
            note = "trainee period complete, paid as %s" % grades.TRAINEE_GRADUATES_TO
        location = sites.allowance_for(shift.site)
        rate = base + location
        ex.add("HOURLY RATE", None, rate, note + (", location +%s" % money(location) if location else ""))
        ex.total -= rate
        day = shift.start // 1440
        self.days.add(day)
        streak = self._streak(day)
        daily, weekly = self._overtime(day, paid)
        overtime = daily + weekly
        if streak >= cfg.consecutive_days:
            overtime = paid
            ex.add("CONSECUTIVE DAY", None, None, "day %d in a row: all paid time is overtime" % streak)
        if grades.is_exempt(grade):
            overtime = 0
        regular = paid - overtime
        day_text = shift.in_text[:10]
        if calendar_uk.is_christmas_day(day_text):
            ex.add("CHRISTMAS DAY", paid, _half_up(regular * rate * 6, 120) + _half_up(overtime * rate * 6, 120),
                   "triple time")
        elif calendar_uk.is_bank_holiday(day_text):
            ex.add("PUBLIC HOLIDAY", paid, _half_up(regular * rate * 4, 120) + _half_up(overtime * rate * 4, 120),
                   "double time")
        else:
            ex.add("BASIC", regular, _half_up(regular * rate * 2, 120))
            if overtime:
                factor = agency_rules.overtime_factor(self.agency)
                ex.add("OVERTIME", overtime, _half_up(overtime * rate * factor, 120),
                       "daily %d, weekly %d" % (daily, weekly))
        night = min(paid, _night_band_minutes(shift.start, shift.end))
        if night:
            percent = grades.night_percent(grade, cfg.night_percent)
            ex.add("NIGHT SUPPLEMENT", night, _half_up(night * rate * percent, 6000), "%d%%" % percent)
        of_day = shift.start % 1440
        if cfg.early_from <= of_day < cfg.early_to:
            ex.add("EARLY START", None, cfg.early_pay)
        if elapsed >= cfg.meal_after:
            ex.add("MEAL ALLOWANCE", None, cfg.meal_pay)
        if paid < cfg.callin_minimum:
            short = cfg.callin_minimum - paid
            ex.add("CALL-IN TOP-UP", short, _half_up(short * rate, 60))
        if self.previous_end is not None and day != self.previous_day:
            gap = shift.start - self.previous_end
            if gap < cfg.rest_gap:
                if self.agency:
                    ex.add("SHORT REST", gap, None, "not paid to agency staff")
                elif self.rest_paid < cfg.rest_cap:
                    self.rest_paid += 1
                    ex.add("REST PREMIUM", gap, cfg.rest_premium)
                else:
                    ex.add("SHORT REST", gap, None, "premium cap reached")
        self.previous_end = shift.end
        self.previous_day = day
        self.paid_so_far += paid
        self.shifts.append(ex)
        return ex

    def summary(self):
        cfg = settings.SETTINGS
        gross = sum(ex.total for ex in self.shifts)
        out = []
        if not self.agency and len(self.days) >= cfg.attendance_days:
            out.append("    %-24s%8s%12s" % ("ATTENDANCE BONUS", "", money(cfg.attendance_pay)))
            gross += cfg.attendance_pay
        out.append("    %-24s%8s%12s" % ("GROSS", "", money(gross)))
        return out


def explain_employee(name, shifts):
    """Text lines explaining one employee's pay. ``shifts`` must be merged and in time order."""
    explainer = Explainer(name)
    out = ["EMPLOYEE %s%s" % (name, " (AGENCY)" if explainer.agency else "")]
    for shift in shifts:
        out.extend(explainer.explain(shift).lines())
    out.extend(explainer.summary())
    return out
