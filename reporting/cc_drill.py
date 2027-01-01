"""Cost centre drill-down.

Finance asks 'what is in 7842?' every peak. This walks from the cost centre family (first digit
of the code, see ``budgets.cc_group``) down to the cost centre, then to site, then to grade, and
prints as much of the tree as the caller asks for.

The tree is built once into nested dicts of ``selectors.Cell``:

    family -> cost centre -> site -> grade

Codes that are not on the finance list (closed codes, typos from the terminals) are kept under
the family 'UNMAPPED' so the money still adds up. Closed codes are described by the closed table
so people can see what they were.
"""

from paysuite.reporting import budgets, fmt, selectors
from paysuite.tables import cost_centres

LEVELS = ("family", "cc", "site", "grade")


class Node(object):
    __slots__ = ("name", "cell", "kids")

    def __init__(self, name):
        self.name = name
        self.cell = selectors.Cell()
        self.kids = {}

    def child(self, name):
        node = self.kids.get(name)
        if node is None:
            node = self.kids[name] = Node(name)
        return node

    def ordered(self):
        """Children by cost, biggest first."""
        return sorted(self.kids.values(), key=lambda n: (-n.cell.total, n.name))


def build_tree(staff, only_agency=None):
    root = Node("ALL")
    for emp, line in selectors.iter_lines(staff):
        if only_agency is not None and bool(emp.agency) != only_agency:
            continue
        code = selectors.line_cc(line)
        fam = budgets.cc_group(code)
        path = (fam, code, selectors.line_site(line), selectors.line_grade(line))
        node = root
        node.cell.add(emp, line)
        for part in path:
            node = node.child(part)
            node.cell.add(emp, line)
    return root


def describe(level, name):
    if level == "cc":
        return cost_centres.describe(name)
    if level == "site":
        from paysuite.tables import sites
        return sites.site_name(name)
    if level == "grade":
        from paysuite.tables import grades
        return grades.describe(name)
    return ""


def _row(depth, level, node, parent_total):
    label = "%s%s" % ("  " * depth, node.name)
    desc = describe(level, node.name)
    return "%-16s %-26s %9s %13s %6s%%" % (
        label, fmt.clip(desc, 26), fmt.hours(node.cell.paid), fmt.pounds(node.cell.total),
        fmt.pct(node.cell.total, parent_total))


def drill_lines(staff, depth=2, min_pence=0, focus=None, only_agency=None):
    """Lines of the drill-down to ``depth`` levels (1 = families only, 4 = down to grade).

    focus: a cost centre code; only that branch is shown (the family is still printed above it).
    min_pence: branches costing less are folded into one 'other' line per parent.
    """
    root = build_tree(staff, only_agency)
    out = ["COST CENTRE DRILL-DOWN", "=" * 40,
           "%-16s %-26s %9s %13s %7s" % ("Node", "Description", "Hours", "Pay", "Share")]
    out.append("-" * 76)
    out.append(_row(0, "", root, root.cell.total))

    def walk(node, level_idx, indent):
        if level_idx >= depth:
            return
        level = LEVELS[level_idx]
        small = selectors.Cell()
        small_n = 0
        for kid in node.ordered():
            if focus and level == "cc" and kid.name != focus:
                continue
            if min_pence and kid.cell.total < min_pence:
                small.merge(kid.cell)
                small_n += 1
                continue
            out.append(_row(indent, level, kid, node.cell.total))
            walk(kid, level_idx + 1, indent + 1)
        if small_n:
            fake = Node("other (%d)" % small_n)
            fake.cell = small
            out.append(_row(indent, "", fake, node.cell.total))

    walk(root, 0, 1)
    return out


def top_cost_centres(staff, count=5):
    root = build_tree(staff)
    flat = []
    for fam in root.kids.values():
        for cc in fam.kids.values():
            flat.append((cc.name, cc.cell.total, cc.cell.paid))
    flat.sort(key=lambda r: (-r[1], r[0]))
    return flat[:count]


def unmapped_summary(staff):
    """(count of distinct unmapped codes, pence booked to them, [codes])."""
    root = build_tree(staff)
    fam = root.kids.get("UNMAPPED")
    if fam is None:
        return 0, 0, []
    return len(fam.kids), fam.cell.total, sorted(fam.kids)


def closed_code_users(staff):
    """Who booked to a closed cost centre: {code: sorted names}. Finance chase these."""
    out = {}
    for emp, line in selectors.iter_lines(staff):
        code = selectors.line_cc(line)
        if code in cost_centres.CLOSED:
            out.setdefault(code, set()).add(emp.name)
    return dict((k, sorted(v)) for k, v in out.items())


def site_mix(staff, code):
    """For one cost centre: {site: share in basis points of its pay}."""
    root = build_tree(staff)
    found = None
    for fam in root.kids.values():
        if code in fam.kids:
            found = fam.kids[code]
    if found is None:
        return {}
    total = found.cell.total
    return dict((s.name, fmt.ratio_bp(s.cell.total, total)) for s in found.kids.values())


def cross_charge(staff):
    """Shifts booked to a cost centre whose family does not match the employee's main one.

    A rough indicator of cross-charging between departments. [(name, main_cc, booked_cc, pence)]
    """
    out = {}
    for emp, line in selectors.iter_lines(staff):
        main = emp.main_cc
        code = selectors.line_cc(line)
        if not main or main == code:
            continue
        if budgets.cc_group(main) == budgets.cc_group(code):
            continue
        key = (emp.name, main, code)
        out[key] = out.get(key, 0) + line.total
    rows = [k + (v,) for k, v in out.items()]
    rows.sort(key=lambda r: (-r[3], r[0], r[2]))
    return rows


def drill_report(staff, depth=3, min_pence=100000, focus=None):
    lines = drill_lines(staff, depth, min_pence, focus)
    count, pence, codes = unmapped_summary(staff)
    if count:
        lines.append("")
        lines.append("Unmapped cost centres: %d codes, %s (%s)" % (count, fmt.pounds(pence), ", ".join(codes[:8])))
    closed = closed_code_users(staff)
    for code in sorted(closed):
        lines.append("Closed code %s still used by %s" % (code, ", ".join(closed[code][:8])))
    cross = cross_charge(staff)
    if cross:
        lines.append("")
        lines.append("Cross-charged hours (main cost centre family differs): %d employee/code pairs" % len(cross))
        for name, main, code, pence in cross[:5]:
            lines.append("  %-8s %s -> %s %12s" % (name, main, code, fmt.pounds(pence)))
    return "\n".join(lines) + "\n"
