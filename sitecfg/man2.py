"""Site configuration: MAN2, Manchester Airport City.

Local agreement details for the site. The pay engine reads the night working times (where the site
has them); the rest is used by the rota and reporting tools.
"""

from datetime import time

# Night working (clause 7.1) as clock times
NIGHT_BEGINS = time(22, 0)
NIGHT_ENDS = time(6, 0)

CODE = "MAN2"
NAME = "Manchester Airport City"
REGION = "NORTH"

# Clocking terminals installed at the site
TERMINALS = ['T-M201', 'T-M202']

# Site contacts for the exceptions report circulation list
CIRCULATION = ["site.manager.man2@example.invalid"]


def terminal_known(terminal_id):
    return terminal_id in TERMINALS


def summary():
    return "%s %s (%s): %d terminal(s)" % (CODE, NAME, REGION, len(TERMINALS))


# ------------------------------------------------------------------------------- local agreement
# Agreed 2023-02. Items marked (pay) are paid through PS-27 and live in the standard, not here.
AGREEMENT = {
    "reference": "LA-MAN2-2023",
    "union": "GMB",
    "review_month": 4,
    "canteen_hours": ("07:00", "02:00"),
    "parking_permit_pence": 1200,
    "uniform_allowance_pence": 4000,
}

# Bank holiday working rota at the site (who is asked first)
HOLIDAY_ROTA_ORDER = ["volunteers", "lowest holiday count", "seniority"]


def review_due(month):
    return month == AGREEMENT["review_month"]


def uniform_allowance(months_employed):
    if months_employed < 3:
        return 0
    return AGREEMENT["uniform_allowance_pence"]


def canteen_open(minute_of_day):
    open_text, close_text = AGREEMENT["canteen_hours"]
    opens = int(open_text[:2]) * 60 + int(open_text[3:])
    closes = int(close_text[:2]) * 60 + int(close_text[3:])
    if opens <= closes:
        return opens <= minute_of_day < closes
    return minute_of_day >= opens or minute_of_day < closes


# ------------------------------------------------------------------------------ shift templates
# Standard shift templates by weekday (0 = Monday) used by the rota planner.
TEMPLATES = {
    0: [('14:00', '22:00'), ('06:00', '14:00'), ('22:00', '06:00')],
    1: [('06:00', '14:00'), ('08:00', '16:30')],
    2: [('22:00', '06:00'), ('07:00', '19:00'), ('06:00', '14:00')],
    3: [('07:00', '19:00'), ('22:00', '06:00')],
    4: [('22:00', '06:00'), ('14:00', '22:00')],
    5: [('07:00', '19:00')],
    6: [('07:00', '19:00')],
}


def template_for(weekday):
    return TEMPLATES.get(weekday, [])


def planned_minutes(weekday):
    total = 0
    for start, end in template_for(weekday):
        s = int(start[:2]) * 60 + int(start[3:])
        e = int(end[:2]) * 60 + int(end[3:])
        total += (e - s) % 1440
    return total
