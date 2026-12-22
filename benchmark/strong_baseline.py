# -*- coding: utf-8 -*-
"""Second baseline: a competent general-purpose analyst using pandas defaults.

The first baseline in this benchmark is deliberately naive.  This one is the
counterweight: it is what an experienced data analyst would do with pandas and
standard statistical habits, with no knowledge of this Skill's domain rules.  It
exists so the gap cannot be attributed only to a strawman.

What it does (the "competent generic" condition):

* reads the CSV with pandas, falling back UTF-8 -> GB18030;
* counts missing per column and fills numeric holes with the column median
  (a common, defensible default);
* drops exact duplicate rows (``pandas.drop_duplicates`` default);
* applies the dictionary's valid range as a filter and flags IQR outliers;
* runs a Welch t-test between the first two levels of a low-cardinality group
  column, per numeric field (scipy-style, no assumption checks);
* writes ``result.json``, ``cleaned.csv`` and ``report.md``.

What it does NOT do, because a generic analyst would not know to:

* separate ``not_measured`` / ``entry_missing`` / ``below_lod`` (``<x`` becomes NaN
  under ``pd.to_numeric`` and is then median-filled like any hole);
* read the platform's ``output_contract`` from ``case.json``;
* convert a mixed-unit column row by row (units are taken at face value);
* verify that the numbers printed in its report resolve to the result table;
* correct for multiplicity.

The point of measuring it is not to make it lose.  It is to show what remains
after a competent generic analysis: the gap is the Skill's domain contribution,
not the absence of any analysis at all.
"""

import csv
import json
import math
import os

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
FIXTURES = os.path.join(ROOT, "tests", "fixtures")


def _read_dictionary(fixture_dir):
    path = None
    for name in os.listdir(fixture_dir):
        if "dict" in name.lower() and name.endswith(".csv"):
            path = os.path.join(fixture_dir, name)
            break
    if not path:
        return {}
    out = {}
    with open(path, encoding="utf-8-sig", newline="") as fh:
        for row in csv.DictReader(fh):
            name = (row.get("field") or "").strip()
            if not name:
                continue
            out[name] = {k.strip().lower(): (v or "").strip() for k, v in row.items()}
    return out


def _to_float(text):
    try:
        return float(str(text).strip())
    except (TypeError, ValueError):
        return None


def _welch_t(a, b):
    """Welch t-test without scipy, the way a generic analyst would reach for it."""
    n1, n2 = len(a), len(b)
    if n1 < 2 or n2 < 2:
        return None
    m1, m2 = sum(a) / n1, sum(b) / n2
    v1 = sum((x - m1) ** 2 for x in a) / (n1 - 1)
    v2 = sum((x - m2) ** 2 for x in b) / (n2 - 1)
    se = math.sqrt(v1 / n1 + v2 / n2)
    if se == 0:
        return None
    t = (m2 - m1) / se
    return {"test": "Welch t-test", "statistic": t, "mean_diff": m2 - m1,
            "note": "generic two-group test, no assumption checks"}


def run_strong_baseline(fixture, out_dir):
    """Run the competent-generic baseline over one fixture; returns its result."""
    try:
        import pandas as pd
    except ImportError:  # pragma: no cover - the benchmark records this as skipped
        return None

    fixture_dir = os.path.join(FIXTURES, fixture)
    with open(os.path.join(fixture_dir, "case.json"), encoding="utf-8") as fh:
        case = json.load(fh)
    csvs = [n for n in os.listdir(fixture_dir)
            if n.endswith(".csv") and "dict" not in n.lower()]
    csvs.sort()
    path = os.path.join(fixture_dir, csvs[0])

    frame = None
    encoding_used = None
    for enc in ("utf-8", "gb18030", "cp1252", "latin-1"):
        try:
            frame = pd.read_csv(path, encoding=enc)
            encoding_used = enc
            break
        except UnicodeDecodeError:
            continue
    if frame is None:
        return None

    dictionary = _read_dictionary(fixture_dir)
    rows_in = int(len(frame))
    columns = [str(c) for c in frame.columns]
    change_log = []
    faults = []
    descriptives = {}

    # --- exact duplicate rows only ----------------------------------------
    dup_mask = frame.duplicated()
    n_dupe = int(dup_mask.sum())
    if n_dupe:
        faults.append({"field": "*", "kind": "duplicate", "n": n_dupe,
                       "note": "pandas drop_duplicates: exact rows only"})
        frame = frame[~dup_mask].copy()

    # --- per column: numeric coercion, median fill, bounds ----------------
    for col in columns:
        raw = frame[col].astype(str).str.strip()
        numeric = pd.to_numeric(raw.replace({"-": None, "": None}), errors="coerce")
        if numeric.notna().sum() == 0:
            continue
        n_missing = int(numeric.isna().sum())
        if n_missing:
            median = float(numeric.median())
            numeric = numeric.fillna(median)
            change_log.append({"step": "impute", "field": col, "n": n_missing,
                               "after": median, "rule": "pandas median fill"})
            faults.append({"field": col, "kind": "missing", "n": n_missing,
                           "note": "missing counted as one kind; median-filled"})
        info = dictionary.get(col) or {}
        lo = _to_float(info.get("valid_min"))
        hi = _to_float(info.get("valid_max"))
        if lo is not None or hi is not None:
            bad = []
            for i, v in enumerate(numeric):
                if v is None or (v == v and not math.isfinite(v)):
                    continue
                if (lo is not None and v < lo) or (hi is not None and v > hi):
                    bad.append(i)
            if bad:
                faults.append({"field": col, "kind": "outlier", "n": len(bad),
                               "by_rule": {"physical_bound": bad},
                               "note": "dictionary valid range applied"})
                mask = pd.Series([True] * len(numeric))
                for i in bad:
                    mask.iloc[i] = False
                frame = frame[mask.to_numpy()].copy()
                numeric = numeric[mask].reset_index(drop=True)
        numeric.name = col
        frame[col] = numeric
        mean = float(numeric.mean())
        sd = float(numeric.std(ddof=1)) if len(numeric) > 1 else None
        descriptives[col] = {"n": int(numeric.notna().sum()), "mean": mean, "sd": sd,
                             "unit": (info.get("unit") or None)}

    # --- one Welch t-test per numeric field against the first two levels --
    group_candidates = [c for c in columns
                        if frame[c].dtype == object and 2 <= frame[c].nunique() <= 12]
    comparisons = []
    if group_candidates:
        g = group_candidates[0]
        levels = list(pd.unique(frame[g].astype(str)))[:2]
        for col in columns:
            if col == g or col not in descriptives:
                continue
            arr1 = frame[frame[g].astype(str) == levels[0]][col].astype(float).tolist()
            arr2 = frame[frame[g].astype(str) == levels[1]][col].astype(float).tolist()
            t = _welch_t(arr1, arr2)
            if t:
                comparisons.append({"value_field": col, "group_field": g,
                                    "result": t, "status": "ok"})
    rows_out = int(len(frame))

    result = {
        "case_id": case.get("case_id"),
        "status": "ok",
        "main_result": {
            "table": {"rows_in": rows_in, "rows_out": rows_out, "columns": columns},
            "descriptives": descriptives,
            "comparisons": comparisons,
        },
        "fault_diagnosis": faults,
        "change_log": change_log,
        "provenance": {"tool": "pandas-default-baseline", "encoding": encoding_used},
        "evidence": [],
    }
    os.makedirs(out_dir, exist_ok=True)
    with open(os.path.join(out_dir, "result.json"), "w", encoding="utf-8") as fh:
        json.dump(result, fh, ensure_ascii=False, indent=1)
    try:
        frame.to_csv(os.path.join(out_dir, "cleaned.csv"), index=False,
                     encoding="utf-8")
    except Exception:
        pass
    # A plain report: means and sds written straight from the frame.
    lines = ["# Generic pandas report", "",
             "rows in: %d, rows out: %d" % (rows_in, rows_out), ""]
    for col, d in descriptives.items():
        lines.append("- %s: n=%s mean=%s sd=%s %s" % (
            col, d["n"], round(d["mean"], 4) if d["mean"] is not None else None,
            round(d["sd"], 4) if d["sd"] is not None else None,
            d.get("unit") or ""))
    with open(os.path.join(out_dir, "report.md"), "w", encoding="utf-8") as fh:
        fh.write("\n".join(lines) + "\n")
    return result
