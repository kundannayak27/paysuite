"""Site registry (PS-27 Annex B).

A site code on the timesheet is 2-6 letters or digits. Sites are *not* validated against this
registry -- a new site appears on the clocking terminals weeks before anybody tells payroll, so the
registry is only used to look up the location allowance. Unknown sites get no allowance.
"""

# Annex B, table B.1 -- location allowance in pence per paid hour
LOCATION_ALLOWANCE = {
    "LON1": 110,
    "LON2": 110,
    "LHR": 145,
}

# Annex B, table B.2 -- the sites we know about, for the site listing
SITE_NAMES = {
    "MAN1": "Manchester Trafford Park",
    "MAN2": "Manchester Airport City",
    "BHM2": "Birmingham Hams Hall",
    "LDS1": "Leeds Stourton",
    "GLA1": "Glasgow Eurocentral",
    "BRS3": "Bristol Avonmouth",
    "NCL1": "Newcastle Team Valley",
    "LON1": "London Park Royal",
    "LON2": "London Barking",
    "LHR": "Heathrow Cargo Centre",
}

# Regions, used by the old regional summary (compat.oldreports)
SITE_REGIONS = {
    "MAN1": "NORTH",
    "MAN2": "NORTH",
    "LDS1": "NORTH",
    "NCL1": "NORTH",
    "GLA1": "SCOTLAND",
    "BHM2": "MIDLANDS",
    "BRS3": "SOUTH WEST",
    "LON1": "LONDON",
    "LON2": "LONDON",
    "LHR": "LONDON",
}


def allowance_for(site):
    """Location allowance in pence per hour for a site (0 for sites without one)."""
    return LOCATION_ALLOWANCE.get(site, 0)


def site_name(site):
    return SITE_NAMES.get(site, site)


def region_of(site):
    return SITE_REGIONS.get(site, "OTHER")


def is_london(site):
    # issue 2 paid London weighting by region; issue 3 pays it by site (LOCATION_ALLOWANCE)
    return region_of(site) == "LONDON"
