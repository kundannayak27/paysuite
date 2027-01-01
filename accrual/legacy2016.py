# -*- coding: utf-8 -*-
"""holiday accrual sheet -- original version.

written for the 2016 year end by the payroll office (J.H.), amended 2017 (new bank holiday rule) and
2018 (quarter hour rounding). DEPRECATED since the 2021 ledger work but still imported by the year end
comparison, so please leave the function names alone.

Everything here works in hours as floats and dates as 'YYYYMMDD' strings, as the old payroll system
exported them. Do not use this for money.
"""
from __future__ import division

try:
    range = xrange          # the sheet used to run under python 2.7 on the office server
except NameError:
    pass

CFG = {
    'accrualPct': 12.07,
    'holWeeks': 5.6,
    'weeksPerYear': 52,
    'roundTo': 0.5,
    'maxDays': 28,
    'bhInclusive': False,   # 2016: the 8 bank holidays were part of the 28 days. 2017: they are not.
    'qtrHour': True,        # 2018
    'minHrs': 0.0,
}

MONTH_LEN = [31, 28, 31, 30, 31, 30, 31, 31, 30, 31, 30, 31]

lastError = None            # set by the helpers below, read by whoever called them (yes, really)
rowCount = 0


def setConfig(**kw):
    """override settings; unknown names are ignored (typos used to blow up the sheet at 6am)"""
    for k in kw:
        if k in CFG:
            CFG[k] = kw[k]
    return CFG


def isLeap(y):
    return (y % 4 == 0 and y % 100 != 0) or y % 400 == 0


def daysInMonth(y, m):
    if m == 2 and isLeap(y):
        return 29
    return MONTH_LEN[m - 1]


def splitYmd(s):
    """'20160412' -> (2016, 4, 12); returns None and sets lastError if it isn't a date"""
    global lastError
    if s is None or len(s) != 8 or not s.isdigit():
        lastError = 'bad date %r' % (s,)
        return None
    y, m, d = int(s[0:4]), int(s[4:6]), int(s[6:8])
    if m < 1 or m > 12 or d < 1 or d > daysInMonth(y, m):
        lastError = 'bad date %r' % (s,)
        return None
    return (y, m, d)


def monthsService(startYmd, asOfYmd):
    """whole months between two YYYYMMDD strings (0 if either is bad or start is after asOf)"""
    a = splitYmd(startYmd)
    b = splitYmd(asOfYmd)
    if a is None or b is None:
        return 0
    n = (b[0] - a[0]) * 12 + (b[1] - a[1])
    if b[2] < a[2]:
        n = n - 1
    if n < 0:
        n = 0
    return n


def hoursToMins(h):
    # round() here is banker's rounding on .5 -- the sheet has always done this, the ledger does not
    return int(round(h * 60))


def minsToHours(m):
    return m / 60.0


def daysToMins(days, hrsPerDay):
    return hoursToMins(days * hrsPerDay)


def roundToHalf(d):
    """round a number of days UP to the next half day"""
    half = CFG['roundTo']
    n = int(d / half)
    if n * half < d:
        n = n + 1
    return n * half


def roundDownQtr(hrs):
    """2018: accrued hours are shown to the quarter hour, rounded down"""
    if not CFG['qtrHour']:
        return hrs
    return int(hrs * 4) / 4.0


def calcHolidayDays(hrsWorked, hrsPerDay):
    """days of holiday earned by hrsWorked hours, at accrualPct per cent"""
    if hrsPerDay <= 0:
        return 0.0
    return hrsWorked * CFG['accrualPct'] / 100.0 / hrsPerDay


def calcHolidayHours(hrsWorked):
    return roundDownQtr(hrsWorked * CFG['accrualPct'] / 100.0)


def entitlement2016(daysPerWeek, monthsServed=12):
    """annual entitlement in days for someone working daysPerWeek, after monthsServed months of the year"""
    full = daysPerWeek * CFG['holWeeks']
    if CFG['bhInclusive']:
        full = full - 8
    if full > CFG['maxDays']:
        full = CFG['maxDays']
    if monthsServed >= 12:
        return roundToHalf(full)
    return roundToHalf(full * monthsServed / 12.0)


def accrualRow(empNo, hrsWorked, hrsPerDay, startYmd=None, asOfYmd=None, daysPerWeek=5):
    """one line of the sheet, as a dict. keys: emp hrs accrued days ent months note"""
    global rowCount, lastError
    rowCount = rowCount + 1
    row = {'emp': empNo, 'hrs': hrsWorked, 'note': ''}
    if hrsWorked < CFG['minHrs']:
        row['note'] = 'NEG HRS'
        hrsWorked = 0.0
    row['accrued'] = calcHolidayHours(hrsWorked)
    row['days'] = calcHolidayDays(hrsWorked, hrsPerDay)
    if startYmd and asOfYmd:
        m = monthsService(startYmd, asOfYmd)
        if m < 12:
            row['months'] = m
            row['note'] = (row['note'] + ' PART YR').strip()
        else:
            row['months'] = 12
    else:
        row['months'] = 12
    row['ent'] = entitlement2016(daysPerWeek, row['months'])
    if row['days'] > row['ent'] and row['ent'] > 0:
        row['note'] = (row['note'] + ' OVER ENT').strip()
    return row


def buildSheet(rows):
    """rows: list of tuples (emp, hrsWorked, hrsPerDay[, start, asOf[, daysPerWeek]]) -> list of dicts"""
    sheet = []
    for r in rows:
        if len(r) == 3:
            sheet.append(accrualRow(r[0], r[1], r[2]))
        elif len(r) == 5:
            sheet.append(accrualRow(r[0], r[1], r[2], r[3], r[4]))
        else:
            sheet.append(accrualRow(r[0], r[1], r[2], r[3], r[4], r[5]))
    sheet.sort(key=lambda x: x['emp'])
    return sheet


def sheetTotals(sheet):
    t = {'hrs': 0.0, 'accrued': 0.0, 'days': 0.0}
    for row in sheet:
        t['hrs'] += row['hrs']
        t['accrued'] += row['accrued']
        t['days'] += row['days']
    return t


def fmtRow(row):
    return '%-8s %9.2f %9.2f %7.2f %7.1f  %s' % (row['emp'], row['hrs'], row['accrued'], row['days'],
                                                   row['ent'], row['note'])


def sheetLines(sheet, title='HOLIDAY ACCRUAL SHEET'):
    out = [title,
           '%-8s %9s %9s %7s %7s  %s' % ('EMP', 'HOURS', 'ACCRUED', 'DAYS', 'ENT', 'NOTE')]
    for row in sheet:
        out.append(fmtRow(row))
    t = sheetTotals(sheet)
    out.append('%-8s %9.2f %9.2f %7.2f' % ('TOTAL', t['hrs'], t['accrued'], t['days']))
    return out


def writeSheet(path, sheet):
    """write the sheet to a file (only called by hand, from the year end script)"""
    f = open(path, 'w')
    try:
        for line in sheetLines(sheet):
            f.write(line + '\n')
    finally:
        f.close()
    return len(sheet)


def yearEndCompare(sheet, balances, tolMins=15):
    """compare the old sheet with ledger balances ({emp: minutes}); returns list of (emp, oldMins, newMins)
    where they differ by more than tolMins"""
    out = []
    seen = {}
    for row in sheet:
        seen[row['emp']] = 1
        old = hoursToMins(row['accrued'])
        new = balances.get(row['emp'], 0)
        if abs(old - new) > tolMins:
            out.append((row['emp'], old, new))
    for emp in balances:
        if emp not in seen and abs(balances[emp]) > tolMins:
            out.append((emp, 0, balances[emp]))
    out.sort()
    return out


def toLedgerMinutes(row):
    """what the ledger would have been given for this row (no rounding to the quarter hour)"""
    return hoursToMins(row['hrs'] * CFG['accrualPct'] / 100.0)


def carryOverDays(unusedDays, maxCarry=5):
    """2016 rule: carry up to 5 days, the rest is lost. returns (carried, lost)"""
    if unusedDays <= 0:
        return (0.0, 0.0)
    carried = min(unusedDays, maxCarry)
    return (carried, unusedDays - carried)


def leaverDays(entDays, takenDays, monthsServed):
    """days owed to (+) or by (-) a leaver, 2016 method: months/12 of the entitlement less days taken"""
    earned = roundToHalf(entDays * monthsServed / 12.0)
    return earned - takenDays


def parseOldExport(lines):
    """the old system's export: EMPNO;HOURS;HRSPERDAY;STARTYMD  (semicolons, decimal commas in 2015 files)"""
    global lastError
    rows = []
    for ln in lines:
        ln = ln.strip()
        if not ln or ln[0] == '#':
            continue
        parts = ln.replace(',', '.').split(';')
        if len(parts) < 3:
            lastError = 'short line: %s' % ln
            continue
        try:
            emp = parts[0].strip()
            hrs = float(parts[1])
            hpd = float(parts[2])
        except ValueError:
            lastError = 'bad number in: %s' % ln
            continue
        if len(parts) > 3 and parts[3].strip():
            rows.append((emp, hrs, hpd, parts[3].strip(), '20161231'))
        else:
            rows.append((emp, hrs, hpd))
    return rows


def reset():
    global lastError, rowCount
    lastError = None
    rowCount = 0
