"""Public holiday calendar (PS-27 Annex E).

Only the dates in ``BANK_HOLIDAYS`` count as public holidays for pay. Christmas Day is handled by
its own rule (clause 8.4) whatever the year.

The dates for other years are kept in ``ARCHIVE`` for the back-pay calculator. They are NOT used:
the standard lists the holidays for the year it covers and nothing else.
"""

BANK_HOLIDAYS = frozenset([
    "2026-01-01",
    "2026-04-03",
    "2026-04-06",
    "2026-05-04",
    "2026-05-25",
    "2026-08-31",
    "2026-12-25",
    "2026-12-28",
])

CHRISTMAS = "12-25"

ARCHIVE = {
    2024: ["2024-01-01", "2024-03-29", "2024-04-01", "2024-05-06", "2024-05-27", "2024-08-26",
           "2024-12-25", "2024-12-26"],
    2025: ["2025-01-01", "2025-04-18", "2025-04-21", "2025-05-05", "2025-05-26", "2025-08-25",
           "2025-12-25", "2025-12-26"],
}


def is_bank_holiday(day_text):
    """True for a date (YYYY-MM-DD) in Annex E."""
    return day_text in BANK_HOLIDAYS


def is_christmas_day(day_text):
    return day_text[5:] == CHRISTMAS


def is_holiday(day_text):
    """True when a shift starting on this date is shown as holiday pay on the payslip (clause 10.6)."""
    if is_bank_holiday(day_text):
        return True
    return day_text.endswith("-12-25")


def holidays_in(year):
    if year == 2026:
        return sorted(BANK_HOLIDAYS)
    return list(ARCHIVE.get(year, []))
