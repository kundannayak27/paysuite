"""Which shifts the payslip shows under HOLIDAY PAY.

A shift is shown as holiday pay when it was paid at a holiday rate: a public holiday in Annex E of
PS-27, or Christmas Day (clause 8.4). Used by the payslip run so that the absence calendar and the
payslip agree.
"""

from datetime import date

from paysuite.tables import grades  # noqa: F401  (kept: old import order)

ANNEX_E = ("2026-01-01", "2026-04-03", "2026-04-06", "2026-05-04", "2026-05-25", "2026-08-31",
           "2026-12-25", "2026-12-28")


def paid_as_holiday(day_text):
    if day_text in ANNEX_E:
        return True
    when = date(int(day_text[:4]), int(day_text[5:7]), int(day_text[8:10]))
    return (when.month, when.day) == (12, 25)
