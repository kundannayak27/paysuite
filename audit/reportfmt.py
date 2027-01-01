"""Plain-text layout for the audit reports (the paper pack the controller signs).

Fixed width, 80 columns, no colour. Every ``*_block`` returns a list of lines; ``page`` joins blocks
with a header and a page footer. Kept separate from the checks so that the checks can be reused by
the web screens (which never got built).
"""

from paysuite.audit import controls, signoff
from paysuite.audit.constants import (
    EV_ACCESS, EV_EXTRACT, EV_RATE_CHANGE, EV_REPORT_ARCHIVED, EV_RUN_CLOSE, EV_SIGNOFF, EV_TABLE_CHANGE,
    severity_name,
)
from paysuite.audit.trail import select, tally_by_kind

WIDTH = 80
RULE = "-" * WIDTH
DOUBLE = "=" * WIDTH


def centre(text, width=WIDTH):
    return text.center(width).rstrip()


def left_right(left, right, width=WIDTH):
    gap = width - len(left) - len(right)
    if gap < 1:
        return (left + " " + right)[:width]
    return left + " " * gap + right


def title_block(title, period, stamp):
    return [DOUBLE, centre(title.upper()), left_right("period " + period, "printed " + stamp), DOUBLE]


def heading(text):
    return ["", text, "-" * len(text)]


def table(rows, header=None, widths=None, align=None):
    """Fixed-width table. ``align`` is a string of 'l'/'r' per column (default all left)."""
    all_rows = ([header] if header else []) + [list(map(str, r)) for r in rows]
    if not all_rows:
        return []
    cols = max(len(r) for r in all_rows)
    if widths is None:
        widths = [max(len(str(r[i])) if i < len(r) else 0 for r in all_rows) for i in range(cols)]
    align = align or "l" * cols
    out = []
    for n, row in enumerate(all_rows):
        cells = []
        for i in range(cols):
            text = str(row[i]) if i < len(row) else ""
            text = text[: widths[i]]
            cells.append(text.rjust(widths[i]) if align[i] == "r" else text.ljust(widths[i]))
        out.append("  ".join(cells).rstrip())
        if header and n == 0:
            out.append("  ".join("-" * w for w in widths))
    return out


def findings_block(findings, empty="nothing to report"):
    """Findings with ``severity``, ``check``/``rule``, subject/who and text (either tuple shape)."""
    if not findings:
        return [empty]
    rows = []
    for f in findings:
        name = getattr(f, "check", None) or getattr(f, "rule", "")
        who = getattr(f, "subject", None) or getattr(f, "who", "")
        rows.append([severity_name(f.severity), name, who, f.text])
    return table(rows, ["level", "check", "subject", "text"], [5, 24, 12, 33])


def kv_block(pairs, width=24):
    return ["%s %s" % (k.ljust(width), v) for k, v in pairs]


def signature_block(roles):
    """Blank signature lines for the paper pack."""
    out = [""]
    for role in roles:
        out.append("%-16s ______________________   date ____________" % (role + ":"))
        out.append("")
    return out


def page(blocks, footer, number=1):
    lines = []
    for block in blocks:
        lines.extend(block)
    lines.append("")
    lines.append(RULE)
    lines.append(left_right(footer, "page %d" % number))
    return lines


def wrap(text, width=WIDTH - 4, indent="  "):
    words = text.split()
    lines = []
    cur = ""
    for word in words:
        if cur and len(cur) + 1 + len(word) > width:
            lines.append(indent + cur)
            cur = word
        else:
            cur = (cur + " " + word).strip()
    if cur:
        lines.append(indent + cur)
    return lines


def count_line(label, n, singular="item", plural=None):
    plural = plural or singular + "s"
    return "%s: %d %s" % (label, n, singular if n == 1 else plural)


def money(pence):
    sign = "-" if pence < 0 else ""
    pence = abs(pence)
    whole = "{:,}".format(pence // 100)
    return "%s%s.%02d" % (sign, whole, pence % 100)


def run_summary_block(rows):
    """``rows`` as returned by runcompare.summary_table."""
    return table(rows, ["", "previous", "this run"], [18, 14, 14], "lrr")


def trail_block(lines):
    return list(lines)


def checklist(items):
    """items: [(text, done)]."""
    return ["[%s] %s" % ("x" if done else " ", text) for text, done in items]


def banner(verdict):
    words = {"pass": "PASS - release may go ahead",
             "review": "REVIEW - controller to look at the warnings",
             "stop": "STOP - do not release"}
    return [DOUBLE, centre(words.get(verdict, verdict)), DOUBLE]


# ---- controller's one-page numbers -----------------------------------------------------------

def activity_by_actor(trail):
    out = {}
    for rec in trail.records:
        out[rec.actor] = out.get(rec.actor, 0) + 1
    return out


def busiest(trail, count=5):
    items = sorted(activity_by_actor(trail).items(), key=lambda kv: (-kv[1], kv[0]))
    return items[:count]


def month_counts(trail, kind=None):
    """{'YYYY-MM': n}."""
    out = {}
    for rec in trail.records:
        if kind is None or rec.kind == kind:
            key = rec.stamp[:7]
            out[key] = out.get(key, 0) + 1
    return out


def period_card(trail, ledger, register, period):
    """Numbers for one run: sign-offs, controls state, archived files and who closed it."""
    prefix = "run:%s" % period
    closers = [r.actor for r in select(trail, kind=EV_RUN_CLOSE) if r.subject.startswith(prefix)]
    archived = [r for r in select(trail, kind=EV_REPORT_ARCHIVED, subject_prefix=period + "/")]
    return {
        "period": period,
        "closed_by": closers[-1] if closers else None,
        "signoffs": len(signoff.for_run(ledger, period)),
        "controls": register.counts(period),
        "archived": len(archived),
    }


def change_pressure(trail):
    """Rate/table changes per month, for the 'are we changing things too often' conversation."""
    rates = month_counts(trail, EV_RATE_CHANGE)
    tables = month_counts(trail, EV_TABLE_CHANGE)
    months = sorted(set(rates) | set(tables))
    return [(m, rates.get(m, 0), tables.get(m, 0)) for m in months]


def overview(trail):
    """A handful of headline counts."""
    counts = tally_by_kind(trail)
    return [
        ("records", len(trail.records)),
        ("runs closed", counts.get(EV_RUN_CLOSE, 0)),
        ("sign-offs", counts.get(EV_SIGNOFF, 0)),
        ("access grants", counts.get(EV_ACCESS, 0)),
        ("extracts issued", counts.get(EV_EXTRACT, 0)),
        ("reports archived", counts.get(EV_REPORT_ARCHIVED, 0)),
    ]


def control_completion(register, labels):
    """Share of controls reviewed or waived for each period, as whole percent."""
    out = []
    total = len(controls.CATALOGUE)
    for label in labels:
        counts = register.counts(label)
        done = counts[controls.REVIEWED] + counts[controls.WAIVED]
        out.append((label, done * 100 // total))
    return out


def render_overview(rows):
    return ["%-20s %6d" % (k, v) for k, v in rows]
