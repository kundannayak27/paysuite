"""export group: registers to CSV or JSON.

    export datasets
    export run NAME [--format csv|json|tsv] [--out PATH] [--include-retired]
    export ytd YEAR [--format csv|json] [--out PATH]
    export all --dir DIR [--format csv|json]

Without --out the data goes to standard output.  CSV settings (delimiter, CRLF line ends, a byte
order mark for the spreadsheet people, money as pence or pounds) come from the [export] section of the
config file.
"""

import json
import os

from paysuite.admin import tablefmt
from paysuite.admin.cmd_inspect import read_ytd, ytd_path
from paysuite.admin.context import AdminError, EXIT_BAD, EXIT_OK
from paysuite.core import dates

FORMATS = ("csv", "json", "tsv")

BOM = "\ufeff"


# ---- dataset definitions: name -> (columns, money columns, function(ctx, include_retired) -> rows) --

def _sites(ctx, retired):
    reg = ctx.store.load("sites")
    for code in sorted(reg):
        rec = reg[code]
        if not retired and not rec.get("active", True):
            continue
        yield [code, rec["name"], rec.get("region", ""), rec.get("allowance", 0),
               "Y" if rec.get("active", True) else "N"]


def _costcentres(ctx, retired):
    reg = ctx.store.load("costcentres")
    for code in sorted(reg):
        rec = reg[code]
        if not retired and rec.get("status") == "closed":
            continue
        yield [code, rec["name"], rec.get("status", "open"), rec.get("owner", "")]


def _grades(ctx, retired):
    reg = ctx.store.load("grades")
    for code in sorted(reg):
        rec = reg[code]
        night = rec.get("night_pct")
        yield [code, rec.get("name", ""), rec["rate"], "" if night is None else night,
               "Y" if rec.get("ot_exempt") else "N"]


def _users(ctx, retired):
    reg = ctx.store.load("users")
    for login in sorted(reg):
        rec = reg[login]
        if not retired and not rec.get("active", True):
            continue
        yield [login, rec.get("name", ""), rec.get("role", ""), " ".join(rec.get("sites") or []),
               "Y" if rec.get("active", True) else "N"]


def _payruns(ctx, retired):
    for rec in sorted(ctx.store.load("payruns"), key=lambda r: r["start"]):
        if not retired and rec["status"] == "cancelled":
            continue
        yield [rec["id"], dates.day_text(rec["start"]), dates.day_text(rec["start"] + 13), rec["status"],
               " ".join(rec.get("sites") or [])]


def _reruns(ctx, retired):
    for rec in sorted(ctx.store.load("reruns"), key=lambda r: r["id"]):
        if not retired and rec["status"] in ("withdrawn", "rejected"):
            continue
        yield [rec["id"], rec["payrun"], rec.get("employee") or "", rec["category"], rec["requested_by"],
               rec["requested"], rec["status"]]


DATASETS = {
    "sites": (["code", "name", "region", "allowance", "active"], (3,), _sites),
    "costcentres": (["code", "description", "status", "owner"], (), _costcentres),
    "grades": (["grade", "description", "rate", "night_pct", "ot_exempt"], (2,), _grades),
    "users": (["login", "name", "role", "sites", "enabled"], (), _users),
    "payruns": (["id", "start", "end", "status", "sites"], (), _payruns),
    "reruns": (["id", "payrun", "employee", "category", "requested_by", "requested", "status"], (), _reruns),
}


def register(sub):
    grp = sub.add_parser("export", help="write registers out as CSV or JSON")
    gsub = grp.add_subparsers(dest="command", metavar="command")
    gsub.required = True

    p = gsub.add_parser("datasets")
    p.set_defaults(func=x_datasets, action="export.datasets", reads=True)

    p = gsub.add_parser("run")
    p.add_argument("name", choices=sorted(DATASETS))
    p.add_argument("--format", choices=FORMATS, default="csv")
    p.add_argument("--out")
    p.add_argument("--include-retired", action="store_true")
    p.set_defaults(func=x_run, action="export.run", reads=True)

    p = gsub.add_parser("ytd")
    p.add_argument("year")
    p.add_argument("--format", choices=("csv", "json"), default="csv")
    p.add_argument("--out")
    p.set_defaults(func=x_ytd, action="export.ytd", reads=True)

    p = gsub.add_parser("all")
    p.add_argument("--dir", required=True)
    p.add_argument("--format", choices=FORMATS, default="csv")
    p.set_defaults(func=x_all, action="export.all", reads=True)


def money_cell(pence, mode):
    if pence is None or pence == "":
        return ""
    if mode == "pounds":
        return tablefmt.money_text(int(pence))
    return str(int(pence))


def prepare(ctx, name, retired):
    """(columns, rows as lists of text) for a dataset, money columns formatted per the config."""
    columns, money_cols, fn = DATASETS[name]
    mode = ctx.config.get("export", "money_as")
    out = []
    for row in fn(ctx, retired):
        cells = []
        for i, value in enumerate(row):
            if i in money_cols:
                cells.append(money_cell(value, mode))
            else:
                cells.append("" if value is None else str(value))
        out.append(cells)
    return columns, out


def csv_text(columns, rows, delimiter, crlf, bom):
    eol = "\r\n" if crlf else "\n"
    lines = [delimiter.join(tablefmt.csv_field(c, delimiter) for c in columns)]
    for row in rows:
        lines.append(delimiter.join(tablefmt.csv_field(c, delimiter) for c in row))
    text = eol.join(lines) + eol
    if bom:
        text = BOM + text
    return text


def json_text(columns, rows):
    records = []
    for row in rows:
        records.append(dict(zip(columns, row)))
    return json.dumps(records, indent=1, sort_keys=False) + "\n"


def tsv_text(columns, rows):
    lines = ["\t".join(columns)]
    for row in rows:
        lines.append("\t".join(c.replace("\t", " ") for c in row))
    return "\n".join(lines) + "\n"


def render_dataset(ctx, columns, rows, fmt):
    if fmt == "json":
        return json_text(columns, rows)
    if fmt == "tsv":
        return tsv_text(columns, rows)
    return csv_text(columns, rows, ctx.config.get("export", "delimiter"),
                    ctx.config.getbool("export", "crlf", True), ctx.config.getbool("export", "bom", False))


def _emit(ctx, text, out):
    if not out:
        # standard output: strip a BOM, nobody wants it on a terminal
        ctx.out.write(text.lstrip(BOM))
        return
    folder = os.path.dirname(out)
    if folder and not os.path.isdir(folder):
        raise AdminError("folder %s does not exist" % folder)
    with open(out, "w", encoding="utf-8", newline="") as handle:
        handle.write(text)
    ctx.say("wrote %s (%d bytes)" % (out, len(text.encode("utf-8"))))


def x_datasets(args, ctx):
    rows = []
    for name in sorted(DATASETS):
        columns, _, _ = DATASETS[name]
        rows.append((name, ",".join(columns)))
    ctx.table(["Dataset", "Columns"], rows)
    return EXIT_OK


def x_run(args, ctx):
    columns, rows = prepare(ctx, args.name, args.include_retired)
    text = render_dataset(ctx, columns, rows, args.format)
    _emit(ctx, text, args.out)
    if args.out:
        ctx.say("%s exported" % tablefmt.plural(len(rows), "row"))
    return EXIT_OK


def x_ytd(args, ctx):
    path = ytd_path(ctx, args.year)
    data, problems = read_ytd(path)
    if problems:
        raise AdminError("%s has %s; run 'inspect check %s' first" % (
            os.path.basename(path), tablefmt.plural(len(problems), "problem"), args.year))
    mode = ctx.config.get("export", "money_as")
    columns = ["employee", "gross", "pension", "tax", "ni", "periods"]
    rows = []
    for rec in data:
        rows.append([rec["employee"]] + [money_cell(rec[k], mode) for k in columns[1:5]] + [str(rec["periods"])])
    _emit(ctx, render_dataset(ctx, columns, rows, args.format), args.out)
    return EXIT_OK


def x_all(args, ctx):
    if not os.path.isdir(args.dir):
        raise AdminError("folder %s does not exist" % args.dir, EXIT_BAD)
    count = 0
    for name in sorted(DATASETS):
        columns, rows = prepare(ctx, name, False)
        target = os.path.join(args.dir, "%s.%s" % (name, args.format))
        _emit(ctx, render_dataset(ctx, columns, rows, args.format), target)
        count += 1
    ctx.say("%s written" % tablefmt.plural(count, "file"))
    return EXIT_OK


# ---------------------------------------------------------------------------------------------
# DEPRECATED: fixed-width layout the 2019 finance import wanted.  Finance moved to CSV in 2021 but
# one report still calls fixed_width_sites().  Do not use for anything new.
# ---------------------------------------------------------------------------------------------

def fixed_width_sites(sites):
    lines = []
    for code in sorted(sites):
        rec = sites[code]
        lines.append("%-6s%-30s%-12s%06d" % (code, rec["name"][:30], rec.get("region", "")[:12],
                                          rec.get("allowance", 0)))
    return lines
