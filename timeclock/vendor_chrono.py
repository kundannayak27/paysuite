"""ChronoWeb cloud exports (XML).

Added in 2023 when the Heathrow cargo gates went to the cloud units, grown since. The export is an XML
document, either bare or in the ``urn:chronoweb:export:v2`` namespace (the v1 exporter had none, and a few
customers' scheduled exports still come out that way). Timestamps are UTC with a ``Z``.

    <Export exported="2024-11-05T07:00:00Z">
      <Device id="CW-LHR-B" fw="6.0.3" tzmode="utc">
        <Events>
          <Event id="e1" emp="E10442" at="2024-11-04T06:12:09Z" type="clockIn" seq="41"/>
        </Events>
        <Manual>
          <Entry emp="E10442" at="2024-11-04T17:30:00Z" type="clockOut" by="E2001" reason="forgot"/>
        </Manual>
        <Corrections>
          <Void ref="e7" by="E2001"/>
        </Corrections>
        <Health battery="97" uptime="1200" reboots="0"/>
      </Device>
    </Export>
"""

import xml.etree.ElementTree as ET

from paysuite.timeclock import registry
from paysuite.timeclock.base import VendorFormatError
from paysuite.timeclock.punch import (BRK_E, BRK_S, IN, OUT, F_QUIRK, F_SUPERVISOR, F_UTC, Punch,
                                      normalise_staff_number)
from paysuite.timeclock.base import make_stamp, utc_to_uk

NAMESPACE = "urn:chronoweb:export:v2"

TYPE_MAP = {
    "clockIn": IN,
    "clockOut": OUT,
    "breakStart": BRK_S,
    "breakEnd": BRK_E,
    # v1 exporter spellings
    "IN": IN,
    "OUT": OUT,
    "BREAK_START": BRK_S,
    "BREAK_END": BRK_E,
}


def _local(tag):
    """Tag name without its namespace."""
    if "}" in tag:
        return tag.split("}", 1)[1]
    return tag


def parse_iso_utc(text):
    """UTC minute stamp for '2024-11-04T06:12:09Z' (also accepts no Z and a space instead of T).

    Returns (stamp, seconds) or None.
    """
    if text is None:
        return None
    t = text.strip().replace(" ", "T")
    if t.endswith("Z"):
        t = t[:-1]
    if len(t) < 16 or t[10] != "T":
        return None
    try:
        y, mo, d = int(t[0:4]), int(t[5:7]), int(t[8:10])
        h, mi = int(t[11:13]), int(t[14:16])
        s = int(t[17:19]) if len(t) >= 19 else 0
        if h > 23 or mi > 59 or s > 59:
            return None
        return make_stamp(y, mo, d, h, mi), s
    except ValueError:
        return None


class ChronoDevice(object):
    """What one <Device> element held."""

    def __init__(self, ident, fw, tzmode):
        self.ident = ident
        self.fw = fw
        self.tzmode = tzmode
        self.punches = []
        self.voided = []        # event ids cancelled by a <Void>
        self.health = {}
        self.errors = []

    def __repr__(self):
        return "ChronoDevice(%s, %d punches)" % (self.ident, len(self.punches))


class ChronoExport(object):
    def __init__(self, exported=None):
        self.exported = exported
        self.devices = []
        self.namespace = None

    def punches(self):
        out = []
        for dev in self.devices:
            out.extend(dev.punches)
        return out

    def errors(self):
        out = []
        for dev in self.devices:
            for e in dev.errors:
                out.append((dev.ident, e))
        return out


def _make_punch(dev, elem, quirks, manual):
    emp = normalise_staff_number(elem.get("emp"))
    if emp is None:
        raise ValueError("bad employee %r" % elem.get("emp"))
    kind = TYPE_MAP.get(elem.get("type"))
    if kind is None:
        raise ValueError("bad event type %r" % elem.get("type"))
    got = parse_iso_utc(elem.get("at"))
    if got is None:
        raise ValueError("bad time %r" % elem.get("at"))
    utc, _secs = got
    if dev.tzmode == "utc":
        stamp = utc_to_uk(utc)
    else:
        stamp = utc
    stamp2 = registry.fix_stamp(stamp, _non_utc(quirks))
    kind2 = registry.fix_kind(kind, quirks)
    seq = elem.get("seq")
    p = Punch(dev.ident, int(seq) if seq and seq.isdigit() else None, emp, stamp2, kind2, "CHR",
              raw_stamp=utc)
    if dev.tzmode == "utc":
        p.tag(F_UTC)
    if stamp2 != stamp or kind2 != kind:
        p.tag(F_QUIRK)
    if manual:
        p.tag(F_SUPERVISOR)
        p.note = "by %s: %s" % (elem.get("by", "?"), elem.get("reason", ""))
    return p


def _non_utc(quirks):
    # the UTC conversion is done by the caller; only the other faults are repaired here
    return frozenset(q for q in quirks if q != registry.Q_UTC_CLOCK)


def parse_export(xml_text, quirks_lookup=None):
    """Parse a ChronoWeb export. Returns a ChronoExport. Raises VendorFormatError if not XML at all."""
    lookup = quirks_lookup or (lambda ident: registry.NO_QUIRKS)
    try:
        root = ET.fromstring(xml_text)
    except ET.ParseError as exc:
        raise VendorFormatError("export is not well formed XML: %s" % exc)
    if _local(root.tag) != "Export":
        raise VendorFormatError("root element is %r, expected Export" % _local(root.tag))
    export = ChronoExport(root.get("exported"))
    if root.tag.startswith("{"):
        export.namespace = root.tag[1:].split("}", 1)[0]
    for dev_el in root.iter():
        if _local(dev_el.tag) != "Device":
            continue
        dev = ChronoDevice(dev_el.get("id"), dev_el.get("fw", ""), dev_el.get("tzmode", "utc"))
        if not dev.ident:
            raise VendorFormatError("Device without an id")
        quirks = lookup(dev.ident)
        _read_device(dev, dev_el, quirks)
        export.devices.append(dev)
    return export


def _read_device(dev, dev_el, quirks):
    events = {}
    for el in dev_el.iter():
        name = _local(el.tag)
        if name in ("Event", "Entry"):
            try:
                p = _make_punch(dev, el, quirks, manual=(name == "Entry"))
            except ValueError as exc:
                dev.errors.append("%s: %s" % (el.get("id") or name, exc))
                continue
            dev.punches.append(p)
            if el.get("id"):
                events[el.get("id")] = p
        elif name == "Void":
            dev.voided.append(el.get("ref"))
        elif name == "Health":
            for key, value in el.attrib.items():
                dev.health[key] = value
    for ref in dev.voided:
        victim = events.get(ref)
        if victim is None:
            dev.errors.append("void of unknown event %s" % ref)
        else:
            dev.punches.remove(victim)
    return dev


def health_numbers(device):
    """Battery %, uptime minutes and reboot count from a device's Health element (None when absent)."""
    out = {}
    for key in ("battery", "uptime", "reboots"):
        value = device.health.get(key)
        out[key] = int(value) if value is not None and value.isdigit() else None
    return out


def build_export(devices, exported="2024-01-01T00:00:00Z"):
    """XML text from {device id: [Punch]} using the current (namespaced) layout. Bench rig only."""
    ET.register_namespace("", NAMESPACE)
    root = ET.Element("{%s}Export" % NAMESPACE, {"exported": exported})
    rev = dict((v, k) for k, v in TYPE_MAP.items() if k[0].islower())
    from paysuite.timeclock.base import split_stamp
    from paysuite.core.dates import day_text
    for ident in sorted(devices):
        dev = ET.SubElement(root, "{%s}Device" % NAMESPACE, {"id": ident, "fw": "6.0.3", "tzmode": "local"})
        events = ET.SubElement(dev, "{%s}Events" % NAMESPACE)
        for idx, p in enumerate(devices[ident], 1):
            day, hh, mm = split_stamp(p.stamp)
            ET.SubElement(events, "{%s}Event" % NAMESPACE, {
                "id": "e%d" % idx, "emp": p.employee, "type": rev[p.kind], "seq": str(p.seq or idx),
                "at": "%sT%02d:%02d:00Z" % (day_text(day), hh, mm)})
    return ET.tostring(root, encoding="unicode")
