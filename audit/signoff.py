"""Exception sign-off records.

When the exceptions report for a run lists something unusual (a seventh day worked, a missing break,
a rest premium over the cap) somebody in authority signs it off before the run is closed. This module
holds the record type, the authority limits, and the ledger that keeps them.

Authority (2022 revision): supervisors up to 100.00 of effect on pay, approvers up to 1,000.00, above
that two approvers must both sign. Amounts are pence.

The ledger is an ordinary list of ``Signoff`` tuples. Voiding does not delete: a void is a second
tuple pointing at the first.
"""

from collections import namedtuple

from paysuite.audit.constants import (
    EV_SIGNOFF, EV_SIGNOFF_VOID, ROLE_ADMIN, ROLE_APPROVER, ROLE_SUPERVISOR, clip,
)
from paysuite.audit.trail import append
from paysuite.core.dates import parse_stamp

Signoff = namedtuple("Signoff", "ident run code employee amount actor role stamp reason voids")

SUPERVISOR_LIMIT = 10000        # pence
APPROVER_LIMIT = 100000
TWO_SIGNATURES_ABOVE = APPROVER_LIMIT

# Exception codes the exceptions report can raise, and whether a sign-off may ever clear them.
CODES = {
    "NOBREAK": True,
    "LONGSHIFT": True,
    "SEVENTH": True,
    "RESTCAP": True,
    "BACKDATE": True,
    "NEGNET": False,       # a negative net pay is never signed off, it is fixed
    "DUPPAY": False,       # nor a duplicated payment
    "RATE0": False,
    "OTHER": True,
}

MIN_REASON = 12


class SignoffError(Exception):
    pass


def authority_needed(amount):
    """Role needed for an exception of this size (absolute pence)."""
    size = abs(amount)
    if size <= SUPERVISOR_LIMIT:
        return ROLE_SUPERVISOR
    return ROLE_APPROVER


def signatures_needed(amount):
    return 2 if abs(amount) > TWO_SIGNATURES_ABOVE else 1


def can_sign(role, amount):
    """Whether a person holding ``role`` may sign one signature's worth of this amount."""
    if role == ROLE_ADMIN:
        return False        # admin can fix systems, not approve pay
    need = authority_needed(amount)
    if need == ROLE_SUPERVISOR:
        return role in (ROLE_SUPERVISOR, ROLE_APPROVER)
    return role == ROLE_APPROVER


def next_ident(ledger):
    top = 0
    for s in ledger:
        if s.ident.startswith("SO"):
            try:
                top = max(top, int(s.ident[2:]))
            except ValueError:
                pass
    return "SO%05d" % (top + 1)


def make(ledger, run, code, employee, amount, actor, role, stamp, reason):
    """Validate and build a sign-off. Does not add it to anything."""
    if parse_stamp(stamp) is None:
        raise SignoffError("bad stamp")
    if code not in CODES:
        raise SignoffError("unknown exception code %r" % code)
    if not CODES[code]:
        raise SignoffError("%s cannot be signed off" % code)
    if not can_sign(role, amount):
        raise SignoffError("%s may not sign %.2f" % (role, abs(amount) / 100.0))
    reason = clip(reason, 160).strip()
    if len(reason) < MIN_REASON:
        raise SignoffError("reason is too short to mean anything")
    if employee and not (employee[0] == "E" and employee[1:].isdigit()):
        raise SignoffError("bad staff number %r" % employee)
    return Signoff(next_ident(ledger), run, code, employee, amount, actor, role, stamp, reason, "")


def add(ledger, signoff):
    if any(s.ident == signoff.ident for s in ledger):
        raise SignoffError("duplicate id %s" % signoff.ident)
    return list(ledger) + [signoff]


def void(ledger, ident, actor, role, stamp, reason):
    """Add a voiding entry for ``ident``. A void needs the same authority as the original."""
    target = find(ledger, ident)
    if target is None:
        raise SignoffError("no such sign-off %s" % ident)
    if target.voids:
        raise SignoffError("%s is itself a void" % ident)
    if is_voided(ledger, ident):
        raise SignoffError("%s is already void" % ident)
    if not can_sign(role, target.amount):
        raise SignoffError("%s may not void %s" % (role, ident))
    reason = clip(reason, 160).strip()
    if len(reason) < MIN_REASON:
        raise SignoffError("reason is too short")
    entry = Signoff(next_ident(ledger), target.run, target.code, target.employee, target.amount, actor,
                    role, stamp, reason, ident)
    return list(ledger) + [entry]


def find(ledger, ident):
    for s in ledger:
        if s.ident == ident:
            return s
    return None


def is_voided(ledger, ident):
    return any(s.voids == ident for s in ledger)


def live(ledger):
    """Sign-offs that are still in force: not voids and not voided."""
    voided = set(s.voids for s in ledger if s.voids)
    return [s for s in ledger if not s.voids and s.ident not in voided]


def for_run(ledger, run):
    return [s for s in live(ledger) if s.run == run]


# ---- is an exception covered? --------------------------------------------------------------------

def coverage(ledger, run, code, employee, amount):
    """Signatures counted for one exception: distinct actors among the live sign-offs that match."""
    people = set()
    for s in for_run(ledger, run):
        if s.code == code and s.employee == employee:
            people.add(s.actor)
    return len(people)


def is_covered(ledger, run, code, employee, amount):
    return coverage(ledger, run, code, employee, amount) >= signatures_needed(amount)


Exc = namedtuple("Exc", "run code employee amount")


def uncovered(ledger, exceptions):
    """Of a list of Exc, those without enough live signatures. Un-signable codes are always listed."""
    out = []
    for e in exceptions:
        if not CODES.get(e.code, True):
            out.append(e)
        elif not is_covered(ledger, e.run, e.code, e.employee, e.amount):
            out.append(e)
    return out


def own_signature_problems(ledger, subject_of=None):
    """Sign-offs where the signer is the person the exception is about. ``subject_of`` maps staff
    number to the user name who has that staff number, if known."""
    found = []
    mapping = subject_of or {}
    for s in live(ledger):
        if s.employee and mapping.get(s.employee) == s.actor:
            found.append(s)
    return found


def double_signature_problems(ledger):
    """Two-signature exceptions where both signatures are by one person (cannot happen through
    ``coverage`` but did in the hand-entered 2021 file)."""
    seen = {}
    for s in live(ledger):
        if signatures_needed(s.amount) == 2:
            seen.setdefault((s.run, s.code, s.employee), []).append(s.actor)
    return [(k, v) for k, v in sorted(seen.items()) if len(v) > len(set(v))]


# ---- text form -------------------------------------------------------------------------------------

def to_line(s):
    return "\t".join([s.ident, s.run, s.code, s.employee, str(s.amount), s.actor, s.role, s.stamp,
                      s.reason.replace("\t", " "), s.voids])


def from_line(line):
    parts = line.rstrip("\n").split("\t")
    if len(parts) == 9:       # files written before voids existed
        parts.append("")
    if len(parts) != 10:
        raise SignoffError("bad ledger line")
    try:
        amount = int(parts[4])
    except ValueError:
        raise SignoffError("bad amount %r" % parts[4])
    return Signoff(parts[0], parts[1], parts[2], parts[3], amount, parts[5], parts[6], parts[7],
                   parts[8], parts[9])


def ledger_to_text(ledger):
    return "".join(to_line(s) + "\n" for s in ledger)


def ledger_from_text(text):
    out = []
    for raw in text.splitlines():
        if raw.strip() and not raw.startswith("#"):
            out.append(from_line(raw))
    return out


def to_trail(trail, signoff):
    """Record one sign-off (or void) in the trail."""
    if signoff.voids:
        return append(trail, signoff.stamp, signoff.actor, EV_SIGNOFF_VOID, "run:%s/%s" % (
            signoff.run, signoff.voids), signoff.reason)
    detail = "%s %s %s %d %s" % (signoff.code, signoff.employee or "-", signoff.role, signoff.amount,
                                 signoff.reason)
    return append(trail, signoff.stamp, signoff.actor, EV_SIGNOFF, "run:%s/%s" % (
        signoff.run, signoff.ident), detail)


def money(pence):
    sign = "-" if pence < 0 else ""
    pence = abs(pence)
    return "%s%d.%02d" % (sign, pence // 100, pence % 100)


def render(ledger, run=None):
    lines = []
    for s in ledger:
        if run is not None and s.run != run:
            continue
        mark = "VOID of %s" % s.voids if s.voids else ""
        lines.append("%s %-9s %-9s %-7s %10s %-9s %-10s %s %s" % (
            s.ident, s.run, s.code, s.employee or "-", money(s.amount), s.actor, s.role, s.stamp, mark))
    return lines


def totals_by_code(ledger):
    out = {}
    for s in live(ledger):
        count, total = out.get(s.code, (0, 0))
        out[s.code] = (count + 1, total + s.amount)
    return out


def oldest_unreviewed(ledger, stamp, days=45):
    """Live sign-offs older than ``days`` -- the quarterly review list."""
    limit = parse_stamp(stamp) - days * 1440
    return [s for s in live(ledger) if parse_stamp(s.stamp) < limit]


# kept from the 2019 version where the role was a free-text title
def legacy_title_to_role(title):
    title = title.strip().lower()
    if title in ("team leader", "shift supervisor", "supervisor"):
        return ROLE_SUPERVISOR
    if title in ("payroll manager", "finance manager", "approver"):
        return ROLE_APPROVER
    return ""


# ---- raising exceptions from a pay run -------------------------------------------------------

LONG_SHIFT_MIN = 14 * 60        # over 14 hours elapsed on one shift
REST_CAP_PENCE = 3 * 1500       # three rest premiums a period is the cap
BIG_DAY_MIN = 16 * 60


def _no_break(emp):
    out = []
    for line in emp.lines:
        if line.no_break:
            out.append(line)
    return out


def _seventh(emp):
    return [l for l in emp.lines if l.seventh]


def _long(emp):
    return [l for l in emp.lines if l.shift.elapsed > LONG_SHIFT_MIN]


def exceptions_for(run_id, emp):
    """Exc tuples for one employee."""
    out = []
    missing = _no_break(emp)
    if missing:
        effect = sum(l.basic for l in missing) // max(1, len(missing)) // 10
        out.append(Exc(run_id, "NOBREAK", emp.name, effect))
    seventh = _seventh(emp)
    if seventh:
        out.append(Exc(run_id, "SEVENTH", emp.name, sum(l.extra for l in seventh)))
    longs = _long(emp)
    if longs:
        out.append(Exc(run_id, "LONGSHIFT", emp.name, sum(l.total for l in longs) // 4))
    rest_total = sum(l.rest_pay for l in emp.lines)
    if rest_total > REST_CAP_PENCE:
        out.append(Exc(run_id, "RESTCAP", emp.name, rest_total - REST_CAP_PENCE))
    if emp.net < 0:
        out.append(Exc(run_id, "NEGNET", emp.name, emp.net))
    rate_zero = [l for l in emp.lines if l.paid and not l.basic and not l.holiday]
    if rate_zero:
        out.append(Exc(run_id, "RATE0", emp.name, 0))
    return out


def exceptions_for_run(run_id, run):
    out = []
    for name in sorted(run):
        out.extend(exceptions_for(run_id, run[name]))
    return out


def duplicate_payments(run_id, run):
    """Two employees with the same gross and the same line count -- weak but cheap, and it found the
    2021 double-keyed batch."""
    seen = {}
    for name in sorted(run):
        emp = run[name]
        if emp.gross <= 0:
            continue
        seen.setdefault((emp.gross, len(emp.lines)), []).append(name)
    out = []
    for names in seen.values():
        if len(names) > 1:
            out.extend(Exc(run_id, "DUPPAY", n, 0) for n in names)
    return out


def tally(excs):
    out = {}
    for e in excs:
        count, total = out.get(e.code, (0, 0))
        out[e.code] = (count + 1, total + e.amount)
    return out


def largest(excs, count=10):
    return sorted(excs, key=lambda e: (-abs(e.amount), e.code, e.employee))[:count]


def needing_two(excs):
    return [e for e in excs if signatures_needed(e.amount) == 2]
