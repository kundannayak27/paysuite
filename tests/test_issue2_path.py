"""The deprecated issue 2 path must keep running (back-pay reruns)."""

import unittest

from paysuite.compat import v2
from paysuite.intake import reader
from paysuite.tests import helpers


class Issue2PathTest(unittest.TestCase):
    def test_runs_every_report(self):
        lines = reader.load(helpers.data_files()[0])
        for mode in ("register", "payslip", "exceptions"):
            out, status = v2.run_issue2(mode, lines)
            self.assertTrue(out)
        helpers.setup_settings()


if __name__ == "__main__":
    unittest.main()
