"""Year to date accumulation and the year end procedure.

Each fortnight's figures are folded into a per-employee year record.  At the end of the year
the records give the P60 data and the final FPS flag.  The order of the year end checklist is
the order of YEAR_END_STEPS and is what the clerk works through.

Everything is held as pence integers.  A year record is a plain dict so it can be written to a
text file by whoever wants to; the keys are in YEAR_KEYS.
"""

from paysuite.core.dates import day_text
from paysuite.returns.periods import tax_year_start, tax_year_end_year, fortnight_number
import csv
import io
from paysuite.returns import fields


YEAR_KEYS = ("pay", "taxable", "tax", "ni", "student_loan", "pension", "periods", "first_day", "last_day")

YEAR_END_STEPS = [
    "send all outstanding FPS for the year",
    "check every FPS is ACCEPTED in the ledger",
    "send final EPS (or the final-FPS flag on the last FPS)",
    "produce P60 for everyone on the books at 5 April",
    "reconcile year totals to the payroll registers",
    "archive the ledger and XML folder",
    "update the tax codes for the new year (P9 and the 6 April emergency code)",
]


def new_year_record():
    return {"pay": 0, "taxable": 0, "tax": 0, "ni": 0, "student_loan": 0, "pension": 0,
            "periods": 0, "first_day": None, "last_day": None}


class YearBook(object):
    """All employees' year records for one tax year."""

    def __init__(self, tax_year_end):
        self.tax_year_end = tax_year_end
        self._by_id = {}
        self._applied = set()

    def record_for(self, payroll_id):
        return self._by_id.setdefault(payroll_id, new_year_record())

    def add_period(self, payroll_id, pay_day, pay=0, taxable=0, tax=0, ni=0, student_loan=0, pension=0):
        """Fold one pay date in.  The same (employee, pay date) is refused the second time.

        A correction FPS replaces figures; use ``replace_period`` for that, not this.
        """
        if tax_year_end_year(pay_day) != self.tax_year_end:
            raise ValueError("pay date %s is not in tax year ending %d" % (day_text(pay_day), self.tax_year_end))
        key = (payroll_id, pay_day)
        if key in self._applied:
            raise ValueError("%s already has pay date %s" % (payroll_id, day_text(pay_day)))
        self._applied.add(key)
        rec = self.record_for(payroll_id)
        rec["pay"] += pay
        rec["taxable"] += taxable
        rec["tax"] += tax
        rec["ni"] += ni
        rec["student_loan"] += student_loan
        rec["pension"] += pension
        rec["periods"] += 1
        if rec["first_day"] is None or pay_day < rec["first_day"]:
            rec["first_day"] = pay_day
        if rec["last_day"] is None or pay_day > rec["last_day"]:
            rec["last_day"] = pay_day
        return rec

    def replace_period(self, payroll_id, pay_day, old, new):
        """Swap one period's figures (dicts of pence keyed like add_period) for corrected ones."""
        if (payroll_id, pay_day) not in self._applied:
            raise ValueError("nothing to replace for %s on %s" % (payroll_id, day_text(pay_day)))
        rec = self.record_for(payroll_id)
        for k in ("pay", "taxable", "tax", "ni", "student_loan", "pension"):
            rec[k] += new.get(k, 0) - old.get(k, 0)
        return rec

    def ids(self):
        return sorted(self._by_id)

    def totals(self):
        t = new_year_record()
        for rec in self._by_id.values():
            for k in ("pay", "taxable", "tax", "ni", "student_loan", "pension"):
                t[k] += rec[k]
            t["periods"] += rec["periods"]
        return t

    def __iter__(self):
        for pid in self.ids():
            yield pid, self._by_id[pid]


def gaps_in_year(pay_days, year_start_day=None):
    """Generator of fortnight numbers (1..26) between the first and last pay date with no payment."""
    nums = sorted(set(fortnight_number(d) for d in pay_days))
    if not nums:
        return
    seen = set(nums)
    for n in range(nums[0], nums[-1] + 1):
        if n not in seen:
            yield n


def on_books_at_year_end(book, year_end_day, leavers):
    """Payroll ids that should get a P60: everybody with a record who did not leave before 6 April.

    ``leavers`` maps payroll id -> leaving day ordinal.
    """
    out = []
    for pid, rec in book:
        left = leavers.get(pid)
        if left is not None and left < year_end_day:
            continue
        out.append(pid)
    return out


def final_fps_ok(ledger, tax_year_end, last_pay_day):
    """Return (ok, reasons) for setting the final submission flag."""
    reasons = []
    pending = ledger.outstanding()
    if pending:
        reasons.append("%d messages awaiting a response" % len(pending))
    unsent = ledger.unsent()
    if unsent:
        reasons.append("%d drafts never sent" % len(unsent))
    missing = ledger.pay_days_without_accepted("F")
    if missing:
        reasons.append("pay dates with no accepted FPS: %s" % ", ".join(day_text(d) for d in missing))
    last = ledger.live_for_pay_day(last_pay_day, "F")
    if last is None:
        reasons.append("last pay date %s has no accepted FPS" % day_text(last_pay_day))
    return (not reasons), reasons


def mark_final(fps_root):
    """Add the final-submission indicator to a built FPS root (an Element)."""
    from xml.etree import ElementTree as ET

    fps = None
    for child in fps_root:
        tag = child.tag.split("}")[-1]
        if tag == "FullPaymentSubmission":
            fps = child
    if fps is None:
        raise ValueError("no FullPaymentSubmission in root")
    flag = ET.SubElement(fps, "FinalSubmission")
    ET.SubElement(flag, "ForYear").text = "yes"
    return fps_root


def year_summary_lines(book):
    """Text lines for the year end page."""
    t = book.totals()
    lines = ["Tax year ending 5 April %d" % book.tax_year_end,
             "employees with records: %d" % len(book.ids()),
             "pay %d  taxable %d  tax %d  ni %d" % (t["pay"], t["taxable"], t["tax"], t["ni"])]
    return lines


def new_year_codes(old_codes):
    """Carry codes into the new year: cumulative codes keep their number, W1/M1 ones are dropped
    back to cumulative as the old year's marker has no meaning.  Returns {pid: code text}."""
    from paysuite.returns.taxcodes import parse_code

    result = {}
    for pid, raw in old_codes.items():
        try:
            code = parse_code(raw)
        except ValueError:
            result[pid] = None
            continue
        result[pid] = code.code_text()
    return result


# ======================================================================
# (formerly opening.py)
# Opening balances: pay and tax to date brought in from elsewhere.
#
# Two sources:
#   * a starter's previous employment (P45 part 3: pay and tax to 'date of leaving');
#   * a whole scheme taken over part way through the year (the 2018 Leeds transfer), loaded from
#     a CSV the previous payroll sent: staff,pay,taxable,tax,ni,periods.
#
# Figures land in a yearend.YearBook as an 'opening' record -- periods are counted as 0 so the
# P60 period count only reflects our own payments.
# ======================================================================

COLUMNS = ("staff", "pay", "taxable", "tax", "ni", "periods")


class OpeningError(ValueError):
    pass


def parse_opening_csv(text):
    """Rows as dicts with integer pence.  Money columns are decimal pounds in the file."""
    rows = []
    reader = csv.DictReader(io.StringIO(text))
    missing = [c for c in ("staff", "pay", "tax") if c not in (reader.fieldnames or [])]
    if missing:
        raise OpeningError("missing column(s): %s" % ", ".join(missing))
    for n, row in enumerate(reader, start=2):
        staff = (row.get("staff") or "").strip()
        if not staff:
            raise OpeningError("line %d: no staff number" % n)
        out = {"staff": staff}
        for key in ("pay", "taxable", "tax", "ni"):
            raw = (row.get(key) or "").strip()
            if raw == "":
                out[key] = 0 if key != "taxable" else None
                continue
            try:
                out[key] = fields.pence_from_text(raw)
            except ValueError:
                raise OpeningError("line %d: bad amount %r in %s" % (n, raw, key))
        if out["taxable"] is None:
            out["taxable"] = out["pay"]
        out["periods"] = int((row.get("periods") or "0").strip() or 0)
        rows.append(out)
    return rows


def load_into(book, rows):
    """Add opening figures to a YearBook.  Refuses a second opening for the same person."""
    applied = getattr(book, "_opening_done", None)
    if applied is None:
        applied = book._opening_done = set()
    for r in rows:
        if r["staff"] in applied:
            raise OpeningError("opening balance for %s loaded twice" % r["staff"])
        applied.add(r["staff"])
        rec = book.record_for(r["staff"])
        rec["pay"] += r["pay"]
        rec["taxable"] += r["taxable"]
        rec["tax"] += r["tax"]
        rec["ni"] += r["ni"]
    return len(rows)


def from_p45(book, staff, pay, tax, taxable=None):
    """One starter's previous-employment figures (pence).  Used for the P60 'previous' lines."""
    row = {"staff": staff, "pay": pay, "taxable": pay if taxable is None else taxable,
           "tax": tax, "ni": 0, "periods": 0}
    return load_into(book, [row])


def totals(rows):
    t = {"pay": 0, "taxable": 0, "tax": 0, "ni": 0}
    for r in rows:
        for k in t:
            t[k] += r[k]
    return t


def check_against_control(rows, control):
    """control: dict of the previous payroll's own totals (pence).  Returns mismatch lines."""
    got = totals(rows)
    lines = []
    for k in sorted(got):
        if k in control and control[k] != got[k]:
            lines.append("%s: file %s, control %s" % (k, fields.pence_text(got[k]),
                                                     fields.pence_text(control[k])))
    return lines


def new_book(tax_year_end, rows=None):
    book = YearBook(tax_year_end)
    if rows:
        load_into(book, rows)
    return book
