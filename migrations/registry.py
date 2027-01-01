"""The migration registry and runner.

``ENTRIES`` lists every migration in date order with the kind of data it works on. Modules are
imported only when asked for (some of them are old and a bit noisy about it), and each one is
checked for describe/plan/apply the first time it is loaded.

    from paysuite.migrations import registry
    result = registry.run("2022-04-ytd-issue3", csv_text)          # dry run by default
    result = registry.run("2022-04-ytd-issue3", csv_text, dry_run=False)

``kind`` is ``timesheet`` or ``ytd``. ``chain()`` gives the ytd migrations needed to bring a store
from one issue to another, which is what people actually ask for.

The migrations do not agree on what plan() and apply() return (they were written by six people over
ten years); ``normalise_changes`` and ``normalise_output`` here take care of that so the callers do
not have to.
"""

import importlib

from paysuite.migrations import ledger, report
from paysuite.migrations.rowtools import Change, MigrationError

PACKAGE = "paysuite.migrations."

# (ident, module, kind, one-line title)
ENTRIES = [
    ("2014-09-grades", "m2014_09_grade_codes", "timesheet", "grade spellings to two character codes"),
    ("2016-03-grades", "m2016_03_grade_codes", "timesheet", "issue 2 terminal grade codes"),
    ("2017-05-sites", "m2017_05_site_codes", "timesheet", "site code renumbering"),
    ("2018-02-v6", "m2018_02_timesheet_v6", "timesheet", "timesheet v5 -> v6"),
    ("2019-11-cc2300", "m2019_11_cost_centre_split", "timesheet", "2300 splits into 2126 / 2307"),
    ("2020-07-ytd-issue2", "m2020_07_ytd_issue1_to_2", "ytd", "YTD store pence to pounds"),
    ("2021-03-clock-stamps", "m2021_03_clock_stamps", "timesheet", "clock stamp repair"),
    ("2022-04-ytd-issue3", "m2022_04_ytd_store_issue3", "ytd", "YTD store adds rest_premiums"),
    ("2023-08-cc-merge", "m2023_08_cost_centre_merge", "timesheet", "closed cost centres folded in"),
    ("2024-02-cc3399", "m2024_02_cost_centre_3399", "timesheet", "3399 splits into 3471 / 4151"),
    ("2024-06-staff-blocks", "m2024_06_staff_blocks", "both", "E973 direct staff block"),
]

KINDS = ("timesheet", "ytd", "both")

# ytd store issue -> the migration that produces the NEXT issue
YTD_STEPS = {
    1: "2020-07-ytd-issue2",
    2: "2022-04-ytd-issue3",
}

_loaded = {}


class RunResult(object):
    """What a run did (or would do). ``output`` is None for a dry run."""

    def __init__(self, ident, title, changes, output, dry_run, notes=None):
        self.ident = ident
        self.title = title
        self.changes = changes
        self.output = output
        self.dry_run = dry_run
        self.notes = notes or []

    @property
    def count(self):
        return len([c for c in self.changes if c.new is not None])

    @property
    def unresolved(self):
        return [c for c in self.changes if c.new is None]

    def __repr__(self):
        return "RunResult(%s, %d change(s)%s)" % (self.ident, len(self.changes), ", dry" if self.dry_run else "")


def _entry(ident):
    for entry in ENTRIES:
        if entry[0] == ident:
            return entry
    raise MigrationError("no migration called %r (try registry.idents())" % ident)


def idents(kind=None):
    """Idents in date order, optionally only those that work on ``kind`` data."""
    out = []
    for ident, module, k, title in ENTRIES:
        if kind is None or k == kind or k == "both":
            out.append(ident)
    return out


def load(ident):
    """The module for an ident. Raises MigrationError if it lacks describe, plan or apply."""
    if ident in _loaded:
        return _loaded[ident]
    entry = _entry(ident)
    mod = importlib.import_module(PACKAGE + entry[1])
    for name in ("describe", "plan", "apply"):
        if not callable(getattr(mod, name, None)):
            raise MigrationError("%s has no %s()" % (entry[1], name))
    _loaded[ident] = mod
    return mod


def describe(ident):
    return load(ident).describe()


# -- the adapters ----------------------------------------------------------------------------------
def as_change(item):
    """One plan() item as a Change. Understands Change, dict, and the 4- and 5-tuples that the older
    modules return; the two shapes of the 2018 converter ('row'/'skip' tuples) as well."""
    if isinstance(item, Change):
        return item
    if isinstance(item, dict):
        return Change(item.get("row"), item.get("field", "*"), item.get("old"), item.get("new"),
                      item.get("note", ""))
    if isinstance(item, (tuple, list)):
        if item and item[0] == "row":
            return Change(item[1], "*", item[2] + " " + item[3], "converted", "v5 record")
        if item and item[0] == "skip":
            return Change(item[1], "*", "line", None, item[2])
        if len(item) == 3:
            return Change(item[0], item[1], item[2], None, "")
        if len(item) == 4:
            return Change(item[0], item[1], item[2], item[3], "")
        if len(item) >= 5:
            new = item[3]
            if new == "ERROR":
                new = None
            return Change(item[0], item[1], item[2], new, str(item[4]))
    raise MigrationError("cannot read plan item %r" % (item,))


def normalise_changes(items):
    return [as_change(item) for item in items]


def normalise_output(result):
    """apply() returns rows/text, or (rows/text, count). Give back just the first."""
    if isinstance(result, tuple) and len(result) == 2 and isinstance(result[1], int):
        return result[0]
    return result


# -- running ---------------------------------------------------------------------------------------
def run(ident, data, dry_run=True, applied=None, **options):
    """Run one migration over ``data`` (list of dicts or CSV text; for the v6 conversion, the lines).

    ``applied`` is an optional list of idents (or a ledger) of what has already been done to this
    data; running one of those again is refused. ``options`` go to plan()/apply() as they are, for
    the few that take any.
    """
    _, module, kind, title = _entry(ident)
    if applied is not None and ledger.has(applied, ident):
        raise MigrationError("%s has already been applied to this data" % ident)
    mod = load(ident)
    changes = normalise_changes(mod.plan(data, **options))
    if dry_run:
        return RunResult(ident, title, changes, None, True)
    output = normalise_output(mod.apply(data, **options))
    return RunResult(ident, title, changes, output, False)


def run_many(idents_in_order, data, dry_run=True, applied=None):
    """Chain of runs. In a dry run each step is planned against the ORIGINAL data, since the earlier
    steps have not happened; for a real run each gets the output of the one before.

    Returns the list of RunResults. Stops at the first error and re-raises it with the ident added.
    """
    results = []
    current = data
    for ident in idents_in_order:
        try:
            result = run(ident, current, dry_run=dry_run, applied=applied)
        except MigrationError as exc:
            raise MigrationError("%s: %s" % (ident, exc))
        results.append(result)
        if not dry_run:
            current = result.output
    return results


def chain(from_issue, to_issue=3):
    """Idents that bring a ytd store from ``from_issue`` to ``to_issue``."""
    if from_issue > to_issue:
        raise MigrationError("cannot go back from issue %d to %d" % (from_issue, to_issue))
    out = []
    for issue in range(from_issue, to_issue):
        if issue not in YTD_STEPS:
            raise MigrationError("no migration from ytd issue %d" % issue)
        out.append(YTD_STEPS[issue])
    return out


def listing():
    """Lines for 'what is there?'"""
    lines = []
    for ident, module, kind, title in ENTRIES:
        lines.append("%-22s %-9s %s" % (ident, kind, title))
    return lines


def check_all():
    """Import every module and check its interface. Returns a list of problems (empty is good)."""
    problems = []
    for ident, module, kind, title in ENTRIES:
        try:
            load(ident)
        except (ImportError, MigrationError) as exc:
            problems.append("%s: %s" % (ident, exc))
    return problems


def main(argv=None):
    """Tiny command line: ``list`` | ``describe IDENT`` | ``dry-run IDENT FILE``.

    Reading the file happens here, not in the migrations. Nothing is ever written; applying a
    migration is done from a script so that somebody has to write down what they ran.
    """
    import sys
    argv = list(sys.argv[1:] if argv is None else argv)
    if not argv or argv[0] == "list":
        print("\n".join(listing()))
        return 0
    if argv[0] == "describe" and len(argv) == 2:
        print(describe(argv[1]))
        return 0
    if argv[0] == "dry-run" and len(argv) == 3:
        with open(argv[2], "r", encoding="latin-1") as handle:
            text = handle.read()
        result = run(argv[1], text, dry_run=True)
        print(report.render(result))
        return 0
    print("usage: registry list | describe IDENT | dry-run IDENT FILE")
    return 2


if __name__ == "__main__":
    raise SystemExit(main())


# ---------------------------------------------------------------------------------------------------
# Order and selection helpers.

def position(ident):
    """0-based place of an ident in ENTRIES."""
    for i, entry in enumerate(ENTRIES):
        if entry[0] == ident:
            return i
    raise MigrationError("no migration called %r" % ident)


def since(ident, kind=None):
    """Idents from ``ident`` onwards (inclusive) in date order, optionally one kind only."""
    start = position(ident)
    out = []
    for entry in ENTRIES[start:]:
        if kind is None or entry[2] == kind or entry[2] == "both":
            out.append(entry[0])
    return out


def pending(applied, kind=None):
    """Idents of ``kind`` not yet applied according to ``applied`` (ledger text, entries or idents),
    in date order."""
    done = ledger.idents_in(applied)
    return [i for i in idents(kind) if i not in done]


def year_of(ident):
    """The four digit year at the front of an ident."""
    return int(ident[:4])


def by_year():
    """{year: [idents]}"""
    out = {}
    for entry in ENTRIES:
        out.setdefault(year_of(entry[0]), []).append(entry[0])
    return out


def title_of(ident):
    return _entry(ident)[3]


def kind_of(ident):
    return _entry(ident)[2]


def preflight(ident, data):
    """Short list of reasons not to run ``ident`` on ``data``; empty means go ahead.

    Cheap checks only: that the columns the migration needs are there. The migrations check again
    themselves, this just gives the operator the answer before reading a long traceback.
    """
    from paysuite.migrations import rowtools
    needs = {
        "2014-09-grades": ("grade",),
        "2016-03-grades": ("grade",),
        "2017-05-sites": ("site", "clock_in"),
        "2019-11-cc2300": ("site", "grade", "cost_centre", "clock_in"),
        "2020-07-ytd-issue2": ("staff", "ytd_gross", "ytd_pension"),
        "2021-03-clock-stamps": ("clock_in", "clock_out"),
        "2022-04-ytd-issue3": ("staff", "ytd_gross", "ytd_pension"),
        "2023-08-cc-merge": ("employee", "site", "cost_centre"),
        "2024-02-cc3399": ("employee", "grade", "clock_in", "cost_centre"),
    }
    wanted = needs.get(ident)
    if wanted is None:
        return []
    if ident == "2018-02-v6":
        return []
    try:
        header, _, _ = rowtools.load(data)
    except MigrationError as exc:
        return [str(exc)]
    return ["missing column %s" % name for name in wanted if name not in header]


def run_chain_report(idents_in_order, data):
    """Dry run of several migrations, as one text. Each step is planned on the original data (the
    earlier steps are not applied), which is only a fair picture if the steps touch different
    columns; the text says so when two of them touch the same one."""
    results = run_many(idents_in_order, data, dry_run=True)
    seen = {}
    notes = []
    for r in results:
        for c in r.changes:
            seen.setdefault(c.field, set()).add(r.ident)
    for field, who in sorted(seen.items()):
        if len(who) > 1 and field != "*":
            notes.append("column %s is changed by %s: plans overlap" % (field, ", ".join(sorted(who))))
    for r in results:
        r.notes.extend(notes)
    return report.render_many(results)


def dependencies(ident):
    """Idents that should be applied before ``ident`` on the same data. Only the ones that matter:
    most migrations do not care what order they are in."""
    table = {
        "2022-04-ytd-issue3": ["2020-07-ytd-issue2"],
        "2024-02-cc3399": ["2019-11-cc2300"],
        "2023-08-cc-merge": ["2017-05-sites"],
    }
    return list(table.get(ident, []))


def missing_dependencies(ident, applied):
    done = ledger.idents_in(applied)
    return [d for d in dependencies(ident) if d not in done]
