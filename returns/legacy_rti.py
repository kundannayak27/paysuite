# legacy_rti.py -- the original FPS writer (R. Hollis, Oct 2013)
#
# Written for the October 2013 pilot, when HMRC wanted the file by hand-upload and nobody
# had heard of schema validation.  Replaced by fps_builder in 2015 but three callers still
# import from here (the archive re-run, the Birmingham agency feed, and the P45 batch), so
# it stays.  DO NOT "tidy" the global counters, the archive re-run depends on them.
#
# 2014-03  added leaver date  (MB)
# 2014-11  NI letter now a parameter, was hard coded 'A'
# 2016-02  escape() added after an apostrophe in a surname broke a whole file
# 2017-06  Hollis left; header comment is all that remains of his notes

from paysuite.core.dates import day_text
from paysuite.returns.fields import pence_text

_count = 0              # lines written this run
_last_pay_id = None     # last employee written, for the "same again" check
_ESC = (("&", "&amp;"), ("<", "&lt;"), (">", "&gt;"), ('"', "&quot;"), ("'", "&apos;"))
VERSION = "1.4"
DEBUG = 0


def escape(s):
    for a, b in _ESC:
        s = s.replace(a, b)
    return s


def reset():
    global _count, _last_pay_id
    _count = 0
    _last_pay_id = None


def lines_written():
    return _count


def _tag(name, value, indent=4):
    global _count
    _count = _count + 1
    return " " * indent + "<" + name + ">" + escape(str(value)) + "</" + name + ">\n"


def header(office, ref, period_end):
    h = '<?xml version="1.0" encoding="UTF-8"?>\n'
    h = h + "<IRenvelope>\n"
    h = h + "  <IRheader>\n"
    h = h + _tag("TaxOffice", office)
    h = h + _tag("PayeRef", ref)
    h = h + _tag("PeriodEnd", day_text(period_end))
    h = h + "  </IRheader>\n"
    return h


def employee_block(pay_id, nino, surname, forename, pay, tax, ni, net, pay_day, code="1257L",
                   leave_day=None, ni_letter="A"):
    # pay, tax, ni, net in pence
    global _last_pay_id
    b = "  <Employee>\n"
    b += _tag("PayId", pay_id)
    if nino:
        b += _tag("NINO", nino)
    b += _tag("Surname", surname)
    if forename:
        b += _tag("Forename", forename)
    b += _tag("TaxCode", code)
    b += _tag("PayDate", day_text(pay_day))
    b += _tag("Pay", pence_text(pay))
    b += _tag("Tax", pence_text(tax))
    b += _tag("NIletter", ni_letter)
    b += _tag("NI", pence_text(ni))
    b += _tag("Net", pence_text(net))
    if leave_day is not None:
        b += _tag("Leaver", day_text(leave_day))
    b += "  </Employee>\n"
    if DEBUG:
        if pay_id == _last_pay_id:
            print("legacy_rti: same employee twice in a row: %s" % pay_id)
    _last_pay_id = pay_id
    return b


def footer():
    return "</IRenvelope>\n"


def build_file(office, ref, period_end, pay_day, rows):
    """rows: list of dicts with the keys employee_block takes (as pay_id, nino, ...)."""
    reset()
    out = header(office, ref, period_end)
    for r in rows:
        out += employee_block(
            r["pay_id"], r.get("nino"), r["surname"], r.get("forename", ""),
            r["pay"], r["tax"], r["ni"], r["net"], pay_day, r.get("code", "1257L"),
            r.get("leave_day"), r.get("ni_letter", "A"))
    out += footer()
    return out


def total_pay(rows):
    t = 0
    for r in rows:
        t = t + r["pay"]
    return t


def check_file(text):
    """The 2013 sanity check: count of <Employee> equals count of <PayId>, and the file closes."""
    n1 = text.count("<Employee>")
    n2 = text.count("<PayId>")
    if n1 != n2:
        return 0, "employee/payid counts differ: %d %d" % (n1, n2)
    if not text.rstrip().endswith("</IRenvelope>"):
        return 0, "file does not close"
    return 1, "ok"


# --- the Birmingham agency feed wants this shape -----------------------------------------------

def agency_line(pay_id, surname, gross, fee):
    # pay_id, surname, gross pence, agency fee pence -- the feed is comma separated, no quotes
    s = surname.replace(",", " ")
    return "%s,%s,%s,%s" % (pay_id, s, pence_text(gross), pence_text(fee))


def agency_file(rows, fee_percent=18):
    out = []
    for r in rows:
        if not r["pay_id"].startswith("E9") or r["pay_id"].startswith("E973"):
            continue
        fee = r["pay"] * fee_percent // 100
        out.append(agency_line(r["pay_id"], r["surname"], r["pay"], fee))
    return "\n".join(out) + ("\n" if out else "")


# --- dead code, kept ------------------------------------------------------------------------------

def old_nino_ok(n):
    # accepted lower case until 2015, and a trailing blank
    if len(n) not in (8, 9):
        return 0
    n = n.upper().strip()
    return n[:2].isalpha() and n[2:8].isdigit()


def format_pence_old(p):
    # printf('%.2f') gave 0.29 for 29 -- float, no longer used
    return "%.2f" % (p / 100.0)


def _unused_batch_marker(n):
    # batch number written in the 2013 file trailer; HMRC stopped wanting it in 2014
    return "<BatchNo>%05d</BatchNo>\n" % n
