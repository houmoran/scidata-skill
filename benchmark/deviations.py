# -*- coding: utf-8 -*-
"""Quantify what common mistakes cost, on the fixtures.

Each row is a mistake a generic workflow makes, the Skill's rule, and the measured
difference between the two on a fixture.  The numbers are recomputed from the
fixture files every run (``benchmark/deviations.json``), never typed by hand.
"""

import csv
import json
import os
import re
import statistics
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
FIX = os.path.join(ROOT, "tests", "fixtures")


def _rows(case, name):
    with open(os.path.join(FIX, case, name), encoding="utf-8-sig", newline="") as fh:
        return list(csv.DictReader(fh))


def _num(text):
    try:
        return float(str(text).strip())
    except (TypeError, ValueError):
        return None


def deviations():
    out = []

    # ---- case_a: the -999 sentinel ---------------------------------------
    rows = _rows("case_a", "samples.csv")
    raw = [r["concentration"] for r in rows]
    with_sentinel = [_num(v) for v in raw]
    with_sentinel = [v for v in with_sentinel if v is not None]
    correct_vals = [v for v in with_sentinel if v != -999 and v != 245.0]
    mean_wrong = statistics.mean(with_sentinel) if with_sentinel else None
    mean_right = statistics.mean(correct_vals) if correct_vals else None
    out.append({
        "fixture": "case_a",
        "mistake": "把 -999 哨兵当作测量值参与均值",
        "skill_rule": "哨兵识别为 entry_missing 并排除（R2.2）",
        "n_wrong": len(with_sentinel), "n_right": len(correct_vals),
        "mean_wrong": round(mean_wrong, 4) if mean_wrong is not None else None,
        "mean_right": round(mean_right, 4) if mean_right is not None else None,
        "ratio": round(abs(mean_wrong / mean_right), 2) if mean_right else None,
        "how": "case_a samples.csv concentration 列",
    })

    # ---- case_a: the below-LOD result -------------------------------------
    vals_with_lod0 = []
    for v in raw:
        s = v.strip()
        if s == "" or s == "-999":
            continue
        if s.startswith("<"):
            vals_with_lod0.append(0.0)
        else:
            x = _num(s)
            if x is not None and x != 245.0:
                vals_with_lod0.append(x)
    out.append({
        "fixture": "case_a",
        "mistake": "把 <0.05 的检出限结果写成 0",
        "skill_rule": "below_lod 左删失保留并排除（R2.3），绝不写 0",
        "n_wrong": len(vals_with_lod0), "n_right": len(correct_vals),
        "mean_wrong": round(statistics.mean(vals_with_lod0), 4) if vals_with_lod0 else None,
        "mean_right": round(mean_right, 4) if mean_right is not None else None,
        "delta": round(statistics.mean(vals_with_lod0) - mean_right, 4)
        if vals_with_lod0 and mean_right is not None else None,
        "how": "同一列，<0.05 以 0 计入",
    })

    # ---- case_d: the g/L row -----------------------------------------------
    rows = _rows("case_d", "measurements.csv")
    w16 = [r for r in rows if r["sample_id"] == "W-16"][0]
    wrong = _num(w16["nitrate_value"])
    out.append({
        "fixture": "case_d",
        "mistake": "忽略 unit 列，把 0.018 g/L 当成 0.018 mg/L",
        "skill_rule": "逐行按自己的单位换算，0.018 g/L -> 18.0 mg/L（R5.4）",
        "value_wrong": wrong, "value_right": round(wrong * 1000.0, 4),
        "factor": 1000.0,
        "how": "case_d measurements.csv W-16 行",
    })

    # ---- case_d: ng/mL rows ------------------------------------------------
    for sid in ("W-04", "W-09"):
        w = [r for r in rows if r["sample_id"] == sid][0]
        out.append({
            "fixture": "case_d",
            "mistake": "把 ng/mL 的值当作 mg/L 用（%s）" % sid,
            "skill_rule": "ng/mL 的因子 0.001 换算成 mg/L",
            "value_wrong": _num(w["nitrate_value"]),
            "value_right": round(_num(w["nitrate_value"]) * 0.001, 4),
            "factor": 0.001,
            "how": "case_d measurements.csv %s 行" % sid,
        })

    # ---- case_a: duplicates by key ----------------------------------------
    rows = _rows("case_a", "samples.csv")
    keys = [(r["sample_code"].strip().lower(), r["collection_date"].strip())
            for r in rows]
    out.append({
        "fixture": "case_a",
        "mistake": "只删整行完全相同的记录（大小写/空格不同就视为不同样本）",
        "skill_rule": "按 sample_code+collection_date 归一化后归并（R4.2/R4.3）",
        "n_rows_in": len(rows),
        "n_distinct_keys": len(set(keys)),
        "duplicate_rows_left_in": len(rows) - len(set(keys)),
        "how": "case_a samples.csv 的 sample_code 大小写/尾随空格差异",
    })

    return {
        "note": ("每个数字都由本文件从 fixture 的原始 CSV 重新计算；它们说明的是"
                 "在作者自写的 fixture 上一次错误规则造成的量级差异，不是官方分数。"),
        "rows": out,
    }


def main():
    data = deviations()
    out = os.path.join(HERE, "deviations.json")
    with open(out, "w", encoding="utf-8") as fh:
        json.dump(data, fh, ensure_ascii=False, indent=1)
        fh.write("\n")
    print("wrote", out)
    for r in data["rows"]:
        print("|", r["fixture"], "|", r["mistake"], "|", r.get("mean_wrong"),
              "|", r.get("mean_right"), "|", r.get("value_wrong"),
              "|", r.get("value_right"), "|")
    return 0


if __name__ == "__main__":
    sys.exit(main())
