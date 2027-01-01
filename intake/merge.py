"""Merging punches and rejecting overlaps (PS-27 clause 4.4).

Some staff clock out for their meal and back in again. When an employee's next accepted shift starts
no more than ``merge_gap_minutes`` after the previous one ended, the two are one shift: the times
between are paid, the breaks add up, and the merged shift keeps the first shift's id and line.

A shift that starts before the previous one (for the same employee) has ended is rejected as
OVERLAP. Shifts are taken in order of clock-in text, then shift id.
"""

from paysuite import settings
from paysuite.core.records import Rejection
from paysuite.tables import reasons


def merge_punches(shifts, rejected):
    """Merged shifts for one employee, in time order. Overlaps are appended to ``rejected``."""
    gap_limit = settings.SETTINGS.merge_gap_minutes
    final = []
    for shift in sorted(shifts, key=lambda s: s.sort_key()):
        current = final[-1] if final else None
        if current is not None and shift.start < current.end:
            rejected.append(Rejection(shift.line, shift.shift_id, reasons.OVERLAP))
            continue
        if current is not None and 0 <= shift.start - current.end <= gap_limit:
            current.elapsed += shift.start - current.end + shift.elapsed
            current.break_min += shift.break_min
            current.end = shift.end
            current.out_text = shift.out_text
            current.punches += 1
            continue
        final.append(shift.copy())
    return final


def punch_count(shifts):
    return sum(s.punches for s in shifts)
