"""Corrections: sending a later FPS to put right an accepted earlier one.

Process, as the clerk does it:

 1. the payroll is re-run for the period (backpay, a corrected shift) and a new EmployeePay list
    produced;
 2. ``diff_against_accepted`` compares it with what the accepted submission said;
 3. ``build_correction`` makes a new FullPaymentSubmission holding only the people whose figures
    changed, with figures as they now stand, and the context flagged as a correction;
 4. the ledger marks the old entry SUPERSEDED when the new one is accepted (ledger does that).

A person who was missed entirely is a correction too (the earlier message simply had no line
for them).
"""

from paysuite.returns import fps_builder, summary


class Change(object):
    def __init__(self, ident, kind, old, new):
        self.ident = ident
        self.kind = kind            # 'added', 'changed', 'removed'
        self.old = old              # parse_submission row or None
        self.new = new              # EmployeePay or None

    def fields_changed(self):
        if self.kind != "changed":
            return []
        out = []
        for key, mine in (("gross", self.new.gross), ("tax", self.new.tax), ("ni", self.new.ni),
                          ("net", self.new.net)):
            was = self.old.get(key, 0)
            if key == "net":
                was += self.old.get("student_loan", 0)   # the payroll's net has no loan in it
            if was != mine:
                out.append(key)
        return out

    def __repr__(self):
        return "Change(%s %s %s)" % (self.ident, self.kind, ",".join(self.fields_changed()))


def diff_against_accepted(accepted_rows, pays):
    """List of Change.  ``accepted_rows`` come from fps_builder.parse_submission."""
    old = {r["pay_id"]: r for r in accepted_rows}
    new = {p.name: p for p in pays}
    changes = []
    for ident in sorted(set(old) | set(new)):
        if ident not in old:
            changes.append(Change(ident, "added", None, new[ident]))
        elif ident not in new:
            # on the old message but no longer paid: only an error if they had money on it
            if old[ident]["gross"] or old[ident]["net"]:
                changes.append(Change(ident, "removed", old[ident], None))
        else:
            c = Change(ident, "changed", old[ident], new[ident])
            if c.fields_changed():
                changes.append(c)
    return changes


def build_correction(changes, master, context, book=None):
    """FullPaymentSubmission with the corrected people.  'removed' people are sent as nil.

    Raises ValueError if there is nothing to correct.
    """
    if not changes:
        raise ValueError("nothing to correct")
    context.late_reason = "A"
    sub = fps_builder.FullPaymentSubmission(context)
    for c in changes:
        if c.kind == "removed":
            rec = master.get(c.ident) or summary.default_record(_Stub(c.ident))
            sub.add_nil(rec)
            continue
        rec = master.get(c.ident) or summary.default_record(c.new)
        ytd = None
        if book is not None and c.ident in book.ids():
            ytd = book.record_for(c.ident)
        sub.add(rec, summary.figures_from_pay(c.new, rec, ytd, context.tax_year_end))
    return sub


class _Stub(object):
    def __init__(self, name):
        self.name = name


def net_effect(changes):
    """Pence change in gross, tax, NI over all changes, for the cover note."""
    t = {"gross": 0, "tax": 0, "ni": 0}
    for c in changes:
        old = c.old or {"gross": 0, "tax": 0, "ni": 0}
        new = c.new
        if new is None:
            t["gross"] -= old["gross"]
            t["tax"] -= old.get("tax", 0)
            t["ni"] -= old["ni"]
        else:
            t["gross"] += new.gross - old["gross"]
            t["tax"] += new.tax - old.get("tax", 0)
            t["ni"] += new.ni - old["ni"]
    return t


def cover_note(changes, pay_day_text):
    lines = ["Correction to FPS of %s" % pay_day_text, "%d employee(s) affected" % len(changes)]
    for c in changes:
        if c.kind == "changed":
            lines.append("  %s: %s" % (c.ident, ", ".join(c.fields_changed())))
        else:
            lines.append("  %s: %s" % (c.ident, c.kind))
    return "\n".join(lines) + "\n"
