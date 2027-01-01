"""Record types passed between the intake, the pay engine and the reports."""


class Shift(object):
    """One accepted (and possibly merged) shift from the timesheet."""

    __slots__ = ("line", "shift_id", "employee", "grade", "site", "cc", "in_text", "out_text", "start",
                 "end", "elapsed", "break_min", "punches")

    def __init__(self, line, shift_id, employee, grade, site, cc, in_text, out_text, start, end, elapsed,
                 break_min):
        self.line = line
        self.shift_id = shift_id
        self.employee = employee
        self.grade = grade
        self.site = site
        self.cc = cc
        self.in_text = in_text
        self.out_text = out_text
        self.start = start
        self.end = end
        self.elapsed = elapsed
        self.break_min = break_min
        self.punches = 1

    def copy(self):
        twin = Shift(self.line, self.shift_id, self.employee, self.grade, self.site, self.cc, self.in_text,
                     self.out_text, self.start, self.end, self.elapsed, self.break_min)
        twin.punches = self.punches
        return twin

    @property
    def start_day_text(self):
        return self.in_text[:10]

    def sort_key(self):
        return (self.in_text, self.shift_id)

    def __repr__(self):
        return "Shift(%s %s %s-%s)" % (self.shift_id, self.employee, self.in_text, self.out_text)


class PayLine(object):
    """Pay worked out for one shift."""

    def __init__(self, shift):
        self.shift = shift
        self.day = 0
        self.paid = 0
        self.regular = 0
        self.overtime = 0
        self.night = 0
        self.holiday = False
        self.basic = 0
        self.extra = 0
        self.night_pay = 0
        self.allowance = 0
        self.callin = 0
        self.callin_pay = 0
        self.rest_pay = 0
        self.no_break = False
        self.seventh = False

    @property
    def total(self):
        return self.basic + self.extra + self.night_pay + self.allowance + self.callin_pay + self.rest_pay

    def __repr__(self):
        return "PayLine(%s paid=%d total=%d)" % (self.shift.shift_id, self.paid, self.total)


class Rejection(object):
    """A rejected timesheet line. Sorts by line number, then shift id, then reason."""

    __slots__ = ("line", "ident", "reason")

    def __init__(self, line, ident, reason):
        self.line = line
        self.ident = ident
        self.reason = reason

    def key(self):
        return (self.line, self.ident, self.reason)

    def __lt__(self, other):
        return self.key() < other.key()

    def __eq__(self, other):
        return isinstance(other, Rejection) and self.key() == other.key()

    def __hash__(self):
        return hash(self.key())

    def __repr__(self):
        return "Rejection(%d, %r, %r)" % (self.line, self.ident, self.reason)


class EmployeePay(object):
    """Everything worked out for one employee over the pay period."""

    def __init__(self, name, agency):
        self.name = name
        self.agency = agency
        self.lines = []
        self.bonus = 0
        self.gross = 0
        self.pension = 0
        self.tax = 0
        self.ni = 0
        self.main_cc = None
        self.home_site = None
        self.grade = None

    @property
    def net(self):
        return self.gross - self.pension - self.tax - self.ni

    @property
    def staff_number(self):
        return int(self.name[1:])

    def __repr__(self):
        return "EmployeePay(%s gross=%d)" % (self.name, self.gross)
