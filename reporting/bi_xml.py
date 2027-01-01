"""XML export for the finance BI loader (the newer of the two feeds, since 2022).

The XML feed carries the same facts as the csv drop but nested, which is what the group
consolidation tool wants:

    <labourcost version="3" period-from="2026-03-27" period-to="2026-04-09">
      <site code="MAN1" name="Manchester Trafford Park">
        <grade code="A1">
          <cell people="12" paid-min="..." overtime-min="..." pay="..." />
        </grade>
      </site>
      <agency> ... </agency>
    </labourcost>

Written by hand rather than with xml.etree because the consolidation tool's parser is picky
about attribute order (it must be as shown above) and about the XML declaration. Amounts are
pence integers. Nothing is written at import time.
"""

from paysuite.core import dates
from paysuite.reporting import fmt, selectors
from paysuite.tables import cost_centres, sites

XML_DECLARATION = '<?xml version="1.0" encoding="UTF-8"?>'
VERSION = 3
INDENT = "  "


class Element(object):
    """Just enough of an element tree: tag, ordered attributes, children, optional text."""

    def __init__(self, tag, attrs=None, text=None):
        self.tag = tag
        self.attrs = list(attrs or [])
        self.children = []
        self.text = text

    def add(self, child):
        self.children.append(child)
        return child

    def sub(self, tag, attrs=None, text=None):
        return self.add(Element(tag, attrs, text))

    def _open(self):
        parts = [self.tag]
        for k, v in self.attrs:
            parts.append('%s="%s"' % (k, fmt.xml_text(v)))
        return " ".join(parts)

    def lines(self, depth=0):
        pad = INDENT * depth
        if not self.children and self.text is None:
            yield "%s<%s />" % (pad, self._open())
            return
        if not self.children:
            yield "%s<%s>%s</%s>" % (pad, self._open(), fmt.xml_text(self.text), self.tag)
            return
        yield "%s<%s>" % (pad, self._open())
        if self.text is not None:
            yield "%s%s%s" % (pad, INDENT, fmt.xml_text(self.text))
        for child in self.children:
            for ln in child.lines(depth + 1):
                yield ln
        yield "%s</%s>" % (pad, self.tag)


def _cell_attrs(cell):
    return [
        ("people", cell.headcount),
        ("shifts", cell.lines),
        ("paid-min", cell.paid),
        ("overtime-min", cell.overtime),
        ("night-min", cell.night),
        ("basic", cell.pay),
        ("pay", cell.total),
    ]


def build_tree(staff, include_cc=False):
    first, last = selectors.day_span(staff)
    attrs = [("version", VERSION)]
    if first is not None:
        attrs.append(("period-from", dates.day_text(first)))
        attrs.append(("period-to", dates.day_text(last)))
    root = Element("labourcost", attrs)
    direct, agency = selectors.split_direct_agency(staff)
    _add_staff_group(root, "direct", direct, include_cc)
    _add_staff_group(root, "agency", agency, include_cc)
    return root


def _add_staff_group(root, tag, staff, include_cc):
    group = root.sub(tag, [("people", len(staff))])
    cube = selectors.Cube(selectors.by_site_grade).feed(staff)
    by_site = {}
    for key in cube.keys():
        by_site.setdefault(key[0], []).append(key[1])
    for site in sorted(by_site):
        el = group.sub("site", [("code", site), ("name", sites.site_name(site))])
        for grade in by_site[site]:
            g = el.sub("grade", [("code", grade)])
            g.sub("cell", _cell_attrs(cube.get((site, grade))))
    if include_cc:
        cc_cube = selectors.Cube(lambda e, l: (selectors.line_cc(l),)).feed(staff)
        ccs = group.sub("costcentres")
        for key in cc_cube.keys():
            code = key[0]
            valid = "Y" if cost_centres.is_valid(code) else "N"
            ccs.sub("cc", [("code", code), ("valid", valid)] + _cell_attrs(cc_cube.get(key))[2:])


def xml_text_for(staff, include_cc=False):
    root = build_tree(staff, include_cc)
    out = [XML_DECLARATION]
    out.extend(root.lines())
    return "\n".join(out) + "\n"


def iter_employee_xml(staff):
    """Generator of <employee> element lines, for the large runs where building a tree is wasteful."""
    for emp in sorted(staff, key=lambda e: e.name):
        el = Element("employee", [
            ("number", emp.name),
            ("agency", "Y" if emp.agency else "N"),
            ("grade", emp.grade or ""),
            ("gross", emp.gross),
            ("net", emp.net),
        ])
        for line in sorted(emp.lines, key=lambda l: (l.shift.start, l.shift.shift_id)):
            el.sub("line", [
                ("shift", line.shift.shift_id),
                ("date", dates.day_text(line.day)),
                ("site", selectors.line_site(line)),
                ("paid-min", line.paid),
                ("pay", line.total),
            ])
        for ln in el.lines(1):
            yield ln


def employees_xml(staff):
    out = [XML_DECLARATION, '<employees version="%d">' % VERSION]
    out.extend(iter_employee_xml(staff))
    out.append("</employees>")
    return "\n".join(out) + "\n"


def write_xml(path, staff, include_cc=False):
    text = xml_text_for(staff, include_cc)
    with open(path, "w", encoding="utf-8", newline="\n") as handle:
        handle.write(text)
    return len(text)


# -- a deliberately tiny reader, used to check our own output ------------------------------------

def _unescape(text):
    return (text.replace("&quot;", '"').replace("&lt;", "<").replace("&gt;", ">")
            .replace("&amp;", "&"))


def parse_attrs(tagtext):
    """Attributes of one open-tag string like 'cell people="3" pay="100"' -> ordered list."""
    out = []
    i = tagtext.find(" ")
    if i < 0:
        return out
    rest = tagtext[i + 1:]
    while rest:
        rest = rest.lstrip()
        eq = rest.find("=")
        if eq < 0:
            break
        key = rest[:eq].strip()
        if rest[eq + 1:eq + 2] != '"':
            break
        end = rest.find('"', eq + 2)
        if end < 0:
            break
        out.append((key, _unescape(rest[eq + 2:end])))
        rest = rest[end + 1:]
    return out


def sum_attr(text, tag, attr):
    """Sum an integer attribute over every <tag .../> line of the text."""
    total = 0
    needle = "<" + tag + " "
    for raw in text.splitlines():
        s = raw.strip()
        if s.startswith(needle):
            for k, v in parse_attrs(s[1:].rstrip("/>").rstrip()):
                if k == attr:
                    total += int(v)
    return total


def self_check(staff):
    problems = []
    text = xml_text_for(staff)
    pay = sum_attr(text, "cell", "pay")
    want = sum(l.total for _e, l in selectors.iter_lines(staff))
    if pay != want:
        problems.append("xml cell pay %d, expected %d" % (pay, want))
    if text.count("<site ") != text.count("</site>"):
        problems.append("unbalanced site elements")
    return problems
