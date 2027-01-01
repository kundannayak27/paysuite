# pence.py -- integer money helpers for SSP.  All amounts are pence.  Half pennies go up.
#
# We have our own copy rather than importing the engine's rounding: this package was first written
# to run on its own against the HR extract, before it was dropped into the suite.

def div_half_up(num, den):
    """num / den rounded to the nearest whole number, halves up.  den must be positive."""
    if den <= 0:
        raise ZeroDivisionError("den must be positive, got %r" % (den,))
    if num >= 0:
        return (2 * num + den) // (2 * den)
    return -((2 * -num + den) // (2 * den))


def mul_div(a, b, den):
    """a * b / den, half up."""
    return div_half_up(a * b, den)


def pounds(pence):
    """'12.34' for 1234; negative amounts get a leading minus."""
    sign = ""
    if pence < 0:
        sign = "-"
        pence = -pence
    return "%s%d.%02d" % (sign, pence // 100, pence % 100)


def gbp(pence):
    # statements print the pound sign; reports do not
    return "\xa3" + pounds(pence)


def parse_pounds(text):
    """Pence for '123.45', '123', '1,234.5'; None if it is not money."""
    t = text.strip().replace(",", "")
    if t == "":
        return None
    neg = False
    if t[0] == "-":
        neg = True
        t = t[1:]
    if t.count(".") > 1:
        return None
    if "." in t:
        whole, frac = t.split(".")
    else:
        whole, frac = t, ""
    if whole == "":
        whole = "0"
    if not whole.isdigit() or (frac and not frac.isdigit()):
        return None
    if len(frac) > 2:
        return None
    frac = (frac + "00")[:2]
    value = int(whole) * 100 + int(frac)
    if neg:
        value = -value
    return value


def split_evenly(total, parts):
    """total pence split into `parts` shares that sum to total (earlier shares get the extra pence)."""
    base = total // parts
    extra = total - base * parts
    out = []
    for i in range(parts):
        out.append(base + (1 if i < extra else 0))
    return out
