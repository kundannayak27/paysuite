import unittest

from paysuite.tests import helpers
from paysuite.tests.helpers import shift, timesheet
from paysuite.intake import batch_reader, normalise, reader, validate


def reasons_of(text, batch=False):
    lines = reader.split_lines(text.encode("latin-1"))
    if batch:
        _, rejected = batch_reader.read_batch(lines)
    else:
        _, rejected = validate.validate(lines)
    return [(r.line, r.ident, r.reason) for r in rejected]


class NormaliseTest(unittest.TestCase):
    def test_strip(self):
        self.assertEqual(normalise.strip(" \tabc\r "), "abc")

    def test_upper_ascii_only(self):
        self.assertEqual(normalise.upper("e1044a\xe9"), "E1044A\xe9")

    def test_split(self):
        self.assertEqual(normalise.split_fields(" a , b,c "), ["a", "b", "c"])


class ReaderTest(unittest.TestCase):
    def test_crlf(self):
        lines = reader.split_lines(b"a\r\nb\r\n")
        self.assertEqual(lines, ["a", "b"])

    def test_header(self):
        with self.assertRaises(reader.TimesheetError):
            reader.check_header(["shift_id;employee"])
        reader.check_header([helpers.HEADER + "  "])

    def test_empty_file(self):
        with self.assertRaises(reader.TimesheetError):
            reader.check_header([])


class ValidationTest(unittest.TestCase):
    def test_accepts_good_line(self):
        text = timesheet([shift("E1044", "2026-03-24 08:00", "2026-03-24 16:00", brk=30, sid="S1")])
        self.assertEqual(reasons_of(text), [])

    def test_bad_format(self):
        text = timesheet(["S1,E1044,A1", ",E1044,A1,2026-03-24 08:00,2026-03-24 16:00,MAN1,2126,30"])
        self.assertEqual(reasons_of(text), [(2, "S1", "BAD FORMAT"), (3, "-", "BAD FORMAT")])

    def test_bad_employee(self):
        for bad in ["E12", "E12345678", "X10442", "E10-42", "EMP1044"]:
            text = timesheet([shift(bad, "2026-03-24 08:00", "2026-03-24 16:00", sid="S1")])
            self.assertEqual(reasons_of(text)[0][2], "BAD EMPLOYEE", bad)

    def test_lower_case_is_folded(self):
        text = timesheet([shift("e1044", "2026-03-24 08:00", "2026-03-24 16:00", grade="b1", site="man1",
                                sid="S1")])
        self.assertEqual(reasons_of(text), [])

    def test_grade_checked_before_timestamps(self):
        # clause 4.3.1: a line with an unknown grade and a bad time is rejected for the grade
        text = timesheet([shift("E1044", "2026-03-24T08:00", "2026-03-24 16:00", grade="C1", sid="S1")])
        self.assertEqual(reasons_of(text), [(2, "S1", "UNKNOWN GRADE")])

    def test_site_and_centre(self):
        text = timesheet([
            shift("E1044", "2026-03-24 08:00", "2026-03-24 16:00", site="MAN-1", sid="S1"),
            shift("E1044", "2026-03-25 08:00", "2026-03-25 16:00", cc="1234", sid="S2"),
        ])
        self.assertEqual([r[2] for r in reasons_of(text)], ["BAD SITE", "BAD COST CENTRE"])

    def test_breaks(self):
        text = timesheet([
            shift("E1044", "2026-03-24 08:00", "2026-03-24 16:00", brk="30m", sid="S1"),
            shift("E1044", "2026-03-25 08:00", "2026-03-25 08:40", brk=45, sid="S2"),
            shift("E1044", "2026-03-26 08:00", "2026-03-26 16:00", brk=1000, sid="S3"),
        ])
        self.assertEqual([r[2] for r in reasons_of(text)], ["BAD BREAK", "BAD BREAK", "BAD BREAK"])

    def test_clock_order_and_length(self):
        text = timesheet([
            shift("E1044", "2026-03-24 16:00", "2026-03-24 08:00", sid="S1"),
            shift("E1044", "2026-03-25 06:00", "2026-03-25 22:01", sid="S2"),
            shift("E1044", "2026-03-26 06:00", "2026-03-26 22:00", sid="S3"),
        ])
        self.assertEqual([r[2] for r in reasons_of(text)], ["CLOCK ORDER", "TOO LONG"])

    def test_duplicate_shift(self):
        text = timesheet([
            shift("E1044", "2026-03-24 08:00", "2026-03-24 16:00", sid="S1"),
            shift("E1044", "2026-03-25 08:00", "2026-03-25 16:00", sid="S1"),
        ])
        self.assertEqual(reasons_of(text), [(3, "S1", "DUPLICATE SHIFT")])

    def test_rejected_line_still_uses_the_id(self):
        # the id of a line rejected for another reason is taken all the same
        text = timesheet([
            shift("E1044", "2026-03-24 08:00", "2026-03-24 16:00", brk="3O", sid="S1"),
            shift("E1044", "2026-03-24 08:00", "2026-03-24 16:00", brk=30, sid="S1"),
        ])
        self.assertEqual(reasons_of(text), [(2, "S1", "BAD BREAK"), (3, "S1", "DUPLICATE SHIFT")])

    def test_blank_lines_ignored(self):
        text = timesheet(["", "   ", shift("E1044", "2026-03-24 08:00", "2026-03-24 16:00", sid="S1"), "\t"])
        self.assertEqual(reasons_of(text), [])


class MergeTest(unittest.TestCase):
    def test_punches_merged(self):
        text = timesheet([
            shift("E1044", "2026-03-24 08:00", "2026-03-24 12:00", sid="S1"),
            shift("E1044", "2026-03-24 12:04", "2026-03-24 16:00", brk=10, sid="S2"),
        ])
        staff, rejected = helpers.staff_for(text)
        self.assertEqual(rejected, [])
        line = staff[0].lines[0]
        self.assertEqual(line.shift.punches, 2)
        self.assertEqual(line.shift.elapsed, 480)
        self.assertEqual(line.shift.shift_id, "S1")

    def test_gap_too_long(self):
        text = timesheet([
            shift("E1044", "2026-03-24 08:00", "2026-03-24 12:00", sid="S1"),
            shift("E1044", "2026-03-24 12:06", "2026-03-24 16:00", sid="S2"),
        ])
        staff, _ = helpers.staff_for(text)
        self.assertEqual(len(staff[0].lines), 2)

    def test_overlap(self):
        text = timesheet([
            shift("E1044", "2026-03-24 08:00", "2026-03-24 16:00", sid="S1"),
            shift("E1044", "2026-03-24 15:00", "2026-03-24 18:00", sid="S2"),
        ])
        staff, rejected = helpers.staff_for(text)
        self.assertEqual([(r.line, r.ident, r.reason) for r in rejected], [(3, "S2", "OVERLAP")])


class ReaderAgreementTest(unittest.TestCase):
    """The batch reader and the line validator must agree on every line of every data file."""

    def test_agree_on_data_files(self):
        for path in helpers.data_files():
            lines = reader.load(path)
            a_emp, a_rej = validate.validate(lines)
            b_emp, b_rej = batch_reader.read_batch(lines)
            self.assertEqual([r.key() for r in a_rej], [r.key() for r in b_rej], path)
            self.assertEqual(sorted(a_emp), sorted(b_emp), path)
            for name in a_emp:
                self.assertEqual([s.shift_id for s in a_emp[name]], [s.shift_id for s in b_emp[name]])


if __name__ == "__main__":
    unittest.main()
