"""Carry-over rules.

What happens to leave not taken by the end of a leave year depends on the contract's rule code. The
rules are a table of small records (``RULES``) so a new one is a new row, not a new branch. Leave that
is carried lives in a ``CarryPot`` with an expiry date; the pot is a little state machine
(OPEN -> SPENT or EXPIRED) because what happens to a day taken in month three depends on what state the
pot is in.
"""

from paysuite.accrual import constants as K
from paysuite.accrual import util


class CarryRule(object):
    __slots__ = ("code", "name", "cap", "expiry_months", "excess_lost")

    def __init__(self, code, name, cap, expiry_months, excess_lost=True):
        self.code = code
        self.name = name
        self.cap = cap                    # callable(contract, balance, ctx) -> minutes that may be carried
        self.expiry_months = expiry_months
        self.excess_lost = excess_lost    # when False the excess is paid out rather than lost


class CarryContext(object):
    """Extra facts a rule may need; only the sick and agreed fields are ever set from outside."""

    __slots__ = ("sick_minutes", "agreed_days", "year_end")

    def __init__(self, year_end, sick_minutes=0, agreed_days=0):
        self.year_end = year_end
        self.sick_minutes = sick_minutes
        self.agreed_days = agreed_days


# The 2020 regulations let leave missed because of the pandemic be carried for two years. HR stopped
# granting it for years ending after this day.
_C19_LAST_YEAR_END = util.day_from_text("2022-03-31")


def _cap_none(contract, balance, ctx):
    return 0


def _cap_statutory(contract, balance, ctx):
    """Only the additional 1.6 weeks may be carried; the first four weeks must be taken in the year."""
    return contract.additional_minutes()


def _cap_agreed(contract, balance, ctx):
    days = ctx.agreed_days or contract.carry_days or K.DEFAULT_CARRY_DAYS
    return days * contract.day_minutes


def _cap_sick(contract, balance, ctx):
    """Leave missed through sickness is carried whole, together with the statutory additional leave."""
    return min(balance, ctx.sick_minutes + contract.additional_minutes())


def _cap_c19(contract, balance, ctx):
    if ctx.year_end > _C19_LAST_YEAR_END:
        return 0
    return contract.directive_minutes()


RULES = {
    K.CARRY_NONE: CarryRule(K.CARRY_NONE, "none", _cap_none, 0),
    K.CARRY_STATUTORY: CarryRule(K.CARRY_STATUTORY, "statutory additional leave", _cap_statutory,
                                 K.CARRY_EXPIRY_MONTHS),
    K.CARRY_AGREED: CarryRule(K.CARRY_AGREED, "agreed in writing", _cap_agreed, K.CARRY_EXPIRY_MONTHS),
    K.CARRY_SICK: CarryRule(K.CARRY_SICK, "missed through sickness", _cap_sick, K.SICK_EXPIRY_MONTHS),
    K.CARRY_C19: CarryRule(K.CARRY_C19, "2020 regulation", _cap_c19, 24),
}


class CarryResult(object):
    __slots__ = ("staff", "rule", "balance", "carried", "lost", "expiry", "notes")

    def __init__(self, staff, rule, balance):
        self.staff = staff
        self.rule = rule
        self.balance = balance
        self.carried = 0
        self.lost = 0
        self.expiry = None
        self.notes = []

    def __repr__(self):
        return "CarryResult(%s %s carried %d lost %d)" % (self.staff, self.rule, self.carried, self.lost)


def rule_for(contract):
    return RULES.get(contract.carry_rule, RULES[K.CARRY_STATUTORY])


def expiry_day(year_end, months):
    """Last day to take carried leave: the end of the ``months``-th month of the new year."""
    if months <= 0:
        return year_end
    return util.add_months(year_end + 1, months) - 1


def carry_forward(contract, balance, year_end, sick_minutes=0, agreed_days=0, requested=None):
    """Decide what carries over from ``balance`` minutes at the end of the leave year.

    ``requested`` is what the employee asked to carry (None when they were not asked, which
    means the most the rule allows). A negative balance (leave taken in advance) carries as a negative
    amount so that next year starts by paying it back.
    """
    rule = rule_for(contract)
    res = CarryResult(contract.staff, rule.code, balance)
    if balance <= 0:
        res.carried = balance
        res.notes.append("overdrawn" if balance < 0 else "nothing to carry")
        return res
    ctx = CarryContext(year_end, sick_minutes, agreed_days)
    cap = min(balance, rule.cap(contract, balance, ctx))
    if requested is not None:
        cap = min(cap, max(0, requested))
    res.carried = cap
    res.lost = balance - cap
    if res.carried:
        res.expiry = expiry_day(year_end, rule.expiry_months)
    if res.lost and not rule.excess_lost:
        res.notes.append("excess to be paid out")
    return res


def carry_all(contracts_balances, year_end, extras=None):
    """Yield a CarryResult for each (contract, balance) pair. ``extras`` is {staff: (sick, agreed)}."""
    extras = extras or {}
    for contract, balance in contracts_balances:
        sick, agreed = extras.get(contract.staff, (0, 0))
        yield carry_forward(contract, balance, year_end, sick, agreed)


# --- the pot ------------------------------------------------------------------------------------------------

ST_OPEN = "open"
ST_SPENT = "spent"
ST_EXPIRED = "expired"

# state -> event -> next state
_TRANSITIONS = {
    ST_OPEN: {"empty": ST_SPENT, "late": ST_EXPIRED},
    ST_SPENT: {},
    ST_EXPIRED: {},
}


class CarryPot(object):
    """Carried leave and the day it runs out."""

    def __init__(self, minutes, expiry):
        self.minutes = minutes
        self.expiry = expiry
        self.state = ST_OPEN if minutes > 0 else ST_SPENT
        self.expired_minutes = 0

    def _go(self, event):
        nxt = _TRANSITIONS[self.state].get(event)
        if nxt is not None:
            self.state = nxt
        return nxt

    def tick(self, day):
        """Move the pot on to ``day``. Returns the minutes that expired because of it (usually 0)."""
        if self.state != ST_OPEN or self.expiry is None or day <= self.expiry:
            return 0
        lost = self.minutes
        self._go("late")
        self.expired_minutes = lost
        self.minutes = 0
        return lost

    def spend(self, day, minutes):
        """Take up to ``minutes`` out of the pot on ``day``; returns how much came from it."""
        self.tick(day)
        if self.state != ST_OPEN:
            return 0
        used = min(self.minutes, minutes)
        self.minutes -= used
        if self.minutes == 0:
            self._go("empty")
        return used

    def __repr__(self):
        return "CarryPot(%d until %s, %s)" % (
            self.minutes, "-" if self.expiry is None else util.day_label(self.expiry), self.state)


def allocate_taken(events, pot, current_minutes, carried_first=True):
    """Split leave taken between the carried pot and the current year's leave.

    ``events`` is an iterable of (day, minutes). Yields (day, from_carried, from_current, short) where
    ``short`` is any part that neither source could cover (the employee has overdrawn).
    """
    current = current_minutes
    for day, minutes in sorted(events):
        if carried_first:
            from_pot = pot.spend(day, minutes)
        else:
            from_pot = 0
            pot.tick(day)
        rest = minutes - from_pot
        from_cur = min(max(current, 0), rest)
        current -= from_cur
        rest -= from_cur
        if rest and not carried_first:
            extra = pot.spend(day, rest)
            from_pot += extra
            rest -= extra
        yield day, from_pot, from_cur, rest


# --- agreements --------------------------------------------------------------------------------------------------

class CarryAgreement(object):
    """Employee and manager agree in writing to carry some days into the next year."""

    __slots__ = ("staff", "year_start", "days", "signed")

    def __init__(self, staff, year_start, days, signed=None):
        self.staff = staff
        self.year_start = year_start
        self.days = days
        self.signed = signed


def agreed_days(agreements, staff, year_start):
    """Days agreed for the leave year starting on ``year_start``; the latest signed one wins."""
    best = None
    for item in agreements:
        if item.staff != staff or item.year_start != year_start:
            continue
        if best is None or (item.signed or 0) >= (best.signed or 0):
            best = item
    return best.days if best is not None else 0


def policy_warnings(contract):
    """Things HR should look at about a contract's carry-over setting."""
    out = []
    if contract.agency and contract.carry_rule != K.CARRY_NONE:
        out.append("agency worker with carry rule %s" % contract.carry_rule)
    if contract.carry_rule == K.CARRY_C19:
        out.append("2020 regulation no longer granted")
    if contract.carry_rule == K.CARRY_AGREED and contract.carry_days * contract.day_minutes > \
            contract.additional_minutes() + contract.directive_minutes():
        out.append("agreed carry-over exceeds the statutory entitlement")
    if contract.method == K.METHOD_NONE and contract.carry_rule != K.CARRY_NONE:
        out.append("rolled-up contract cannot carry leave")
    return out


def cap_text(contract):
    rule = rule_for(contract)
    if rule.code == K.CARRY_NONE:
        return "no carry-over"
    ctx = CarryContext(0)
    cap = rule.cap(contract, 10 ** 9, ctx)
    return "%s: up to %s, by %d months" % (rule.name, util.hm(cap), rule.expiry_months)


def old_carry_limit(contract):
    """Before 2019 a flat 5 days could be carried by anyone. Still used by the back-pay report."""
    return 5 * contract.day_minutes


def projected_carry(contract, balance_now, days_left_in_year, planned_taken):
    """How much would carry if the person took ``planned_taken`` minutes in the days remaining.

    Quick estimate for the manager's planning screen; ignores sick leave and agreements."""
    remaining = balance_now - planned_taken
    if remaining <= 0:
        return 0, 0
    cap = rule_for(contract).cap(contract, remaining, CarryContext(0))
    carried = min(remaining, cap)
    return carried, remaining - carried


def use_it_or_lose_it(contracts_balances, year_end, warn_days=60):
    """Yield (staff, minutes at risk) for people who would lose leave at the coming year end; the
    caller passes (contract, balance, today) triples and we only report within ``warn_days``."""
    for contract, balance, today in contracts_balances:
        if year_end - today > warn_days:
            continue
        res = carry_forward(contract, balance, year_end)
        if res.lost:
            yield contract.staff, res.lost
