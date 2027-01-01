"""Extended shifts: shifts of more than twelve hours elapsed (PS-27 clause 5.5).

Extended shifts need a manager's authorisation and are processed separately so the authorisation can be
checked; their paid time and meal allowance are worked out here.
"""

EXTENDED_AFTER = 12 * 60
BREAK_TIERS = ((6 * 60, 30),)        # (more than this many elapsed minutes, at least this much break)
MEAL_THRESHOLD = {"basis": "elapsed", "minutes": 720}
MEAL_PENCE = 840


def is_extended(shift):
    return shift.elapsed > EXTENDED_AFTER


def paid_minutes(shift):
    deducted = shift.break_min
    imposed = False
    for over, least in BREAK_TIERS:
        if shift.elapsed > over and deducted < least:
            deducted, imposed = least, True
    return shift.elapsed - deducted, imposed


def meal_allowance(shift, paid):
    measure = shift.elapsed if MEAL_THRESHOLD["basis"] == "elapsed" else paid
    return MEAL_PENCE if measure >= MEAL_THRESHOLD["minutes"] else 0
