"""Conversion of resolved pairs into timesheet export lines.

Line layout (PS-27 issue 3): ``shift_id,employee,grade,clock_in,clock_out,site,cost_centre,break_min``.
The terminals know nothing about grades or cost centres, so those come from a roster file::

    employee,grade,cost_centre
    E10442,B1,2307

A pair that cannot be written (unknown employee, grade not in Annex A, cost centre not on the Annex C
list, no site, negative or absurd length) is rejected with a reason and not written.
"""

from paysuite.core.dates import day_text, parse_stamp
from paysuite.tables import cost_centres, grades
from paysuite.timeclock.punch import valid_staff_number
from paysuite.timeclock.base import format_stamp

MAX_LENGTH = 24 * 60

# (longer than this many elapsed minutes, deduct this many minutes of break when none was recorded)
AUTO_BREAK = [(360, 30)]

BREAK_AUTO = "auto"
BREAK_RECORDED = "recorded"

HEADER = "shift_id,employee,grade,clock_in,clock_out,site,cost_centre,break_min"


class RosterEntry(object):
    __slots__ = ("employee", "grade", "cost_centre")

    def __init__(self, employee, grade, cost_centre):
        self.employee = employee
        self.grade = grade
        self.cost_centre = cost_centre


def load_roster(text):
    """(dict employee -> RosterEntry, list of (line number, reason) for lines not used)."""
    roster = {}
    bad = []
    for n, line in enumerate(text.splitlines(), 1):
        line = line.strip()
        if not line or line.startswith("#") or line.lower().startswith("employee,"):
            continue
        bits = [b.strip() for b in line.split(",")]
        if len(bits) != 3:
            bad.append((n, "expected employee,grade,cost_centre"))
            continue
        emp, grade, cc = bits[0].upper(), bits[1].upper(), bits[2]
        if not valid_staff_number(emp):
            bad.append((n, "bad staff number %r" % bits[0]))
        elif emp in roster:
            bad.append((n, "%s listed twice" % emp))
        else:
            roster[emp] = RosterEntry(emp, grade, cc)
    return roster, bad


def auto_break(elapsed):
    deduct = 0
    for over, mins in AUTO_BREAK:
        if elapsed > over:
            deduct = mins
    return deduct


def break_for(pair, policy=BREAK_AUTO):
    """(minutes, source). A supervisor's figure wins, then recorded breaks, then the automatic rule."""
    if pair.break_override is not None:
        return pair.break_override, "override"
    recorded = pair.break_minutes()
    if recorded > 0 or policy == BREAK_RECORDED:
        return recorded, "recorded"
    return auto_break(pair.elapsed()), "auto"


class ExportLine(object):
    __slots__ = ("shift_id", "employee", "grade", "clock_in", "clock_out", "site", "cost_centre",
                 "break_min", "estimated", "break_source")

    def __init__(self, shift_id, employee, grade, clock_in, clock_out, site, cost_centre, break_min,
                 estimated=False, break_source="recorded"):
        self.shift_id = shift_id
        self.employee = employee
        self.grade = grade
        self.clock_in = clock_in
        self.clock_out = clock_out
        self.site = site
        self.cost_centre = cost_centre
        self.break_min = break_min
        self.estimated = estimated
        self.break_source = break_source

    def text(self):
        return ",".join([self.shift_id, self.employee, self.grade, self.clock_in, self.clock_out, self.site,
                         self.cost_centre, str(self.break_min)])

    def __repr__(self):
        return "ExportLine(%s)" % self.text()


class ExportResult(object):
    def __init__(self):
        self.lines = []
        self.rejects = []       # (employee, text of when, reason)

    def texts(self):
        return [ln.text() for ln in self.lines]

    def estimated_count(self):
        return len([ln for ln in self.lines if ln.estimated])


def shift_id_for(pair, used):
    """TC + yymmdd + staff digits, with a letter appended for a second or later shift that day."""
    base = "TC%s%s" % (day_text(pair.day())[2:].replace("-", ""), pair.employee[1:])
    if base not in used:
        used[base] = 0
        return base
    used[base] += 1
    return base + chr(ord("a") + used[base] - 1)


def check_pair(pair, roster):
    """Reason text if the pair cannot be exported, else None."""
    entry = roster.get(pair.employee)
    if entry is None:
        return "not on the roster"
    if not grades.known_grade(entry.grade):
        return "grade %s is not in Annex A" % entry.grade
    if not cost_centres.is_valid(entry.cost_centre):
        return "cost centre %s is not on the list" % entry.cost_centre
    if not pair.complete:
        return "shift has no %s" % ("clock-out" if pair.in_stamp is not None else "clock-in")
    if not pair.site:
        return "no site known for terminal %s" % pair.terminal
    if pair.elapsed() <= 0:
        return "clock-out is not after clock-in"
    if pair.elapsed() > MAX_LENGTH:
        return "shift is longer than 24 hours"
    return None


def build_lines(pairs, roster, policy=BREAK_AUTO):
    """ExportResult for a list of resolved pairs."""
    result = ExportResult()
    used = {}
    for pr in sorted(pairs, key=lambda p: (p.employee, p.in_stamp if p.in_stamp is not None else 0)):
        why = check_pair(pr, roster)
        if why is not None:
            when = format_stamp(pr.in_stamp if pr.in_stamp is not None else pr.out_stamp)
            result.rejects.append((pr.employee, when, why))
            continue
        entry = roster[pr.employee]
        mins, source = break_for(pr, policy)
        line = ExportLine(shift_id_for(pr, used), pr.employee, entry.grade, format_stamp(pr.in_stamp),
                          format_stamp(pr.out_stamp), pr.site, entry.cost_centre, mins,
                          estimated=("EST_OUT" in pr.flags or "EST_IN" in pr.flags), break_source=source)
        result.lines.append(line)
    return result


def check_roundtrip(result):
    """Re-read each line's times with the core parser; returns the lines whose times do not parse."""
    bad = []
    for ln in result.lines:
        if parse_stamp(ln.clock_in) is None or parse_stamp(ln.clock_out) is None:
            bad.append(ln)
    return bad


def write_timesheet(path, result, header=False):
    """Write the lines to a file. Only called explicitly, never at import."""
    with open(path, "w") as fh:
        if header:
            fh.write(HEADER + "\n")
        for line in result.texts():
            fh.write(line + "\n")
    return len(result.lines)


def reject_report(result):
    return ["%s  %s  %s" % r for r in sorted(result.rejects)]
