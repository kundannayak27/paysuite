"""The in-memory ledger.

Everything else in the package reads and writes through a ``Ledger``. It is deliberately dumb: dicts
and lists plus a few indexes. The real data lives in the HR database; the intranet loads what it needs
into a Ledger at the start of a request and throws it away at the end.

``dump_text`` / ``load_text`` give a line-based snapshot that the nightly job writes for the support
team (pipe separated, one record per line, first field is the record kind).
"""

from datetime import date

from paysuite.core.dates import day_text, weekday


def parse_day(text):
    """Day ordinal for 'YYYY-MM-DD', or None. Accepts 'YYYY/MM/DD' and 'DD/MM/YYYY' as well (HR feed)."""
    text = str(text).strip()
    try:
        if len(text) == 10 and text[4] == "-" and text[7] == "-":
            return date(int(text[:4]), int(text[5:7]), int(text[8:])).toordinal()
        if len(text) == 10 and text[4] == "/" and text[7] == "/":
            return date(int(text[:4]), int(text[5:7]), int(text[8:])).toordinal()
        if len(text) == 10 and text[2] == "/" and text[5] == "/":
            return date(int(text[6:]), int(text[3:5]), int(text[:2])).toordinal()
    except ValueError:
        return None
    return None


class Employee(object):
    """What the absence code needs to know about a person."""

    def __init__(self, number, name, site, pattern=None, grade="A1", cc="", start=None, leave=None,
                 manager=None):
        self.number = number            # 'E' + digits, as on the timesheet
        self.name = name
        self.site = site
        self.pattern = pattern or WorkPattern.full_time()
        self.grade = grade
        self.cc = cc
        self.start = start              # day ordinal or None
        self.leave = leave              # last day of employment or None
        self.manager = manager          # staff number of line manager
        self.service_years_at = None    # optional override used by tests and the old import

    @property
    def agency(self):
        # same rule as the pay engine: E9xxxx is agency, except the E973 block
        n = self.number
        return n.startswith("E9") and not n.startswith("E973")

    def service_years(self, on_day):
        if self.service_years_at is not None:
            return self.service_years_at
        if self.start is None:
            return 0
        begin = date.fromordinal(self.start)
        now = date.fromordinal(on_day)
        years = now.year - begin.year
        if (now.month, now.day) < (begin.month, begin.day):
            years -= 1
        return max(years, 0)

    def __repr__(self):
        return "Employee(%s %s %s)" % (self.number, self.name, self.site)


class ToilEntry(object):
    """One credit or debit of time off in lieu, in hundredths of an hour."""

    def __init__(self, employee, day, hours, reason=""):
        self.employee = employee
        self.day = day
        self.hours = hours
        self.reason = reason

    def __repr__(self):
        return "ToilEntry(%s %s %+d)" % (self.employee, day_text(self.day), self.hours)


class CarryOver(object):
    """Approved carry over into a leave year."""

    def __init__(self, employee, year, hours, approved_by):
        self.employee = employee
        self.year = year           # the year the hours are carried INTO
        self.hours = hours
        self.approved_by = approved_by


class Ledger(object):
    def __init__(self):
        self.employees = {}
        self.requests = []
        self.toil = []
        self.carry = []
        self.rtw = []
        self.audit = []
        self._next_id = 1000

    # -- employees ---------------------------------------------------------------------------
    def add_employee(self, emp):
        self.employees[emp.number] = emp
        return emp

    def employee(self, number):
        return self.employees.get(number)

    def staff_at_site(self, site):
        return sorted((e for e in self.employees.values() if e.site == site), key=lambda e: e.number)

    def reports_of(self, manager_number):
        return sorted((e for e in self.employees.values() if e.manager == manager_number),
                      key=lambda e: e.number)

    # -- ids -----------------------------------------------------------------------------------
    def new_id(self, prefix="AB"):
        self._next_id += 1
        return "%s%d" % (prefix, self._next_id)

    # -- requests ---------------------------------------------------------------------------
    def requests_for(self, number):
        return [r for r in self.requests if r.employee == number]

    def find(self, request_id):
        for r in self.requests:
            if r.rid == request_id:
                return r
        return None

    # -- audit -----------------------------------------------------------------------------------
    def note(self, who, what, rid=""):
        self.audit.append((len(self.audit) + 1, who, what, rid))

    # -- snapshot ---------------------------------------------------------------------------------
    def dump_text(self):
        lines = []
        for num in sorted(self.employees):
            e = self.employees[num]
            lines.append("|".join(["EMP", e.number, e.name, e.site, e.grade, e.cc, e.pattern.as_text(),
                                   day_text(e.start) if e.start else "", day_text(e.leave) if e.leave else "",
                                   e.manager or ""]))
        for r in self.requests:
            lines.append("|".join(["REQ", r.rid, r.employee, r.type_code, day_text(r.first), day_text(r.last),
                                   r.part_first, r.part_last, r.state, str(r.hours)]))
        for t in self.toil:
            lines.append("|".join(["TOIL", t.employee, day_text(t.day), str(t.hours), t.reason]))
        for c in self.carry:
            lines.append("|".join(["CARRY", c.employee, str(c.year), str(c.hours), c.approved_by]))
        return "\n".join(lines) + "\n"

    def write_snapshot(self, path):
        """Explicit only -- nothing in the package calls this on import."""
        with open(path, "w") as fh:
            fh.write(self.dump_text())

    def load_employees(self, text):
        """Read back just the EMP lines of a snapshot (the rest is rebuilt from the database)."""
        count = 0
        for raw in text.splitlines():
            parts = raw.split("|")
            if not parts or parts[0] != "EMP" or len(parts) < 10:
                continue
            pat = WorkPattern.from_text(parts[6]) if parts[6] else None
            emp = Employee(parts[1], parts[2], parts[3], pat, parts[4], parts[5], parse_day(parts[7]),
                           parse_day(parts[8]), parts[9] or None)
            self.add_employee(emp)
            count += 1
        return count


def sample_ledger():
    """A small ledger for the demo page and for poking at the package from a prompt."""
    led = Ledger()
    led.add_employee(Employee("E1001", "A. Hughes", "MAN1", WorkPattern.full_time(), "B1", "CC10",
                              parse_day("2014-03-03"), None, "E1900"))
    led.add_employee(Employee("E1002", "R. Okafor", "MAN1", WorkPattern.days([0, 1, 2]), "A2", "CC10",
                              parse_day("2019-09-02"), None, "E1900"))
    led.add_employee(Employee("E1003", "J. Murray", "GLA1", WorkPattern.days([1, 2, 3, 4], 750), "B2", "CC22",
                              parse_day("2021-01-11"), None, "E1901"))
    led.add_employee(Employee("E1900", "P. Lindqvist", "MAN1", WorkPattern.full_time(), "S1", "CC10",
                              parse_day("2009-06-01")))
    led.add_employee(Employee("E1901", "K. Aziz", "GLA1", WorkPattern.full_time(), "S1", "CC22",
                              parse_day("2012-02-13")))
    return led

# ============================================================================================
# Contracted working patterns
# (was patterns.py; moved here when the package was tidied)
# ============================================================================================
# Contracted working patterns.
#
# A pattern says how many hours (hundredths) an employee is contracted for on each weekday, Monday = 0.
# Full time here is 5 x 8.00 = 40 hours, which is also where the suite's weekly overtime starts.


FULL_TIME_WEEK = 4000


class WorkPattern(object):
    def __init__(self, hours_by_weekday, label=""):
        hrs = [0] * 7
        for wd, h in hours_by_weekday.items():
            if wd < 0 or wd > 6:
                raise ValueError("weekday out of range: %r" % (wd,))
            hrs[wd] = int(h)
        self._hours = tuple(hrs)
        self.label = label

    # -- construction helpers ---------------------------------------------------------------
    @classmethod
    def full_time(cls):
        return cls(dict((d, 800) for d in range(5)), "FT")

    @classmethod
    def days(cls, weekdays, hours_each=800, label=""):
        return cls(dict((d, hours_each) for d in weekdays), label or "PT%d" % len(weekdays))

    @classmethod
    def from_text(cls, text):
        """Parse 'MTWTF' style or 'Mon:800,Tue:800'. Anything else raises ValueError.

        The 'MTWTF' form is what the old HR screen produced: seven characters, a dot for a day off, a
        letter for a day on, always eight hours. Kept because the feed still carries it.
        """
        text = text.strip()
        if ":" in text:
            names = ["MON", "TUE", "WED", "THU", "FRI", "SAT", "SUN"]
            out = {}
            for part in text.split(","):
                name, _, hrs = part.partition(":")
                name = name.strip().upper()[:3]
                if name not in names:
                    raise ValueError("bad day name %r" % name)
                out[names.index(name)] = int(hrs)
            return cls(out, "custom")
        if len(text) != 7:
            raise ValueError("pattern text must be 7 characters")
        out = {}
        for i, ch in enumerate(text):
            if ch != ".":
                out[i] = 800
        return cls(out, "legacy")

    # -- queries --------------------------------------------------------------------------------
    def hours_on(self, day):
        """Contracted hours (hundredths) on a day ordinal."""
        return self._hours[weekday(day)]

    def works_on(self, day):
        return self._hours[weekday(day)] > 0

    def weekly_hours(self):
        return sum(self._hours)

    def working_days_per_week(self):
        return sum(1 for h in self._hours if h)

    def fraction_of_full_time(self):
        """Contracted hours as a fraction of FULL_TIME_WEEK, as (numerator, denominator)."""
        return (self.weekly_hours(), FULL_TIME_WEEK)

    def is_part_time(self):
        return self.weekly_hours() < FULL_TIME_WEEK

    def working_days_between(self, first, last):
        """Working days (not hours) in the inclusive range."""
        n = 0
        d = first
        while d <= last:
            if self.works_on(d):
                n += 1
            d += 1
        return n

    def hours_between(self, first, last):
        total = 0
        d = first
        while d <= last:
            total += self._hours[weekday(d)]
            d += 1
        return total

    def next_working_day(self, day):
        """The first working day strictly after ``day``. A pattern with no days raises ValueError."""
        if self.weekly_hours() == 0:
            raise ValueError("pattern has no working days")
        d = day + 1
        while not self.works_on(d):
            d += 1
        return d

    def as_text(self):
        letters = "MTWTFSS"
        return "".join(letters[i] if self._hours[i] else "." for i in range(7))

    def __eq__(self, other):
        return isinstance(other, WorkPattern) and self._hours == other._hours

    def __hash__(self):
        return hash(self._hours)

    def __repr__(self):
        return "WorkPattern(%s %d)" % (self.as_text(), self.weekly_hours())


def default_pattern():
    return WorkPattern.full_time()
