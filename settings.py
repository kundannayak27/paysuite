"""Run-time settings for paysuite.

Every number the pay engine needs lives on the ``SETTINGS`` object. The object starts with the
values below and ``cli.main`` then applies the profile for the issue of PS-27 that is in force
(``ACTIVE_PROFILE``), so a change to a value must be made in the profile as well as in the
defaults -- otherwise the profile silently puts the old value back.

Some modules still read ``paysuite.constants`` instead of this object; see the note at the top of
that module.
"""

import os

ACTIVE_PROFILE = "PS27-3"


def data_dir():
    """Folder of the persistent payroll data, beside the paysuite package."""
    return os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "paysuite_data")


class PayrollSettings(object):
    """Mutable bag of settings. One instance, ``SETTINGS``, is shared by the whole program."""

    def __init__(self):
        # --- timesheet intake (clause 4) ---
        self.merge_gap_minutes = 5
        self.max_shift_minutes = 960
        # --- breaks (clause 5.4) ---
        self.min_break_after = 360
        self.min_break = 30
        # --- overtime (clause 6) ---
        self.daily_ot_limit = 600
        self.weekly_ot_limit = 2400
        self.consecutive_days = 7
        # --- trainees (clause 6.6) ---
        self.trainee_limit = 3600
        # --- daily rest (clause 7.5) ---
        self.rest_gap = 660
        self.rest_premium = 1500
        self.rest_cap = 3
        self.rest_annual_limit = 20      # premiums in a tax year (clause 7.5.3)
        # --- night work (clause 7.1) ---
        self.night_start = 1320          # 22:00
        self.night_end = 6 * 60
        self.night_percent = 20
        # --- call-in (clause 7.4) ---
        self.callin_minimum = 180
        # --- allowances (clause 7.2, 7.3) ---
        self.early_from = 4 * 60
        self.early_to = 5 * 60 + 30
        self.early_pay = 650
        self.meal_after = 720
        self.meal_pay = 840
        # --- attendance bonus (clause 7.6) ---
        self.attendance_days = 10
        self.attendance_pay = 3000
        # --- deductions (clause 11) ---
        self.pension_threshold = 24000
        self.pension_percent = 5
        self.pension_annual_cap = 150000  # member pension in a tax year (clause 11.2.2)
        self.tax_allowance = 48500
        self.tax_percent = 20
        self.ni_threshold = 48000
        self.ni_percent = 8
        # --- costing (clause 12) ---
        self.oncost_percent = 12
        self.agency_fee_percent = 18
        # --- agency staff (clause 9) ---
        self.agency_prefix = "E9"
        self.direct_block = "E973"
        # --- report header ---
        self.product_banner = "PAYSUITE 6.0"
        self.profile_name = None

    def as_dict(self):
        return dict(self.__dict__)

    def update(self, values):
        for key, value in values.items():
            if not hasattr(self, key):
                raise KeyError("unknown setting %r" % key)
            setattr(self, key, value)


# Values that differ between issues of the standard. The profile is applied over the defaults.
PROFILES = {
    "PS27-2": {
        "merge_gap_minutes": 3,
        "daily_ot_limit": 600,
        "weekly_ot_limit": 2400,
        "rest_gap": 600,
        "rest_cap": 5,
        "night_start": 21 * 60,
        "callin_minimum": 120,
        "attendance_days": 10,
        "attendance_pay": 2500,
        "pension_threshold": 24000,
        "tax_allowance": 47000,
        "ni_threshold": 46000,
        "oncost_percent": 11,
        "agency_fee_percent": 16,
        "product_banner": "PAYSUITE 5.2",
    },
    "PS27-3": {
        "merge_gap_minutes": 5,
        "daily_ot_limit": 600,
        "weekly_ot_limit": 2400,
        "rest_gap": 660,
        "rest_cap": 3,
        "night_start": 1320,
        "callin_minimum": 180,
        "attendance_days": 10,
        "attendance_pay": 3000,
        "pension_threshold": 24000,
        "tax_allowance": 48500,
        "ni_threshold": 48000,
        "oncost_percent": 12,
        "agency_fee_percent": 18,
        "product_banner": "PAYSUITE 6.0",
    },
}

SETTINGS = PayrollSettings()


def use_profile(name=None):
    """Apply a profile to ``SETTINGS`` (the active one when ``name`` is None)."""
    name = name or ACTIVE_PROFILE
    if name not in PROFILES:
        raise KeyError("no settings profile %r" % name)
    SETTINGS.update(PROFILES[name])
    SETTINGS.profile_name = name
    return SETTINGS


def reset():
    """Back to the built-in defaults (tests use this)."""
    global SETTINGS
    fresh = PayrollSettings()
    SETTINGS.__dict__.clear()
    SETTINGS.__dict__.update(fresh.__dict__)
    return SETTINGS


def get(name):
    return getattr(SETTINGS, name)
