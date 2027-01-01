"""Reconcile what we submitted with what the payroll says.

Three comparisons:

  1. headline totals (gross, tax, NI, net, head count) of an FPS against the payroll register;
  2. employee by employee (matched on payroll id), listing who is missing from either side and
     whose figures differ;
  3. year to date: the sum of accepted FPS figures against the year book.

Tolerance is zero on money.  A difference of a penny has always meant a real rounding mistake
somewhere (pension rounds half up, NI drops the fraction), so we do not hide it.  The one
tolerance that exists is on head count where nil-payment employees are included on the FPS
but not on the register (``count_nil_as_present``).

Payroll side figures come from ``paysuite.core.records.EmployeePay``: gross, pension, tax, ni,
net (a property).  The submission side from fps_builder.parse_submission() or FullPaymentSubmission.totals().
"""

from paysuite.returns import fields
from paysuite.core.dates import day_text


SEVERITY_ORDER = {"error": 0, "warning": 1, "note": 2}


class Difference(object):
    def __init__(self, scope, ident, item, submitted, payroll, severity="error"):
        self.scope = scope           # 'total', 'employee', 'ytd'
        self.ident = ident           # payroll id or '' for totals
        self.item = item             # 'gross', 'tax', ...
        self.submitted = submitted
        self.payroll = payroll
        self.severity = severity

    @property
    def delta(self):
        if self.submitted is None or self.payroll is None:
            return None
        return self.submitted - self.payroll

    def line(self):
        def show(v):
            if v is None:
                return "(none)"
            if isinstance(v, int) and self.item != "count":
                return fields.pence_text(v)
            return str(v)

        d = self.delta
        dtext = "" if d is None else "  diff %s" % (fields.pence_text(d) if self.item != "count" else str(d))
        who = (" " + self.ident) if self.ident else ""
        return "%-7s %-8s%s %s: submitted %s, payroll %s%s" % (
            self.severity.upper(), self.scope, who, self.item, show(self.submitted), show(self.payroll), dtext)

    def sort_key(self):
        return (SEVERITY_ORDER[self.severity], self.scope, self.ident, self.item)

    def __repr__(self):
        return "Difference(%s)" % self.line()


def payroll_totals(pays, include_agency=True):
    """Pence totals from a list of EmployeePay."""
    t = {"gross": 0, "taxable": 0, "tax": 0, "ni": 0, "net": 0, "count": 0, "pension": 0}
    for p in pays:
        if p.agency and not include_agency:
            continue
        t["gross"] += p.gross
        t["pension"] += p.pension
        t["taxable"] += p.gross - p.pension
        t["tax"] += p.tax
        t["ni"] += p.ni
        t["net"] += p.net
        t["count"] += 1
    return t


def submitted_totals(rows):
    """Pence totals from parse_submission() rows."""
    t = {"gross": 0, "taxable": 0, "tax": 0, "ni": 0, "net": 0, "count": 0}
    for r in rows:
        t["gross"] += r["gross"]
        t["taxable"] += r["taxable"]
        t["tax"] += r.get("tax", 0)
        t["ni"] += r["ni"]
        t["net"] += r["net"] + r.get("student_loan", 0)   # the payroll has no loan column
        t["count"] += 1
    return t


def compare_totals(sub, pay, items=("gross", "taxable", "tax", "ni", "net", "count")):
    out = []
    for item in items:
        if sub.get(item) != pay.get(item):
            out.append(Difference("total", "", item, sub.get(item), pay.get(item)))
    return out


def _index(rows, key):
    idx = {}
    for r in rows:
        idx[r[key]] = r
    return idx


def compare_employees(sub_rows, pays, id_of=None, count_nil_as_present=True):
    """Employee level comparison.

    ``id_of`` maps an EmployeePay to the payroll id used on the FPS (default: its name).
    """
    id_of = id_of or (lambda p: p.name)
    sub = _index(sub_rows, "pay_id")
    pay_idx = {}
    for p in pays:
        pay_idx[id_of(p)] = p
    out = []
    for pid in sorted(set(sub) | set(pay_idx)):
        s, p = sub.get(pid), pay_idx.get(pid)
        if s is None:
            out.append(Difference("employee", pid, "presence", None, 1))
            continue
        if p is None:
            nil = s["gross"] == 0 and s["net"] == 0 and s.get("tax", 0) == 0
            sev = "note" if (nil and count_nil_as_present) else "error"
            out.append(Difference("employee", pid, "presence", 1, None, sev))
            continue
        pairs = (
            ("gross", s["gross"], p.gross),
            ("tax", s.get("tax", 0), p.tax),
            ("ni", s["ni"], p.ni),
            ("net", s["net"] + s.get("student_loan", 0), p.net),
        )
        for item, a, b in pairs:
            if a != b:
                out.append(Difference("employee", pid, item, a, b))
    return out


def compare_ytd(ledger_sums, book):
    """ledger_sums: {payroll id: {'gross':.., 'tax':.., 'ni':..}} from accepted FPS.
    book: yearend.YearBook."""
    out = []
    ids = set(ledger_sums) | set(book.ids())
    for pid in sorted(ids):
        s = ledger_sums.get(pid)
        rec = book.record_for(pid) if pid in book.ids() else None
        if s is None or rec is None:
            out.append(Difference("ytd", pid, "presence", 1 if s else None, 1 if rec else None))
            continue
        for item, key in (("gross", "pay"), ("tax", "tax"), ("ni", "ni")):
            if s.get(item, 0) != rec[key]:
                out.append(Difference("ytd", pid, item, s.get(item, 0), rec[key]))
    return out


def explain(diff):
    """A hint for the clerk about the usual cause of a difference."""
    if diff.scope == "employee" and diff.item == "presence":
        if diff.submitted is None:
            return "paid in the payroll but not on the submission: late starter, or filtered by the FPS selection"
        return "on the submission but not in the payroll: leaver paid after leaving, or nil payment"
    d = diff.delta
    if d is None:
        return ""
    if diff.item == "tax":
        if abs(d) < 100:
            return "under a pound: whole-pound rule applied twice or not at all"
        return "tax code change not carried into the payroll before the FPS was built"
    if diff.item == "ni":
        if abs(d) <= 5:
            return "NI rounding: the payroll drops fractions of a penny, check the other side does too"
        return "NI threshold different on the two sides"
    if diff.item == "gross":
        if d == 0:
            return ""
        return "gross differs: a backpay or bonus line is in one side only"
    if diff.item == "net":
        return "net follows gross, tax and NI; look at those first"
    if diff.item == "count":
        return "head count differs"
    return ""


class Reconciliation(object):
    """Runs the comparisons and holds the result."""

    def __init__(self, pays, sub_rows, id_of=None):
        self.pays = pays
        self.rows = sub_rows
        self.id_of = id_of
        self.differences = []
        self.ran = False

    def run(self, include_agency=True):
        self.differences = []
        pay_t = payroll_totals(self.pays, include_agency)
        sub_t = submitted_totals(self.rows)
        self.differences.extend(compare_totals(sub_t, pay_t))
        pays = self.pays if include_agency else [p for p in self.pays if not p.agency]
        self.differences.extend(compare_employees(self.rows, pays, self.id_of))
        self.differences.sort(key=lambda d: d.sort_key())
        self.ran = True
        return self

    def clean(self):
        return self.ran and not [d for d in self.differences if d.severity == "error"]

    def error_count(self):
        return len([d for d in self.differences if d.severity == "error"])

    def report(self):
        if not self.ran:
            raise RuntimeError("run() first")
        lines = ["Submission reconciliation"]
        pay_t = payroll_totals(self.pays)
        sub_t = submitted_totals(self.rows)
        lines.append("  payroll:   %d employees, gross %s, tax %s, NI %s" % (
            pay_t["count"], fields.pence_text(pay_t["gross"]), fields.pence_text(pay_t["tax"]),
            fields.pence_text(pay_t["ni"])))
        lines.append("  submitted: %d employees, gross %s, tax %s, NI %s" % (
            sub_t["count"], fields.pence_text(sub_t["gross"]), fields.pence_text(sub_t["tax"]),
            fields.pence_text(sub_t["ni"])))
        if not self.differences:
            lines.append("  all figures agree")
        for d in self.differences:
            lines.append("  " + d.line())
            hint = explain(d)
            if hint:
                lines.append("      -> " + hint)
        lines.append("  result: %s" % ("CLEAN" if self.clean() else "%d error(s)" % self.error_count()))
        return "\n".join(lines) + "\n"


def sum_accepted(rows_by_pay_day):
    """Sum parse_submission() rows over several pay dates (only accepted ones passed in).

    rows_by_pay_day: {pay_day: [row, ...]}.  Returns {pay_id: {'gross','tax','ni'}}.
    """
    sums = {}
    for _, rows in sorted(rows_by_pay_day.items()):
        for r in rows:
            s = sums.setdefault(r["pay_id"], {"gross": 0, "tax": 0, "ni": 0})
            s["gross"] += r["gross"]
            s["tax"] += r.get("tax", 0)
            s["ni"] += r["ni"]
    return sums


def rounding_suspects(pays):
    """Employees whose NI or tax is not what the 5/8/20% rules would give from their gross.

    Used when a difference is a few pence and the clerk wants to know who to look at first.
    """
    from paysuite.returns.taxcodes import suite_period_tax

    out = []
    for p in pays:
        taxable = p.gross - p.pension
        if suite_period_tax(taxable) != p.tax:
            out.append((p.name, "tax", p.tax, suite_period_tax(taxable)))
        ni_excess = p.gross - 48000
        ni = (ni_excess * 8) // 100 if ni_excess > 0 else 0
        if ni != p.ni:
            out.append((p.name, "ni", p.ni, ni))
    return out


# ======================================================================
# (formerly exceptions.py)
# Exception worklist for returns.
#
# Collects findings from the validator, differences from the reconciliation and outstanding
# ledger items into one list the clerk clears before the pay date.  Grouped by "owner": who can
# fix it (payroll, HR for the master file, the clerk for the gateway).
#
# Items are tuples (owner, code, who, text) so they sort and print without a class.  The owner
# table OWNERS says who gets which validator code; anything not in the table goes to payroll.
# ======================================================================

OWNERS = {
    "V101": "HR", "V102": "HR", "V103": "HR", "V104": "HR", "V105": "HR", "V106": "HR",
    "V107": "HR", "V110": "payroll", "V114": "HR", "V115": "HR",
    "X306": "HR", "X310": "HR", "X311": "HR",
    "H201": "clerk", "H202": "clerk", "H203": "clerk", "H210": "clerk",
    "X320": "payroll",
}

OWNER_ORDER = ("payroll", "HR", "clerk")


def from_findings(findings):
    items = []
    for f in findings:
        items.append((OWNERS.get(f.code, "payroll"), f.code, f.who or "-", f.message))
    return items


def from_differences(differences):
    items = []
    for d in differences:
        if d.severity == "note":
            continue
        items.append(("payroll", "R-" + d.item.upper(), d.ident or "-", d.line()))
    return items


def from_ledger(ledger, today):
    items = []
    for e in ledger.outstanding():
        age = today - e.pay_day
        text = "sent, no response recorded (%d days after pay date)" % age if age >= 0 \
            else "sent, no response recorded"
        items.append(("clerk", "L-AWAIT", e.local_id, text))
    for e in ledger.unsent():
        items.append(("clerk", "L-DRAFT", e.local_id, "draft for %s never sent" % day_text(e.pay_day)))
    for day in ledger.pay_days_without_accepted("F"):
        if day < today:
            items.append(("clerk", "L-NOACC", day_text(day), "no accepted FPS for this pay date"))
    return items


def merge(*lists):
    out = []
    for lst in lists:
        out.extend(lst)
    return sorted(out, key=lambda t: (OWNER_ORDER.index(t[0]) if t[0] in OWNER_ORDER else 9, t[1], t[2]))


def by_owner(items):
    groups = {}
    for it in items:
        groups.setdefault(it[0], []).append(it)
    return groups


def worklist_text(items, title="Returns worklist"):
    if not items:
        return "%s\n  nothing outstanding\n" % title
    lines = [title, "  %d item(s)" % len(items)]
    for owner, group in sorted(by_owner(items).items(),
                               key=lambda kv: OWNER_ORDER.index(kv[0]) if kv[0] in OWNER_ORDER else 9):
        lines.append("")
        lines.append(owner.upper())
        for _, code, who, text in group:
            lines.append("  %-8s %-12s %s" % (code, who, text))
    return "\n".join(lines) + "\n"


def top_codes(items, n=5):
    counts = {}
    for it in items:
        counts[it[1]] = counts.get(it[1], 0) + 1
    ranked = sorted(counts.items(), key=lambda kv: (-kv[1], kv[0]))
    return ranked[:n]


def blocking(items):
    """Items that must be cleared before sending: everything except warnings-only owners.

    The validator warnings were already dropped by the caller if it only passed errors; this
    drops the ledger housekeeping (L-DRAFT of other days), which never blocks.
    """
    return [it for it in items if not it[1].startswith("L-")]


def resubmission_plan(ledger, pay_day):
    """What the clerk must do for a pay date, as a short list of strings."""
    entries = ledger.for_pay_day(pay_day, "F")
    if not entries:
        return ["build and send the FPS"]
    last = entries[-1]
    if last.status == "DRAFT":
        return ["send draft %s" % last.local_id]
    if last.status == "SENT":
        return ["wait for the response to %s; if none by next working day, ring the helpdesk" % last.local_id]
    if last.status == "REJECTED":
        return ["correct the cause (%s), rebuild, send as a new message" % last.response_code]
    if last.status == "ACCEPTED":
        return ["nothing; accepted"]
    return ["nothing; superseded by a later message"]
