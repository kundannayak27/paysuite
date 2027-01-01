"""Validation of timesheet lines (PS-27 clause 4.3).

Each body line is either blank (ignored), accepted, or rejected with exactly one reason. The checks
are made in the order of ``CHECK_ORDER`` and the first one that fails gives the reason (clause 4.3.1,
table 4).

This is the validator used by the register, payslip and exceptions reports. The costing report and
the BACS export still go through ``intake.batch_reader``.
"""

from paysuite import constants
from paysuite import settings
from paysuite.core import dates
from paysuite.core.records import Rejection, Shift
from paysuite.intake import normalise
from paysuite.tables import cost_centres, grades, reasons

# Clause 4.3.1, table 4: order in which the checks are applied.
CHECK_ORDER = (
    "format",
    "duplicate",
    "employee",
    "grade",
    "timestamps",
    "site",
    "cost_centre",
    "break_text",
    "clock_order",
    "length",
    "break_size",
)


class RowContext(object):
    """What the checks know about one line while it is being validated."""

    def __init__(self, number, text):
        self.number = number
        self.text = text
        self.fields = normalise.split_fields(text)
        self.ident = self.fields[0] or "-"
        self.shift_id = None
        self.employee = None
        self.grade = None
        self.clock_in = None
        self.clock_out = None
        self.site = None
        self.cc = None
        self.break_text = None
        self.start = None
        self.end = None
        self.elapsed = None

    def unpack(self):
        (self.shift_id, employee, grade, self.clock_in, self.clock_out, site, self.cc,
         self.break_text) = self.fields
        self.employee = normalise.upper(employee)
        self.grade = normalise.upper(grade)
        self.site = normalise.upper(site)


class LineValidator(object):
    """Validates the lines of one timesheet. Keeps the shift ids already seen."""

    def __init__(self, order=CHECK_ORDER):
        self.order = order
        self.seen = set()
        self.accepted = []
        self.rejected = []

    # ----------------------------------------------------------------- checks
    # Each check returns None when the line passes and the reason when it fails.

    def check_format(self, ctx):
        if len(ctx.fields) != constants.FIELD_COUNT or ctx.fields[0] == "":
            return reasons.BAD_FORMAT
        ctx.unpack()
        return None

    def check_duplicate(self, ctx):
        # A shift id may appear once per file. The id is remembered as soon as the line gets this far.
        if ctx.shift_id in self.seen:
            return reasons.DUPLICATE_SHIFT
        self.seen.add(ctx.shift_id)
        return None

    def check_employee(self, ctx):
        employee = ctx.employee
        if not (5 <= len(employee) <= 7 and employee[0] == "E" and normalise.is_digits(employee[1:])):
            return reasons.BAD_EMPLOYEE
        return None

    def check_grade(self, ctx):
        if not grades.known_grade(ctx.grade):
            return reasons.UNKNOWN_GRADE
        return None

    def check_timestamps(self, ctx):
        ctx.start = dates.parse_stamp(ctx.clock_in)
        ctx.end = dates.parse_stamp(ctx.clock_out)
        if ctx.start is None or ctx.end is None:
            return reasons.BAD_TIMESTAMP
        return None

    def check_site(self, ctx):
        if not (2 <= len(ctx.site) <= 6 and normalise.is_alnum(ctx.site)):
            return reasons.BAD_SITE
        return None

    def check_cost_centre(self, ctx):
        if not cost_centres.is_valid(ctx.cc):
            return reasons.BAD_COST_CENTRE
        return None

    def check_break_text(self, ctx):
        if not normalise.is_digits(ctx.break_text) or len(ctx.break_text) > 3:
            return reasons.BAD_BREAK
        return None

    def check_clock_order(self, ctx):
        if ctx.start is None or ctx.end is None:
            ctx.start = dates.parse_stamp(ctx.clock_in)
            ctx.end = dates.parse_stamp(ctx.clock_out)
        if ctx.end <= ctx.start:
            return reasons.CLOCK_ORDER
        ctx.elapsed = ctx.end - ctx.start + dates.clock_change_adjustment(ctx.start, ctx.end)
        if ctx.elapsed <= 0:
            return reasons.CLOCK_ORDER
        return None

    def check_length(self, ctx):
        if ctx.elapsed > settings.SETTINGS.max_shift_minutes:
            return reasons.TOO_LONG
        return None

    def check_break_size(self, ctx):
        if int(ctx.break_text) >= ctx.elapsed:
            return reasons.BAD_BREAK
        return None

    # ------------------------------------------------------------------ driver

    def first_failure(self, ctx):
        for name in self.order:
            reason = getattr(self, "check_" + name)(ctx)
            if reason is not None:
                return reason
        return None

    def feed(self, number, text):
        if normalise.is_blank(text):
            return None
        ctx = RowContext(number, text)
        reason = self.first_failure(ctx)
        if reason is not None:
            self.rejected.append(Rejection(number, ctx.ident, reason))
            return None
        shift = Shift(number, ctx.shift_id, ctx.employee, ctx.grade, ctx.site, ctx.cc, ctx.clock_in,
                      ctx.clock_out, ctx.start, ctx.end, ctx.elapsed, int(ctx.break_text))
        self.accepted.append(shift)
        return shift


def validate(lines):
    """Validate a whole timesheet (header first).

    Returns ({employee: [Shift, ...]} in file order, [Rejection, ...]).
    """
    validator = LineValidator()
    for number, text in enumerate(lines[1:], 2):
        validator.feed(number, text)
    by_employee = {}
    for shift in validator.accepted:
        by_employee.setdefault(shift.employee, []).append(shift)
    return by_employee, validator.rejected
