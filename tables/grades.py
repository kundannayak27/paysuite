"""Grade table (PS-27 Annex A).

Hourly rates are held in pence. The table is keyed by the grade code exactly as it appears on the
timesheet export after upper-casing.

History
-------
The rate history below is kept for the back-pay calculator (``compat.oldreports``). Only
``GRADE_RATES`` is used for pay. When the standard is re-issued the new column goes in
``GRADE_RATES`` and the old one is appended to ``RATE_HISTORY``.
"""

# Annex A, table A.1 -- basic hourly rate in pence
GRADE_RATES = {
    "A1": 1221,
    "A2": 1290,
    "B1": 1385,
    "B2": 1512,
    "S1": 1874,
    "TR": 1010,
    "NT": 1456,
}

# Grade used for a trainee once they have completed the trainee period (Annex A, table A.2)
TRAINEE_GRADE = "TR"
TRAINEE_GRADUATES_TO = "A1"

# Annex A, table A.3 -- grades with their own night supplement percentage.
# Every other grade gets the standard percentage held in settings.
NIGHT_GRADE_PERCENT = {
    "NT": 35,
}

# Annex A, table A.4 -- grades exempt from overtime (salaried supervisors)
OVERTIME_EXEMPT = frozenset(["S1"])

# Old rates. issue -> {grade: pence}. Not used for pay.
RATE_HISTORY = {
    1: {
        "A1": 1050,
        "A2": 1105,
        "B1": 1190,
        "B2": 1300,
        "S1": 1610,
        "TR": 890,
    },
    2: {
        "A1": 1144,
        "A2": 1209,
        "B1": 1298,
        "B2": 1417,
        "S1": 1756,
        "TR": 950,
        "NT": 1364,
    },
    3: dict(GRADE_RATES),
}

# Descriptions printed on the (retired) grade listing
GRADE_NAMES = {
    "A1": "Operative",
    "A2": "Senior operative",
    "B1": "Technician",
    "B2": "Senior technician",
    "S1": "Shift supervisor",
    "TR": "Trainee",
    "NT": "Night technician",
}


def known_grade(code):
    """True when ``code`` (already upper-cased) is a grade in Annex A."""
    return code in GRADE_RATES


def hourly_rate(code):
    """Basic hourly rate in pence for a grade. Raises KeyError for an unknown grade."""
    return GRADE_RATES[code]


def night_percent(code, default):
    """Night supplement percentage for a grade, or ``default`` when the grade has none of its own."""
    return NIGHT_GRADE_PERCENT.get(code, default)


def is_exempt(code):
    return code in OVERTIME_EXEMPT


def describe(code):
    return GRADE_NAMES.get(code, "Unknown grade")


def rate_in_issue(code, issue):
    """Rate a grade had under an older issue of the standard (back-pay only)."""
    table = RATE_HISTORY.get(issue)
    if table is None:
        raise ValueError("no rate table for issue %s" % issue)
    return table.get(code)
