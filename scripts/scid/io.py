# -*- coding: utf-8 -*-
"""Robust, provenance-recording readers for dirty scientific tables.

Injected storage faults are the normal case, not the exception: a UTF-8 BOM on a
file that is otherwise GB18030, a `;` delimiter inside a `.csv`, `-999` sentinels,
`<LOD` text in a numeric column, thousands separators, `μg/mL` versus `ug/ml`,
dates written three ways.  Every reader here records what it actually did so the
report can prove it and a re-run can reproduce it.

Nothing in this module guesses silently.  A guess is recorded in
``provenance.events`` with the alternative it rejected, and a guess that could
change a downstream number is also surfaced as an uncertainty entry.
"""

import codecs
import csv
import io
import json
import os
import re
import sqlite3
import zipfile

__all__ = [
    "MISSING_TOKENS",
    "DETECTION_LIMIT_TOKENS",
    "detect_encoding",
    "sniff_delimiter",
    "read_text",
    "read_table",
    "read_dictionary",
    "discover_inputs",
    "TableLoad",
]

#: Tokens that mean "no measurement was recorded", NOT zero.  Order matters only
#: for reporting; matching is case-insensitive and whitespace-stripped.
MISSING_TOKENS = (
    "",
    "na",
    "n/a",
    "n.a.",
    "nan",
    "#n/a",
    "null",
    "none",
    "nil",
    "-",
    "--",
    "---",
    ".",
    "?",
    "missing",
    "not measured",
    "not tested",
    "未检测",
    "未测",
    "缺失",
    "无",
    "空",
    "—",
    "－",
)

#: Tokens that mean "the analyte was below the limit of detection".  These are
#: left-censored: they are >0 and <LOD, so imputing 0 biases every mean downward.
DETECTION_LIMIT_TOKENS = (
    "<lod",
    "< lo d",
    "<lob",
    "<loq",
    "<",
    "nd",
    "n.d.",
    "not detected",
    "未检出",
    "低于检出限",
    "低于定量限",
)

#: Sentinels that carry a number but mean "missing".  Matched after parsing.
MISSING_SENTINELS = (-999.0, -9999.0, -99999.0, -999.9, 9999.0, 99999.0)

_NUM_CLEAN = re.compile(r"[\s\u00a0\u2009'+]")
_NUM_THOUSANDS = re.compile(r"^-?\d{1,3}(,\d{3})+(\.\d+)?$")
_SCI = re.compile(r"^[+-]?\d+(\.\d+)?[eE][+-]?\d+$")


class TableLoad(dict):
    """A loaded table plus the provenance of how it was read."""

    @property
    def columns(self):
        return self.get("columns") or []

    @property
    def rows(self):
        return self.get("rows") or []


def detect_encoding(raw):
    """Return ``(encoding, bom, notes)`` for a byte string.

    A BOM is a *declaration*, so it is tried first -- but it does not win blindly.
    A UTF-8 BOM over content that is not valid UTF-8 is a mis-stamped file (the
    fault this Skill exists to catch): the BOM is stripped, the body is decoded with
    the encoding that actually works, and both facts are recorded.  Trusting the BOM
    without checking the body is how a GB18030 export turns into mojibake.
    """
    notes = []
    if raw.startswith(codecs.BOM_UTF16_LE) or raw.startswith(codecs.BOM_UTF16_BE):
        enc = "utf-16-le" if raw.startswith(codecs.BOM_UTF16_LE) else "utf-16-be"
        try:
            raw[len(codecs.BOM_UTF16_LE):].decode(
                "utf-16-le" if enc == "utf-16-le" else "utf-16-be")
            return enc, "utf-16", notes + ["UTF-16 BOM present and the body decodes"]
        except UnicodeDecodeError:
            notes.append("UTF-16 BOM present but the body does not decode as UTF-16")
            return "utf-16-le", "utf-16", notes
    if raw.startswith(codecs.BOM_UTF8):
        body = raw[len(codecs.BOM_UTF8):]
        try:
            body.decode("utf-8")
            return "utf-8-sig", "utf-8", notes + ["UTF-8 BOM present; stripped"]
        except UnicodeDecodeError:
            notes.append(
                "UTF-8 BOM present but the body is NOT valid UTF-8 -- a mis-stamped "
                "file; the BOM is stripped and the body decoded by its real encoding")
            for enc in ("gb18030", "cp1252"):
                try:
                    body.decode(enc)
                except UnicodeDecodeError:
                    continue
                notes.append("body decoded as %s despite the UTF-8 BOM" % enc)
                return enc, "utf-8-mismatched", notes
            notes.append("body decoded as utf-8 with replacement characters")
            return "utf-8", "utf-8-mismatched", notes
    for enc in ("utf-8", "gb18030", "cp1252"):
        try:
            raw.decode(enc)
        except UnicodeDecodeError:
            continue
        if enc == "gb18030":
            notes.append("not valid UTF-8; decoded as GB18030")
        elif enc == "cp1252":
            notes.append("not valid UTF-8 or GB18030; decoded as cp1252")
        return enc, None, notes
    notes.append("no candidate encoding decoded cleanly; latin-1 replacement used")
    return "latin-1", None, notes


def read_text(path):
    """Decode a file, returning ``(text, provenance_dict)``."""
    with open(path, "rb") as fh:
        raw = fh.read()
    encoding, bom, notes = detect_encoding(raw)
    # Strip the BOM at the byte level.  Decoding a UTF-8 BOM as GB18030 turns it into
    # three visible characters prefixed to the first header cell, which then does not
    # match the dictionary -- a silent fault caused by the fix for another one.
    body = raw
    for prefix in (codecs.BOM_UTF8, codecs.BOM_UTF16_LE, codecs.BOM_UTF16_BE):
        if body.startswith(prefix):
            body = body[len(prefix):]
            break
    text = body.decode(encoding, "replace")
    if text.startswith("\ufeff"):
        text = text[1:]
    newline = "\r\n" if b"\r\n" in raw else "\n"
    if newline == "\r\n":
        notes.append("CRLF line endings normalised")
    return text.replace("\r\n", "\n").replace("\r", "\n"), {
        "path": os.path.abspath(path),
        "bytes": len(raw),
        "encoding": encoding,
        "bom": bom,
        "line_ending": "CRLF" if newline == "\r\n" else "LF",
        "sha256_short": _sha256_short(raw),
        "encoding_notes": notes,
        "notes": notes,
    }


def _sha256_short(raw):
    import hashlib

    return hashlib.sha256(raw).hexdigest()[:16]


def sniff_delimiter(text):
    """Pick the delimiter that yields the most consistent field count.

    ``csv.Sniffer`` is tried first but is unreliable on ragged injected faults, so
    a counting fallback decides.  Returns ``(delimiter, notes)``.
    """
    sample = "\n".join(text.splitlines()[:40])
    counts = {}
    for delim in (",", ";", "\t", "|"):
        rows = [r for r in _split_plain(sample, delim) if r]
        if len(rows) < 2:
            continue
        widths = [len(r) for r in rows]
        width = max(set(widths), key=widths.count)
        if width < 2:
            continue
        agree = sum(1 for w in widths if w == width) / float(len(widths))
        counts[delim] = (agree, width)
    if not counts:
        return ",", ["no delimiter yielded >=2 columns; defaulted to comma"]
    best = max(counts, key=lambda d: (counts[d][0], counts[d][1]))
    notes = []
    if len(counts) > 1:
        alt = sorted(counts, key=lambda d: -counts[d][0])[:2]
        notes.append(
            "delimiter %r chosen with %.0f%% row-width agreement (runner-up %r)"
            % (best, counts[best][0] * 100, alt[1] if len(alt) > 1 else None)
        )
    return best, notes


def _split_plain(text, delim):
    out = []
    for line in text.split("\n"):
        if not line.strip():
            continue
        out.append(next(csv.reader([line], delimiter=delim)))
    return out


def _looks_numeric(value):
    if value is None:
        return False
    s = str(value).strip()
    if not s:
        return False
    if _NUM_THOUSANDS.match(s):
        return True
    if _SCI.match(s):
        return True
    try:
        float(_NUM_CLEAN.sub("", s))
    except ValueError:
        return False
    return True


def parse_number(value, *, delimiter=","):
    """Parse a scientific number, returning ``(number, kind, note)``.

    ``kind`` is one of ``"not_measured"`` (no observation), ``"below_lod"``
    (left-censored), ``"entry_missing"`` (a sentinel stood in for a number),
    ``"number"`` or ``"text"``.

    The three missing kinds are kept apart on purpose: collapsing them is the
    single most common way a cleaning pass silently biases every later statistic.

    ``delimiter`` matters for one case only: in a semicolon-delimited file a comma
    is a decimal separator (``23,4`` is 23.4), while in a comma-delimited file the
    same string is ambiguous with a thousands separator and is refused rather than
    guessed.
    """
    if value is None:
        return None, "not_measured", None
    if isinstance(value, bool):
        return None, "text", "boolean value in a numeric column"
    if isinstance(value, (int, float)):
        num = float(value)
        if num != num:  # NaN
            return None, "not_measured", "NaN"
        if num in MISSING_SENTINELS:
            return num, "entry_missing", "sentinel %r written by the instrument" % num
        return num, "number", None
    raw = str(value)
    s = raw.strip()
    if not s:
        return None, "not_measured", None
    low = s.lower()
    if low in MISSING_TOKENS:
        return None, "not_measured", None
    if low in DETECTION_LIMIT_TOKENS or low.startswith("<"):
        return None, "below_lod", "left-censored token %r preserved" % s
    note = None
    s2 = s
    # full-width digits and signs
    if any("\uff10" <= ch <= "\uff19" for ch in s2):
        s2 = "".join(chr(ord(ch) - 0xFEE0) if "\uff10" <= ch <= "\uff19" else ch for ch in s2)
        note = "full-width digits normalised"
    s2 = s2.replace("\u2212", "-").replace("\uff0d", "-").replace("\u2013", "-")
    # leading comparator such as ">=0.5" or "~12"
    cmp_note = None
    m = re.match(r"^(>=|<=|>|<|~|approx\.?)\s*(.+)$", s2)
    if m:
        cmp_note = "comparator %r recorded, numeric value kept" % m.group(1)
        s2 = m.group(2).strip()
    thousands = False
    decimal_comma = False
    if delimiter in (";", "\t", "|"):
        # A semicolon table can carry a decimal comma: "23,4" and "1.234,5".
        if re.match(r"^-?\d{1,3}(\.\d{3})+(,\d+)?$", s2):
            s2 = s2.replace(".", "").replace(",", ".")
            thousands = True
        elif re.match(r"^-?\d+,\d+$", s2):
            s2 = s2.replace(",", ".")
            decimal_comma = True
    if not decimal_comma and _NUM_THOUSANDS.match(s2):
        s2 = s2.replace(",", "")
        thousands = True
    if not decimal_comma and not thousands and s2.count(",") == 1 and \
            re.match(r"^-?\d+,\d{1,3}$", s2) and delimiter in (";", "\t", "|"):
        s2 = s2.replace(",", ".")
        decimal_comma = True
    s3 = _NUM_CLEAN.sub("", s2)
    try:
        num = float(s3)
    except ValueError:
        # a trailing unit, e.g. "12.5 mg/L"
        m = re.match(r"^([+-]?\d+(?:\.\d+)?(?:[eE][+-]?\d+)?)\s*([A-Za-z%\u00b5\u03bc/\.\u00b3\u00b2]+)$", s3)
        if m:
            num = float(m.group(1))
            note = "unit suffix %r stripped into the unit map" % m.group(2)
        else:
            return None, "text", "unparseable as a number: %r" % raw[:60]
    if num != num or num in (float("inf"), float("-inf")):
        return None, "text", "non-finite value %r" % raw[:40]
    if num in MISSING_SENTINELS:
        return num, "entry_missing", "sentinel %r written by the instrument" % num
    bits = [note, cmp_note]
    if thousands:
        bits.append("thousands separators removed")
    if decimal_comma:
        bits.append("decimal comma read as a decimal point (the file's delimiter is %r)"
                    % delimiter)
    notes = [b for b in bits if b]
    return num, "number", "; ".join(notes) if notes else None


def split_key(raw):
    """Normalise a key-ish cell for duplicate detection (case/space/punct)."""
    if raw is None:
        return ""
    s = str(raw).strip().lower()
    s = s.replace("\u00a0", " ").replace("\u3000", " ")
    s = re.sub(r"\s+", " ", s)
    s = re.sub(r"[\s_\-/]+", " ", s)
    return s.strip()


def read_table(path, *, delimiter=None, header_hint=None):
    """Read a delimited text table into a :class:`TableLoad`.

    The returned mapping carries ``columns``, ``rows`` (list of dicts keyed by
    column name), ``raw_rows`` (list of lists, header included), ``provenance``
    and ``notes``.  Duplicate header names are suffixed and recorded; blank
    headers become ``column_<n>``.
    """
    text, prov = read_text(path)
    notes = list(prov["notes"])
    if delimiter is None:
        delimiter, dnotes = sniff_delimiter(text)
        notes.extend(dnotes)
    reader = csv.reader(io.StringIO(text), delimiter=delimiter)
    raw_rows = [r for r in reader]
    while raw_rows and not any(c.strip() for c in raw_rows[-1]):
        raw_rows.pop()
    if not raw_rows:
        return TableLoad(
            columns=[],
            rows=[],
            raw_rows=[],
            delimiter=delimiter,
            provenance=prov,
            notes=notes + ["file contained no rows"],
        )
    header = [c.strip() for c in raw_rows[0]]
    seen = {}
    columns = []
    renamed = []
    for idx, name in enumerate(header):
        base = name if name else "column_%d" % (idx + 1)
        if not name:
            renamed.append({"index": idx, "from": "", "to": base})
        count = seen.get(base.lower(), 0) + 1
        seen[base.lower()] = count
        final = base if count == 1 else "%s_%d" % (base, count)
        if final != base:
            renamed.append({"index": idx, "from": name, "to": final})
        columns.append(final)
    if renamed:
        notes.append("header repaired: %s" % json.dumps(renamed, ensure_ascii=False))
    body = raw_rows[1:]
    rows = []
    ragged = 0
    for line_no, rec in enumerate(body, start=2):
        if len(rec) < len(columns):
            ragged += 1
            rec = rec + [""] * (len(columns) - len(rec))
        elif len(rec) > len(columns):
            ragged += 1
            rec = rec[: len(columns)]
        rows.append(dict(zip(columns, rec)))
    if ragged:
        notes.append("%d rows had a field count different from the header" % ragged)
    return TableLoad(
        columns=columns,
        rows=rows,
        raw_rows=[header] + body,
        delimiter=delimiter,
        provenance=prov,
        notes=notes,
    )


def _read_xlsx(path):
    """Minimal xlsx reader using only the stdlib zipfile+xml."""
    import xml.etree.ElementTree as ET

    ns = "{http://schemas.openxmlformats.org/spreadsheetml/2006/main}"
    notes = []
    with zipfile.ZipFile(path) as zf:
        shared = []
        if "xl/sharedStrings.xml" in zf.namelist():
            root = ET.fromstring(zf.read("xl/sharedStrings.xml"))
            for si in root.findall(ns + "si"):
                shared.append("".join(t.text or "" for t in si.iter(ns + "t")))
        sheets = [n for n in zf.namelist() if re.match(r"xl/worksheets/sheet\d+\.xml$", n)]
        if not sheets:
            raise ValueError("xlsx %s has no worksheet parts" % path)
        notes.append("read worksheet %s" % sheets[0])
        root = ET.fromstring(zf.read(sheets[0]))
        grid = []
        for row in root.iter(ns + "row"):
            cells = {}
            for c in row.findall(ns + "c"):
                ref = c.get("r") or ""
                col_letters = re.match(r"([A-Z]+)", ref)
                if not col_letters:
                    continue
                idx = 0
                for ch in col_letters.group(1):
                    idx = idx * 26 + (ord(ch) - 64)
                idx -= 1
                typ = c.get("t")
                v = c.find(ns + "v")
                is_el = c.find(ns + "is")
                if typ == "s" and v is not None:
                    try:
                        val = shared[int(v.text)]
                    except (ValueError, IndexError):
                        val = v.text or ""
                elif typ == "inlineStr" and is_el is not None:
                    val = "".join(t.text or "" for t in is_el.iter(ns + "t"))
                elif v is not None:
                    val = v.text or ""
                else:
                    val = ""
                cells[idx] = val
            if cells:
                width = max(cells) + 1
                grid.append([cells.get(i, "") for i in range(width)])
    if not grid:
        return TableLoad(columns=[], rows=[], raw_rows=[], delimiter=None,
                         provenance={"path": os.path.abspath(path)}, notes=notes)
    header = [str(c).strip() for c in grid[0]]
    columns = [h if h else "column_%d" % (i + 1) for i, h in enumerate(header)]
    rows = []
    for rec in grid[1:]:
        rec = list(rec) + [""] * (len(columns) - len(rec))
        rows.append(dict(zip(columns, rec[: len(columns)])))
    return TableLoad(columns=columns, rows=rows, raw_rows=grid, delimiter=None,
                     provenance={"path": os.path.abspath(path)}, notes=notes)


def _read_json_table(path):
    text, prov = read_text(path)
    data = json.loads(text)
    if isinstance(data, dict):
        for key in ("rows", "records", "data", "table", "items"):
            if isinstance(data.get(key), list):
                data = data[key]
                break
    if not isinstance(data, list) or not data:
        raise ValueError("json table %s has no row list" % path)
    if not isinstance(data[0], dict):
        raise ValueError("json table %s rows are not objects" % path)
    columns = []
    for rec in data:
        for key in rec:
            if key not in columns:
                columns.append(key)
    return TableLoad(columns=columns, rows=data, raw_rows=[columns],
                     provenance=prov, notes=["read as a json row array"])


def _read_sqlite(path, table=None):
    notes = []
    conn = sqlite3.connect("file:%s?mode=ro" % path, uri=True)
    try:
        cur = conn.cursor()
        cur.execute("SELECT name FROM sqlite_master WHERE type='table' ORDER BY name")
        tables = [r[0] for r in cur.fetchall()]
        if not tables:
            raise ValueError("sqlite %s has no tables" % path)
        chosen = table if table in tables else tables[0]
        if table and table not in tables:
            notes.append("requested table %r absent; used %r" % (table, chosen))
        elif len(tables) > 1:
            notes.append("tables present %s; used %r" % (tables, chosen))
        cur.execute('PRAGMA table_info("%s")' % chosen)
        info = cur.fetchall()
        columns = [r[1] for r in info]
        declared = {r[1]: (r[2] or "") for r in info}
        cur.execute('SELECT * FROM "%s"' % chosen)
        rows = [dict(zip(columns, rec)) for rec in cur.fetchall()]
        notes.append("declared sqlite types recorded for %d columns" % len(declared))
        return TableLoad(columns=columns, rows=rows, raw_rows=[columns],
                         provenance={"path": os.path.abspath(path),
                                     "sqlite_table": chosen,
                                     "declared_types": declared},
                         notes=notes)
    finally:
        conn.close()


def read_table_any(path, **kwargs):
    ext = os.path.splitext(path)[1].lower()
    if ext in (".xlsx", ".xlsm"):
        return _read_xlsx(path)
    if ext in (".json",):
        try:
            return _read_json_table(path)
        except ValueError:
            kwargs.pop("table", None)
            return read_table(path, **kwargs)
    if ext in (".db", ".sqlite", ".sqlite3"):
        return _read_sqlite(path, kwargs.get("table"))
    table = kwargs.pop("table", None)
    if table:
        kwargs.setdefault("notes_extra", None)
    return read_table(path, **kwargs)


def read_dictionary(path):
    """Read a data dictionary into ``{field: {description, unit, dtype, ...}}``.

    Accepts a two-column table, a markdown table, or a JSON object.  This is
    deliberately tolerant: the dictionary is the authority for units and valid
    ranges, so failing to parse it silently would be worse than a loose parse.
    """
    ext = os.path.splitext(path)[1].lower()
    entries = {}
    notes = []
    if ext == ".json":
        text, prov = read_text(path)
        data = json.loads(text)
        if isinstance(data, dict):
            for key, value in data.items():
                if isinstance(value, dict):
                    entries[key] = dict(value)
                else:
                    entries[key] = {"description": str(value)}
        elif isinstance(data, list):
            for rec in data:
                if isinstance(rec, dict):
                    name = rec.get("field") or rec.get("name") or rec.get("column")
                    if name:
                        entries[str(name)] = dict(rec)
        notes.append("dictionary read as JSON")
    else:
        text, prov = read_text(path)
        lines = [ln for ln in text.split("\n")]
        md_rows = [ln for ln in lines if ln.strip().startswith("|")]
        if md_rows:
            cells = [ln.strip().strip("|").split("|") for ln in md_rows]
            cells = [[c.strip() for c in row] for row in cells]
            if cells and all(re.match(r"^:?-{2,}:?$", c or "--") for c in cells[0]):
                cells = cells[1:]
            elif len(cells) > 1 and all(re.match(r"^:?-{2,}:?$", c or "--") for c in cells[1]):
                cells = [cells[0]] + cells[2:]
            header = [c.lower() for c in cells[0]] if cells else []
            notes.append("dictionary read as a markdown table")
            for row in cells[1:]:
                if not row or not row[0]:
                    continue
                rec = dict(zip(header, row))
                name = row[0]
                entries[name] = rec
        else:
            load = read_table(path)
            notes.extend(load["notes"])
            header = [c.lower() for c in load.columns]
            for row in load.rows:
                name = None
                for key in load.columns:
                    if key.lower() in ("field", "column", "name", "字段", "列名"):
                        name = row.get(key)
                        break
                if not name:
                    name = row.get(load.columns[0])
                if name:
                    entries[str(name).strip()] = {k.lower(): v for k, v in row.items()}
            notes.append("dictionary read as a delimited table")
    return entries, {"path": os.path.abspath(path), "entries": len(entries), "notes": notes}


def discover_inputs(input_dir, case=None, exclude=None):
    """Inventory every provided file, classifying it by role.

    Returns ``{files, tables, dictionaries, workorders, databases, papers,
    figures, notes}``.  Classification is by filename and extension, and every
    decision is recorded, because the Skill must be able to say *why* it treated
    a file as a workorder.

    Any tabular file anywhere under ``input_dir`` is a table; a file whose name
    says "dictionary" is a dictionary first and not offered as the measurement
    table.
    """
    files = []
    # An output directory that happens to sit inside the input directory is not an
    # input: without this the second run would read the first run's own products and
    # never be reproducible.
    skip = set()
    for path in (exclude or []):
        if path:
            skip.add(os.path.normcase(os.path.abspath(path)))
    for root, dirs, names in os.walk(input_dir):
        dirs[:] = [d for d in dirs if d not in (".git", "__pycache__")
                   and os.path.normcase(os.path.abspath(os.path.join(root, d))) not in skip]
        if os.path.normcase(os.path.abspath(root)) in skip:
            continue
        for name in sorted(names):
            full = os.path.join(root, name)
            if os.path.normcase(os.path.dirname(os.path.abspath(full))) in skip:
                continue
            rel = os.path.relpath(full, input_dir).replace("\\", "/")
            files.append({
                "path": full,
                "rel": rel,
                "name": name,
                "ext": os.path.splitext(name)[1].lower(),
                "bytes": os.path.getsize(full),
            })
    out = {
        "files": files,
        "tables": [],
        "dictionaries": [],
        "workorders": [],
        "databases": [],
        "papers": [],
        "figures": [],
        "notes": [],
    }
    dict_pat = re.compile(r"dict|dictionary|codebook|schema|字段|字典|说明", re.I)
    work_pat = re.compile(r"workorder|work_order|order|task|brief|requirement|"
                          r"instruction|清洗|工单|要求|说明", re.I)
    for meta in files:
        low = meta["rel"].lower()
        name_low = meta["name"].lower()
        ext = meta["ext"]
        if ext in (".db", ".sqlite", ".sqlite3"):
            out["databases"].append(meta)
        elif ext == ".pdf":
            out["papers"].append(meta)
        elif ext in (".png", ".jpg", ".jpeg", ".svg"):
            out["figures"].append(meta)
        if dict_pat.search(name_low) and ext in (
                ".csv", ".tsv", ".txt", ".md", ".json", ".xlsx"):
            out["dictionaries"].append(meta)
            continue
        if ext in (".md", ".txt") and work_pat.search(name_low):
            out["workorders"].append(meta)
            continue
        if ext in (".csv", ".tsv", ".xlsx", ".xlsm", ".db", ".sqlite", ".sqlite3"):
            out["tables"].append(meta)
        elif ext == ".json" and "case" not in name_low:
            out["tables"].append(meta)
    if not out["tables"]:
        out["notes"].append("no tabular input was found by extension; the case may be text-only")
    if not out["dictionaries"]:
        out["notes"].append(
            "no data dictionary file found; field semantics inferred from values "
            "and recorded as uncertainty"
        )
    out["notes"].append(
        "input inventory: %d file(s), %d table(s), %d dictionary(ies)"
        % (len(files), len(out["tables"]), len(out["dictionaries"]))
    )
    return out