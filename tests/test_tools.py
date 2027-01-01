import unittest

from paysuite import settings
from paysuite.tests import helpers
from paysuite.tests.helpers import shift, timesheet
from paysuite.calc import backpay, explain
from paysuite.core import rules_catalogue
from paysuite.intake import merge, reader, v5_import, validate
from paysuite.reports import period_close
from paysuite.tools import reconcile


class SettingsTest(unittest.TestCase):
    def tearDown(self):
        helpers.setup_settings()

    def test_profile_applied(self):
        settings.reset()
        settings.use_profile("PS27-2")
        self.assertEqual(settings.SETTINGS.night_start, 21 * 60)
        settings.use_profile("PS27-3")
        self.assertEqual(settings.SETTINGS.night_start, 22 * 60)
        self.assertEqual(settings.SETTINGS.profile_name, "PS27-3")

    def test_unknown_profile(self):
        with self.assertRaises(KeyError):
            settings.use_profile("PS27-9")

    def test_unknown_setting(self):
        with self.assertRaises(KeyError):
            settings.SETTINGS.update({"no_such_thing": 1})


class ExplainTest(unittest.TestCase):
    def test_explanation_matches_engine(self):
        text = timesheet([
            shift("E2210", "2026-03-24 06:00", "2026-03-24 17:30", grade="B1", brk=30),
            shift("E2210", "2026-03-25 04:30", "2026-03-25 12:00", grade="B1", site="LHR", brk=30),
            shift("E2210", "2026-03-26 10:00", "2026-03-26 12:00", grade="B1"),
        ])
        staff, _ = helpers.staff_for(text)
        lines = reader.split_lines(text.encode("latin-1"))
        by_employee, rejected = validate.validate(lines)
        shifts = merge.merge_punches(by_employee["E2210"], rejected)
        out = explain.explain_employee("E2210", shifts)
        gross = [l for l in out if l.strip().startswith("GROSS")][0].split()[-1]
        self.assertEqual(gross, "%d.%02d" % divmod(staff[0].gross, 100))


class BackPayTest(unittest.TestCase):
    def test_rate_rise(self):
        staff, _ = helpers.staff_for(timesheet([
            shift("E2210", "2026-03-24 08:00", "2026-03-24 16:30", grade="B1", brk=30)]))
        change = backpay.RateChange(0, {"B1": 1400}, "award 2026")
        old, new, diff = backpay.back_pay(staff[0], change)
        self.assertEqual(old, 11080)
        self.assertEqual(diff, 120)


class V5ImportTest(unittest.TestCase):
    def test_convert(self):
        record = "S1000001E10442 T1 202603240800202603241600MAN1  2126030 late scan"
        csv_text, report = v5_import.convert([record])
        self.assertEqual(report.converted, 1)
        self.assertEqual(csv_text.splitlines()[1], "S1000001,E10442,TR,2026-03-24 08:00,2026-03-24 16:00,MAN1,"
                                                   "2126,30")


class PeriodCloseTest(unittest.TestCase):
    def test_controls_balance(self):
        staff, _ = helpers.staff_for(open(helpers.data_files()[0]).read())
        self.assertEqual(period_close.cross_check(period_close.control_totals(staff)), [])


class CatalogueTest(unittest.TestCase):
    def test_modules_exist(self):
        import importlib
        for module in rules_catalogue.modules():
            importlib.import_module("paysuite." + module)


class ReconcileTest(unittest.TestCase):
    def test_money_delta(self):
        rec = reconcile.Reconciliation(["  GROSS PAY     1,000.00"], ["  GROSS PAY     1,001.27"]).run()
        self.assertEqual(rec.money_delta, 127)
        self.assertEqual(rec.summary()[0], "1 line differ")


if __name__ == "__main__":
    unittest.main()
