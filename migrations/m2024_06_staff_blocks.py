"""Staff number re-blocking: the E973 block (June 2024).

Background. Staff numbers are ``E`` plus four to six digits. Numbers starting ``E9`` belong to
agency staff, and the pay engine uses that to apply plain-time overtime and the agency fee. Over the
years some agency workers were taken on directly and kept their ``E9...`` numbers, so they were
paid as agency staff long after they were not.

HR fixed this in 2024 by creating a block of direct staff numbers inside the agency range, E973,
and moving the converted workers into it. ``E973`` followed by up to two digits is DIRECT; every
other ``E9`` number is still agency. (It looks like a hack because it is one. The numbers could not
be moved out of E9 without reissuing badge cards.)

What this migration does
------------------------
For each conversion (old number, new number, effective day):

* timesheet rows: the employee number is changed on shifts that start ON OR AFTER the effective
  day. Earlier shifts stay under the old number, because that is how they were paid and billed
  (agency rate rules, agency fee) and rewriting them would change the cost of closed periods;
* ytd store rows (column ``staff``): there is no date, so the old number is renamed. If the store
  already has a row for the new number the migration stops; merging two people's totals is a
  decision for payroll, not a script.

A row whose clock-in cannot be read is left alone and reported.

``CONVERSIONS`` is the list HR signed off. Keep it sorted by old number.
"""

from __future__ import annotations

import re

from paysuite.migrations import rowtools
from paysuite.migrations.rowtools import Change, MigrationError

STAFF_RE = re.compile(r"^E\d{4,6}$")
DIRECT_BLOCK = "E973"

# old number -> (new number, effective day).
CONVERSIONS: dict[str, tuple[str, str]] = {
    "E90417": ("E97301", "2024-03-04"),
    "E90988": ("E97302", "2024-03-04"),
    "E91250": ("E97303", "2024-03-18"),
    "E91833": ("E97304", "2024-03-18"),
    "E92064": ("E97305", "2024-04-01"),
    "E92611": ("E97306", "2024-04-01"),
    "E93175": ("E97307", "2024-04-15"),
    "E94402": ("E97308", "2024-04-29"),
    "E95520": ("E97309", "2024-04-29"),
    "E96893": ("E97310", "2024-05-13"),
    "E98127": ("E97311", "2024-05-13"),
    "E98750": ("E97312", "2024-05-27"),
}


def describe() -> str:
    return (
        "Moves converted agency workers into the direct E973 staff number block. Timesheet rows are "
        "renumbered from each person's effective day (earlier shifts keep the agency number); the "
        "YTD store renames the number outright and stops if the new number already has a row. "
        f"{len(CONVERSIONS)} conversions in the signed-off list."
    )


def block_of(number: str) -> str:
    """'direct-973', 'agency', 'direct' or 'invalid' for a staff number."""
    number = number.strip().upper()
    if not STAFF_RE.match(number):
        return "invalid"
    match number[:2]:
        case "E9":
            return "direct-973" if number.startswith(DIRECT_BLOCK) else "agency"
        case _:
            return "direct"


def is_agency(number: str) -> bool:
    return block_of(number) == "agency"


def check_conversions(table: dict[str, tuple[str, str]] | None = None) -> list[str]:
    """Problems with a conversion list, as text. Empty means it is usable."""
    table = CONVERSIONS if table is None else table
    problems: list[str] = []
    seen_new: dict[str, str] = {}
    for old, (new, day) in sorted(table.items()):
        if block_of(old) != "agency":
            problems.append(f"{old}: old number is not an agency number")
        if block_of(new) != "direct-973":
            problems.append(f"{old}: new number {new} is not in the {DIRECT_BLOCK} block")
        if new in table:
            problems.append(f"{old}: new number {new} is itself being converted (chain)")
        if new in seen_new:
            problems.append(f"{old}: new number {new} also given to {seen_new[new]}")
        seen_new[new] = old
        if rowtools.day_of_stamp(day + " 00:00") is None:
            problems.append(f"{old}: effective day {day!r} is not a date")
    return problems


def next_free(taken: set[str], start: int = 1) -> str:
    """Next unused number in the E973 block, counting up from E97301 (two digit suffix 01-99)."""
    for suffix in range(start, 100):
        number = f"{DIRECT_BLOCK}{suffix:02d}"
        if number not in taken:
            return number
    raise MigrationError("the E973 block is full")


def propose(old_numbers: list[str], taken: set[str], day: str) -> dict[str, tuple[str, str]]:
    """Conversion entries for ``old_numbers``, allocated from the free end of the block.

    For the next batch of conversions. Does not change CONVERSIONS; print the result and paste it
    in once HR have agreed it.
    """
    out: dict[str, tuple[str, str]] = {}
    used = set(taken)
    for old in sorted(old_numbers):
        new = next_free(used)
        used.add(new)
        out[old] = (new, day)
    return out


# -------------------------------------------------------------------------------------------------
def _kind(header: list[str]) -> str:
    if "employee" in header and "clock_in" in header:
        return "timesheet"
    if "staff" in header:
        return "ytd"
    raise MigrationError("neither a timesheet (employee, clock_in) nor a ytd store (staff)")


def _timesheet_changes(data: list[dict[str, str]], table) -> list[Change]:
    out: list[Change] = []
    in_data = {rowtools.clean(r.get("employee")) for r in data}
    for old, (new, _) in table.items():
        if new in in_data and old in in_data:
            # both numbers worked in the same file: fine as long as the dates do not overlap, and
            # that is exactly what the effective day guarantees. Nothing to do.
            pass
    for number, row in enumerate(data, 1):
        who = rowtools.clean(row.get("employee"))
        if who not in table:
            continue
        new, day = table[who]
        when = rowtools.day_of_stamp(row.get("clock_in"))
        if when is None:
            out.append(Change(number, "employee", who, None, "unplaced: clock-in not readable"))
        elif when >= day:
            out.append(Change(number, "employee", who, new, f"effective {day}"))
    return out


def _ytd_changes(data: list[dict[str, str]], table) -> list[Change]:
    out: list[Change] = []
    present = {rowtools.clean(r.get("staff")) for r in data}
    for number, row in enumerate(data, 1):
        who = rowtools.clean(row.get("staff"))
        if who not in table:
            continue
        new, _ = table[who]
        if new in present:
            raise MigrationError(
                f"ytd store already has a row for {new}; {who} cannot be renamed to it "
                "(merging the totals is a payroll decision)"
            )
        out.append(Change(number, "staff", who, new, "renamed"))
    return out


def plan(rows, table=None) -> list[Change]:
    table = CONVERSIONS if table is None else table
    header, data, _ = rowtools.load(rows)
    if _kind(header) == "timesheet":
        return _timesheet_changes(data, table)
    return _ytd_changes(data, table)


def apply(rows, table=None):
    table = CONVERSIONS if table is None else table
    bad = check_conversions(table)
    if bad:
        raise MigrationError("conversion list is not usable: " + "; ".join(bad[:3]))
    header, data, was_text = rowtools.load(rows)
    kind = _kind(header)
    changes = _timesheet_changes(data, table) if kind == "timesheet" else _ytd_changes(data, table)
    column = "employee" if kind == "timesheet" else "staff"
    for change in changes:
        if change.new is not None:
            data[change.row - 1][column] = change.new
    return rowtools.dump(header, data, was_text)


def agency_after(rows, table=None) -> dict[str, int]:
    """Count of rows per staff number that the pay engine will still treat as agency after the
    migration. For a timesheet this should only be people who were not converted, plus converted
    people's shifts before their effective day."""
    header, data, _ = rowtools.load(apply(rows, table))
    column = "employee" if "employee" in header else "staff"
    return rowtools.count_by([r for r in data if is_agency(rowtools.clean(r.get(column)))], column)


def reverse_table(table=None) -> dict[str, tuple[str, str]]:
    """new -> (old, effective day), for backing the migration out of a ytd store."""
    table = CONVERSIONS if table is None else table
    return {new: (old, day) for old, (new, day) in table.items()}


# This is what the first version looked like, before the effective day was added. It renumbered
# every shift, which turned the March agency invoices upside down (the fee was no longer charged).
# Kept as a warning; not reachable from plan() or apply().
def _renumber_everything(data, table):  # pragma: no cover
    for row in data:
        who = row.get("employee", "").strip()
        if who in table:
            row["employee"] = table[who][0]
    return data


# -------------------------------------------------------------------------------------------------
# Checks for payroll and HR, run before and after.

def before_after_blocks(rows, table=None) -> dict[str, dict[str, int]]:
    """Rows per block ('agency', 'direct', 'direct-973') before and after the migration, as
    {'before': {...}, 'after': {...}}. The agency count must go down by exactly the number of
    renumbered rows, and the direct-973 count up by the same."""
    header, data, _ = rowtools.load(rows)
    column = "employee" if "employee" in header else "staff"

    def tally(items):
        out: dict[str, int] = {}
        for row in items:
            kind = block_of(rowtools.clean(row.get(column)))
            out[kind] = out.get(kind, 0) + 1
        return out

    after_header, after_rows, _ = rowtools.load(apply(rows, table))
    return {"before": tally(data), "after": tally(after_rows)}


def balanced(rows, table=None) -> bool:
    """True when the block counts moved the way before_after_blocks says they must."""
    counts = before_after_blocks(rows, table)
    moved = len([c for c in plan(rows, table) if c.new is not None])
    b, a = counts["before"], counts["after"]
    return (
        b.get("agency", 0) - a.get("agency", 0) == moved
        and a.get("direct-973", 0) - b.get("direct-973", 0) == moved
        and b.get("direct", 0) == a.get("direct", 0)
    )


def invalid_numbers(rows) -> list[str]:
    """Staff numbers in the data that are not E plus four to six digits. Not changed by anything here,
    but they stop block_of() from classifying a row, so they are listed."""
    header, data, _ = rowtools.load(rows)
    column = "employee" if "employee" in header else "staff"
    bad = {rowtools.clean(r.get(column)) for r in data if block_of(rowtools.clean(r.get(column))) == "invalid"}
    return sorted(bad)


def converted_people(rows, table=None) -> list[tuple[str, str, int, int]]:
    """For each conversion present in a timesheet: (old, new, rows on old number kept, rows moved).
    'kept' are the shifts before the effective day."""
    table = CONVERSIONS if table is None else table
    header, data, _ = rowtools.load(rows)
    if "employee" not in header:
        return []
    out = []
    for old, (new, day) in sorted(table.items()):
        kept = moved = 0
        for row in data:
            if rowtools.clean(row.get("employee")) != old:
                continue
            when = rowtools.day_of_stamp(row.get("clock_in"))
            if when is not None and when >= day:
                moved += 1
            else:
                kept += 1
        if kept or moved:
            out.append((old, new, kept, moved))
    return out


def e973_in_use(rows) -> list[str]:
    """Distinct numbers in the E973 block present in the data, sorted. Compared with CONVERSIONS this
    shows direct staff who were hired straight into the block."""
    header, data, _ = rowtools.load(rows)
    column = "employee" if "employee" in header else "staff"
    return sorted({rowtools.clean(r.get(column)) for r in data
                   if block_of(rowtools.clean(r.get(column))) == "direct-973"})


def free_numbers(rows, how_many: int = 5) -> list[str]:
    """The next few unused E973 numbers, given the data, so HR can see how much room is left."""
    taken = set(e973_in_use(rows)) | {new for new, _ in CONVERSIONS.values()}
    out = []
    used = set(taken)
    for _ in range(how_many):
        try:
            number = next_free(used)
        except MigrationError:
            break
        used.add(number)
        out.append(number)
    return out


def table_lines(table=None) -> list[str]:
    table = CONVERSIONS if table is None else table
    return [f"{old} -> {new}  from {day}" for old, (new, day) in sorted(table.items())]
