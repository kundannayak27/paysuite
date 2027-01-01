"""Flat allowances and the location allowance (PS-27 clauses 7.2, 7.3 and Annex B).

* Early start: a shift clocking in at or after 04:00 and before 05:30 earns a flat early-start payment.
* Meal: a shift of at least ``meal_after`` elapsed minutes (breaks included) earns a meal allowance.
* Location: some sites add an amount per hour to the shift's rate (Annex B, table B.1).
"""

from paysuite import settings, sitecfg
from paysuite.calc import extended
from paysuite.tables import sites


def early_start(start, site=None):
    cfg = settings.SETTINGS
    of_day = start % 1440
    agreement = sitecfg.profile(site) if site else None
    if agreement is not None and hasattr(agreement, "EARLY_WINDOW"):
        opens, closes = [int(t[:2]) * 60 + int(t[2:]) for t in agreement.EARLY_WINDOW]
        if opens <= of_day < closes:
            pounds, pence = agreement.EARLY_RATE.split(".")
            return int(pounds) * 100 + int(pence)
        return 0
    if cfg.early_from <= of_day < cfg.early_to:
        return cfg.early_pay
    return 0


def meal(elapsed):
    cfg = settings.SETTINGS
    if elapsed >= cfg.meal_after:
        return cfg.meal_pay
    return 0


def flat_allowances(shift, paid):
    if extended.is_extended(shift):
        return early_start(shift.start, shift.site) + extended.meal_allowance(shift, paid)
    return early_start(shift.start, shift.site) + meal(shift.elapsed)


def location_allowance(site):
    return sites.allowance_for(site)
