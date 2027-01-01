"""Cost centre list (PS-27 Annex C).

Finance owns this list. A shift booked to a code that is not on it is rejected.
"""

COST_CENTRES = {
    "1083": "Inbound goods - North",
    "1369": "Outbound despatch - North",
    "1440": "Returns processing",
    "1669": "Cross-dock - Midlands",
    "1920": "Inventory control",
    "2126": "Picking - ambient",
    "2307": "Picking - chilled",
    "2380": "Packing - general",
    "2505": "Packing - fragile",
    "2755": "Yard and shunting",
    "3471": "Maintenance - mechanical",
    "4151": "Maintenance - electrical",
    "4240": "Facilities and cleaning",
    "4533": "Health and safety",
    "4736": "Automation commissioning",
    "4916": "Training school",
    "5025": "Customer collections",
    "5254": "Value added services",
    "6212": "Inbound goods - South",
    "6324": "Outbound despatch - South",
    "6468": "Cross-dock - South",
    "6712": "Bonded store",
    "6778": "Hazardous goods store",
    "7015": "Night trunking",
    "7206": "Fleet workshop",
    "7465": "Air freight handling",
    "7607": "Customs clearance",
    "7714": "Stock counting",
    "7842": "Seasonal peak pool",
    "7977": "Quality control",
    "8133": "Site administration",
    "8308": "Security",
    "8460": "Supervision",
    "9017": "Projects",
    "9527": "Transport planning",
}

# Codes closed by finance. Kept so old exports can still be described; they are NOT valid.
CLOSED = {
    "1001": "Inbound goods (closed 2023)",
    "3399": "Maintenance - general (split 2024)",
    "5500": "Temporary labour (moved to agency costing)",
}


def is_valid(code):
    return code in COST_CENTRES


def describe(code):
    if code in COST_CENTRES:
        return COST_CENTRES[code]
    if code in CLOSED:
        return CLOSED[code]
    return "Unknown cost centre"


def all_codes():
    return sorted(COST_CENTRES)
