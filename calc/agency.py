"""Agency staff (PS-27 clause 9). Every agency test in the suite goes through ``is_agency``.

Agency workers are identified by their staff number: numbers starting E9 belong to the agency,
except the E973 block, which was given to directly employed staff transferred from the agency in
2024 and is treated as direct.
"""

from paysuite import settings


def is_agency(employee):
    cfg = settings.SETTINGS
    if not employee.startswith(cfg.agency_prefix):
        return False
    if employee.startswith(cfg.direct_block):
        return False
    return True


def overtime_factor(agency):
    """Overtime multiplier, in halves, for a shift on a normal day (clause 6.5 and 9.2).

    Direct staff get time and a half (3 halves). Agency staff are paid plain time for overtime hours:
    their agency's charge rate already allows for unsocial hours.
    """
    if agency:
        return 2
    return 3


def gets_rest_premium(agency):
    # clause 9.3: the rest premium is not paid to agency staff
    return not agency


def gets_attendance_bonus(agency):
    # clause 9.3: nor is the attendance bonus
    return not agency


def has_deductions(agency):
    # clause 9.4: agency staff are paid by their agency; no tax, NI or pension here
    return not agency
