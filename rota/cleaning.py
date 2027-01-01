"""Rota planner: Facilities cleaning.

Builds a fortnight's rota for a team from a pattern list and checks it against the working-time rules
before it is published, so that the rota itself does not create exceptions on the payroll side
(seventh consecutive day, short rests, long weeks). Planning tool only; it never touches pay.
"""

from datetime import date, timedelta

TEAM = "Facilities cleaning"
PATTERNS = ['earlies', 'nights']
MAX_CONSECUTIVE = 6
MIN_REST_MINUTES = 660
MAX_WEEK_MINUTES = 2880
PATTERN_TIMES = {
    "earlies": (6 * 60, 14 * 60),
    "lates": (14 * 60, 22 * 60),
    "nights": (22 * 60, 30 * 60),
    "days": (8 * 60, 16 * 60 + 30),
    "continental": (7 * 60, 19 * 60),
}


class RotaSlot(object):
    __slots__ = ("person", "day", "pattern")

    def __init__(self, person, day, pattern):
        self.person = person
        self.day = day
        self.pattern = pattern

    def start(self):
        return self.day.toordinal() * 1440 + PATTERN_TIMES[self.pattern][0]

    def end(self):
        return self.day.toordinal() * 1440 + PATTERN_TIMES[self.pattern][1]

    def minutes(self):
        return self.end() - self.start()


class Rota(object):
    def __init__(self, first_day, people):
        self.first_day = first_day
        self.people = list(people)
        self.slots = []

    def add(self, person, offset, pattern):
        self.slots.append(RotaSlot(person, self.first_day + timedelta(days=offset), pattern))

    def for_person(self, person):
        return sorted((s for s in self.slots if s.person == person), key=lambda s: s.start())

    def days(self):
        return [self.first_day + timedelta(days=offset) for offset in range(14)]


def plan(first_day, people, days_on=5, days_off=2):
    """A simple rolling rota: each person works ``days_on`` then rests ``days_off``, staggered."""
    rota = Rota(first_day, people)
    cycle = days_on + days_off
    for index, person in enumerate(people):
        pattern = PATTERNS[index % len(PATTERNS)]
        for offset in range(14):
            if (offset + index) % cycle < days_on:
                rota.add(person, offset, pattern)
    return rota


def consecutive_runs(slots):
    runs = []
    current = 0
    last = None
    for slot in slots:
        day = slot.day.toordinal()
        if last is not None and day == last + 1:
            current += 1
        elif last is None or day != last:
            current = 1
        last = day
        runs.append(current)
    return runs


def check(rota):
    """List of problems, each a (person, date, text) tuple."""
    problems = []
    for person in rota.people:
        slots = rota.for_person(person)
        for slot, run in zip(slots, consecutive_runs(slots)):
            if run > MAX_CONSECUTIVE:
                problems.append((person, slot.day, "day %d in a row" % run))
        for before, after in zip(slots, slots[1:]):
            if after.day != before.day and after.start() - before.end() < MIN_REST_MINUTES:
                problems.append((person, after.day, "rest of %d minutes" % (after.start() - before.end())))
        weeks = {}
        for slot in slots:
            monday = slot.day - timedelta(days=slot.day.weekday())
            weeks[monday] = weeks.get(monday, 0) + slot.minutes()
        for monday, minutes in sorted(weeks.items()):
            if minutes > MAX_WEEK_MINUTES:
                problems.append((person, monday, "%d minutes in the week" % minutes))
    return problems


def cover(rota):
    """{(date, pattern): headcount}."""
    counts = {}
    for slot in rota.slots:
        key = (slot.day, slot.pattern)
        counts[key] = counts.get(key, 0) + 1
    return counts


def render(rota):
    out = ["ROTA %s FROM %s" % (TEAM, rota.first_day.isoformat())]
    header = "%-10s" % "PERSON" + "".join(d.strftime("%d%a")[:5].rjust(6) for d in rota.days())
    out.append(header)
    for person in rota.people:
        working = dict((slot.day, slot.pattern[:1].upper()) for slot in rota.for_person(person))
        out.append("%-10s" % person + "".join(working.get(d, ".").rjust(6) for d in rota.days()))
    problems = check(rota)
    if problems:
        out.append("PROBLEMS")
        for person, day, text in problems:
            out.append("  %-10s%s  %s" % (person, day.isoformat(), text))
    return out


def example():
    return render(plan(date(2026, 3, 23), ["E1001", "E1002", "E1003", "E1004"]))


# ------------------------------------------------------------------------------------------ swaps
class SwapRequest(object):
    def __init__(self, giver, taker, day, reason=""):
        self.giver = giver
        self.taker = taker
        self.day = day
        self.reason = reason


def apply_swap(rota, request):
    """Move the giver's slot on ``request.day`` to the taker if the result passes the checks.

    Returns the list of problems; the rota is unchanged when there are any."""
    slot = None
    for candidate in rota.slots:
        if candidate.person == request.giver and candidate.day == request.day:
            slot = candidate
            break
    if slot is None:
        return ["%s has no shift on %s" % (request.giver, request.day.isoformat())]
    if any(s.person == request.taker and s.day == request.day for s in rota.slots):
        return ["%s already works on %s" % (request.taker, request.day.isoformat())]
    if request.taker not in rota.people:
        rota.people.append(request.taker)
    slot.person = request.taker
    problems = [p for p in check(rota) if p[0] in (request.giver, request.taker)]
    if problems:
        slot.person = request.giver
        return ["%s %s: %s" % (p[0], p[1].isoformat(), p[2]) for p in problems]
    return []


# ---------------------------------------------------------------------------------------- fairness
def fairness(rota):
    """{person: (weekend shifts, night shifts, total shifts)}."""
    result = {}
    for person in rota.people:
        slots = rota.for_person(person)
        weekends = sum(1 for s in slots if s.day.weekday() >= 5)
        nights = sum(1 for s in slots if s.pattern == "nights")
        result[person] = (weekends, nights, len(slots))
    return result


def fairness_report(rota):
    out = ["FAIRNESS %s" % TEAM, "%-10s%10s%8s%8s" % ("PERSON", "WEEKENDS", "NIGHTS", "SHIFTS")]
    table = fairness(rota)
    for person in sorted(table):
        weekends, nights, total = table[person]
        out.append("%-10s%10d%8d%8d" % (person, weekends, nights, total))
    spread = [v[0] for v in table.values()]
    if spread and max(spread) - min(spread) > 2:
        out.append("WEEKEND SPREAD %d EXCEEDS %d" % (max(spread) - min(spread), 2))
    return out


# ------------------------------------------------------------------------------------------- cover
MIN_CREW = 3


def cover_gaps(rota):
    gaps = []
    counts = cover(rota)
    for day in rota.days():
        for pattern in PATTERNS:
            have = counts.get((day, pattern), 0)
            if have < MIN_CREW:
                gaps.append((day, pattern, MIN_CREW - have))
    return gaps


def fill_gaps(rota, reserves):
    """Offer gaps to reserve staff in turn; returns the gaps still open."""
    still_open = []
    queue = list(reserves)
    for day, pattern, missing in cover_gaps(rota):
        for _ in range(missing):
            placed = False
            for _ in range(len(queue)):
                person = queue.pop(0)
                queue.append(person)
                if any(s.person == person and s.day == day for s in rota.slots):
                    continue
                rota.slots.append(RotaSlot(person, day, pattern))
                if person not in rota.people:
                    rota.people.append(person)
                if [p for p in check(rota) if p[0] == person]:
                    rota.slots.pop()
                    continue
                placed = True
                break
            if not placed:
                still_open.append((day, pattern))
    return still_open


# --------------------------------------------------------------------------------------- publishing
def publish_lines(rota):
    out = []
    for slot in sorted(rota.slots, key=lambda s: (s.day, s.pattern, s.person)):
        start = PATTERN_TIMES[slot.pattern][0]
        end = PATTERN_TIMES[slot.pattern][1] % 1440
        out.append("%s,%s,%s,%02d:%02d,%02d:%02d" % (slot.day.isoformat(), slot.person, slot.pattern,
                                                     start // 60, start % 60, end // 60, end % 60))
    return out


def bank_holiday_slots(rota):
    from paysuite.core import calendar_uk
    return [s for s in rota.slots if calendar_uk.is_bank_holiday(s.day.isoformat())]


# ------------------------------------------------------------------------------ annualised hours
ANNUAL_MINUTES = 97500


class AnnualAccount(object):
    def __init__(self, person, contracted=ANNUAL_MINUTES):
        self.person = person
        self.contracted = contracted
        self.rostered = 0
        self.worked = 0

    def balance(self):
        return self.contracted - self.worked

    def add_rota(self, rota):
        self.rostered += sum(slot.minutes() for slot in rota.for_person(self.person))

    def add_worked(self, minutes):
        self.worked += minutes


def annual_statement(account):
    return ["ANNUAL HOURS %s" % account.person,
            "  CONTRACTED %d:%02d" % divmod(account.contracted, 60),
            "  ROSTERED   %d:%02d" % divmod(account.rostered, 60),
            "  WORKED     %d:%02d" % divmod(account.worked, 60),
            "  BALANCE    %d:%02d" % divmod(max(account.balance(), 0), 60)]


# ------------------------------------------------------------------------------------- fatigue
# Simple fatigue index from the HSE fatigue and risk index, as used by the team's safety rep.
FATIGUE_LIMIT = 25


def fatigue_points(slot, previous):
    points = 0
    start = PATTERN_TIMES[slot.pattern][0]
    if slot.pattern == "nights":
        points += 4
    if start < 6 * 60:
        points += 2
    if slot.minutes() > 600:
        points += 3
    if previous is not None and slot.start() - previous.end() < MIN_REST_MINUTES + 60:
        points += 2
    return points


def fatigue(rota):
    scores = {}
    for person in rota.people:
        total = 0
        previous = None
        for slot in rota.for_person(person):
            total += fatigue_points(slot, previous)
            previous = slot
        scores[person] = total
    return scores


def fatigue_warnings(rota):
    return sorted(person for person, score in fatigue(rota).items() if score > FATIGUE_LIMIT)


# ------------------------------------------------------------------------------------- on call
ON_CALL_PENCE_PER_NIGHT = 1500


def on_call_nights(rota, reserves):
    """Reserve staff on call for each night with fewer than the minimum crew."""
    plan = []
    for day, pattern, missing in cover_gaps(rota):
        if pattern != "nights":
            continue
        plan.append((day, reserves[: missing]))
    return plan


def on_call_cost(plan):
    return sum(len(people) for _, people in plan) * ON_CALL_PENCE_PER_NIGHT
