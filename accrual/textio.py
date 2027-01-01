"""Readers (and a few writers) for the text files HR and the timekeeping team send.

All the readers take an iterable of lines and return what they could read together with a list of
``ReadError``; none of them raises for a bad line, because one bad line in the contracts extract should
not stop the period run.

Files:

    contracts   pipe separated, one contract per line (see CONTRACT_FIELDS)
    history     staff,week-commencing,minutes,pence,holiday minutes   (pay before the new system)
    requests    staff,day,minutes,note                                   (leave taken)
    agreements  staff,year start,days,signed                             (carry-over agreements)
    sick        staff,year start,minutes                                 (leave missed through sickness)
"""

from paysuite.accrual import constants as K
from paysuite.accrual import carryover, leaveyear, reference, util
from paysuite.accrual.contracts import Contract, ContractBook, problems
from paysuite.core import dates

CONTRACT_FIELDS = ("staff", "method", "year", "start", "end", "week_h", "days", "day_h", "annual_h",
                   "rolled", "rolled_pct", "carry", "carry_days", "grade", "site", "cc", "note")


class ReadError(object):
    __slots__ = ("line", "text", "why")

    def __init__(self, line, text, why):
        self.line = line
        self.text = text
        self.why = why

    def __repr__(self):
        return "ReadError(%d %s)" % (self.line, self.why)


def hours_to_minutes(text):
    """Minutes for decimal hours written as text: '37.5' -> 2250, '7.25' -> 435, '8' -> 480.

    Done on the digits so that no float is involved. Raises ValueError on anything that is not a
    non-negative decimal number with at most two decimals."""
    text = text.strip()
    if not text:
        raise ValueError("blank hours")
    whole, _dot, frac = text.partition(".")
    if not whole.isdigit() or (frac and not frac.isdigit()) or len(frac) > 2:
        raise ValueError("bad hours %r" % (text,))
    frac = (frac + "00")[:2]
    return int(whole) * 60 + util.round_div(int(frac) * 60, 100)


def percent_to_bp(text):
    """Basis points for a percentage written as '12.07': 1207."""
    text = text.strip()
    whole, _dot, frac = text.partition(".")
    if not whole.isdigit() or (frac and not frac.isdigit()) or len(frac) > 2:
        raise ValueError("bad percentage %r" % (text,))
    frac = (frac + "00")[:2]
    return int(whole) * 100 + int(frac)


def days_to_tenths(text):
    """Days a week as tenths: '5' -> 50, '2.5' -> 25."""
    text = text.strip()
    whole, _dot, frac = text.partition(".")
    if not whole.isdigit() or (frac and (not frac.isdigit() or len(frac) > 1)):
        raise ValueError("bad days %r" % (text,))
    return int(whole) * 10 + (int(frac) if frac else 0)


def _blank(line):
    stripped = line.strip()
    return not stripped or stripped.startswith("#")


# --- contracts -----------------------------------------------------------------------------------------------------

def parse_contract(text):
    """Contract from one line, or raises ValueError with the reason."""
    cols = [c.strip() for c in text.rstrip("\n").split("|")]
    if len(cols) < 12:
        raise ValueError("%d columns, need at least 12" % len(cols))
    cols = cols + [""] * (len(CONTRACT_FIELDS) - len(cols))
    row = dict(zip(CONTRACT_FIELDS, cols))
    contract = Contract(row["staff"], row["method"].upper() or K.METHOD_PCT_HOURS,
                        util.maybe_day(row["start"]))
    if row["start"] and contract.start_day is None:
        raise ValueError("bad start date %r" % row["start"])
    contract.end_day = util.maybe_day(row["end"])
    if row["end"] and contract.end_day is None:
        raise ValueError("bad end date %r" % row["end"])
    if not leaveyear.parse_basis(contract, row["year"] or K.YEAR_CALENDAR):
        raise ValueError("bad leave year %r" % row["year"])
    if row["week_h"]:
        contract.week_minutes = hours_to_minutes(row["week_h"])
    if row["days"]:
        contract.tenths_days = days_to_tenths(row["days"])
    if row["day_h"]:
        contract.day_minutes = hours_to_minutes(row["day_h"])
    elif row["week_h"] and row["days"]:
        contract.day_minutes = util.round_div(contract.week_minutes * 10, contract.tenths_days)
    if row["annual_h"]:
        contract.annual_minutes = hours_to_minutes(row["annual_h"])
    contract.rolled_up = row["rolled"].upper() in ("Y", "YES", "1")
    if row["rolled_pct"]:
        contract.rolled_bp = percent_to_bp(row["rolled_pct"])
    contract.carry_rule = row["carry"].upper() or K.CARRY_STATUTORY
    if contract.carry_rule not in carryover.RULES:
        raise ValueError("bad carry rule %r" % row["carry"])
    if row["carry_days"]:
        contract.carry_days = int(row["carry_days"])
    contract.grade = row["grade"].upper() or None
    contract.site = row["site"].upper() or None
    contract.cc = row["cc"] or None
    contract.note = row["note"]
    if contract.rolled_up and contract.method == K.METHOD_PCT_HOURS:
        contract.method = K.METHOD_NONE
    return contract


def read_contracts(lines):
    """(contracts, errors). A contract with problems (see ``contracts.problems``) is an error, not a contract."""
    out = []
    errors = []
    for number, text in enumerate(lines, 1):
        if _blank(text):
            continue
        try:
            contract = parse_contract(text)
        except ValueError as exc:
            errors.append(ReadError(number, text.rstrip("\n"), str(exc)))
            continue
        bad = problems(contract)
        if bad:
            errors.append(ReadError(number, text.rstrip("\n"), "; ".join(bad)))
            continue
        out.append(contract)
    return out, errors


def load_contract_book(lines):
    book = ContractBook()
    contracts, errors = read_contracts(lines)
    for contract in contracts:
        book.add(contract)
    return book, errors


def format_contract(contract):
    """One contract as a line the reader will accept (used when HR ask for a corrected extract)."""
    def hours(minutes):
        return "%d.%02d" % (minutes // 60, util.round_div((minutes % 60) * 100, 60))

    if contract.year_kind == K.YEAR_CUSTOM:
        year = "%02d-%02d" % (contract.year_month, contract.year_dom)
    else:
        year = contract.year_kind
    cols = [
        contract.staff, contract.method, year,
        dates.day_text(contract.start_day) if contract.start_day is not None else "",
        dates.day_text(contract.end_day) if contract.end_day is not None else "",
        hours(contract.week_minutes), "%d.%d" % divmod(contract.tenths_days, 10),
        hours(contract.day_minutes),
        hours(contract.annual_minutes) if contract.annual_minutes else "",
        "Y" if contract.rolled_up else "N",
        "%d.%02d" % divmod(contract.rolled_bp, 100),
        contract.carry_rule, str(contract.carry_days) if contract.carry_days else "",
        contract.grade or "", contract.site or "", contract.cc or "", contract.note,
    ]
    return "|".join(cols)


# --- the comma separated files ---------------------------------------------------------------------------------------

def _rows(lines, width):
    """Yield (number, cells, text) for non-blank lines with at least ``width`` comma separated cells."""
    for number, text in enumerate(lines, 1):
        if _blank(text):
            continue
        cells = [c.strip() for c in text.rstrip("\n").split(",")]
        yield number, cells, text.rstrip("\n")


def read_history(lines):
    """({staff: [(wc, minutes, pence, holiday minutes)]}, errors)."""
    out = {}
    errors = []
    for number, cells, text in _rows(lines, 5):
        if len(cells) < 4:
            errors.append(ReadError(number, text, "too few columns"))
            continue
        try:
            day = util.day_from_text(cells[1])
            minutes = int(cells[2])
            pence = int(cells[3])
            hol = int(cells[4]) if len(cells) > 4 and cells[4] else 0
        except ValueError as exc:
            errors.append(ReadError(number, text, str(exc)))
            continue
        if minutes < 0 or pence < 0:
            errors.append(ReadError(number, text, "negative pay week"))
            continue
        out.setdefault(cells[0], []).append((day, minutes, pence, hol))
    return out, errors


def read_requests(lines):
    """({staff: [LeaveTaken]}, errors)."""
    out = {}
    errors = []
    for number, cells, text in _rows(lines, 3):
        try:
            if len(cells) < 3:
                raise ValueError("too few columns")
            day = util.day_from_text(cells[1])
            minutes = hours_to_minutes(cells[2]) if "." in cells[2] else int(cells[2])
        except ValueError as exc:
            errors.append(ReadError(number, text, str(exc)))
            continue
        note = ",".join(cells[3:])
        out.setdefault(cells[0], []).append(reference.LeaveTaken(day, minutes, note))
    return out, errors


def read_agreements(lines):
    out = []
    errors = []
    for number, cells, text in _rows(lines, 3):
        try:
            if len(cells) < 3:
                raise ValueError("too few columns")
            signed = util.maybe_day(cells[3]) if len(cells) > 3 else None
            out.append(carryover.CarryAgreement(cells[0], util.day_from_text(cells[1]), int(cells[2]),
                                                signed))
        except ValueError as exc:
            errors.append(ReadError(number, text, str(exc)))
    return out, errors


def read_sick(lines):
    """({(staff, year start): minutes}, errors)."""
    out = {}
    errors = []
    for number, cells, text in _rows(lines, 3):
        try:
            if len(cells) < 3:
                raise ValueError("too few columns")
            key = (cells[0], util.day_from_text(cells[1]))
            out[key] = out.get(key, 0) + int(cells[2])
        except ValueError as exc:
            errors.append(ReadError(number, text, str(exc)))
    return out, errors


def read_file(path):
    """Lines of a file; a missing file is an empty list, as the extracts are sometimes not sent."""
    try:
        with open(path) as handle:
            return handle.readlines()
    except FileNotFoundError:
        return []


def error_lines(errors, name):
    """Lines for the exceptions listing."""
    for err in errors:
        yield "%s line %d: %s" % (name, err.line, err.why)


def write_contracts(path, book):
    """Write the whole contract book in the extract layout. Only runs when called by hand."""
    count = 0
    with open(path, "w") as handle:
        handle.write("# " + "|".join(CONTRACT_FIELDS) + "\n")
        for contract in book.all():
            handle.write(format_contract(contract) + "\n")
            count += 1
    return count


def read_all(paths):
    """Read the five files named in ``paths`` ({'contracts': ..., 'history': ...}); missing ones are empty.

    Returns a dict with the parsed things and one list of every error, tagged by file."""
    out = {}
    errors = []
    readers = (("contracts", load_contract_book), ("history", read_history), ("requests", read_requests),
               ("agreements", read_agreements), ("sick", read_sick))
    for name, reader in readers:
        got, errs = reader(read_file(paths[name]) if name in paths else [])
        out[name] = got
        errors.extend((name, e) for e in errs)
    return out, errors
