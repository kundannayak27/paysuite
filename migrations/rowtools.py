"""Small helpers shared by the newer migrations (2018 onwards).

The earlier ones (m2014, m2016) predate this module and carry their own copies of some of it. Leave
those alone: they ran in production and what they write has to stay exactly what it was.

Rows are plain dicts of strings. A "table" here is (header, rows, was_text): the column order, the
list of row dicts, and whether the caller handed us CSV text (so that we hand text back).
"""

import csv
import io

from paysuite.core import dates

TIMESHEET_FIELDS = ("shift_id", "employee", "grade", "clock_in", "clock_out", "site", "cost_centre",
                    "break_min")
YTD_FIELDS = ("staff", "ytd_gross", "ytd_pension", "rest_premiums")


class MigrationError(Exception):
    """The data is not in a state the migration can work with. Nothing has been changed."""


class Change(object):
    """One change a migration proposes (or made).

    ``row`` is the 1-based data row number, not counting the header, so it matches what somebody sees
    in a spreadsheet minus one. ``field`` may be '*' for a whole row.
    """

    __slots__ = ("row", "field", "old", "new", "note")

    def __init__(self, row, field, old, new, note=""):
        self.row = row
        self.field = field
        self.old = old
        self.new = new
        self.note = note

    def as_tuple(self):
        return (self.row, self.field, self.old, self.new, self.note)

    def __eq__(self, other):
        return isinstance(other, Change) and self.as_tuple() == other.as_tuple()

    def __hash__(self):
        return hash(self.as_tuple())

    def __repr__(self):
        return "Change(%r, %r, %r -> %r%s)" % (self.row, self.field, self.old, self.new,
                                                ", " + self.note if self.note else "")


def is_text(data):
    return isinstance(data, str)


def parse_csv(text):
    """(header, rows) from CSV text. Blank lines are skipped, short lines padded, long ones refused."""
    reader = csv.reader(io.StringIO(text, newline=""))
    header = None
    rows = []
    for number, record in enumerate(reader, 1):
        if not record or all(cell.strip() == "" for cell in record):
            continue
        if header is None:
            header = [cell.strip() for cell in record]
            continue
        if len(record) > len(header):
            raise MigrationError("line %d has %d fields, header has %d" % (number, len(record), len(header)))
        record = record + [""] * (len(header) - len(record))
        rows.append(dict(zip(header, record)))
    if header is None:
        raise MigrationError("no header line")
    return header, rows


def emit_csv(header, rows):
    buf = io.StringIO()
    writer = csv.writer(buf, lineterminator="\n")
    writer.writerow(header)
    for row in rows:
        writer.writerow([row.get(name, "") for name in header])
    return buf.getvalue()


def load(data):
    """Normalise what a migration was given. Returns (header, rows, was_text); rows are fresh copies."""
    if is_text(data):
        header, rows = parse_csv(data)
        return header, rows, True
    header = []
    rows = []
    for row in data:
        copy = dict(row)
        for name in copy:
            if name not in header:
                header.append(name)
        rows.append(copy)
    return header, rows, False


def dump(header, rows, was_text):
    if was_text:
        return emit_csv(header, rows)
    return rows


def need_columns(header, names, what="input"):
    missing = [name for name in names if name not in header]
    if missing:
        raise MigrationError("%s is missing column(s): %s" % (what, ", ".join(missing)))


def add_column(header, name, after=None):
    """Header with ``name`` added (at the end, or after ``after``). Returns a new list."""
    out = list(header)
    if name in out:
        return out
    if after is not None and after in out:
        out.insert(out.index(after) + 1, name)
    else:
        out.append(name)
    return out


def clean(value):
    """String form of a cell: None is empty, numbers are written plainly, blanks trimmed."""
    if value is None:
        return ""
    return str(value).strip()


def day_of_stamp(text):
    """'YYYY-MM-DD' of a clock-in text, or None when the text is not a valid time."""
    stamp = dates.parse_stamp(clean(text))
    if stamp is None:
        return None
    return dates.day_text(dates.day_of(stamp))


def count_by(rows, field):
    out = {}
    for row in rows:
        key = clean(row.get(field))
        out[key] = out.get(key, 0) + 1
    return out


def first_seen(rows, field):
    """Distinct values of a field in the order they first appear."""
    seen = []
    mark = set()
    for row in rows:
        value = clean(row.get(field))
        if value not in mark:
            mark.add(value)
            seen.append(value)
    return seen


def diff_rows(before, after, fields=None):
    """Changes that turn ``before`` into ``after`` (same length, same order)."""
    if len(before) != len(after):
        raise MigrationError("cannot diff %d rows against %d" % (len(before), len(after)))
    out = []
    for number, (old, new) in enumerate(zip(before, after), 1):
        names = fields if fields is not None else sorted(set(old) | set(new))
        for name in names:
            if old.get(name) != new.get(name):
                out.append(Change(number, name, old.get(name), new.get(name)))
    return out


def group_changes(changes):
    """{field: count} of a change list, for the one-line summaries."""
    out = {}
    for change in changes:
        field = change.field if isinstance(change, Change) else change[1]
        out[field] = out.get(field, 0) + 1
    return out


def mapped(rows, field, table, default=None):
    """Rows with ``field`` looked up in ``table`` (unknown values kept unless ``default`` is given)."""
    out = []
    for row in rows:
        row = dict(row)
        value = clean(row.get(field))
        if value in table:
            row[field] = table[value]
        elif default is not None:
            row[field] = default
        out.append(row)
    return out


# ---------------------------------------------------------------------------------------------------
# Odds and ends the 2022 and 2024 migrations wanted.

def only_changed(rows, changes):
    """The rows touched by a list of Change (by row number), in file order, without duplicates."""
    wanted = sorted(set(c.row for c in changes if c.row))
    return [rows[n - 1] for n in wanted if 0 < n <= len(rows)]


def column_values(rows, field, unique=True):
    """Values of a column as clean strings, in file order; distinct when ``unique``."""
    out = []
    seen = set()
    for row in rows:
        value = clean(row.get(field))
        if unique:
            if value in seen:
                continue
            seen.add(value)
        out.append(value)
    return out


def rename_column(header, rows, old, new):
    """(header, rows) with a column renamed. Refuses when ``new`` already exists."""
    if new in header:
        raise MigrationError("column %s already exists" % new)
    new_header = [new if h == old else h for h in header]
    new_rows = []
    for row in rows:
        row = dict(row)
        if old in row:
            row[new] = row.pop(old)
        new_rows.append(row)
    return new_header, new_rows


def drop_column(header, rows, name):
    return [h for h in header if h != name], [{k: v for k, v in r.items() if k != name} for r in rows]


def sort_rows(rows, *fields):
    """Rows sorted by the given columns (stable, string order). Migrations do not reorder rows; this
    is for the reports."""
    return sorted(rows, key=lambda r: tuple(clean(r.get(f)) for f in fields))


def chunks(items, size):
    """Lists of at most ``size`` items. For the batch reporters."""
    if size < 1:
        raise MigrationError("chunk size must be at least 1")
    return [items[i:i + size] for i in range(0, len(items), size)]


def is_blank_row(row):
    return all(clean(v) == "" for v in row.values())
