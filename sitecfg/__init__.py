"""Per-site configuration (local agreements).

``profile(site)`` gives the module for a site code, or ``generic`` for a site without one. A site module
may state its night working times; each agreement wrote them its own way and ``night_band`` reads them.
"""

import importlib

_MODULES = {
    "MAN1": "man1",
    "MAN2": "man2",
    "BHM2": "bhm2",
    "LDS1": "lds1",
    "GLA1": "gla1",
    "BRS3": "brs3",
    "NCL1": "ncl1",
    "LON1": "lon1",
    "LON2": "lon2",
    "LHR": "lhr",
    "EDI1": "edi1",
}


def profile(site):
    name = _MODULES.get(site, "generic")
    return importlib.import_module("paysuite.sitecfg." + name)


def night_band(site, default_start, default_end):
    """(start, end) of night working at a site, minutes after midnight."""
    module = profile(site)
    if hasattr(module, "UNSOCIAL_FROM"):
        return module.UNSOCIAL_FROM, module.UNSOCIAL_TO
    if hasattr(module, "NIGHT_BEGINS"):
        return (module.NIGHT_BEGINS.hour * 60 + module.NIGHT_BEGINS.minute,
                module.NIGHT_ENDS.hour * 60 + module.NIGHT_ENDS.minute)
    if hasattr(module, "NIGHT_HOURS"):
        begin, end = module.NIGHT_HOURS
        return int(begin[:2]) * 60 + int(begin[3:]), int(end[:2]) * 60 + int(end[3:])
    if hasattr(module, "NIGHT_START_HOUR"):
        return module.NIGHT_START_HOUR * 60, module.NIGHT_END_HOUR * 60
    if hasattr(module, "NIGHT"):
        begin, end = module.NIGHT.split("-")
        return int(begin[:2]) * 60 + int(begin[2:]), int(end[:2]) * 60 + int(end[2:])
    return default_start, default_end
