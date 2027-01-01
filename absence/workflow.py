"""Approval workflow for absence requests.

A small state machine. The transition table is the single source of truth; ``Workflow`` methods only
check the rules around a transition (who may do it, notice, entitlement, cover) and then call
``_move``.

    DRAFT --submit--> SUBMITTED --approve--> APPROVED --(day passes)--> TAKEN
                         |  \\--reject--> REJECTED
                         |  \\--query---> QUERIED --answer--> SUBMITTED
                         \\--withdraw--> CANCELLED
    APPROVED --cancel_request--> CANCEL_REQ --approve_cancel--> CANCELLED
                                      \\--refuse_cancel--> APPROVED

Types with ``needs_approval == False`` (sickness, jury service) go from DRAFT straight to APPROVED at
submit, decided by the system.

Cover rule (added 2020 after the Park Royal Christmas week): no more than ``COVER_PERCENT`` of a
site's staff may be off on one day. It only produces a *warning* for the manager; it never blocks.
"""

from paysuite.absence import abs_types, bank_holidays, entitlement, states
from paysuite.absence.entitlement import ToilBalance, leave_year_of
from paysuite.absence.states import (AbsenceError, BadDateRange, EntitlementError, IllegalTransition,
                                     NotAuthorised)
from paysuite.core.dates import day_text

COVER_PERCENT = 20
MIN_COVER_STAFF = 5          # below this many staff at a site the cover rule is not applied

# state -> {action: (next state, roles allowed)}
TRANSITIONS = {
    states.DRAFT: {
        "submit": (states.SUBMITTED, (states.ROLE_EMPLOYEE, states.ROLE_HR, states.ROLE_MANAGER)),
        "withdraw": (states.CANCELLED, (states.ROLE_EMPLOYEE, states.ROLE_HR)),
    },
    states.SUBMITTED: {
        "approve": (states.APPROVED, (states.ROLE_MANAGER, states.ROLE_HR)),
        "reject": (states.REJECTED, (states.ROLE_MANAGER, states.ROLE_HR)),
        "query": (states.QUERIED, (states.ROLE_MANAGER, states.ROLE_HR)),
        "withdraw": (states.CANCELLED, (states.ROLE_EMPLOYEE, states.ROLE_HR)),
        "lapse": (states.LAPSED, (states.ROLE_SYSTEM,)),
    },
    states.QUERIED: {
        "answer": (states.SUBMITTED, (states.ROLE_EMPLOYEE,)),
        "withdraw": (states.CANCELLED, (states.ROLE_EMPLOYEE, states.ROLE_HR)),
        "lapse": (states.LAPSED, (states.ROLE_SYSTEM,)),
    },
    states.APPROVED: {
        "cancel_request": (states.CANCEL_REQ, (states.ROLE_EMPLOYEE,)),
        "cancel": (states.CANCELLED, (states.ROLE_MANAGER, states.ROLE_HR)),
        "take": (states.TAKEN, (states.ROLE_SYSTEM,)),
    },
    states.CANCEL_REQ: {
        "approve_cancel": (states.CANCELLED, (states.ROLE_MANAGER, states.ROLE_HR)),
        "refuse_cancel": (states.APPROVED, (states.ROLE_MANAGER, states.ROLE_HR)),
        "take": (states.TAKEN, (states.ROLE_SYSTEM,)),
    },
}


def allowed_actions(state, role):
    """Names of the actions ``role`` may take on a request in ``state``."""
    table = TRANSITIONS.get(state, {})
    return sorted(a for a, (_, roles) in table.items() if role in roles)


def can_reach(start, goal):
    """True if ``goal`` can be reached from ``start`` by some sequence of actions (any role)."""
    seen = set([start])
    todo = [start]
    while todo:
        cur = todo.pop()
        if cur == goal:
            return True
        for nxt, _ in TRANSITIONS.get(cur, {}).values():
            if nxt not in seen:
                seen.add(nxt)
                todo.append(nxt)
    return False


class Workflow(object):
    def __init__(self, ledger, book, today=None):
        self.ledger = ledger
        self.book = book
        self.today = today
        self.warnings = []     # (rid, text) -- filled by checks, read by the manager screen
        self.listeners = []    # callables(request, action)

    # -- plumbing -----------------------------------------------------------------------------
    def _move(self, req, action, who, role, text=""):
        table = TRANSITIONS.get(req.state, {})
        if action not in table:
            raise IllegalTransition("cannot %s a request that is %s" % (action, req.state),
                                    rid=req.rid, state=req.state)
        nxt, roles = table[action]
        if role not in roles:
            raise NotAuthorised("%s may not %s" % (role, action), rid=req.rid, who=who)
        req.push(nxt, who, role, text or action)
        self.ledger.note(who, "%s -> %s" % (action, nxt), req.rid)
        for fn in self.listeners:
            fn(req, action)
        return req

    def _check_manager(self, req, who, role):
        if role == states.ROLE_HR:
            return
        emp = self.ledger.employee(req.employee)
        if who == req.employee:
            raise NotAuthorised("nobody approves their own absence", rid=req.rid, who=who)
        if emp is None or emp.manager != who:
            raise NotAuthorised("not the line manager", rid=req.rid, who=who)

    def _today(self):
        return self.today if self.today is not None else 0

    # -- checks -------------------------------------------------------------------------------
    def notice_ok(self, req):
        t = req.type
        if t.notice_days == 0 or self.today is None:
            return True
        return req.first - self.today >= t.notice_days

    def cover_warning(self, req):
        """Warn text if approving would leave a site short of cover on any day, else ''."""
        emp = self.ledger.employee(req.employee)
        staff = self.ledger.staff_at_site(emp.site)
        if len(staff) < MIN_COVER_STAFF:
            return ""
        limit = max(1, (len(staff) * COVER_PERCENT) // 100)
        numbers = set(e.number for e in staff)
        worst = 0
        worst_day = None
        for d in req.days():
            if not emp.pattern.works_on(d):
                continue
            off = 1
            for other in self.ledger.requests:
                if other is req or other.employee not in numbers or other.state not in states.OFF_STATES:
                    continue
                if other.covers(d):
                    off += 1
            if off > worst:
                worst, worst_day = off, d
        if worst > limit:
            return "%d of %d staff at %s off on %s (limit %d)" % (worst, len(staff), emp.site,
                                                                  day_text(worst_day), limit)
        return ""

    def _check_run(self, req):
        mx = req.type.max_run
        if mx and req.run_days > mx:
            raise BadDateRange("%s longer than %d days" % (req.type.name, mx), rid=req.rid)

    def _check_entitlement(self, req):
        t = req.type
        if t.takes_entitlement:
            year = leave_year_of(req.first)
            entitlement.check_booking(self.ledger, req.employee, year, req.hours)
        elif t.code == abs_types.TOIL:
            have = ToilBalance(self.ledger, req.employee).total()
            if req.hours > have:
                raise EntitlementError("not enough TOIL", short=req.hours - have)

    # -- actions ----------------------------------------------------------------------------
    def submit(self, req, who, role=states.ROLE_EMPLOYEE):
        if req.hours == 0 and req.type.code != abs_types.SICK:
            raise BadDateRange("request has no working hours in it", rid=req.rid)
        self._check_run(req)
        if req not in self.ledger.requests:
            self.book.add(req)
        if req.type.takes_entitlement or req.type.code == abs_types.TOIL:
            self._check_entitlement(req)
        self._move(req, "submit", who, role)
        if not self.notice_ok(req):
            self.warnings.append((req.rid, "short notice: %d days needed" % req.type.notice_days))
        if req.type.auto_approved():
            self._finish_approval(req, "system", states.ROLE_SYSTEM, auto=True)
        return req

    def _finish_approval(self, req, who, role, auto=False):
        if auto:
            # SUBMITTED -> APPROVED is a manager/HR step in the table; the system does it by
            # hand here because nobody is asked.
            req.push(states.APPROVED, who, role, "auto")
            self.ledger.note(who, "auto approved", req.rid)
            for fn in self.listeners:
                fn(req, "approve")
        if req.type.code == abs_types.TOIL:
            ToilBalance(self.ledger, req.employee).debit(req.first, req.hours, "booked " + req.rid)
        req.decided_by = who

    def approve(self, req, who, role=states.ROLE_MANAGER):
        self._check_manager(req, who, role)
        if req.type.needs_approval and req.type.takes_entitlement:
            self._check_entitlement(req)
        self._move(req, "approve", who, role)
        text = self.cover_warning(req)
        if text:
            self.warnings.append((req.rid, text))
        self._finish_approval(req, who, role)
        return req

    def reject(self, req, who, reason, role=states.ROLE_MANAGER):
        if not reason:
            raise NotAuthorised("a reason is needed to reject", rid=req.rid)
        self._check_manager(req, who, role)
        req.decided_by = who
        return self._move(req, "reject", who, role, reason)

    def query(self, req, who, text, role=states.ROLE_MANAGER):
        self._check_manager(req, who, role)
        req.query_text = text
        return self._move(req, "query", who, role, text)

    def answer(self, req, who, text):
        if who != req.employee:
            raise NotAuthorised("only the requester answers a query", rid=req.rid, who=who)
        req.note = (req.note + " | " + text).strip(" |")
        return self._move(req, "answer", who, states.ROLE_EMPLOYEE, text)

    def withdraw(self, req, who, role=states.ROLE_EMPLOYEE):
        return self._move(req, "withdraw", who, role)

    def request_cancel(self, req, who):
        if self.today is not None and req.first <= self.today:
            raise IllegalTransition("leave has already started", rid=req.rid)
        return self._move(req, "cancel_request", who, states.ROLE_EMPLOYEE)

    def approve_cancel(self, req, who, role=states.ROLE_MANAGER):
        self._check_manager(req, who, role)
        self._move(req, "approve_cancel", who, role)
        self._release(req)
        return req

    def refuse_cancel(self, req, who, role=states.ROLE_MANAGER):
        self._check_manager(req, who, role)
        return self._move(req, "refuse_cancel", who, role)

    def force_cancel(self, req, who, role=states.ROLE_HR):
        self._move(req, "cancel", who, role)
        self._release(req)
        return req

    def _release(self, req):
        """Give back TOIL when an approved TOIL request is cancelled."""
        if req.type.code == abs_types.TOIL and req.hours:
            ToilBalance(self.ledger, req.employee).credit(req.first, req.hours, "cancelled " + req.rid)

    # -- sweeps (nightly) ------------------------------------------------------------------
    def sweep(self, today):
        """Mark finished approved leave TAKEN and lapse undecided requests whose start has passed.

        Returns (taken, lapsed) counts.
        """
        taken = lapsed = 0
        for req in list(self.ledger.requests):
            if req.state in (states.APPROVED, states.CANCEL_REQ) and req.last < today:
                self._move(req, "take", "system", states.ROLE_SYSTEM)
                taken += 1
            elif req.state in (states.SUBMITTED, states.QUERIED) and req.first < today:
                self._move(req, "lapse", "system", states.ROLE_SYSTEM)
                lapsed += 1
        return taken, lapsed

    def pending_for(self, manager_number):
        return self.book.awaiting(manager_number)

    def bulk_approve(self, manager_number, request_ids, role=states.ROLE_MANAGER):
        """Approve several at once; returns (approved ids, [(id, error text)])."""
        done, failed = [], []
        for rid in request_ids:
            req = self.ledger.find(rid)
            if req is None:
                failed.append((rid, "no such request"))
                continue
            try:
                self.approve(req, manager_number, role)
                done.append(rid)
            except (NotAuthorised, IllegalTransition, EntitlementError) as exc:
                failed.append((rid, exc.message))
        return done, failed

    def history_lines(self, req):
        lines = []
        for state, who, role, text in req.history:
            lines.append("%-10s %-8s %-4s %s" % (state, who, role, text))
        return lines


def holiday_clash_note(req, region):
    """Note text if the range includes bank holidays (they are not charged to the employee)."""
    days = bank_holidays.holidays_between(req.first, req.last, region)
    if not days:
        return ""
    return "includes bank holiday(s): " + ", ".join(day_text(d) for d in days)

# ============================================================================================
# Approver delegation
# (was delegation.py; moved here when the package was tidied)
# ============================================================================================
# Approver delegation.
#
# When a line manager is away their requests would sit until they are back. A delegation names another
# person who may approve in their place for a range of days. Delegations are kept on the ledger as
# ``ledger.delegations`` (created on first use; not part of the snapshot).
#
# Rules:
#   * the delegate must be a manager or supervisor at the same site, or HR (``HR`` as the number)
#   * a delegation cannot be to the person themselves, nor to someone who reports to them
#   * delegations do not chain: if B is delegate for A and B is away, requests go to HR, not to B's delegate
#   * the manager's own requests are never approved by their delegate if the delegate is the requester


HR_DESK = "HR"

# grades allowed to hold a delegation (S1 is the supervisor grade); the intranet shows only these
DELEGATE_GRADES = frozenset(["S1", "B2"])


class DelegationError(AbsenceError):
    code = "ABS090"


class Delegation(object):
    def __init__(self, manager, delegate, first, last):
        self.manager = manager
        self.delegate = delegate
        self.first = first
        self.last = last

    def covers(self, day):
        return self.first <= day <= self.last

    def __repr__(self):
        return "<Delegation %s -> %s %s..%s>" % (self.manager, self.delegate, day_text(self.first), day_text(self.last))


def _all(ledger):
    if not hasattr(ledger, "delegations"):
        ledger.delegations = []
    return ledger.delegations


def add(ledger, manager, delegate, first, last):
    if last < first:
        raise DelegationError("delegation ends before it starts")
    if manager == delegate:
        raise DelegationError("cannot delegate to yourself")
    mgr = ledger.employee(manager)
    if mgr is None:
        raise DelegationError("unknown manager", manager=manager)
    if delegate != HR_DESK:
        dele = ledger.employee(delegate)
        if dele is None:
            raise DelegationError("unknown delegate", delegate=delegate)
        if dele.site != mgr.site:
            raise DelegationError("delegate is at another site", delegate=delegate)
        if dele.grade not in DELEGATE_GRADES:
            raise DelegationError("delegate grade cannot approve", grade=dele.grade)
        if dele.manager == manager:
            raise DelegationError("delegate reports to the manager", delegate=delegate)
    for existing in _all(ledger):
        if existing.manager == manager and existing.first <= last and first <= existing.last:
            raise DelegationError("overlaps an earlier delegation", with_=repr(existing))
    d = Delegation(manager, delegate, first, last)
    _all(ledger).append(d)
    return d


def remove(ledger, manager, first):
    keep = [d for d in _all(ledger) if not (d.manager == manager and d.first == first)]
    removed = len(_all(ledger)) - len(keep)
    ledger.delegations[:] = keep
    return removed


def away(ledger, number, day):
    """True when the person is on approved leave or sick on ``day``."""
    for r in ledger.requests:
        if r.employee == number and r.state in states.OFF_STATES and r.covers(day):
            return True
    return False


def approver_for(ledger, requester, day):
    """Who should decide a request from ``requester`` submitted on ``day``: staff number or 'HR'."""
    emp = ledger.employee(requester)
    if emp is None or not emp.manager:
        return HR_DESK
    boss = emp.manager
    if not away(ledger, boss, day):
        return boss
    for d in _all(ledger):
        if d.manager == boss and d.covers(day):
            if d.delegate == requester:
                return HR_DESK
            if d.delegate != HR_DESK and away(ledger, d.delegate, day):
                return HR_DESK
            return d.delegate
    return HR_DESK


def may_approve(ledger, who, requester, day):
    """True if ``who`` may decide ``requester``'s request on ``day`` (line manager, delegate, or HR)."""
    if who == requester:
        return False
    return approver_for(ledger, requester, day) == who or who == HR_DESK


def check(ledger, who, requester, day):
    if not may_approve(ledger, who, requester, day):
        raise NotAuthorised("not the approver on that day", who=who, requester=requester)


def queue_for(ledger, who, day):
    """Pending requests ``who`` could decide on ``day``, oldest start first."""
    out = []
    for r in ledger.requests:
        if r.state not in (states.SUBMITTED, states.CANCEL_REQ):
            continue
        if may_approve(ledger, who, r.employee, day) and who != HR_DESK:
            out.append(r)
        elif who == HR_DESK and approver_for(ledger, r.employee, day) == HR_DESK:
            out.append(r)
    return sorted(out, key=lambda r: (r.first, r.rid))


def active(ledger, day):
    return sorted((d for d in _all(ledger) if d.covers(day)), key=lambda d: (d.manager, d.first))
