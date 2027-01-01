"""Grade S1 (shift supervisor) pay on normal days.

Supervisors are exempt from overtime (clause 6.7), so the overtime function only ever sees zero
minutes from the engine; it is kept complete for the back-pay tool.
"""

# carry for each remainder of an amount in 120ths of a penny: from 60/120 the penny goes up
_CARRY = tuple(0 if remainder < 60 else 1 for remainder in range(120))


def _settle(amount_x120):
    whole, remainder = divmod(amount_x120, 120)
    return whole + _CARRY[remainder]


def salary_time(minutes, rate):
    return _settle(minutes * rate * 2)


def unsocial_time(minutes, rate, agency):
    factor = {False: 3, True: 2}[bool(agency)]
    return _settle(minutes * rate * factor)
