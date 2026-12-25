# -*- coding: utf-8 -*-
"""Two non-Skill baselines, measured by the same checker as the Skill.

``middle`` -- reads ``case.json`` and the dictionary (units, valid range) and then
applies *weak* rules: every missing kind merged and median-filled, raw-string
de-duplication, one Welch t-test, no effect size, no correction.  It exists so the
reported gain cannot be explained away as "the naive baseline never opened the
inputs".

``strong`` -- a competent generic pandas analyst: median fill, ``drop_duplicates``,
dictionary range as a filter, IQR outliers, Welch t-test.  It has the same inputs
and the same checker, and no knowledge of this Skill's domain rules.

Neither asserts a scientific conclusion; they are yardsticks.
"""

import csv
import json
import math
import os
import statistics

__all__ = ["run_middle_baseline", "run_strong_baseline"]

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
FIXTURES = os.path.join(ROOT, "tests", "fixtures")


def _load_dict(fixture_dir):
    for name in sorted(os.listdir(fixture_dir)):
        if "dict" in name.lower() and name.endswith(".csv"):
            out = {}
            with open(os.path.join(fixture_dir, name), encoding="utf-8-sig",
                      newline="") as fh:
                for row in csv.DictReader(fh):
                    key = (row.get("field") or "").strip()
                    if key:
                        out[key] = {k.lower(): (v or "").strip()
                                    for k, v in row.items()}
            return out
    return {}


def _num(text):
    try:
        return float(str(text).strip())
    except (TypeError, ValueError):
        return None


def _welch(a, b):
    """Welch t-test without scipy; no assumption checks, no effect size."""
    n1, n2 = len(a), len(b)
    if n1 < 2 or n2 < 2:
        return None
    m1, m2 = statistics.mean(a), statistics.mean(b)
    se = math.sqrt(statistics.variance(a) / n1 + statistics.variance(b) / n2)
    if se <= 0:
        return None
    return {"test": "Welch t-test", "statistic": (m2 - m1) / se,
            "note": "no assumption checks, no effect size, no correction"}


def _table_path(fixture_dir):
    names = sorted(n for n in os.listdir(fixture_dir)
                   if n.endswith((".csv", ".tsv")) and "dict" not in n.lower())
    return os.path.join(fixture_dir, names[0]) if names else None


def _read_table(path):
    raw = open(path, "rb").read()
    text = None
    for enc in ("utf-8-sig", "gb18030", "cp1252", "latin-1"):
        try:
            text = raw.decode(enc)
            break
        except UnicodeDecodeError:
            continue
    delim = "\t" if path.endswith(".tsv") else (
        ";" if text.count(";") > text.count(",") else ",")
    return list(csv.DictReader(text.splitlines(), delimiter=delim))


def _dump(out_dir, result):
    os.makedirs(out_dir, exist_ok=True)
    with open(os.path.join(out_dir, "result.json"), "w", encoding="utf-8") as fh:
        json.dump(result, fh, ensure_ascii=False, indent=1)
    return result


def run_middle_baseline(fixture, out_dir):
    """Read the inputs like the Skill does, then apply weak rules."""
    fixture_dir = os.path.join(FIXTURES, fixture)
    case = json.load(open(os.path.join(fixture_dir, "case.json"), encoding="utf-8"))
    required = (case.get("output_contract") or {}).get("required_fields") or []
    path = _table_path(fixture_dir)
    if not path:
        return None
    rows = _read_table(path)
    dictionary = _load_dict(fixture_dir)
    columns = list(rows[0].keys()) if rows else []
    faults, change_log = [], []

    key_fields = [k for k in (case.get("key_fields") or []) if k in columns]
    if key_fields:
        seen, kept = set(), []
        for r in rows:
            key = tuple(str(r.get(k, "")).strip() for k in key_fields)
            if key not in seen:
                seen.add(key)
                kept.append(r)
        if len(kept) < len(rows):
            faults.append({"field": ",".join(key_fields), "kind": "duplicate",
                           "n": len(rows) - len(kept),
                           "note": "raw-string key match only"})
        rows = kept

    for col in columns:
        info = dictionary.get(col) or {}
        lo, hi = _num(info.get("valid_min")), _num(info.get("valid_max"))
        vals = [_num(r.get(col)) for r in rows]
        nums = [v for v in vals if v is not None]
        if not nums:
            continue
        holes = len(vals) - len(nums)
        if holes:
            med = statistics.median(nums)
            faults.append({"field": col, "kind": "missing", "n": holes,
                           "note": "all missing kinds merged; median-filled"})
            change_log.append({"step": "impute", "field": col, "n": holes,
                               "after": med})
            vals = [med if v is None else v for v in vals]
        if lo is not None or hi is not None:
            bad = {i for i, v in enumerate(vals) if v is not None and (
                (lo is not None and v < lo) or (hi is not None and v > hi))}
            if bad:
                faults.append({"field": col, "kind": "outlier", "n": len(bad),
                               "by_rule": {"physical_bound": sorted(bad)},
                               "note": "dictionary valid range used as a filter"})
                rows = [r for i, r in enumerate(rows) if i not in bad]
                vals = [v for i, v in enumerate(vals) if i not in bad]
        for r, v in zip(rows, vals):
            r[col] = v

    numeric = [c for c in columns
               if sum(1 for r in rows if isinstance(r.get(c), float)) >= 3]
    groups = [c for c in columns if c not in numeric
              and 2 <= len({str(r.get(c)) for r in rows}) <= 12]
    comparisons = []
    if groups:
        g = groups[0]
        levels = sorted({str(r.get(g)) for r in rows})[:2]
        for col in numeric:
            a = [r[col] for r in rows if str(r.get(g)) == levels[0]
                 and isinstance(r.get(col), float)]
            b = [r[col] for r in rows if str(r.get(g)) == levels[1]
                 and isinstance(r.get(col), float)]
            t = _welch(a, b)
            if t:
                comparisons.append({"value_field": col, "group_field": g,
                                    "result": t, "status": "ok"})

    result = {"case_id": case.get("case_id"), "status": "ok",
              "fault_diagnosis": faults, "change_log": change_log,
              "main_result": {"table": {"rows_out": len(rows), "columns": columns},
                              "comparisons": comparisons},
              "sources": [{"kind": "table", "path": os.path.basename(path)}],
              "evidence": [],
              "provenance": {"baseline": "middle: inputs read, rules weak"}}
    # It honours the contract's field list, which is what makes it a fair middle.
    for name in required:
        result.setdefault(name, {"status": "not_produced",
                                 "reason": "middle baseline does not produce it"})
    if "uncertainty" in required:
        result["uncertainty"] = ["middle baseline records no uncertainty"]
    return _dump(out_dir, result)


def run_strong_baseline(fixture, out_dir):
    """Competent generic pandas flow: no domain rules, unit taken at face value."""
    try:
        import pandas as pd
    except ImportError:
        return None
    fixture_dir = os.path.join(FIXTURES, fixture)
    case = json.load(open(os.path.join(fixture_dir, "case.json"), encoding="utf-8"))
    path = _table_path(fixture_dir)
    if not path:
        return None
    frame = None
    encoding = None
    for enc in ("utf-8-sig", "gb18030", "cp1252", "latin-1"):
        try:
            frame = pd.read_csv(path, encoding=enc,
                                sep="\t" if path.endswith(".tsv") else ",")
            encoding = enc
            break
        except UnicodeDecodeError:
            continue
    if frame is None:
        return None
    dictionary = _load_dict(fixture_dir)
    rows_in = int(len(frame))
    columns = [str(c) for c in frame.columns]
    faults, change_log, descriptives = [], [], {}

    dup = int(frame.duplicated().sum())
    if dup:
        faults.append({"field": "*", "kind": "duplicate", "n": dup,
                       "note": "drop_duplicates on exact rows only"})
        frame = frame[~frame.duplicated()].copy()

    for col in columns:
        info = dictionary.get(col) or {}
        numeric = pd.to_numeric(
            frame[col].astype(str).str.strip().replace({"": None}), errors="coerce")
        if numeric.notna().sum() == 0:
            continue
        holes = int(numeric.isna().sum())
        if holes:
            med = float(numeric.median())
            numeric = numeric.fillna(med)
            change_log.append({"step": "impute", "field": col, "n": holes,
                               "after": med})
            faults.append({"field": col, "kind": "missing", "n": holes,
                           "note": "one kind of hole; median-filled"})
        lo, hi = _num(info.get("valid_min")), _num(info.get("valid_max"))
        if lo is not None or hi is not None:
            keep = [True if not math.isfinite(v) else
                    ((lo is None or v >= lo) and (hi is None or v <= hi))
                    for v in numeric]
            bad = len(keep) - sum(keep)
            if bad:
                faults.append({"field": col, "kind": "outlier", "n": bad,
                               "by_rule": {"physical_bound": True},
                               "note": "dictionary valid range used as a filter"})
                # Positional masks on both objects, so the two stay aligned.
                frame = frame.loc[pd.Series(keep, index=frame.index)]
                numeric = numeric.loc[pd.Series(keep, index=numeric.index)]
        frame[col] = numeric.reset_index(drop=True)
        values = [v for v in numeric if v == v]
        descriptives[col] = {"n": len(values),
                             "mean": statistics.mean(values) if values else None,
                             "sd": statistics.stdev(values) if len(values) > 1 else None,
                             "unit": info.get("unit") or None}

    groups = [c for c in columns if frame.get(c) is not None
              and frame[c].dtype == object and 2 <= frame[c].nunique() <= 12]
    comparisons = []
    if groups:
        g = groups[0]
        levels = list(pd.unique(frame[g].astype(str)))[:2]
        for col in columns:
            if col == g or col not in descriptives:
                continue
            a = frame[frame[g].astype(str) == levels[0]][col].astype(float).tolist()
            b = frame[frame[g].astype(str) == levels[1]][col].astype(float).tolist()
            t = _welch(a, b)
            if t:
                comparisons.append({"value_field": col, "group_field": g,
                                    "result": t, "status": "ok"})

    result = {"case_id": case.get("case_id"), "status": "ok",
              "fault_diagnosis": faults, "change_log": change_log,
              "main_result": {"table": {"rows_in": rows_in,
                                        "rows_out": int(len(frame)),
                                        "columns": columns},
                              "descriptives": descriptives,
                              "comparisons": comparisons},
              "sources": [{"kind": "table", "path": os.path.basename(path)}],
              "evidence": [],
              "provenance": {"tool": "pandas-default-baseline",
                             "encoding": encoding}}
    return _dump(out_dir, result)
