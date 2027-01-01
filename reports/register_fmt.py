"""Formatting helpers for the payroll register (PS-27 clause 10.4)."""

import re

_AGENCY_NUMBER = re.compile(r"^E9(?!73)")


def hhmm(minutes):
    return "%d:%02d" % divmod(minutes, 60)


def amount(pence):
    negative = pence < 0
    pence = abs(pence)
    pounds = str(pence // 100)
    groups = []
    while len(pounds) > 3:
        groups.append(pounds[-3:])
        pounds = pounds[:-3]
    groups.append(pounds)
    text = ",".join(reversed(groups)) + ".%02d" % (pence % 100)
    return "-" + text if negative else text


def rejected_line(rejection):
    return "  line %d: %s" % (rejection.line, rejection.reason)


def agency_marker(staff_number):
    """True for agency staff (clause 9.1), whom the register marks AGENCY."""
    return _AGENCY_NUMBER.match(staff_number) is not None
