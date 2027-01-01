"""YTD store issue 2 -> issue 3 (April 2022).

PS-27 issue 3 caps the rest premium at three a pay period, and to police the cap across the tax
year the store now keeps a running count of the premiums each person has had. That is a new fourth
column:

    staff,ytd_gross,ytd_pension              (issue 2)
    staff,ytd_gross,ytd_pension,rest_premiums   (issue 3)

``rest_premiums`` is a COUNT, a plain integer. It is not money and must not be given decimals, which
is what the first draft of this did (the lines in the money-column list were copied from the issue 2
migration). Do not add it to ``MONEY``.

The money columns are not touched. They must already be in the issue 2 layout (pounds, two
decimals); a store still in pence is refused, with a message that says to run the 2020 migration
first, because converting it silently would give every count a hundredth of its meaning.

Counts: the issue 2 store never recorded them, so for an existing store the honest starting value
is 0. If the previous year's premium counts are known from the period close reports, pass them as
``counts={"E1234": 2, ...}`` through ``apply_with_counts``.
"""

from __future__ import annotations

from paysuite.migrations.rowtools import Change, MigrationError, add_column, emit_csv, load, need_columns

NEW_COLUMN = "rest_premiums"
MONEY = ("ytd_gross", "ytd_pension")
# Three a period, 26 periods in the tax year. A count above this was not produced by payroll.
MAX_PLAUSIBLE = 3 * 26


def describe() -> str:
    return (
        "YTD store issue 2 -> 3: adds the rest_premiums count column (integer, default 0) after "
        "ytd_pension. Money columns are unchanged and must already hold pounds with two decimals. "
        "A store that already has the column is returned as it is."
    )


class Issue3Upgrade:
    """One upgrade run. Holds what it saw so the report can say something useful."""

    def __init__(self, counts: dict[str, int] | None = None) -> None:
        self.counts = dict(counts or {})
        self.header: list[str] = []
        self.rows: list[dict[str, str]] = []
        self.was_text = False
        self.already = False
        self.unmatched: list[str] = []
        self.suspicious: list[tuple[int, str, int]] = []

    # -- steps -----------------------------------------------------------------------------------
    def read(self, data) -> "Issue3Upgrade":
        self.header, self.rows, self.was_text = load(data)
        need_columns(self.header, ("staff",) + MONEY, "ytd store")
        self.already = NEW_COLUMN in self.header
        return self

    def check_issue2(self) -> None:
        for number, row in enumerate(self.rows, 1):
            for col in MONEY:
                cell = str(row.get(col, "")).strip()
                if cell == "":
                    continue
                if "." not in cell:
                    raise MigrationError(
                        f"row {number} {col} is {cell!r}: no decimal point, so this store is still "
                        "issue 1 (pence). Run m2020_07_ytd_issue1_to_2 first."
                    )
                pounds, _, pence = cell.lstrip("+-").partition(".")
                if len(pence) != 2 or not (pounds + pence).isdigit():
                    raise MigrationError(f"row {number} {col} is {cell!r}: not pounds and two decimals")

    def count_for(self, staff: str) -> int:
        return int(self.counts.get(staff.strip(), 0))

    def changes(self) -> list[Change]:
        out: list[Change] = []
        if self.already:
            return out
        known = set()
        for number, row in enumerate(self.rows, 1):
            staff = str(row.get("staff", "")).strip()
            known.add(staff)
            value = self.count_for(staff)
            note = "from counts" if staff in self.counts else "default"
            out.append(Change(number, NEW_COLUMN, None, str(value), note))
        self.unmatched = sorted(set(self.counts) - known)
        return out

    def build(self) -> list[dict[str, str]]:
        if self.already:
            return [dict(r) for r in self.rows]
        built = []
        for number, row in enumerate(self.rows, 1):
            row = dict(row)
            value = self.count_for(str(row.get("staff", "")))
            if value < 0:
                raise MigrationError(f"row {number}: negative premium count {value}")
            if value > MAX_PLAUSIBLE:
                self.suspicious.append((number, str(row.get("staff", "")), value))
            row[NEW_COLUMN] = str(value)
            built.append(row)
        return built

    def new_header(self) -> list[str]:
        return add_column(self.header, NEW_COLUMN, after="ytd_pension")

    def finish(self, rows: list[dict[str, str]]):
        if self.was_text:
            return emit_csv(self.new_header(), rows)
        return rows


def plan(rows) -> list[Change]:
    up = Issue3Upgrade().read(rows)
    if not up.already:
        up.check_issue2()
    return up.changes()


def apply(rows):
    up = Issue3Upgrade().read(rows)
    if not up.already:
        up.check_issue2()
    return up.finish(up.build())


def apply_with_counts(rows, counts: dict[str, int]):
    """As apply(), with known premium counts. Staff numbers in ``counts`` that are not in the store
    are an error: it means the counts came from a different year or a different population."""
    up = Issue3Upgrade(counts).read(rows)
    if not up.already:
        up.check_issue2()
    up.changes()
    if up.unmatched:
        raise MigrationError("counts given for staff not in the store: " + ", ".join(up.unmatched))
    return up.finish(up.build())


def counts_from_period_close(lines) -> dict[str, int]:
    """Premium counts from period close lines of the form ``E1234 3`` (staff, premiums paid).

    The period close reports have been written in at least two layouts. This reads the 2021 one;
    anything it does not recognise is skipped silently, which is how a count of zero for a whole
    site went unnoticed once. Look at the length of what comes back.
    """
    totals: dict[str, int] = {}
    for line in lines:
        parts = line.split()
        if len(parts) != 2:
            continue
        staff, number = parts
        if not (staff.startswith("E") and number.isdigit()):
            continue
        totals[staff] = totals.get(staff, 0) + int(number)
    return totals


def downgrade(rows):
    """Issue 3 -> issue 2: drops the count column. Information is lost; used only to feed the one
    external extract that still reads the three column layout."""
    header, data, was_text = load(rows)
    if NEW_COLUMN not in header:
        return emit_csv(header, data) if was_text else data
    kept = [h for h in header if h != NEW_COLUMN]
    data = [{k: v for k, v in r.items() if k != NEW_COLUMN} for r in data]
    return emit_csv(kept, data) if was_text else data


def layout_of(rows) -> int:
    """Which issue of the store a set of rows is in: 1, 2 or 3. 0 if it cannot be told."""
    try:
        header, data, _ = load(rows)
    except MigrationError:
        return 0
    if NEW_COLUMN in header:
        return 3
    for row in data:
        for col in MONEY:
            cell = str(row.get(col, "")).strip()
            if cell:
                return 2 if "." in cell else 1
    return 0


# ---------------------------------------------------------------------------------------------------
# Reconciliation helpers used for the April 2022 run (and handy for the next tax year's roll over).

def totals(rows) -> dict[str, int]:
    """Row count and the sum of the counts in an issue 3 store: {'rows': n, 'premiums': total}."""
    header, data, _ = load(rows)
    need_columns(header, (NEW_COLUMN,))
    total = 0
    for row in data:
        cell = str(row.get(NEW_COLUMN, "")).strip()
        if cell.isdigit():
            total += int(cell)
    return {"rows": len(data), "premiums": total}


def money_untouched(before, after) -> bool:
    """True when every money cell and staff number is identical before and after. This is the one
    guarantee the migration makes, so it is the one thing worth checking."""
    h1, a, _ = load(before)
    h2, b, _ = load(after)
    if len(a) != len(b):
        return False
    for x, y in zip(a, b):
        for col in ("staff",) + MONEY:
            if str(x.get(col, "")) != str(y.get(col, "")):
                return False
    return True


def column_order_ok(rows) -> bool:
    """Issue 3 header is exactly staff, ytd_gross, ytd_pension, rest_premiums, in that order. The bank
    export reads by position, not by name."""
    header, _, _ = load(rows)
    return header == ["staff", "ytd_gross", "ytd_pension", NEW_COLUMN]


def with_default_for_blank(rows, value: int = 0):
    """Issue 3 store with blank counts set to ``value``. A hand edited store sometimes arrives with
    the column present but empty."""
    header, data, was_text = load(rows)
    need_columns(header, (NEW_COLUMN,))
    for row in data:
        if str(row.get(NEW_COLUMN, "")).strip() == "":
            row[NEW_COLUMN] = str(value)
    return emit_csv(header, data) if was_text else data


def over_cap(rows, per_period: int = 3, periods: int = 26) -> list[str]:
    """Staff whose count is above what the cap allows in a year. Not an error in the migration;
    it is what the policing was introduced to catch."""
    header, data, _ = load(rows)
    limit = per_period * periods
    out = []
    for row in data:
        cell = str(row.get(NEW_COLUMN, "")).strip()
        if cell.isdigit() and int(cell) > limit:
            out.append(str(row.get("staff", "")))
    return out
