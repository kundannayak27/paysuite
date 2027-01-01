"""Consistency checks across the registers, run by 'maint check' and 'maint status'.

Each check is a function taking the store and returning a list of (level, text) where level is
"error" or "warn".  CHECKS is the order they run in.
"""

from paysuite.admin.perms import ROLES
from paysuite.core import dates
from paysuite.tables import cost_centres as cc_table
from paysuite.tables import grades as grade_table
from paysuite.tables import sites as site_table

ERROR = "error"
WARN = "warn"


def check_users(store):
    out = []
    users = store.load("users")
    sites = store.load("sites")
    admins = 0
    for login in sorted(users):
        rec = users[login]
        if rec.get("role") not in ROLES:
            out.append((ERROR, "user %s has unknown role %r" % (login, rec.get("role"))))
        for code in rec.get("sites") or []:
            if code not in sites:
                out.append((WARN, "user %s is scoped to unknown site %s" % (login, code)))
        if rec.get("role") == "payroll_admin" and rec.get("active", True):
            admins += 1
    if admins == 0:
        out.append((ERROR, "no active payroll_admin"))
    return out


def check_sites(store):
    out = []
    sites = store.load("sites")
    for code in sorted(sites):
        rec = sites[code]
        suite = site_table.allowance_for(code)
        if rec.get("active", True) and rec.get("allowance", 0) != suite:
            out.append((WARN, "site %s allowance %d differs from the suite table (%d)" % (
                code, rec.get("allowance", 0), suite)))
        if len(code) < 2 or len(code) > 6:
            out.append((ERROR, "site code %r is the wrong length" % code))
    for code in sorted(site_table.SITE_NAMES):
        if code not in sites:
            out.append((WARN, "suite site %s is not in the register" % code))
    return out


def check_costcentres(store):
    out = []
    reg = store.load("costcentres")
    for code in cc_table.all_codes():
        rec = reg.get(code)
        if rec is None:
            out.append((WARN, "valid cost centre %s is missing from the register" % code))
        elif rec.get("status") == "closed":
            out.append((WARN, "cost centre %s is closed here but valid in Annex C" % code))
    for code in sorted(reg):
        if code not in cc_table.COST_CENTRES and reg[code].get("status", "open") == "open":
            out.append((WARN, "cost centre %s is open here but not in Annex C" % code))
    return out


def check_grades(store):
    out = []
    reg = store.load("grades")
    for code in sorted(grade_table.GRADE_RATES):
        rec = reg.get(code)
        if rec is None:
            out.append((ERROR, "grade %s missing from register" % code))
            continue
        if rec["rate"] != grade_table.hourly_rate(code):
            out.append((WARN, "grade %s rate %d differs from Annex A (%d)" % (
                code, rec["rate"], grade_table.hourly_rate(code))))
        if rec.get("night_pct") is not None and rec["night_pct"] < 20:
            out.append((WARN, "grade %s night supplement %d%% is below the standard 20%%" % (
                code, rec["night_pct"])))
    return out


def check_payruns(store):
    out = []
    runs = sorted(store.load("payruns"), key=lambda r: r["start"])
    sites = store.load("sites")
    prev = None
    for rec in runs:
        if dates.weekday(rec["start"]) != 0:
            out.append((ERROR, "%s does not start on a Monday" % rec["id"]))
        for code in rec.get("sites") or []:
            if code not in sites:
                out.append((WARN, "%s names unknown site %s" % (rec["id"], code)))
        if rec["status"] == "cancelled":
            continue
        if prev is not None and rec["start"] < prev["start"] + 14:
            out.append((ERROR, "%s overlaps %s" % (rec["id"], prev["id"])))
        prev = rec
    ids = [r["id"] for r in runs]
    if len(set(ids)) != len(ids):
        out.append((ERROR, "duplicate pay run ids"))
    return out


def check_reruns(store):
    out = []
    runs = dict((r["id"], r) for r in store.load("payruns"))
    seen = set()
    for rec in store.load("reruns"):
        if rec["id"] in seen:
            out.append((ERROR, "duplicate re-run number %d" % rec["id"]))
        seen.add(rec["id"])
        run = runs.get(rec["payrun"])
        if run is None:
            out.append((ERROR, "re-run %d refers to missing run %s" % (rec["id"], rec["payrun"])))
        elif run["status"] == "cancelled" and rec["status"] in ("pending", "approved"):
            out.append((WARN, "re-run %d is open against cancelled run %s" % (rec["id"], rec["payrun"])))
    return out


CHECKS = (
    ("users", check_users),
    ("sites", check_sites),
    ("costcentres", check_costcentres),
    ("grades", check_grades),
    ("payruns", check_payruns),
    ("reruns", check_reruns),
)


def run_all(store, only=None):
    """[(check name, level, text)] for every finding."""
    found = []
    for name, fn in CHECKS:
        if only and name not in only:
            continue
        for level, text in fn(store):
            found.append((name, level, text))
    return found


def count_levels(found):
    errors = len([1 for _, level, _ in found if level == ERROR])
    warns = len([1 for _, level, _ in found if level == WARN])
    return errors, warns
