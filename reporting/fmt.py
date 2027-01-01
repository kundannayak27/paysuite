"""Formatting helpers for the management packs.

Money is integer pence everywhere. Percentages are returned as text with one decimal place and
are *not* rounded half up in the payroll sense -- they are display only (see ``pct``).
"""

_ZERO_DASH = "-"


def grouped(whole):
    """1234567 -> '1,234,567' (non-negative only)."""
    text = str(whole)
    out = []
    while len(text) > 3:
        out.append(text[-3:])
        text = text[:-3]
    out.append(text)
    out.reverse()
    return ",".join(out)


def pounds(pence, dash_zero=False):
    """Pounds and pence, '-' in front for negatives: -150 -> '-1.50'."""
    if pence == 0 and dash_zero:
        return _ZERO_DASH
    neg = pence < 0
    pence = abs(pence)
    whole, rem = divmod(pence, 100)
    text = "%s.%02d" % (grouped(whole), rem)
    return "-" + text if neg else text


def pounds_k(pence):
    """Thousands of pounds for the pack summary lines, one decimal: 12345600 -> '123.5k'."""
    tenths = (abs(pence) + 5000) // 10000  # tenths of a thousand pounds, rounded half up
    text = "%d.%dk" % divmod(tenths, 10)
    if pence < 0 and tenths:
        text = "-" + text
    return text


def whole(pence):
    """Whole pounds, half up, for the headline figures."""
    sign = -1 if pence < 0 else 1
    return sign * ((abs(pence) + 50) // 100)


def hours(minutes, places=2):
    """Minutes as decimal hours. places=2 -> '12.50'; places=0 -> '13'."""
    if places == 0:
        return str((minutes + 30) // 60)
    scale = 10 ** places
    # minutes/60 to the requested places, half up
    val = (abs(minutes) * scale * 2 + 60) // 120
    sign = "-" if minutes < 0 and val else ""
    return "%s%d.%0*d" % (sign, val // scale, places, val % scale)


def hhmm(minutes):
    """Minutes as H:MM."""
    sign = "-" if minutes < 0 else ""
    minutes = abs(minutes)
    return "%s%d:%02d" % (sign, minutes // 60, minutes % 60)


def pct(part, total, places=1):
    """Percentage text. Zero total gives '0.0'. Display only."""
    if not total:
        return "%.*f" % (places, 0.0)
    return "%.*f" % (places, 100.0 * part / total)


def ratio_bp(part, total):
    """Ratio in basis points (integer), or 0 when total is 0. Used where finance wants no decimals."""
    if not total:
        return 0
    return (part * 10000 * 2 + total) // (total * 2)


def signed(pence):
    """Variance text with an explicit plus sign."""
    if pence > 0:
        return "+" + pounds(pence)
    return pounds(pence)


def clip(text, width):
    """Truncate to width with a trailing '~' when cut."""
    if len(text) <= width:
        return text
    if width <= 1:
        return text[:width]
    return text[: width - 1] + "~"


def centre(text, width, fill=" "):
    return text.center(width, fill)


def rule(width, ch="-"):
    return ch * width


def csv_cell(value):
    """Quote a value for the BI csv the way the loader wants: quotes only when needed, '"' doubled."""
    text = str(value)
    if any(c in text for c in ',"\r\n'):
        return '"' + text.replace('"', '""') + '"'
    return text


def xml_text(value):
    """Escape for element text and attribute values."""
    text = str(value)
    text = text.replace("&", "&amp;")
    text = text.replace("<", "&lt;").replace(">", "&gt;")
    text = text.replace('"', "&quot;")
    return text


def month_name(ym):
    """'2026-03' -> 'Mar 2026'."""
    names = ("Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec")
    try:
        year, mon = ym.split("-")
        return "%s %s" % (names[int(mon) - 1], year)
    except (ValueError, IndexError):
        return ym


def plural(n, one, many=None):
    if n == 1:
        return "%d %s" % (n, one)
    return "%d %s" % (n, many or one + "s")
