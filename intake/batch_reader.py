"""Batch reader used by the finance outputs (costing report and BACS export).

History: finance's overnight batch had its own reader long before paysuite 5 brought the line
validator (``intake.validate``) in for the payroll reports. When the batch was folded into paysuite
the reader came with it so that finance's reconciliation would not move. It applies the same rules
as the validator and the two must give the same answer for every line -- see
``tests/test_intake.py::ReaderAgreementTest``.
"""

from paysuite import constants
from paysuite.core import dates
from paysuite.core.records import Rejection, Shift
from paysuite.intake import normalise
from paysuite.tables import cost_centres, grades, reasons


def _reject(rejected, number, ident, reason):
    rejected.append(Rejection(number, ident, reason))


def read_batch(lines):
    """Accept or reject every body line. Same return value as ``validate.validate``."""
    seen_ids = {}
    by_employee = {}
    rejected = []
    number = 1
    for text in lines[1:]:
        number += 1
        if normalise.strip(text) == "":
            continue
        fields = normalise.split_fields(text)
        ident = fields[0] or "-"
        if len(fields) != constants.FIELD_COUNT or fields[constants.F_SHIFT] == "":
            _reject(rejected, number, ident, reasons.BAD_FORMAT)
            continue
        shift_id = fields[constants.F_SHIFT]
        # duplicate shift ids (the old DUP SHIFT check)
        if shift_id in seen_ids:
            _reject(rejected, number, ident, reasons.DUPLICATE_SHIFT)
            continue
        seen_ids[shift_id] = number
        employee = normalise.upper(fields[constants.F_EMPLOYEE])
        grade = normalise.upper(fields[constants.F_GRADE])
        site = normalise.upper(fields[constants.F_SITE])
        cc = fields[constants.F_CC]
        break_text = fields[constants.F_BREAK]
        if len(employee) < 5 or len(employee) > 7 or employee[:1] != "E" or not normalise.is_digits(employee[1:]):
            _reject(rejected, number, ident, reasons.BAD_EMPLOYEE)
            continue
        if grade not in grades.GRADE_RATES:
            _reject(rejected, number, ident, reasons.UNKNOWN_GRADE)
            continue
        start = dates.parse_stamp(fields[constants.F_IN])
        end = dates.parse_stamp(fields[constants.F_OUT])
        if start is None or end is None:
            _reject(rejected, number, ident, reasons.BAD_TIMESTAMP)
            continue
        if len(site) < 2 or len(site) > 6 or not normalise.is_alnum(site):
            _reject(rejected, number, ident, reasons.BAD_SITE)
            continue
        if not cost_centres.is_valid(cc):
            _reject(rejected, number, ident, reasons.BAD_COST_CENTRE)
            continue
        if not normalise.is_digits(break_text) or len(break_text) > 3:
            _reject(rejected, number, ident, reasons.BAD_BREAK)
            continue
        if end <= start:
            _reject(rejected, number, ident, reasons.CLOCK_ORDER)
            continue
        elapsed = end - start
        elapsed += dates.clock_change_adjustment(start, end)
        if elapsed <= 0:
            _reject(rejected, number, ident, reasons.CLOCK_ORDER)
            continue
        if elapsed > constants.MAX_SHIFT:
            _reject(rejected, number, ident, reasons.TOO_LONG)
            continue
        break_min = int(break_text)
        if break_min >= elapsed:
            _reject(rejected, number, ident, reasons.BAD_BREAK)
            continue
        shift = Shift(number, shift_id, employee, grade, site, cc, fields[constants.F_IN],
                      fields[constants.F_OUT], start, end, elapsed, break_min)
        by_employee.setdefault(employee, []).append(shift)
    return by_employee, rejected
