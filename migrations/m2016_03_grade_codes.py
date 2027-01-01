"""Issue 2 grade codes -> PS grade codes (March 2016).

When the issue 2 terminals went in they sent T1, T2 (trainee years one and two), N1 (night
technician) and SUP (shift supervisor). The pay tables were changed to TR, NT and S1 at the same time
and the stored data was brought into line with this.

Author: Priya (payroll systems), reviewed by Dave Okonkwo.

Things that were argued about at the time and are written down so nobody argues again:

* T1 and T2 both become TR. The rate was the same for both under issue 2, so no pay changes. The
  difference is lost. ``Collapsed`` remembers which rows had which, for the training team.
* Lower case and padded codes are normalised first (the terminals were not consistent).
* A grade that is not in the table is NOT touched; plan() lists it so somebody can look.
"""

from paysuite.tables import grades

__all__ = ["describe", "plan", "apply", "GradeCodeMigration"]

OLD_TO_NEW = {
    "T1": "TR",
    "T2": "TR",
    "N1": "NT",
    "SUP": "S1",
}

# Codes that look like grades from a very old terminal (see m2014). Not our business here.
_BELONGS_TO_2014 = ("OP", "OPS", "TCH", "STCH", "SPV", "TRN")


class Collapsed(object):
    """Remembers T1/T2 rows because TR has no year in it. One per migration run."""

    def __init__(self):
        self.by_year = {"T1": [], "T2": []}
        self.both = set()

    def note(self, rownum, old, employee):
        if old in self.by_year:
            self.by_year[old].append((rownum, employee))

    def finish(self):
        first = set(e for _, e in self.by_year["T1"])
        second = set(e for _, e in self.by_year["T2"])
        self.both = first & second
        return self

    def lines(self):
        out = []
        out.append("T1 rows: %d, T2 rows: %d" % (len(self.by_year["T1"]), len(self.by_year["T2"])))
        if self.both:
            out.append("seen in both years: " + ", ".join(sorted(self.both)))
        return out


class GradeCodeMigration(object):

    def __init__(self, table=None, grade_field="grade", employee_field="employee"):
        self.table = dict(OLD_TO_NEW if table is None else table)
        self.grade_field = grade_field
        self.employee_field = employee_field
        self.collapsed = Collapsed()
        self.unrecognised = {}

    # -- reading -----------------------------------------------------------------------------------
    def _split_text(self, text):
        lines = text.replace("\r\n", "\n").split("\n")
        while lines and lines[-1].strip() == "":
            lines.pop()
        if not lines:
            return [], []
        header = [h.strip() for h in lines[0].split(",")]
        rows = []
        for ln in lines[1:]:
            if not ln.strip():
                continue
            parts = ln.split(",")
            if len(parts) < len(header):
                parts += [""] * (len(header) - len(parts))
            rows.append(dict(zip(header, parts)))
        return header, rows

    def _join_text(self, header, rows):
        out = [",".join(header)]
        for row in rows:
            out.append(",".join(str(row.get(h, "")) for h in header))
        return "\n".join(out) + "\n"

    # -- the work ----------------------------------------------------------------------------------
    def _new_code(self, raw):
        """(new code or None, reason). None means leave the row alone."""
        code = ("" if raw is None else str(raw)).strip().upper()
        if code == "":
            return None, "blank"
        if code in self.table:
            return self.table[code], "renamed"
        if grades.known_grade(code):
            if code != raw:
                return code, "tidied"
            return None, "current"
        return None, "unknown"

    def plan(self, rows):
        if isinstance(rows, str):
            header, rows = self._split_text(rows)
        found = []
        self.collapsed = Collapsed()
        self.unrecognised = {}
        for num, row in enumerate(rows, 1):
            raw = row.get(self.grade_field)
            new, why = self._new_code(raw)
            if why == "unknown":
                key = str(raw).strip().upper()
                self.unrecognised[key] = self.unrecognised.get(key, 0) + 1
                continue
            if new is None:
                continue
            old = str(raw).strip().upper()
            self.collapsed.note(num, old, str(row.get(self.employee_field, "")).strip())
            found.append({"row": num, "field": self.grade_field, "old": raw, "new": new, "note": why})
        self.collapsed.finish()
        return found

    def apply(self, rows):
        was_text = isinstance(rows, str)
        if was_text:
            header, rows = self._split_text(rows)
        else:
            header = None
        out = []
        for row in rows:
            row = dict(row)
            new, why = self._new_code(row.get(self.grade_field))
            if new is not None:
                row[self.grade_field] = new
            out.append(row)
        if was_text:
            return self._join_text(header, out)
        return out

    def description(self):
        pairs = ", ".join("%s->%s" % (old, new) for old, new in sorted(self.table.items()))
        return ("Renames the issue 2 terminal grade codes (%s). T1 and T2 merge into TR; the "
                "year is not kept in the data. Unknown codes are reported, not changed." % pairs)


# Module level entry points, the way the runner wants them. One shared instance is fine: the
# migration keeps nothing between runs except the report notes, and plan() resets those.
_M = GradeCodeMigration()


def describe():
    return _M.description()


def plan(rows):
    return _M.plan(rows)


def apply(rows):
    return _M.apply(rows)


def collapsed_report():
    """Lines about the T1/T2 merge from the last plan(). Empty before the first plan()."""
    return _M.collapsed.lines()


def unrecognised():
    return dict(_M.unrecognised)


# Dead path. Was going to graduate T2 trainees to A1 here when they reached 24 months (see
# tables.grades.TRAINEE_GRADUATES_TO) but HR decided to do it by hand on the anniversary instead.
def _graduate(rows, today):  # pragma: no cover
    raise NotImplementedError("graduation is done by HR, not by a migration")


# ---------------------------------------------------------------------------------------------------
# Support the training team asked for (April 2016). Written after the run, from its output.

class TraineeRoll(object):
    """People who were on T1 or T2 in the data, with the first and last day they were seen.

    The data is only what is passed in, so for a real roll it has to be the whole archive.
    """

    def __init__(self):
        self.people = {}

    def add(self, row):
        code = str(row.get("grade", "")).strip().upper()
        if code not in ("T1", "T2", "TR"):
            return
        who = str(row.get("employee", "")).strip()
        day = str(row.get("clock_in", ""))[:10]
        entry = self.people.setdefault(who, {"first": day, "last": day, "codes": set()})
        entry["codes"].add(code)
        if day and (not entry["first"] or day < entry["first"]):
            entry["first"] = day
        if day and day > entry["last"]:
            entry["last"] = day

    def lines(self):
        out = []
        for who in sorted(self.people):
            e = self.people[who]
            out.append("%-8s %s .. %s  %s" % (who, e["first"], e["last"], "/".join(sorted(e["codes"]))))
        return out

    def moved_up(self):
        """People seen as T1 and later as T2 -- i.e. who really did progress."""
        return sorted(w for w, e in self.people.items() if "T1" in e["codes"] and "T2" in e["codes"])


def trainee_roll(rows):
    if isinstance(rows, str):
        _, rows = _M._split_text(rows)
    roll = TraineeRoll()
    for row in rows:
        roll.add(row)
    return roll


def counts_after(rows):
    """{grade: count} after apply(), to compare with the pay table listing."""
    out = apply(rows)
    if isinstance(out, str):
        _, out = _M._split_text(out)
    tally = {}
    for row in out:
        code = str(row.get("grade", "")).strip().upper()
        tally[code] = tally.get(code, 0) + 1
    return tally


def rates_unchanged():
    """The 2016 agreement was that no rate moved with the rename. Check it against the pay table:
    every new code must have a rate. Returns the codes that do not (should be empty)."""
    return [new for new in set(OLD_TO_NEW.values()) if not grades.known_grade(new)]


def night_grade_rows(rows):
    """Row numbers of NT shifts that do not touch the night band at all. The night technician
    supplement is 35% of the night hours so a day shift under NT is harmless but odd; supervisors
    asked to see them. Clock-in hour 06-21 with clock-out the same day."""
    if isinstance(rows, str):
        _, rows = _M._split_text(rows)
    found = []
    for n, row in enumerate(rows, 1):
        code = str(row.get("grade", "")).strip().upper()
        if code not in ("N1", "NT"):
            continue
        cin = str(row.get("clock_in", ""))
        cout = str(row.get("clock_out", ""))
        if len(cin) == 16 and len(cout) == 16 and cin[:10] == cout[:10]:
            hour_in = int(cin[11:13]) if cin[11:13].isdigit() else -1
            hour_out = int(cout[11:13]) if cout[11:13].isdigit() else 99
            if 6 <= hour_in and hour_out < 22:
                found.append(n)
    return found
