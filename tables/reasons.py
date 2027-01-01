"""Rejection reasons (PS-27 Annex D).

The text of each reason is printed on the reports exactly as it is spelled here.
"""

BAD_FORMAT = "BAD FORMAT"
DUPLICATE_SHIFT = "DUPLICATE SHIFT"
BAD_EMPLOYEE = "BAD EMPLOYEE"
UNKNOWN_GRADE = "UNKNOWN GRADE"
BAD_TIMESTAMP = "BAD TIMESTAMP"
BAD_SITE = "BAD SITE"
BAD_COST_CENTRE = "BAD COST CENTRE"
BAD_BREAK = "BAD BREAK"
CLOCK_ORDER = "CLOCK ORDER"
TOO_LONG = "TOO LONG"
OVERLAP = "OVERLAP"

# issue 2 called this "DUP SHIFT"; the old name is still accepted by the reconciliation macro
ALIASES = {
    "DUP SHIFT": DUPLICATE_SHIFT,
    "BAD CC": BAD_COST_CENTRE,
    "NEGATIVE": CLOCK_ORDER,
}

ALL = [
    BAD_FORMAT,
    DUPLICATE_SHIFT,
    BAD_EMPLOYEE,
    UNKNOWN_GRADE,
    BAD_TIMESTAMP,
    BAD_SITE,
    BAD_COST_CENTRE,
    BAD_BREAK,
    CLOCK_ORDER,
    TOO_LONG,
    OVERLAP,
]


def canonical(reason):
    return ALIASES.get(reason, reason)


# --- help texts (formerly tables/messages.py); not printed on any report ---


REASON_HELP = {
    "BAD FORMAT": "The line does not have exactly eight fields, or the shift id is empty.",
    "DUPLICATE SHIFT": "The shift id has already been used earlier in the file.",
    "BAD EMPLOYEE": "The staff number is not E followed by four to six digits.",
    "UNKNOWN GRADE": "The grade is not in Annex A.",
    "BAD TIMESTAMP": "The clock-in or clock-out time is not a valid YYYY-MM-DD HH:MM time.",
    "BAD SITE": "The site code is not two to six letters or digits.",
    "BAD COST CENTRE": "The cost centre is not in Annex C.",
    "BAD BREAK": "The break is not a whole number of minutes (at most three digits), or is not shorter "
                 "than the shift.",
    "CLOCK ORDER": "The clock-out time is not after the clock-in time.",
    "TOO LONG": "The shift is longer than 16 hours.",
    "OVERLAP": "The shift starts before the employee's previous shift has ended.",
}

FLAG_HELP = {
    "LONG DAY": "More than 12 hours paid on one day.",
    "WEEK HOURS": "More than 48 hours paid in one pay week.",
    "AGENCY OT": "An agency worker was given overtime in the week (agency overtime needs approval).",
    "SEVENTH DAY": "Seventh (or later) consecutive day worked.",
    "SHORT REST": "Less than 11 hours between the end of one shift and the start of the next.",
    "NO BREAK": "A shift of more than 6 hours with less than 30 minutes' break recorded.",
    "CALL-IN": "A shift shorter than the 3 hour call-in minimum.",
    "MERGED": "Two or more punches were merged into one shift.",
}

DEDUCTION_HELP = {
    "PENSION": "5% of pay above 240.00 in the period.",
    "TAX": "20% of pay above 485.00 after pension, on whole pounds.",
    "NI": "8% of pay above 480.00.",
}


def reason_help(reason):
    return REASON_HELP.get(reason, "No help text.")


def flag_help(flag):
    return FLAG_HELP.get(flag, "No help text.")
