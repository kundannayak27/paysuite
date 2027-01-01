"""Record layouts of the BACS payment file (PS-27 clause 14.2).

H record: 'H PAYSUITE 6.0 BACS ' + last day of the pay period as YYYYMMDD ('00000000' with no shifts).
P / R record: record type, space, staff number left aligned in 8, net pay in pence zero padded to 11.
T record: 'T', count of payment records (6), total net pay (13), staff number hash (6), rejected lines (4).
"""

from paysuite.core import dates


def header(last_day):
    stamp = dates.compact_day(last_day) if last_day is not None else "00000000"
    return "H PAYSUITE 6.0 BACS %s" % stamp


def payment(kind, staff, pence):
    return "%s %-8s%011d" % (kind, staff, pence)


def trailer(count, total, hash_total, rejected_count):
    return "T %06d %013d %06d %04d" % (count, total, hash_total % 1000000, rejected_count)
