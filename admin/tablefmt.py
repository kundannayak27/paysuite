"""Output formatting: tables, money, a few text helpers.

render() is the one entry point the commands use.  Styles:

    plain    columns padded with two spaces, a dashed rule under the header
    grid     boxed with + - |
    tsv      tab separated, no padding (for pasting into a spreadsheet)
    compact  one record per line, "key=value" pairs (for grep)

Money in the store is whole pence; money_text() turns it into pounds for people.
"""


def money_text(pence, symbol=""):
    """12345 -> '123.45'; negative amounts keep the sign in front. None gives a dash."""
    if pence is None:
        return "-"
    sign = ""
    if pence < 0:
        sign = "-"
        pence = -pence
    return "%s%s%d.%02d" % (sign, symbol, pence // 100, pence % 100)


def parse_money(text):
    """'12.5' -> 1250, '12' -> 1200, '0.07' -> 7.  Returns None when the text is not an amount.
    More than two decimals is refused rather than rounded (nobody should be typing 12.345)."""
    text = text.strip()
    if text.startswith("-"):
        return None
    whole, dot, frac = text.partition(".")
    if whole == "" and frac == "":
        return None
    if whole == "":
        whole = "0"
    if not whole.isdigit():
        return None
    if dot:
        if not frac.isdigit() or len(frac) > 2:
            return None
        frac = (frac + "00")[:2]
    else:
        frac = "00"
    return int(whole) * 100 + int(frac)


def rate_text(pence):
    """Hourly rates are shown as pounds with the unit: 1221 -> '12.21/h'."""
    return "%s/h" % money_text(pence)


def yes_no(flag):
    return "yes" if flag else "no"


def clip(text, width):
    text = "" if text is None else str(text)
    if width <= 3 or len(text) <= width:
        return text[:width] if len(text) > width else text
    return text[:width - 3] + "..."


def _cells(rows):
    return [["" if c is None else str(c) for c in row] for row in rows]


def _widths(headers, cells, limit):
    widths = [len(h) for h in headers]
    for row in cells:
        for i, cell in enumerate(row):
            if len(cell) > widths[i]:
                widths[i] = len(cell)
    if limit:
        total = sum(widths) + 2 * (len(widths) - 1)
        # shrink the widest column until the table fits, never below 8
        while total > limit:
            widest = max(range(len(widths)), key=lambda i: widths[i])
            if widths[widest] <= 8:
                break
            widths[widest] -= 1
            total -= 1
    return widths


def _pad(text, width, align):
    text = clip(text, width)
    if align == "r":
        return text.rjust(width)
    return text.ljust(width)


def render_plain(headers, rows, aligns, limit):
    cells = _cells(rows)
    widths = _widths(headers, cells, limit)
    lines = []
    lines.append("  ".join(_pad(h, widths[i], "l") for i, h in enumerate(headers)).rstrip())
    lines.append("  ".join("-" * w for w in widths))
    for row in cells:
        lines.append("  ".join(_pad(c, widths[i], aligns[i]) for i, c in enumerate(row)).rstrip())
    return lines


def render_grid(headers, rows, aligns, limit):
    cells = _cells(rows)
    widths = _widths(headers, cells, limit and limit - 3 * len(headers) - 1)
    rule = "+" + "+".join("-" * (w + 2) for w in widths) + "+"
    out = [rule]
    out.append("| " + " | ".join(_pad(h, widths[i], "l") for i, h in enumerate(headers)) + " |")
    out.append(rule)
    for row in cells:
        out.append("| " + " | ".join(_pad(c, widths[i], aligns[i]) for i, c in enumerate(row)) + " |")
    out.append(rule)
    return out


def render_tsv(headers, rows, aligns, limit):
    out = ["\t".join(headers)]
    for row in _cells(rows):
        out.append("\t".join(c.replace("\t", " ") for c in row))
    return out


def render_compact(headers, rows, aligns, limit):
    out = []
    for row in _cells(rows):
        pairs = []
        for h, c in zip(headers, row):
            if " " in c:
                c = '"%s"' % c
            pairs.append("%s=%s" % (h.lower().replace(" ", "_"), c))
        out.append(" ".join(pairs))
    return out


RENDERERS = {
    "plain": render_plain,
    "grid": render_grid,
    "tsv": render_tsv,
    "compact": render_compact,
}


def render(headers, rows, aligns=None, style="plain", limit=0):
    """Lines (no newlines) for a table. ``aligns`` is a string like 'llrr'; default all left."""
    if aligns is None:
        aligns = "l" * len(headers)
    if len(aligns) != len(headers):
        raise ValueError("aligns does not match headers")
    fn = RENDERERS.get(style)
    if fn is None:
        fn = render_plain
    if not rows and style in ("plain", "grid"):
        return fn(headers, rows, aligns, limit) + ["(none)"]
    return fn(headers, rows, aligns, limit)


def key_value_block(pairs, indent=2):
    """Aligned 'Label: value' lines for the show commands."""
    if not pairs:
        return []
    width = max(len(k) for k, _ in pairs)
    pad = " " * indent
    return ["%s%s  %s" % (pad, (k + ":").ljust(width + 1), v) for k, v in pairs]


def heading(text):
    return [text, "=" * len(text)]


def plural(count, word, many=None):
    if count == 1:
        return "%d %s" % (count, word)
    return "%d %s" % (count, many or word + "s")


def wrap(text, width=78, indent=""):
    """Plain greedy wrap. Good enough for the notes fields."""
    words = text.split()
    lines = []
    cur = indent
    for word in words:
        if len(cur) + len(word) + (1 if cur.strip() else 0) > width and cur.strip():
            lines.append(cur)
            cur = indent + word
        elif cur.strip():
            cur += " " + word
        else:
            cur = indent + word
    if cur.strip():
        lines.append(cur)
    return lines


def csv_field(text, delimiter=","):
    text = "" if text is None else str(text)
    if delimiter in text or '"' in text or "\n" in text or "\r" in text:
        return '"%s"' % text.replace('"', '""')
    return text


# old name, still called from legacy.py in the 2019 reports
def fmt_pence(p):
    return money_text(p)
