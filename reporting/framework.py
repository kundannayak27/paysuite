"""A small rendering framework for the class based management reports.

A report is a title, a list of ``Column`` objects and rows added one at a time. ``render``
paginates (``page_length`` lines including headers), repeats the column headings on every page,
carries running totals for columns flagged ``total=True`` and prints a grand total at the end.

Written for the 2018 pack by D. Okafor, extended for group breaks in 2020 and the 'carry' line
in 2022 when finance asked for page totals. The page numbering is 'Page n' only; 'of m' needs a
second pass and nobody has needed it.
"""

from paysuite.reporting import fmt

DEFAULT_PAGE_LENGTH = 60
FORM_FEED = "\f"

ALIGN_LEFT = "l"
ALIGN_RIGHT = "r"
ALIGN_CENTRE = "c"


class Column(object):
    """One printed column.

    kind: 'text', 'money' (pence), 'hours' (minutes), 'int', 'pct' (value is a (part, total) pair)
    total: accumulate into the page and grand totals (only meaningful for money/hours/int).
    """

    def __init__(self, title, width, kind="text", total=False, align=None, places=2, dash_zero=False):
        self.title = title
        self.width = width
        self.kind = kind
        self.total = total
        self.places = places
        self.dash_zero = dash_zero
        if align is None:
            align = ALIGN_LEFT if kind == "text" else ALIGN_RIGHT
        self.align = align

    def text(self, value):
        if value is None:
            return ""
        if self.kind == "money":
            return fmt.pounds(value, self.dash_zero)
        if self.kind == "hours":
            if value == 0 and self.dash_zero:
                return "-"
            return fmt.hours(value, self.places)
        if self.kind == "int":
            if value == 0 and self.dash_zero:
                return "-"
            return str(value)
        if self.kind == "pct":
            return fmt.pct(value[0], value[1], self.places)
        return str(value)

    def cell(self, value):
        txt = fmt.clip(self.text(value), self.width)
        if self.align == ALIGN_LEFT:
            return txt.ljust(self.width)
        if self.align == ALIGN_CENTRE:
            return txt.center(self.width)
        return txt.rjust(self.width)

    def heading(self):
        txt = fmt.clip(self.title, self.width)
        if self.align == ALIGN_LEFT:
            return txt.ljust(self.width)
        return txt.rjust(self.width)


class _Entry(object):
    __slots__ = ("kind", "values", "label")

    def __init__(self, kind, values=None, label=None):
        self.kind = kind
        self.values = values
        self.label = label


class TableReport(object):
    """Base for the paginated reports. Subclasses fill rows in ``build(staff)``."""

    title = "MANAGEMENT REPORT"
    code = "MR00"
    gap = 2
    page_length = DEFAULT_PAGE_LENGTH
    banner = "PAYSUITE MANAGEMENT"

    def __init__(self, subtitle=None, page_length=None):
        self.subtitle = subtitle
        if page_length:
            self.page_length = page_length
        self.columns = self.define_columns()
        self._entries = []
        self._notes = []
        self._group_totals = None
        self.carry = False

    # -- to be overridden -------------------------------------------------
    def define_columns(self):
        raise NotImplementedError

    def build(self, staff):
        raise NotImplementedError

    # -- row API ---------------------------------------------------------
    def add_row(self, *values):
        if len(values) != len(self.columns):
            raise ValueError("%s: row has %d values for %d columns" %
                             (self.code, len(values), len(self.columns)))
        self._entries.append(_Entry("row", list(values)))

    def add_rule(self):
        self._entries.append(_Entry("rule"))

    def add_blank(self):
        self._entries.append(_Entry("blank"))

    def add_heading(self, text):
        self._entries.append(_Entry("head", label=text))

    def add_subtotal(self, label):
        """Subtotal of the total-flagged columns since the last subtotal (or start)."""
        self._entries.append(_Entry("sub", label=label))

    def add_page_break(self):
        self._entries.append(_Entry("break"))

    def add_note(self, text):
        self._notes.append(text)

    # -- rendering -------------------------------------------------------
    def width(self):
        return sum(c.width for c in self.columns) + self.gap * (len(self.columns) - 1)

    def _join(self, parts):
        return (" " * self.gap).join(parts).rstrip()

    def _heading_lines(self, page_no):
        width = self.width()
        top = "%s  %s" % (self.banner, self.title)
        page = "Page %d" % page_no
        pad = max(1, width - len(top) - len(page))
        lines = [top + " " * pad + page]
        if self.subtitle:
            lines.append(self.subtitle)
        lines.append(self._join([c.heading() for c in self.columns]))
        lines.append("=" * width)
        return lines

    def _total_row(self, sums, label):
        # the label may spill over any further text columns that directly follow the first one
        parts = []
        span = 0
        for i, col in enumerate(self.columns):
            if col.kind != "text" or (i > 0 and span == 0):
                break
            span = i + 1
        room = sum(c.width for c in self.columns[:span]) + self.gap * max(0, span - 1)
        for i, (col, tot) in enumerate(zip(self.columns, sums)):
            if i == 0:
                parts.append(fmt.clip(label, room).ljust(room))
            elif i < span:
                continue
            elif col.total:
                parts.append(col.cell(tot))
            else:
                parts.append(" " * col.width)
        return self._join(parts)

    def render(self):
        ncol = len(self.columns)
        run = [0] * ncol          # grand totals
        since = [0] * ncol        # since last subtotal
        page_sums = [0] * ncol    # this page (for carry)
        out = []
        page_no = 1
        head = self._heading_lines(page_no)
        out.extend(head)
        used = len(head)
        width = self.width()

        def need(n):
            nonlocal page_no, used
            if used + n > self.page_length:
                if self.carry and any(c.total for c in self.columns):
                    out.append(self._total_row(page_sums, "carried forward"))
                out.append(FORM_FEED)
                page_no += 1
                new = self._heading_lines(page_no)
                out.extend(new)
                used = len(new)
                for i in range(ncol):
                    page_sums[i] = 0
                return True
            return False

        for entry in self._entries:
            if entry.kind == "row":
                need(1)
                parts = []
                for i, (col, val) in enumerate(zip(self.columns, entry.values)):
                    parts.append(col.cell(val))
                    if col.total and isinstance(val, int):
                        run[i] += val
                        since[i] += val
                        page_sums[i] += val
                out.append(self._join(parts))
                used += 1
            elif entry.kind == "rule":
                need(1)
                out.append("-" * width)
                used += 1
            elif entry.kind == "blank":
                if used + 1 <= self.page_length:
                    out.append("")
                    used += 1
            elif entry.kind == "head":
                need(3)
                out.append("")
                out.append(entry.label)
                used += 2
            elif entry.kind == "sub":
                need(2)
                out.append("-" * width)
                out.append(self._total_row(since, entry.label))
                used += 2
                since = [0] * ncol
            elif entry.kind == "break":
                used = self.page_length  # forces the next need() to start a page
                need(1)
        if any(c.total for c in self.columns):
            need(2)
            out.append("=" * width)
            out.append(self._total_row(run, "TOTAL"))
        if self._notes:
            out.append("")
            out.extend(self._notes)
        return out

    def run(self, staff):
        """Build and render; returns report text with a closing newline."""
        self._entries = []
        self._notes = []
        self.build(staff)
        return "\n".join(self.render()) + "\n"


class TextBlock(object):
    """A plain list of lines with a title -- the packs use these for the narrative sections."""

    def __init__(self, title, width=72):
        self.title = title
        self.width = width
        self.lines = []

    def para(self, text):
        # greedy wrap, no hyphenation
        cur = ""
        for word in text.split():
            if cur and len(cur) + 1 + len(word) > self.width:
                self.lines.append(cur)
                cur = word
            else:
                cur = word if not cur else cur + " " + word
        if cur:
            self.lines.append(cur)

    def kv(self, key, value, key_width=30):
        self.lines.append("%-*s %s" % (key_width, key, value))

    def blank(self):
        self.lines.append("")

    def render(self):
        out = [self.title.upper(), "-" * len(self.title)]
        out.extend(self.lines)
        return out


def stack(blocks, spacer=1):
    """Join rendered blocks (lists of lines) with ``spacer`` blank lines between them."""
    out = []
    for i, block in enumerate(blocks):
        if i:
            out.extend([""] * spacer)
        out.extend(block)
    return out
