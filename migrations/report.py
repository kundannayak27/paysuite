"""Dry run report printer.

Turns a ``registry.RunResult`` (or just a title and a list of changes) into the plain text that goes
in the change ticket before anybody is allowed to press the button. The format is fixed because the
ticket template has a box for it; the widths are not, they follow the data.

    === 2022-04-ytd-issue3: YTD store adds rest_premiums ===
    dry run: 3 change(s) to apply, 0 left unresolved

    by column
      rest_premiums            3

    row  column         was        becomes   note
    ---  ------------   --------   -------   -------
      1  rest_premiums  -          0         default
    ...
"""

import sys

from paysuite.migrations.rowtools import Change, group_changes

MAX_LINES = 40          # detail lines per report; the rest is summarised
BLANK = "-"
UNRESOLVED = "(unresolved)"


def _show(value, limit=24):
    if value is None:
        return BLANK
    text = str(value)
    if text == "":
        return "''"
    if len(text) > limit:
        text = text[:limit - 3] + "..."
    return text


def summary_block(changes):
    """'by column' lines. Whole row entries (field '*') are counted under 'rows'."""
    counts = group_changes(changes)
    lines = ["by column"]
    for name in sorted(counts):
        lines.append("  %-24s %d" % ("rows" if name == "*" else name, counts[name]))
    return lines


def _table(changes, limit):
    shown = changes[:limit]
    if not shown:
        return []
    w_field = max([len("column")] + [len(_show(c.field)) for c in shown])
    w_old = max([len("was")] + [len(_show(c.old)) for c in shown])
    w_new = max([len("becomes")] + [len(_show(c.new if c.new is not None else UNRESOLVED)) for c in shown])
    head = "%3s  %-*s  %-*s  %-*s  %s" % ("row", w_field, "column", w_old, "was", w_new, "becomes", "note")
    rule = "%3s  %-*s  %-*s  %-*s  %s" % ("---", w_field, "-" * w_field, w_old, "-" * w_old,
                                          w_new, "-" * w_new, "----")
    lines = [head, rule]
    for c in shown:
        new = c.new if c.new is not None else UNRESOLVED
        lines.append("%3s  %-*s  %-*s  %-*s  %s" % (
            c.row if c.row is not None else "?", w_field, _show(c.field), w_old, _show(c.old),
            w_new, _show(new), c.note or ""))
    if len(changes) > limit:
        lines.append("... and %d more" % (len(changes) - limit))
    return lines


def render(result, limit=MAX_LINES):
    """Text of the report for one RunResult."""
    changes = result.changes
    applied = [c for c in changes if c.new is not None]
    open_ = [c for c in changes if c.new is None]
    lines = ["=== %s: %s ===" % (result.ident, result.title)]
    mode = "dry run" if result.dry_run else "applied"
    lines.append("%s: %d change(s) %s, %d left unresolved" % (
        mode, len(applied), "to apply" if result.dry_run else "made", len(open_)))
    for note in result.notes:
        lines.append("note: " + note)
    if changes:
        lines.append("")
        lines.extend(summary_block(changes))
        lines.append("")
        lines.extend(_table(changes, limit))
    else:
        lines.append("")
        lines.append("nothing to do")
    return "\n".join(lines)


def render_many(results, limit=MAX_LINES):
    parts = [render(r, limit) for r in results]
    total = sum(r.count for r in results)
    parts.append("%d step(s), %d change(s) in all" % (len(results), total))
    return "\n\n".join(parts)


def print_report(result, out=None, limit=MAX_LINES):
    out = out if out is not None else sys.stdout
    out.write(render(result, limit) + "\n")


def print_many(results, out=None, limit=MAX_LINES):
    out = out if out is not None else sys.stdout
    out.write(render_many(results, limit) + "\n")


def csv_of(changes):
    """The change list as CSV text, for people who want it in a spreadsheet."""
    lines = ["row,column,was,becomes,note"]
    for c in changes:
        cells = [str(c.row), str(c.field), _csv(c.old), _csv(c.new), _csv(c.note)]
        lines.append(",".join(cells))
    return "\n".join(lines) + "\n"


def _csv(value):
    if value is None:
        return ""
    text = str(value)
    if "," in text or '"' in text or "\n" in text:
        text = '"' + text.replace('"', '""') + '"'
    return text


def one_line(result):
    """For the run log: 'ident: N changes (M unresolved)'."""
    open_ = len([c for c in result.changes if c.new is None])
    return "%s: %d change(s) (%d unresolved)" % (result.ident, len(result.changes), open_)


def compare(before_changes, after_changes):
    """Lines saying how two plans differ -- used when a rule is edited and somebody asks 'what did
    that change?'. Plans are lists of Change; two changes are the same when all five fields match."""
    a = set(c.as_tuple() for c in before_changes if isinstance(c, Change))
    b = set(c.as_tuple() for c in after_changes if isinstance(c, Change))
    lines = []
    for t in sorted(a - b, key=lambda x: (x[0] or 0, str(x[1]))):
        lines.append("- row %s %s: %s -> %s" % (t[0], t[1], _show(t[2]), _show(t[3])))
    for t in sorted(b - a, key=lambda x: (x[0] or 0, str(x[1]))):
        lines.append("+ row %s %s: %s -> %s" % (t[0], t[1], _show(t[2]), _show(t[3])))
    if not lines:
        lines.append("no difference")
    return lines


# ---------------------------------------------------------------------------------------------------
# Terse forms for the run log and for e-mail.

def width_of(changes):
    """Widest 'was' or 'becomes' text in a change list; used to choose between the wide and narrow
    layouts below."""
    best = 0
    for c in changes:
        best = max(best, len(_show(c.old, 200)), len(_show(c.new, 200)))
    return best


def narrow(changes, limit=MAX_LINES):
    """One line per change, no columns: 'row 12 grade T1 -> TR (renamed)'. For mail clients that wrap."""
    lines = []
    for c in changes[:limit]:
        new = c.new if c.new is not None else UNRESOLVED
        text = "row %s %s %s -> %s" % (c.row, c.field, _show(c.old, 40), _show(new, 40))
        if c.note:
            text += " (%s)" % c.note
        lines.append(text)
    if len(changes) > limit:
        lines.append("... and %d more" % (len(changes) - limit))
    return lines


def render_auto(result, limit=MAX_LINES):
    """Wide table when it fits in 78 columns, the narrow list otherwise."""
    if width_of(result.changes) > 24:
        head = ["=== %s: %s ===" % (result.ident, result.title),
                "%d change(s), %d unresolved" % (result.count, len(result.unresolved)), ""]
        return "\n".join(head + narrow(result.changes, limit))
    return render(result, limit)


def unresolved_lines(result):
    """Just the rows a person has to deal with."""
    return narrow(result.unresolved, 1000)


def histogram(changes, field):
    """{old value: count} for one column -- 'how many of each grade spelling'."""
    out = {}
    for c in changes:
        if c.field == field:
            key = _show(c.old, 40)
            out[key] = out.get(key, 0) + 1
    return out
