"""Starters, leavers and contract changes from PeopleHR.

PeopleHR sends a nightly file of changes. paysuite keeps no employee master (the timesheet carries the
grade on every line), so this feed is only used to warn when a timesheet has shifts for somebody who
has left, or a grade that does not match the contract.
"""

from paysuite.tables import grades

PRODUCT = "PeopleHR"
DELIMITER = ","
KEY_FIELD = "staff_no"


class Person(object):
    def __init__(self, staff_number, grade, start, leave=None):
        self.staff_number = staff_number
        self.grade = grade
        self.start = start
        self.leave = leave


def parse(lines):
    people = {}
    header = None
    for raw in lines:
        raw = raw.rstrip("\r\n")
        if not raw:
            continue
        parts = raw.split(DELIMITER)
        if header is None:
            header = [p.strip() for p in parts]
            continue
        row = dict(zip(header, [p.strip() for p in parts]))
        number = row.get(KEY_FIELD, "")
        if not number:
            continue
        staff = "E" + number.lstrip("E")
        people[staff] = Person(staff, row.get("grade", "").upper(), row.get("start", ""), row.get("leave") or None)
    return people


def warnings_for(staff, people):
    out = []
    for emp in staff:
        person = people.get(emp.name)
        if person is None:
            out.append("%s: not known to %s" % (emp.name, PRODUCT))
            continue
        if person.grade and person.grade != emp.grade and grades.known_grade(person.grade):
            out.append("%s: timesheet grade %s, contract grade %s" % (emp.name, emp.grade, person.grade))
        if person.leave:
            late = [l for l in emp.lines if l.shift.in_text[:10] > person.leave]
            if late:
                out.append("%s: %d shift(s) after leaving date %s" % (emp.name, len(late), person.leave))
    return out


def starters_since(people, day_text_from):
    return sorted(p.staff_number for p in people.values() if p.start and p.start >= day_text_from)


def leavers_between(people, first, last):
    return sorted(p.staff_number for p in people.values() if p.leave and first <= p.leave <= last)


def grade_changes(old_people, new_people):
    changes = []
    for number, person in sorted(new_people.items()):
        before = old_people.get(number)
        if before is not None and before.grade != person.grade:
            changes.append((number, before.grade, person.grade))
    return changes


def render_changes(changes):
    out = ["GRADE CHANGES (%s)" % PRODUCT]
    for number, old, new in changes:
        out.append("  %-8s %-3s -> %s" % (number, old, new))
    return out
