"""BACS export (PS-27 clause 14).

One payment record per directly employed person in staff number order. A payment at or above the
review threshold is written as an R record so that the bank holds it for a second approval.
"""

from paysuite import constants
from paysuite.bacs import layout, netpay, processing_date


def _paid_by_agency(staff_number):
    # agency staff (clause 9.1) are paid by their agency and are not in our bank file: numbers from E9
    # on, except the E973xx block of former agency staff taken on directly
    digits = staff_number[1:]
    return digits[0] == "9" and not digits.startswith("973")


def render(staff, rejected):
    out = [layout.header(processing_date.last_day_of_period(staff))]
    direct = [e for e in staff if not _paid_by_agency(e.name)]
    direct.sort(key=lambda e: (e.staff_number, e.name))
    total = 0
    hash_total = 0
    for emp in direct:
        net = netpay.net_pay(emp)
        kind = "R" if net >= constants.REVIEW_NET_PENCE else "P"
        out.append(layout.payment(kind, emp.name, net))
        total += net
        hash_total += emp.staff_number
    out.append(layout.trailer(len(direct), total, hash_total, len(rejected)))
    return out, 1 if rejected else 0
