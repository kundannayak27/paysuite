"""End-to-end runs of the command line, one process per report (slow: about a minute)."""

import os
import subprocess
import sys
import unittest

from paysuite import constants
from paysuite.tests import helpers


def run_cli(*args):
    return subprocess.run([sys.executable, helpers.CLI] + list(args), capture_output=True)


class CliArgumentsTest(unittest.TestCase):
    def test_usage(self):
        result = run_cli()
        self.assertEqual(result.returncode, 2)
        self.assertIn(b"usage", result.stderr)

    def test_unknown_mode(self):
        result = run_cli("summary", helpers.data_files()[0])
        self.assertEqual(result.returncode, 2)

    def test_missing_file(self):
        result = run_cli("register", "/nonexistent/timesheet.csv")
        self.assertEqual(result.returncode, 2)
        self.assertEqual(result.stdout, b"")

    def test_bad_header(self):
        path = helpers.write_temp("shift;employee\n")
        try:
            result = run_cli("register", path)
        finally:
            os.unlink(path)
        self.assertEqual(result.returncode, 2)


class CliGoldenTest(unittest.TestCase):
    def test_every_file_every_mode(self):
        failures = []
        for path in helpers.data_files():
            for mode in constants.MODES:
                result = run_cli(mode, path)
                expected = helpers.read_bytes(helpers.expected_path(path, mode))
                if result.stdout != expected:
                    failures.append("%s %s" % (os.path.basename(path), mode))
                    continue
                in_process, status = helpers.run_file(mode, path)
                if status != result.returncode:
                    failures.append("%s %s exit %d" % (os.path.basename(path), mode, result.returncode))
        self.assertEqual(failures, [])


if __name__ == "__main__":
    unittest.main()
