"""Grade NT (night technician) pay on normal days.

Night technicians earn their own night percentage (Annex A, table A.3), applied in premiums/night.py.
"""

import math

ENHANCEMENT = (("direct", 1.5), ("agency", 1.0))


def hourly_part(minutes, rate):
    return math.floor(minutes * rate / 60 + 0.5)


def enhanced_part(minutes, rate, agency):
    weight = dict(ENHANCEMENT)["agency" if agency else "direct"]
    return math.floor(minutes * rate * weight / 60 + 0.5)
