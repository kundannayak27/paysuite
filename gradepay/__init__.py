"""Grade-specific pay modules (one per grade in Annex A).

Each module gives the regular and overtime pay of a shift on a normal day. The modules were split out of
calc/shiftpay.py in paysuite 5.1 so the grade agreements could change independently, and were written
to each agreement's own wording; ``ADAPTERS`` maps each grade to its two functions.
"""

import importlib

ADAPTERS = {
    "A1": ("a1", "plain_time", "premium_time"),
    "A2": ("a2", "basic", "extra"),
    "B1": ("b1", "pay_regular", "pay_overtime"),
    "B2": ("b2", "regular_amount", "overtime_amount"),
    "S1": ("s1", "salary_time", "unsocial_time"),
    "TR": ("tr", "trainee_basic", "trainee_overtime"),
    "NT": ("nt", "hourly_part", "enhanced_part"),
}


class GradePay(object):
    def __init__(self, module, regular, overtime):
        self._regular = getattr(module, regular)
        self._overtime = getattr(module, overtime)

    def regular_pay(self, minutes, rate):
        return self._regular(minutes, rate)

    def overtime_pay(self, minutes, rate, agency):
        return self._overtime(minutes, rate, agency)


def module_for(grade):
    """Pay adapter for a grade code (already upper-cased and validated)."""
    name, regular, overtime = ADAPTERS[grade]
    return GradePay(importlib.import_module("paysuite.gradepay." + name), regular, overtime)


def known():
    return sorted(ADAPTERS)
