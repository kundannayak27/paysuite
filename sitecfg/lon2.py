"""Site configuration: LON2, London Barking.

Local agreement details for the site. The pay engine reads the night working times (where the site
has them); the rest is used by the rota and reporting tools.
"""

# Night band, whole hours (clause 7.1)
NIGHT_START_HOUR = 22
NIGHT_END_HOUR = 6

CODE = "LON2"
NAME = "London Barking"
REGION = "LONDON"

# Clocking terminals installed at the site
TERMINALS = ['T-K201', 'T-K202']

# Site contacts for the exceptions report circulation list
CIRCULATION = ["site.manager.lon2@example.invalid"]


def terminal_known(terminal_id):
    return terminal_id in TERMINALS


def summary():
    return "%s %s (%s): %d terminal(s)" % (CODE, NAME, REGION, len(TERMINALS))


# ------------------------------------------------------------------------------- local agreement
# Agreed 2024-05. Items marked (pay) are paid through PS-27 and live in the standard, not here.
AGREEMENT = {
    "reference": "LA-LON2-2025",
    "union": "GMB",
    "review_month": 7,
    "canteen_hours": ("07:00", "20:00"),
    "parking_permit_pence": 500,
    "uniform_allowance_pence": 2500,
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
    0: [('14:00', '22:00'), ('08:00', '16:30')],
    1: [('06:00', '14:00'), ('22:00', '06:00')],
    2: [('08:00', '16:30')],
    3: [('06:00', '14:00'), ('22:00', '06:00')],
    4: [('14:00', '22:00'), ('22:00', '06:00')],
    5: [('06:00', '14:00'), ('14:00', '22:00')],
    6: [('07:00', '19:00'), ('08:00', '16:30')],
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
