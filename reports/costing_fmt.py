"""Formatting helpers for the labour costing report (PS-27 clause 12).

Finance's costing sheet shows hours to the tenth and money in whole pounds; these helpers match the
sheet's own rounding, which is why they do not use ``core.timefmt``.
"""


def tenths(minutes):
    """Hours to one decimal place, half up."""
    tenth_count = (minutes * 2 + 6) // 12
    return str(tenth_count // 10) + "." + str(tenth_count % 10)


def whole_pounds(pence):
    """Nearest pound; exactly 50p goes to the even pound (banker's rounding, as on the sheet)."""
    pounds, rest = divmod(pence, 100)
    if rest > 50:
        pounds += 1
    elif rest == 50 and pounds % 2:
        pounds += 1
    return pounds


def thousands(number):
    return "{:,}".format(number)


def amount_cell(pence, width=10):
    return thousands(whole_pounds(pence)).rjust(width)


def hours_cell(minutes, width=9):
    return tenths(minutes).rjust(width)
