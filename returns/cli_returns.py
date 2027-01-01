"""Command line entry for the returns, run by the clerk as  python -m paysuite.returns.cli_returns

    cli_returns schedule 2024
    cli_returns code 1257L
    cli_returns ledger  <ledger file>
    cli_returns check   <fps xml file>
    cli_returns p60     <master csv> <year record csv> <out folder> <year end>

Nothing here is automatic: each sub command reads the files it is given and prints, apart from
p60 which writes the certificate files into the folder given.  Exit status is 0 on success, 1
when something needs attention, 2 for a usage error.
"""

import sys
from paysuite.returns import ledger as ledger_mod, periods, submission_validate, taxcodes
from datetime import date
from paysuite.core.records import EmployeePay
from paysuite.returns import summary


def _usage(out):
    out.write(__doc__.split("\n\n")[1] + "\n")
    return 2


def cmd_schedule(args, out):
    if len(args) != 1 or not args[0].isdigit():
        return _usage(out)
    items = periods.schedule(int(args[0]))
    out.write(periods.format_schedule(items))
    return 0


def cmd_code(args, out):
    if len(args) != 1:
        return _usage(out)
    try:
        code = taxcodes.parse_code(args[0])
    except ValueError as exc:
        out.write("bad code: %s\n" % exc)
        return 1
    out.write(taxcodes.describe(code) + "\n")
    out.write("annual free pay (pence): %d\n" % taxcodes.allowance_pence(code))
    return 0


def cmd_ledger(args, out):
    if len(args) != 1:
        return _usage(out)
    led = ledger_mod.Ledger.load(args[0])
    out.write(ledger_mod.listing(led) + "\n")
    counts = led.status_counts()
    out.write("counts: %s\n" % ", ".join("%s=%d" % kv for kv in sorted(counts.items())))
    return 1 if (led.outstanding() or led.unsent()) else 0


def cmd_check(args, out):
    if len(args) != 1:
        return _usage(out)
    with open(args[0]) as fh:
        text = fh.read()
    findings = submission_validate.validate_text(text)
    for f in findings:
        out.write(f.line() + "\n")
    out.write("%d finding(s), %s\n" % (len(findings),
                                       "ready" if submission_validate.ready_to_send(findings) else "NOT ready"))
    return 0 if submission_validate.ready_to_send(findings) else 1


def cmd_schemes(args, out):
    problems = summary.check_registry()
    for p in problems:
        out.write(p + "\n")
    for key in sorted(summary.SCHEMES):
        s = summary.SCHEMES[key]
        out.write("%-7s %s  %s\n" % (key, s["employer_ref"], s["name"]))
    return 1 if problems else 0


COMMANDS = {
    "schedule": cmd_schedule,
    "code": cmd_code,
    "ledger": cmd_ledger,
    "check": cmd_check,
    "schemes": cmd_schemes,
}


def main(argv=None, out=None):
    argv = list(sys.argv[1:] if argv is None else argv)
    out = out or sys.stdout
    if not argv or argv[0] not in COMMANDS:
        return _usage(out)
    return COMMANDS[argv[0]](argv[1:], out)


if __name__ == "__main__":
    sys.exit(main())


# ======================================================================
# (formerly sample.py)
# Sample data for dry runs of the returns, used when training a new clerk.
#
# Makes a small made-up master file and a matching EmployeePay list so every step from build to
# reconcile can be tried without the real payroll.  Staff, numbers and names are invented.
# ======================================================================

SAMPLE_PEOPLE = [
    # staff, forename, surname, nino, birth, gender, code, loans, gross pence
    ("E1001", "Anita", "Rowley", "AB123456C", "1988-03-14", "F", "1257L", "", 61250),
    ("E1002", "Colm", "Hegarty", "JK234567D", "1975-11-02", "M", "1257L", "2", 98300),
    ("E1003", "Priya", "Nair", "ST345678A", "1999-07-21", "F", "1257L W1", "", 52100),
    ("E1004", "Dale", "Whitcombe", "WX456789B", "1962-01-30", "M", "BR", "", 70020),
    ("E1005", "Sam", "O'Neill", "CE567890A", "2004-09-09", "M", "1257L", "", 41800),
    ("E1006", "Lena", "Fisk", "NP678901C", "1991-05-05", "F", "S1257L", "1+PG", 88650),
]


def master_text():
    lines = ["staff,forename,surname,nino,birth,gender,taxcode,loans,start,leave,address,postcode"]
    for staff, fore, sur, nino, birth, gender, code, loans, _ in SAMPLE_PEOPLE:
        lines.append("%s,%s,%s,%s,%s,%s,%s,%s,,,%s,%s" % (
            staff, fore, sur, nino, birth, gender, code, loans, "1 Test Street;Manchester", "M1 1AA"))
    return "\n".join(lines) + "\n"


def pays(scale=100):
    """EmployeePay list with pension, tax and NI worked as the payroll does.

    ``scale`` is a percentage of the sample gross, so a run can be made bigger or smaller.
    """
    out = []
    for staff, _, _, _, _, _, _, _, gross in SAMPLE_PEOPLE:
        p = EmployeePay(staff, False)
        p.gross = gross * scale // 100
        if p.gross > 24000:
            p.pension = ((p.gross - 24000) * 5 + 50) // 100
        taxable = p.gross - p.pension - 48500
        p.tax = (taxable // 100 * 20) if taxable > 0 else 0
        p.ni = ((p.gross - 48000) * 8 // 100) if p.gross > 48000 else 0
        out.append(p)
    return out


def pay_day():
    return date(2023, 6, 16).toordinal()


def demo_context():
    return summary.make_context("DIRECT", 2024, pay_day())


def run_demo():
    """Whole path in memory.  Returns the Bundle."""
    from paysuite.returns.ledger import Ledger

    master = summary.load_master(master_text())
    led = Ledger()
    return summary.prepare_period(pays(), master, demo_context(), led)
