"""Volume tests: a big site's fortnight through every report.

The timesheets are generated here (``make_timesheet``) so the suite does not need large files checked
in. They are cached in the temp directory between runs because generating them is slow on the payroll
server.
"""

import os
import random
import tempfile
import time
import unittest
from datetime import date, timedelta

from paysuite import constants
from paysuite.tests import helpers

CACHE = os.path.join(tempfile.gettempdir(), "paysuite_volume.csv")
CACHE_MAX_AGE = 600
GRADES = ["A1", "A1", "A2", "B1", "B2", "TR", "NT", "S1"]
SITES = ["MAN1", "MAN2", "LDS1", "BHM2", "LON1", "LHR"]
CENTRES = ["2126", "2307", "2380", "7015", "7465", "8460", "1083", "6212"]


def make_timesheet(seed, employees=120, first_day=date(2026, 6, 1)):
    rng = random.Random(seed)
    rows = []
    serial = 0
    for index in range(employees):
        if rng.random() < 0.15:
            name = "E9%04d" % rng.randint(0, 9999)
            if name.startswith("E973"):
                name = "E9800%d" % index
        else:
            name = "E%d" % rng.randint(1000, 89999)
        grade = rng.choice(GRADES)
        site = rng.choice(SITES)
        cc = rng.choice(CENTRES)
        hour = rng.choice([6, 7, 8, 14, 22])
        length = rng.choice([480, 510, 540, 600, 660])
        for day in range(14):
            when = first_day + timedelta(days=day)
            if when.weekday() == 6 and rng.random() < 0.8:
                continue
            if rng.random() < 0.15:
                continue
            start = time_text(when, hour * 60 + rng.randint(-10, 10))
            end_minutes = hour * 60 + length + rng.randint(-10, 10)
            end = time_text(when + timedelta(days=end_minutes // 1440), end_minutes % 1440)
            serial += 1
            rows.append(",".join(["V%06d" % serial, name, grade, start, end, site, cc,
                                  str(rng.choice([30, 30, 45, 60, 20]))]))
    rng.shuffle(rows)
    return helpers.timesheet(rows)


def time_text(day, minutes):
    return "%s %02d:%02d" % (day.isoformat(), minutes // 60, minutes % 60)


def cached_timesheet():
    """The volume timesheet, regenerated when the cached copy is older than CACHE_MAX_AGE."""
    fresh = os.path.exists(CACHE) and time.time() - os.path.getmtime(CACHE) < CACHE_MAX_AGE
    if not fresh:
        seed = int(time.time()) // 60
        with open(CACHE, "w") as handle:
            handle.write(make_timesheet(seed))
    return CACHE


class VolumeTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.path = helpers.write_temp(make_timesheet(1234, employees=400))

    @classmethod
    def tearDownClass(cls):
        os.unlink(cls.path)

    def test_all_modes_run(self):
        for mode in constants.MODES:
            out, status = helpers.run_file(mode, self.path)
            self.assertTrue(out.startswith("H PAYSUITE" if mode == "export" else "PAYSUITE"))

    def test_register_and_payslip_agree(self):
        reg, _ = helpers.run_file("register", self.path)
        slip, _ = helpers.run_file("payslip", self.path)
        gross_reg = [l.split()[-1] for l in reg.splitlines() if l.startswith("  GROSS PAY")]
        gross_slip = [l.split()[-1] for l in slip.splitlines() if l.startswith("  GROSS PAY")]
        self.assertEqual(sorted(gross_slip), sorted(g for g, l in zip(gross_reg, [
            l for l in reg.splitlines() if l.startswith("EMPLOYEE ")]) if "AGENCY" not in l))

    def test_payslip_and_export_agree(self):
        slip, _ = helpers.run_file("payslip", self.path)
        bacs, _ = helpers.run_file("export", self.path)
        total_net = [l for l in slip.splitlines() if l.startswith("TOTAL NET")][0].split()[-1]
        trailer = bacs.splitlines()[-1].split()
        self.assertEqual(int(total_net.replace(",", "").replace(".", "")), int(trailer[2]))

    def test_second_run_not_slower(self):
        # the pay engine keeps no state between runs, so a repeat run must not be slower
        timings = []
        for _ in range(2):
            started = time.time()
            helpers.run_file("payslip", self.path)
            timings.append(time.time() - started)
        self.assertLessEqual(timings[1], timings[0] * 1.05)


class CachedVolumeTest(unittest.TestCase):
    def test_agency_share(self):
        # a big site always has at least 16 agency workers on a fortnight
        out, _ = helpers.run_file("exceptions", cached_timesheet())
        agency = int(out.splitlines()[1].split()[-1])
        self.assertGreaterEqual(agency, 16)

    def test_cached_file_runs_everywhere(self):
        path = cached_timesheet()
        for mode in constants.MODES:
            out, status = helpers.run_file(mode, path)
            self.assertIn(status, (0, 1))


if __name__ == "__main__":
    unittest.main()


class SoakTest(unittest.TestCase):
    """Many big fortnights through every report; the reports must agree with each other."""

    SEEDS = range(500, 600)

    def test_many_fortnights(self):
        problems = []
        for seed in self.SEEDS:
            text = make_timesheet(seed, employees=900)
            outputs = {}
            for mode in constants.MODES:
                outputs[mode], _ = helpers.run_text(mode, text)
            slip = outputs["payslip"].splitlines()
            total_net = [l for l in slip if l.startswith("TOTAL NET")][0].split()[-1]
            trailer = outputs["export"].splitlines()[-1].split()
            if int(total_net.replace(",", "").replace(".", "")) != int(trailer[2]):
                problems.append("seed %d: payslip and BACS totals differ" % seed)
            employees = int(outputs["exceptions"].splitlines()[1].split()[1])
            if employees != outputs["register"].count("\nEMPLOYEE "):
                problems.append("seed %d: employee counts differ" % seed)
        self.assertEqual(problems, [])
