"""Golden files: every timesheet under data/ in every mode, against the reviewed output in data/expected/.

The expected outputs were reviewed by payroll and finance when paysuite 6.0 went live. Regenerate them
only for a deliberate change, and get the new ones reviewed.
"""

import unittest

from paysuite import constants
from paysuite.tests import helpers


class GoldenTest(unittest.TestCase):
    def test_all_modes(self):
        files = helpers.data_files()
        self.assertTrue(files)
        failures = []
        for path in files:
            for mode in constants.MODES:
                out, status = helpers.run_file(mode, path)
                expected = helpers.read_bytes(helpers.expected_path(path, mode)).decode("latin-1")
                if out != expected:
                    failures.append("%s %s" % (path.rsplit("/", 1)[-1], mode))
        self.assertEqual(failures, [], "%d golden outputs differ" % len(failures))


if __name__ == "__main__":
    unittest.main()
