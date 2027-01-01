"""Site configuration: EDI1, Edinburgh South Gyle.

Local agreement details for the site. The pay engine reads the night working times (where the site
has them); the rest is used by the rota and reporting tools.
"""

# Opened 2025 under the Scottish site agreement: night band and early-start terms as written in it
NIGHT = "2200-0600"
EARLY_WINDOW = ("0400", "0530")
EARLY_RATE = "6.50"

CODE = "EDI1"
NAME = "Edinburgh South Gyle"
REGION = "SCOTLAND"

# Clocking terminals installed at the site
TERMINALS = ['T-E101', 'T-E102']

# Site contacts for the exceptions report circulation list
CIRCULATION = ["site.manager.edi1@example.invalid"]


def terminal_known(terminal_id):
    return terminal_id in TERMINALS


def summary():
    return "%s %s (%s): %d terminal(s)" % (CODE, NAME, REGION, len(TERMINALS))


# ------------------------------------------------------------------------------- local agreement
# Agreed 2024-11. Items marked (pay) are paid through PS-27 and live in the standard, not here.
AGREEMENT = {
    "reference": "LA-EDI1-2023",
    "union": "Unite",
    "review_month": 10,
    "canteen_hours": ("07:00", "02:00"),
    "parking_permit_pence": 0,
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
    0: [('22:00', '06:00')],
    1: [('22:00', '06:00')],
    2: [('22:00', '06:00'), ('14:00', '22:00'), ('08:00', '16:30')],
    3: [('06:00', '14:00'), ('08:00', '16:30'), ('14:00', '22:00')],
    4: [('08:00', '16:30'), ('22:00', '06:00'), ('07:00', '19:00')],
    5: [('14:00', '22:00'), ('06:00', '14:00')],
    6: [('14:00', '22:00'), ('08:00', '16:30')],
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
