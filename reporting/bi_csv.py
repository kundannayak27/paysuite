"""CSV exports for the finance BI loader.

Three feeds, all comma separated, CRLF line ends (the loader is a Windows service and rejects
bare LF), one header row, amounts in *pence* as integers and hours in *minutes*. Dates are
ISO. The loader keys on the first column, which is always the feed name, so the feed can be
appended to a shared drop file.

    PAYLINES    one row per pay line
    EMPLOYEES   one row per employee for the period
    SITEMONTH   cube cells by site and month

Column lists are in ``FEEDS``; the loader reads the header, so adding a column on the right is
safe and anything else is a conversation with finance.
"""

import csv
import io

from paysuite.core import dates
from paysuite.reporting import fmt, selectors

EOL = "\r\n"
FORMAT_VERSION = 3

PAYLINE_COLUMNS = (
    "feed", "staff", "agency", "shift_id", "date", "site", "grade", "cost_centre",
    "paid_min", "regular_min", "overtime_min", "night_min",
    "basic", "overtime_pay", "night_pay", "allowance", "callin_pay", "rest_pay", "total",
    "holiday", "seventh", "no_break",
)

EMPLOYEE_COLUMNS = (
    "feed", "staff", "agency", "grade", "home_site", "main_cc", "shifts", "paid_min",
    "bonus", "gross", "pension", "tax", "ni", "net", "oncost",
)

SITEMONTH_COLUMNS = ("feed", "month", "site") + selectors.MEASURES + ("total", "people")

FEEDS = {
    "PAYLINES": PAYLINE_COLUMNS,
    "EMPLOYEES": EMPLOYEE_COLUMNS,
    "SITEMONTH": SITEMONTH_COLUMNS,
}


def _flag(value):
    return "Y" if value else "N"


def payline_rows(staff):
    """Generator of row lists for the PAYLINES feed, staff in name order, lines in time order."""
    for emp in sorted(staff, key=lambda e: e.name):
        for line in sorted(emp.lines, key=lambda l: (l.shift.start, l.shift.shift_id)):
            sh = line.shift
            yield [
                "PAYLINES", emp.name, _flag(emp.agency), sh.shift_id, dates.day_text(line.day),
                selectors.line_site(line), selectors.line_grade(line), selectors.line_cc(line),
                line.paid, line.regular, line.overtime, line.night,
                line.basic, line.extra, line.night_pay, line.allowance, line.callin_pay,
                line.rest_pay, line.total,
                _flag(line.holiday), _flag(line.seventh), _flag(line.no_break),
            ]


def employee_rows(staff):
    for emp in sorted(staff, key=lambda e: e.name):
        yield [
            "EMPLOYEES", emp.name, _flag(emp.agency), emp.grade or "", emp.home_site or "",
            emp.main_cc or "", len(emp.lines), sum(l.paid for l in emp.lines),
            emp.bonus, emp.gross, emp.pension, emp.tax, emp.ni, emp.net, selectors.oncost(emp),
        ]


def sitemonth_rows(staff):
    cube = selectors.Cube(selectors.by_month_site).feed(staff)
    for key in cube.keys():
        cell = cube.get(key)
        row = ["SITEMONTH", key[0], key[1]]
        row.extend(getattr(cell, m) for m in selectors.MEASURES)
        row.append(cell.total)
        row.append(cell.headcount)
        yield row


_ROW_SOURCES = {
    "PAYLINES": payline_rows,
    "EMPLOYEES": employee_rows,
    "SITEMONTH": sitemonth_rows,
}


def feed_text(feed, staff, header=True):
    """One feed as CSV text built by hand (what the 2016 exporter did, kept for byte-for-byte
    compatibility with the loader's checksum tests)."""
    if feed not in FEEDS:
        raise KeyError("unknown feed %r" % feed)
    out = []
    if header:
        out.append(",".join(FEEDS[feed]))
    for row in _ROW_SOURCES[feed](staff):
        out.append(",".join(fmt.csv_cell(v) for v in row))
    return EOL.join(out) + EOL


def feed_text_csvmodule(feed, staff, header=True):
    """Same output through the csv module. They agree for every value our data can hold;
    the difference test is in the helpdesk toolbox."""
    buf = io.StringIO()
    writer = csv.writer(buf, lineterminator=EOL)
    if header:
        writer.writerow(FEEDS[feed])
    for row in _ROW_SOURCES[feed](staff):
        writer.writerow(row)
    return buf.getvalue()


def control_row(feed, staff):
    """Trailer the loader uses to check a drop: feed, row count, sum of the money columns."""
    count = 0
    money = 0
    money_cols = {"PAYLINES": ("total",), "EMPLOYEES": ("gross",), "SITEMONTH": ("total",)}[feed]
    idx = [FEEDS[feed].index(c) for c in money_cols]
    for row in _ROW_SOURCES[feed](staff):
        count += 1
        for i in idx:
            money += row[i]
    return ["CONTROL", feed, count, money, FORMAT_VERSION]


def drop_text(staff, feeds=("PAYLINES", "EMPLOYEES", "SITEMONTH")):
    """All feeds in one text, each followed by its control row."""
    parts = []
    for feed in feeds:
        body = feed_text(feed, staff)
        ctl = ",".join(str(v) for v in control_row(feed, staff)) + EOL
        parts.append(body + ctl)
    return "".join(parts)


def write_drop(path, staff, feeds=("PAYLINES", "EMPLOYEES", "SITEMONTH")):
    """Write the drop file. Newline translation is off so the CRLF endings survive."""
    text = drop_text(staff, feeds)
    with open(path, "w", newline="") as handle:
        handle.write(text)
    return len(text)


def read_back(text):
    """Parse a drop text into {feed: [dict rows]} -- used by the self check, not by the loader."""
    out = {}
    header = None
    for row in csv.reader(io.StringIO(text)):
        if not row:
            continue
        if row[0] == "feed":
            header = row
            continue
        if row[0] == "CONTROL":
            continue
        out.setdefault(row[0], []).append(dict(zip(header, row)))
    return out


def self_check(staff):
    """Round trip the drop and compare counts and money against the in-memory totals."""
    problems = []
    back = read_back(drop_text(staff))
    lines = sum(len(e.lines) for e in staff)
    if len(back.get("PAYLINES", [])) != lines:
        problems.append("PAYLINES rows %d, lines %d" % (len(back.get("PAYLINES", [])), lines))
    total = sum(int(r["total"]) for r in back.get("PAYLINES", []))
    want = sum(l.total for _e, l in selectors.iter_lines(staff))
    if total != want:
        problems.append("PAYLINES money %d, expected %d" % (total, want))
    gross = sum(int(r["gross"]) for r in back.get("EMPLOYEES", []))
    if gross != sum(e.gross for e in staff):
        problems.append("EMPLOYEES gross does not match")
    if feed_text("PAYLINES", staff) != feed_text_csvmodule("PAYLINES", staff):
        problems.append("hand built and csv module output differ")
    return problems


def quoted_names(staff):
    """Staff numbers that needed quoting. Should be none; here so someone notices if it changes."""
    return [e.name for e in staff if fmt.csv_cell(e.name) != e.name]
