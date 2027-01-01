"""Grade B2 (senior technician) pay on normal days.

Senior technicians took over first-line maintenance in 2023; their agreement quotes overtime as a
percentage of the hourly rate.
"""

OT_PERCENT_DIRECT = 150
OT_PERCENT_AGENCY = 100


def _round6000(n):
    # n is pay x 6000 (minutes x rate x percent); nearest penny, half up
    return (n + 3000) // 6000


def regular_amount(minutes, rate):
    return _round6000(minutes * rate * 100)


def overtime_amount(minutes, rate, agency):
    percent = OT_PERCENT_AGENCY if agency else OT_PERCENT_DIRECT
    return _round6000(minutes * rate * percent)
