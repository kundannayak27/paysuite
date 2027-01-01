# legacy_csv.py -- csv handling from before we trusted the csv module
#
# JRH 2013-11.  The payroll export never has quoted fields (no commas in any of our codes) so
# splitting on commas is fine and a lot faster than what the csv module did on the old server.
#
# NOTE 2019: the clocking terminals can now put a supervisor's note in a quoted field. The note is
# the last field and is dropped by intake, so nothing here needs to care, but don't use split_line
# on anything with free text in it.

DEPRECATED = True        # only m2014 uses this now

COMMA = ","


def split_line(line):
    """Fields of one line, trimmed. A trailing newline is ignored."""
    line = line.rstrip("\r\n")
    return [part.strip() for part in line.split(COMMA)]


def join_line(fields):
    return COMMA.join(fields)


def read_rows(text, header=None):
    """List of dicts from CSV text. ``header`` overrides the first line (for files that lack one)."""
    lines = [ln for ln in text.split("\n") if ln.strip() != ""]
    if not lines:
        return [], []
    if header is None:
        header = split_line(lines[0])
        lines = lines[1:]
    rows = []
    for ln in lines:
        parts = split_line(ln)
        while len(parts) < len(header):
            parts.append("")
        rows.append(dict(zip(header, parts[:len(header)])))
    return header, rows


def write_rows(header, rows):
    out = [join_line(header)]
    for row in rows:
        out.append(join_line([row.get(h, "") for h in header]))
    return "\n".join(out) + "\n"


# ---------------------------------------------------------------------------------------------------
# Everything below was used by the 2013 weekly extract and is not called any more. Kept because
# somebody always asks for "the old column dump" at audit time.

def column(rows, name):
    return [r.get(name, "") for r in rows]


def distinct(rows, name):
    seen = {}
    for value in column(rows, name):
        seen[value] = 1
    keys = list(seen.keys())
    keys.sort()
    return keys


def column_dump(text, name):
    """Print-ready lines: value, count. Sorted by value."""
    header, rows = read_rows(text)
    tally = {}
    for value in column(rows, name):
        tally[value] = tally.get(value, 0) + 1
    out = []
    for value in sorted(tally):
        out.append("%-12s %6d" % (value, tally[value]))
    return out


def pad_fixed(text, width):
    # used by the fixed width dump to the finance system (retired)
    if len(text) > width:
        return text[:width]
    return text + " " * (width - len(text))
