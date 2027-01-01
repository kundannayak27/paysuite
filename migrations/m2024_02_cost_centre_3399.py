"""Cost centre 3399 (Maintenance - general) splits into 3471 (mechanical) and 4151 (electrical).

February 2024. Finance split the maintenance budget; from the pay period starting 2024-01-29 shifts
are booked to one or the other. Shifts already stored on 3399 from that date have to be moved.

The department has no list of who is an electrician in the payroll data, so it comes from three
sources, tried in order:

    1. EXPLICIT       a hand list agreed with the maintenance manager (staff number -> centre)
    2. ELECTRICAL_PREFIXES   the 41xx staff number block the electrical apprentices were hired into
    3. grade          B2 (senior technician) on 3399 is electrical, everything else mechanical

Source 3 is a guess and is flagged as such in the plan, so the manager can look at what it did.
"""

from paysuite.migrations import rowtools
from paysuite.migrations.rowtools import Change, MigrationError

OLD = "3399"
MECHANICAL = "3471"
ELECTRICAL = "4151"
FROM_DAY = "2024-01-29"

EXPLICIT = {
    "E40871": ELECTRICAL,
    "E40912": ELECTRICAL,
    "E41033": MECHANICAL,    # electrician by trade, works the compressors
    "E52207": MECHANICAL,
}
ELECTRICAL_PREFIXES = ("E412", "E413")
GUESS_GRADE = {"B2": ELECTRICAL}


class Rule(object):
    """Why a row went where it did. Used for the plan notes and the tally."""

    EXPLICIT = "explicit"
    PREFIX = "prefix"
    GRADE = "grade-guess"
    DEFAULT = "default-guess"

    guesses = (GRADE, DEFAULT)


class Splitter(object):

    def __init__(self, explicit=None, prefixes=None):
        self.explicit = dict(EXPLICIT if explicit is None else explicit)
        self.prefixes = tuple(ELECTRICAL_PREFIXES if prefixes is None else prefixes)
        self.log = []

    def __call__(self, row):
        """(new centre, rule) for one row on 3399, or (None, reason) if it is not to be moved."""
        who = rowtools.clean(row.get("employee"))
        if rowtools.clean(row.get("cost_centre")) != OLD:
            return None, "not-3399"
        day = rowtools.day_of_stamp(row.get("clock_in"))
        if day is None:
            return None, "no-time"
        if day < FROM_DAY:
            return None, "before"
        if who in self.explicit:
            return self.explicit[who], Rule.EXPLICIT
        for prefix in self.prefixes:
            if who.startswith(prefix):
                return ELECTRICAL, Rule.PREFIX
        grade = rowtools.clean(row.get("grade")).upper()
        if grade in GUESS_GRADE:
            return GUESS_GRADE[grade], Rule.GRADE
        return MECHANICAL, Rule.DEFAULT

    def run(self, data):
        self.log = []
        for index, row in enumerate(data):
            new, rule = self(row)
            self.log.append((index, new, rule))
        return self.log


def describe():
    return ("Splits cost centre 3399 into 3471 (mechanical) and 4151 (electrical) for shifts from "
            "2024-01-29. Uses the maintenance manager's list, then the E412/E413 staff number block, "
            "then guesses from grade (B2 electrical, else mechanical). Guesses are marked as such in "
            "the plan. Earlier shifts stay on 3399.")


def plan(rows):
    header, data, was_text = rowtools.load(rows)
    rowtools.need_columns(header, ("employee", "grade", "clock_in", "cost_centre"))
    sp = Splitter()
    out = []
    for index, new, rule in sp.run(data):
        if new is None:
            if rule in ("no-time",):
                out.append(Change(index + 1, "cost_centre", OLD, None, "unplaced: " + rule))
            continue
        note = rule + (" (a guess)" if rule in Rule.guesses else "")
        out.append(Change(index + 1, "cost_centre", OLD, new, note))
    return out


def apply(rows):
    header, data, was_text = rowtools.load(rows)
    rowtools.need_columns(header, ("employee", "grade", "clock_in", "cost_centre"))
    sp = Splitter()
    for index, new, rule in sp.run(data):
        if new is not None:
            data[index]["cost_centre"] = new
    return rowtools.dump(header, data, was_text)


def guesses(rows):
    """Distinct staff numbers whose centre was decided by a guess, with the centre they got."""
    header, data, was_text = rowtools.load(rows)
    sp = Splitter()
    seen = {}
    for index, new, rule in sp.run(data):
        if new is not None and rule in Rule.guesses:
            seen[rowtools.clean(data[index].get("employee"))] = new
    return sorted(seen.items())


def tally(rows):
    header, data, was_text = rowtools.load(rows)
    sp = Splitter()
    out = {}
    for index, new, rule in sp.run(data):
        out[rule] = out.get(rule, 0) + 1
    return out


def check_explicit():
    """Sanity check of the hand list: every target must be one of the two new centres."""
    bad = [k for k, v in EXPLICIT.items() if v not in (MECHANICAL, ELECTRICAL)]
    if bad:
        raise MigrationError("bad targets in EXPLICIT for: " + ", ".join(bad))
    return len(EXPLICIT)


# TODO(2024-03): the maintenance manager wants the apprentices (TR) on 4916 (Training school) for
# their classroom days. Needs a day-of-week rule and a list of the classroom days. Not done.
def _apprentice_rule(row):
    return None


# ---------------------------------------------------------------------------------------------------
# For the maintenance manager's review (week of 2024-02-12).

def review_lines(rows):
    """One line per person on 3399 from the first day: staff number, grade, where they went, why.
    People who appear on more than one centre (a grade guess that disagrees with a prefix, say) are
    marked so that the manager looks at them first."""
    header, data, was_text = rowtools.load(rows)
    sp = Splitter()
    per = {}
    for index, new, rule in sp.run(data):
        if new is None:
            continue
        who = rowtools.clean(data[index].get("employee"))
        grade = rowtools.clean(data[index].get("grade")).upper()
        per.setdefault(who, {"grade": grade, "targets": set(), "rules": set()})
        per[who]["targets"].add(new)
        per[who]["rules"].add(rule)
    lines = []
    for who in sorted(per):
        entry = per[who]
        flag = "  <-- check" if len(entry["targets"]) > 1 else ""
        lines.append("%-8s %-3s %-10s %s%s" % (who, entry["grade"], "/".join(sorted(entry["targets"])),
                                               ",".join(sorted(entry["rules"])), flag))
    return lines


def people_by_target(rows):
    """{centre: number of distinct people} after the split."""
    header, data, was_text = rowtools.load(rows)
    sp = Splitter()
    who = {MECHANICAL: set(), ELECTRICAL: set()}
    for index, new, rule in sp.run(data):
        if new is not None:
            who.setdefault(new, set()).add(rowtools.clean(data[index].get("employee")))
    return {k: len(v) for k, v in who.items()}


def shifts_before_cut(rows):
    """Shifts still on 3399 that are earlier than FROM_DAY. They are correct as they are."""
    header, data, was_text = rowtools.load(rows)
    sp = Splitter()
    return sum(1 for index, new, rule in sp.run(data) if rule == "before")


def conflicts(rows):
    """People where two of the three sources disagree about the centre. Source 1 beats 2 beats 3
    in the migration; this lists where that mattered, so the manager can confirm the list."""
    header, data, was_text = rowtools.load(rows)
    out = []
    seen = set()
    for row in data:
        who = rowtools.clean(row.get("employee"))
        if who in seen or rowtools.clean(row.get("cost_centre")) != OLD:
            continue
        seen.add(who)
        answers = {}
        if who in EXPLICIT:
            answers["explicit"] = EXPLICIT[who]
        if any(who.startswith(p) for p in ELECTRICAL_PREFIXES):
            answers["prefix"] = ELECTRICAL
        grade = rowtools.clean(row.get("grade")).upper()
        if grade in GUESS_GRADE:
            answers["grade"] = GUESS_GRADE[grade]
        if len(set(answers.values())) > 1:
            out.append((who, answers))
    return out


def new_codes_valid():
    """Both targets must be live centres in Annex C. They are today; the check was written in case
    finance renumber again."""
    from paysuite.tables import cost_centres
    return cost_centres.is_valid(MECHANICAL) and cost_centres.is_valid(ELECTRICAL)


def old_code_closed():
    from paysuite.tables import cost_centres
    return OLD in cost_centres.CLOSED


def dry_summary(rows):
    """Short text for the run log: how many moved, how many were guesses."""
    changes = plan(rows)
    guessed = len([c for c in changes if "guess" in (c.note or "")])
    moved = len([c for c in changes if c.new is not None])
    return "3399: %d moved, %d of them guessed" % (moved, guessed)
