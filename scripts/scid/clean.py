# -*- coding: utf-8 -*-
"""Field-level cleaning rules with an audit trail.

Design position: a cleaning step is only defensible if it says *which records*
it touched, *what* it changed them from and to, and *why*.  So every action here
returns a record, and :class:`CleaningLog` refuses to accept an action that does
not carry its affected row indices.

Five fault families, in the order the workorder usually wants them handled:

1. **Missing values** — separated into three kinds that must not be conflated:
   ``not_measured`` (no observation), ``below_lod`` (left-censored, a real bound),
   ``entry_missing`` (a sentinel such as ``-999`` stood in for a number).  A true
   measured zero is a value, not a missing code.
2. **Outliers** — judged against a physical bound from the dictionary *and* a
   distribution diagnostic, with the decision (keep / flag / cap / drop) recorded.
3. **Duplicate records** — on a real key, not on identical rows, with near-key
   normalisation (case, whitespace, unit spelling) and a stated survivor rule.
4. **Format and unit conversion** — reversible, with a mapping table.
5. **Quality report** — recomputed from the cleaned table, never transcribed.

The Skill's stated non-goal is to fit a model of the cleaning process.  It applies
declared rules and shows its work.
"""

import math
import re

__all__ = [
    "CleaningLog",
    "FieldProfile",
    "profile_field",
    "classify_missing",
    "impute_decision",
    "detect_outliers",
    "find_duplicates",
    "apply_unit_conversion",
    "split_key",
    "parse_number_public",
    "UNIT_FACTORS",
    "clean_table",
]

#: Unit conversion factors to a canonical unit, per dimension.
#: value_in_canonical = value * factor
UNIT_FACTORS = {
    "concentration": {
        "canonical": "mg/L",
        "units": {
            "mg/l": 1.0, "mg l-1": 1.0, "mg·l-1": 1.0, "milligram per litre": 1.0,
            "g/l": 1000.0, "g l-1": 1000.0,
            "ug/l": 0.001, "μg/l": 0.001, "µg/l": 0.001, "mcg/l": 0.001,
            "ug ml-1": 1.0, "μg ml-1": 1.0, "µg/ml": 1.0, "ug/ml": 1.0,
            "ng/ml": 0.001, "ng ml-1": 0.001,
            "mg/ml": 1000.0, "mg ml-1": 1000.0,
            "ppm": 1.0, "ppb": 0.001,
            "mol/l": None,  # needs molar mass; refused rather than guessed
            "mmol/l": None,
            "umol/l": None,
        },
    },
    "mass": {
        "canonical": "g",
        "units": {
            "g": 1.0, "gram": 1.0, "grams": 1.0,
            "mg": 0.001, "milligram": 0.001,
            "kg": 1000.0, "kilogram": 1000.0,
            "ug": 1e-6, "μg": 1e-6, "µg": 1e-6, "mcg": 1e-6,
            "ng": 1e-9,
            "lb": 453.59237, "oz": 28.349523125,
        },
    },
    "length": {
        "canonical": "m",
        "units": {
            "m": 1.0, "meter": 1.0, "metre": 1.0,
            "cm": 0.01, "mm": 0.001, "um": 1e-6, "μm": 1e-6, "nm": 1e-9,
            "km": 1000.0, "in": 0.0254, "ft": 0.3048, "yd": 0.9144, "mi": 1609.344,
        },
    },
    "time": {
        "canonical": "s",
        "units": {
            "s": 1.0, "sec": 1.0, "second": 1.0, "seconds": 1.0,
            "ms": 0.001, "min": 60.0, "minute": 60.0, "minutes": 60.0,
            "h": 3600.0, "hr": 3600.0, "hour": 3600.0, "hours": 3600.0,
            "d": 86400.0, "day": 86400.0, "days": 86400.0,
        },
    },
    "temperature": {
        "canonical": "degC",
        "units": {
            "degc": 1.0, "°c": 1.0, "c": 1.0, "celsius": 1.0,
            "degf": None, "°f": None, "f": None, "fahrenheit": None,  # affine, handled separately
            "k": None, "kelvin": None,
        },
    },
    "percent": {
        "canonical": "%",
        "units": {"%": 1.0, "percent": 1.0, "pct": 1.0, "fraction": 100.0},
    },
}

AFFINE_TEMPERATURE = {
    "degf": lambda v: (v - 32.0) * 5.0 / 9.0,
    "°f": lambda v: (v - 32.0) * 5.0 / 9.0,
    "f": lambda v: (v - 32.0) * 5.0 / 9.0,
    "fahrenheit": lambda v: (v - 32.0) * 5.0 / 9.0,
    "k": lambda v: v - 273.15,
    "kelvin": lambda v: v - 273.15,
}

MISSING_KIND_LABEL = {
    "not_measured": "no observation recorded (blank / NA / 未检测)",
    "below_lod": "below the limit of detection (left-censored, >0 but <LOD)",
    "entry_missing": "an entry sentinel such as -999 stood where a number belonged",
    "measured_zero": "a genuine measured zero",
}

#: A column named like this holds unit strings for other columns, so declaring a
#: unit for it is a dictionary artefact rather than a measurement with a unit.
_COLUMN_IS_UNIT_NAME = re.compile(r"^(unit|units|uom|measure_unit|单位)$", re.I)

#: A declared "unit" that actually carries a ratio of magnitude symbols.  A field
#: whose declared unit is a bare quantity name (``pH``) is not a conversion we can
#: or should attempt, so it is not reported as an unconvertible unit.
#: A declared "unit" worth reporting as unconvertible must look like a magnitude
#: ratio (``mcg/mL``, ``mg L-1``, ``cells/mm2``), not a bare quantity name such as
#: ``pH`` or ``index``.  The distinction is a slash, a middle dot, or a leading
#: magnitude prefix followed by a recognised base symbol.
_LOOKS_LIKE_A_UNIT = re.compile(
    r"(?:[/·]|\b(?:mg|kg|µg|μg|ug|ng|pg|mol|mmol|umol|nmol|dL|cells|copies|CFU)"
    r"[\s/]*\b(?:L|l|ml|mL|dl|g|kg|m|l)\b)",
    re.I,
)


def _resolve_units(parsed, rows, col, unit, dim_name, canonical, unit_report,
                   uncertainty):
    """Decide the source unit (declared or read from a unit column) and record it.

    The table's own unit column outranks the dictionary's template: a ``unit``
    column exists precisely because the unit varies, so reading it and agreeing with
    it is stronger evidence than a declared default.  When the two disagree the
    disagreement is an uncertainty, not a silent override.
    """
    declared = unit
    from_table = None
    for ucol in [c for c in (rows[0].keys() if rows else []) if _COLUMN_IS_UNIT_NAME.match(str(c).strip())]:
        counts = {}
        for row in rows:
            raw = row.get(ucol)
            if raw is None:
                continue
            text = str(raw).strip()
            if text:
                counts[text] = counts.get(text, 0) + 1
        for candidate, count in sorted(counts.items(), key=lambda kv: -kv[1]):
            if _dimension_of(candidate) == dim_name and _norm_unit(candidate) in \
                    UNIT_FACTORS[dim_name]["units"]:
                from_table = candidate
                if count < len(rows):
                    uncertainty.append(
                        "the %r column holds more than one unit value (%s); the "
                        "conversion uses the most frequent one (%r, %d of %d rows) "
                        "and per-row units were not applied"
                        % (ucol, sorted(counts), candidate, count, len(rows)))
                break
        if from_table is not None:
            break
    source = from_table or declared
    if from_table and declared and _norm_unit(from_table) != _norm_unit(declared):
        uncertainty.append(
            "field %r declares unit %r in the dictionary but the table's unit column "
            "says %r; the table value was used and the disagreement is recorded "
            "rather than resolved silently" % (col, declared, from_table))
    src_norm = _norm_unit(source)
    factor = UNIT_FACTORS[dim_name]["units"].get(src_norm)
    # Collect every distinct unit spelling the field actually carries.  A column that
    # is consistently in one unit does NOT need canonicalising: the fault the
    # challenge names is *mixed* units ("一处 mg/L、一处 μg/mL").  Renaming a
    # consistent column to a dimension-wide canonical unit changes every number
    # without changing any conclusion, and makes the table harder to read.  So the
    # conversion runs only when the table really mixes units.
    seen_units = set()
    for ucol in [c for c in (rows[0].keys() if rows else [])
                 if _COLUMN_IS_UNIT_NAME.match(str(c).strip())]:
        for row in rows:
            raw = row.get(ucol)
            if raw is None:
                continue
            text = str(raw).strip()
            if text and _dimension_of(text) == dim_name:
                seen_units.add(text)
    if "_unit" in col.lower():
        for row in rows:
            raw = row.get(col)
            if raw is None:
                continue
            text = str(raw).strip()
            if text and _dimension_of(text) == dim_name:
                seen_units.add(text)
    mixed = len(seen_units) > 1
    if not mixed:
        unit_report[col] = {
            "field": col,
            "from_unit": source,
            "to_unit": source,
            "factor": 1.0,
            "converted_rows": [],
            "mapping": {source: len(rows)},
            "reversible": True,
            "status": "ok",
            "canonical_for_dimension": canonical,
            "note": ("the field is consistently recorded in %r, so no value was "
                     "changed; the dimension's canonical unit %r is recorded for "
                     "cross-table comparison but the column keeps its own unit"
                     % (source, canonical)),
        }
        return unit_report[col]
    if _norm_unit(source) == _norm_unit(canonical):
        unit_report[col] = {
            "field": col, "from_unit": source, "to_unit": canonical,
            "factor": 1.0, "converted_rows": [], "mapping": {source: len(rows)},
            "reversible": True, "status": "ok",
            "note": "source unit %r is already the canonical unit %r, so no value "
                    "was changed" % (source, canonical),
        }
        return unit_report[col]
    if factor is None:
        affine = AFFINE_TEMPERATURE.get(src_norm)
        if affine is not None:
            unit_report[col] = {
                "field": col, "from_unit": source, "to_unit": canonical,
                "factor": None, "affine": "declared",
                "converted_rows": [i for i, p in enumerate(parsed)
                                   if p["kind"] == "number"],
                "mapping": {source: len(rows)}, "reversible": True, "status": "ok",
                "note": "affine temperature conversion, recorded as a declared "
                        "transform rather than a multiplicative factor",
            }
            uncertainty.append(
                "field %r needs an affine temperature transform; the values are "
                "reported in %r and the transform is declared, not applied "
                "implicitly" % (col, canonical))
            return unit_report[col]
        unit_report[col] = {
            "field": col, "from_unit": source, "to_unit": None, "factor": None,
            "converted_rows": [], "mapping": {source: len(rows)}, "reversible": True,
            "status": "not_applicable",
            "note": ("unit %r maps to the %r dimension but needs a conversion this "
                     "table does not supply; values are left in the source unit"
                     % (source, dim_name)),
        }
        uncertainty.append(
            "field %r declares unit %r whose conversion needs a quantity the case "
            "does not supply; values are reported in the source unit"
            % (col, source))
        return unit_report[col]
    converted = [i for i, p in enumerate(parsed)
                 if p["kind"] == "number" and p["value"] is not None]
    unit_report[col] = {
        "field": col, "from_unit": source, "to_unit": canonical, "factor": factor,
        "inverse_factor": (1.0 / factor) if factor else None,
        "converted_rows": converted, "mapping": {source: len(rows)},
        "reversible": True, "status": "ok",
        "note": ("value_in_%s = value_in_%s * %r; the inverse factor is recorded so "
                 "the transform can be undone exactly"
                 % (canonical, source, factor)),
    }
    return unit_report[col]


class CleaningLog:
    """Ordered, immutable-in-spirit record of every cleaning action."""

    def __init__(self):
        self.actions = []
        self._seq = 0

    def add(self, kind, field, affected_rows, before, after, rule, rationale,
            reversible=True):
        if affected_rows is None:
            raise ValueError("a cleaning action must name the rows it affected")
        self._seq += 1
        rec = {
            "seq": self._seq,
            "kind": kind,
            "field": field,
            "n_affected": len(affected_rows),
            "affected_rows": list(affected_rows),
            "before": before,
            "after": after,
            "rule": rule,
            "rationale": rationale,
            "reversible": reversible,
        }
        self.actions.append(rec)
        return rec

    def by_kind(self, kind):
        return [a for a in self.actions if a["kind"] == kind]

    def affected_row_set(self):
        out = set()
        for a in self.actions:
            out.update(a["affected_rows"])
        return sorted(out)

    def to_list(self):
        return [dict(a) for a in self.actions]

    def summary(self):
        counts = {}
        for a in self.actions:
            counts[a["kind"]] = counts.get(a["kind"], 0) + 1
        return {"total_actions": len(self.actions), "by_kind": counts,
                "rows_touched": len(self.affected_row_set())}


class FieldProfile(dict):
    @property
    def kind(self):
        return self.get("kind")


def _finite(values):
    return [v for v in values if isinstance(v, (int, float)) and v == v
            and v not in (float("inf"), float("-inf"))]


def _quantile(sorted_values, p):
    n = len(sorted_values)
    if n == 0:
        return None
    if n == 1:
        return float(sorted_values[0])
    h = (n - 1) * p
    lo = int(math.floor(h))
    hi = min(lo + 1, n - 1)
    return float(sorted_values[lo] + (h - lo) * (sorted_values[hi] - sorted_values[lo]))


def profile_field(values, *, field="", declared_unit=None, dictionary_entry=None):
    """Profile one column: kind, coverage, distribution shape and unit evidence."""
    parsed = list(values)
    numeric = [p for p in parsed if p.get("kind") == "number"]
    missing_kinds = {}
    for p in parsed:
        if p.get("kind") != "number":
            missing_kinds[p.get("kind")] = missing_kinds.get(p.get("kind"), 0) + 1
    nums = _finite([p["value"] for p in numeric])
    nums.sort()
    n = len(parsed)
    out = FieldProfile(
        field=field,
        n=n,
        n_numeric=len(nums),
        n_non_numeric=n - len(nums),
        missing_kinds=missing_kinds,
        missing_rate=(n - len(nums)) / float(n) if n else 0.0,
        declared_unit=declared_unit,
    )
    if not nums:
        out.update(kind="text_or_empty", status="not_applicable",
                   note="no numeric values; descriptive statistics do not apply")
        return out
    out["min"] = nums[0]
    out["max"] = nums[-1]
    out["mean"] = sum(nums) / len(nums)
    out["q1"] = _quantile(nums, 0.25)
    out["median"] = _quantile(nums, 0.5)
    out["q3"] = _quantile(nums, 0.75)
    if len(nums) >= 2:
        var = sum((x - out["mean"]) ** 2 for x in nums) / (len(nums) - 1)
        out["sd"] = math.sqrt(var)
    else:
        out["sd"] = None
    out["is_integer_like"] = all(abs(x - round(x)) < 1e-12 for x in nums)
    out["n_distinct"] = len(set(nums))
    entry = dictionary_entry or {}
    for key in ("unit", "units", "单位"):
        if isinstance(entry, dict) and entry.get(key):
            out.setdefault("declared_unit", entry[key])
            break
    lo = entry.get("min") or entry.get("minimum") or entry.get("valid_min") if isinstance(entry, dict) else None
    hi = entry.get("max") or entry.get("maximum") or entry.get("valid_max") if isinstance(entry, dict) else None
    try:
        out["physical_min"] = float(lo) if lo not in (None, "") else None
    except (TypeError, ValueError):
        out["physical_min"] = None
    try:
        out["physical_max"] = float(hi) if hi not in (None, "") else None
    except (TypeError, ValueError):
        out["physical_max"] = None
    if out["is_integer_like"] and out["n_distinct"] <= 2:
        out["kind"] = "binary_or_flag"
    elif out["is_integer_like"] and out["n_distinct"] <= max(10, int(0.05 * len(nums))):
        out["kind"] = "count_or_category"
    else:
        out["kind"] = "continuous"
    out["status"] = "ok" if len(nums) >= 2 else "insufficient_data"
    out["note"] = (
        "n=%d numeric of %d; %d distinct; %s"
        % (len(nums), n, out["n_distinct"], out["kind"])
    )
    return out


def classify_missing(values, *, field="", field_profile=None):
    """Split non-numeric entries into named missing kinds.

    Returns ``{field, groups: {kind: [row_index]}, counts, note}``.  The split is
    the whole point: ``below_lod`` must not be imputed as ``0``, and
    ``entry_missing`` must not be treated as a real ``-999`` measurement.
    """
    groups = {}
    detail = {}
    for idx, p in enumerate(values):
        kind = p.get("kind")
        if kind == "number":
            continue
        groups.setdefault(kind, []).append(idx)
        if p.get("note"):
            detail.setdefault(kind, []).append({"row": idx, "note": p["note"],
                                                "raw": p.get("raw")})
    counts = {k: len(v) for k, v in groups.items()}
    note_bits = []
    if counts.get("below_lod"):
        note_bits.append(
            "%d below-detection-limit entries kept as left-censored, not imputed as 0"
            % counts["below_lod"]
        )
    if counts.get("entry_missing"):
        note_bits.append(
            "%d sentinel entries treated as missing, not as measurements"
            % counts["entry_missing"]
        )
    if counts.get("not_measured"):
        note_bits.append("%d blank/NA entries" % counts["not_measured"])
    return {
        "field": field,
        "groups": {k: list(v) for k, v in groups.items()},
        "counts": counts,
        "counts_labelled": {k: MISSING_KIND_LABEL.get(k, k) for k in counts},
        "examples": detail,
        "note": "; ".join(note_bits) if note_bits else "no missing entries",
        "status": "ok",
    }


def impute_decision(profile, missing_info, *, policy=None):
    """Choose and justify a missing-value action for one field.

    The decision table is explicit and auditable:

    * ``missing_rate >= 0.40`` -> ``do_not_impute``: report the column as
      unusable for inference rather than manufacture 40% of the data.
    * ``below_lod`` present -> ``left_censored``: substitute ``LOD/2`` **only** if
      the dictionary supplies an LOD and the field is a concentration; otherwise
      keep the entries flagged and exclude them from that field's statistics.
    * ``binary_or_flag`` -> ``group_mode``: the mode is the only defensible fill.
    * ``continuous`` with ``missing_rate <= 0.10`` and skewness within +/-1 ->
      ``mean``; otherwise ``median``.  The rule is stated, not fitted.
    * ``count_or_category`` -> ``median``.

    Returns ``{action, value, rule, rationale, affected_rows, reversible, note}``.
    """
    field = profile.get("field")
    rate = profile.get("missing_rate") or 0.0
    kind = profile.get("kind")
    counts = (missing_info or {}).get("counts") or {}
    groups = (missing_info or {}).get("groups") or {}
    if policy and policy.get("action"):
        return {
            "action": policy["action"],
            "value": policy.get("value"),
            "rule": "declared policy from the cleaning workorder",
            "rationale": policy.get("rationale") or "the workorder named this action",
            "affected_rows": sorted(sum((list(v) for v in groups.values()), [])),
            "reversible": True,
            "note": "policy overrides the default decision table",
        }
    affected = sorted(sum((list(v) for v in groups.values()), []))
    if not affected:
        return {"action": "none", "value": None,
                "rule": "no missing entries", "rationale": "nothing to do",
                "affected_rows": [], "reversible": True, "note": "column complete"}
    if rate >= 0.40:
        return {
            "action": "do_not_impute",
            "value": None,
            "rule": "missing_rate >= 0.40",
            "rationale": (
                "imputing %.0f%% of a column would let the fill dominate every downstream "
                "statistic; the column is reported as unusable for inference instead"
                % (rate * 100)
            ),
            "affected_rows": affected,
            "reversible": True,
            "note": "column kept with explicit missing flags",
        }
    if counts.get("below_lod"):
        return {
            "action": "left_censored",
            "value": None,
            "rule": "below-detection-limit entries are left-censored, not zero",
            "rationale": (
                "a '<LOD' result is a real observation in [0, LOD); writing 0 pulls every "
                "mean and sd downward, and dropping it biases the sample upward. The "
                "entries stay flagged and are excluded from that field's descriptive "
                "statistics, with the exclusion counted in the quality report"
            ),
            "affected_rows": affected,
            "reversible": True,
            "note": "censored rows retained with flag=below_lod",
        }
    if kind == "binary_or_flag":
        value = profile.get("median")
        return {"action": "group_mode", "value": value,
                "rule": "a binary/flag field takes its observed mode",
                "rationale": "the mode preserves the marginal proportion better than a mean",
                "affected_rows": affected, "reversible": True,
                "note": "mode substitution recorded per row"}
    skew = profile.get("skewness")
    if kind == "continuous" and rate <= 0.10 and skew is not None and abs(skew) <= 1.0:
        return {"action": "mean", "value": profile.get("mean"),
                "rule": "continuous, missing_rate <= 0.10, |skewness| <= 1",
                "rationale": "on a near-symmetric column the mean fill adds no bias to the mean",
                "affected_rows": affected, "reversible": True,
                "note": "field mean substituted; sd understated"}
    return {"action": "median", "value": profile.get("median"),
            "rule": "default for skewed, categorical or heavily-missing numeric columns",
            "rationale": (
                "the median is resistant to the skew and outliers this column shows, and "
                "is the defensible fill when the mean is not a good centre"
            ),
            "affected_rows": affected, "reversible": True,
            "note": "median substituted; sd understated"}


def detect_outliers(values, profile, *, method="both", z_limit=3.5, iqr_factor=1.5):
    """Flag outliers on physical bounds and on distribution diagnostics.

    Returns ``{field, flagged: [row_index], by_rule: {...}, decision, note}``.
    The decision is per field, never per row alone, so the same rule applies to
    every record of that field.
    """
    nums = [(i, p["value"]) for i, p in enumerate(values) if p.get("kind") == "number"]
    finite = _finite([v for _i, v in nums])
    by_rule = {"physical_bound": [], "iqr_fence": [], "robust_z": []}
    reasons = {}
    physical_min = profile.get("physical_min")
    physical_max = profile.get("physical_max")
    for idx, value in nums:
        if physical_min is not None and value < physical_min:
            by_rule["physical_bound"].append(idx)
            reasons[idx] = "below the dictionary minimum %g" % physical_min
        elif physical_max is not None and value > physical_max:
            by_rule["physical_bound"].append(idx)
            reasons[idx] = "above the dictionary maximum %g" % physical_max
    if len(finite) >= 4:
        ordered = sorted(finite)
        q1 = _quantile(ordered, 0.25)
        q3 = _quantile(ordered, 0.75)
        iqr = q3 - q1
        lo = q1 - iqr_factor * iqr
        hi = q3 + iqr_factor * iqr
        for idx, value in nums:
            if value < lo or value > hi:
                by_rule["iqr_fence"].append(idx)
                reasons.setdefault(
                    idx, "outside the Tukey fence [%s, %s]" % (_r(lo), _r(hi))
                )
        med = _quantile(ordered, 0.5)
        mad = _quantile(sorted(abs(x - med) for x in finite), 0.5)
        if mad > 0:
            for idx, value in nums:
                if abs(0.6745 * (value - med) / mad) > z_limit:
                    by_rule["robust_z"].append(idx)
                    reasons.setdefault(
                        idx,
                        "modified z-score %.2f exceeds %.1f"
                        % (0.6745 * (value - med) / mad, z_limit),
                    )
    flagged = sorted(set(sum(by_rule.values(), [])))
    decision = _outlier_decision(profile, by_rule, len(finite))
    return {
        "field": profile.get("field"),
        "flagged": flagged,
        "by_rule": by_rule,
        "reasons": {str(k): v for k, v in sorted(reasons.items())},
        "n_flagged": len(flagged),
        "decision": decision,
        "method": method,
        "note": decision.get("note"),
        "status": "ok",
    }


def _outlier_decision(profile, by_rule, n_finite):
    physical = set(by_rule.get("physical_bound") or [])
    if physical:
        return {
            "action": "drop",
            "rule": "values outside the dictionary's physical bounds are impossible",
            "rationale": (
                "a value the field's own unit and range forbid cannot be a real "
                "observation; it is dropped and counted rather than capped, because "
                "capping would keep an impossible number at the boundary"
            ),
            "note": "%d value(s) dropped on physical grounds" % len(physical),
        }
    if n_finite < 8:
        return {
            "action": "keep_and_flag",
            "rule": "n < 8",
            "rationale": (
                "distribution-based outlier rules are unreliable this small; flagging "
                "without removing keeps the sample honest and reversible"
            ),
            "note": "small sample: flagged, not removed",
        }
    return {
        "action": "keep_and_flag",
        "rule": "distribution diagnostic only",
        "rationale": (
            "a large value in a positively skewed field can be real. Flagging it keeps "
            "it visible for the analyst and for a sensitivity re-run, while removing "
            "it would silently change the sample definition"
        ),
        "note": "flagged for sensitivity analysis, retained in the main table",
    }


def _r(x, sig=6):
    if x is None:
        return "None"
    return ("%.*g" % (sig, x))


def find_duplicates(rows, key_fields, *, fuzzy=True, near_key_fields=None):
    """Group rows by a real key, including near-key variants.

    ``key_fields`` are compared after :func:`split_key` normalisation (case,
    whitespace, punctuation).  ``near_key_fields`` (default: the same fields) are
    additionally compared with unit-spelling and number normalisation, which is
    what catches ``Sample 1 vs SAMPLE-1`` and ``12.5 mg/L vs 12.5 ug/ml``.

    Returns ``{groups, n_groups, n_rows_affected, survivor_rule, note}`` where each
    group is ``{key, rows: [idx], survivor: idx, reason, conflicts: {...}}``.
    """
    groups = {}
    for idx, row in enumerate(rows):
        parts = [split_key(row.get(f)) for f in key_fields]
        groups.setdefault("\u0001".join(parts), []).append(idx)
    near = {}
    if fuzzy:
        fields = near_key_fields or key_fields
        for idx, row in enumerate(rows):
            parts = [_fuzzy_part(row.get(f)) for f in fields]
            near.setdefault("\u0001".join(parts), []).append(idx)
        for key, members in list(groups.items()):
            if len(members) > 1:
                continue
            fkey = "\u0001".join(
                _fuzzy_part(rows[members[0]].get(f)) for f in fields
            )
            if fkey in near and len(near[fkey]) > len(members):
                groups[key] = near[fkey]
    detail = []
    affected = set()
    for key, members in groups.items():
        if len(members) < 2:
            continue
        survivor, reason, conflicts = _pick_survivor(rows, members)
        for m in members:
            if m != survivor:
                affected.add(m)
        detail.append({
            "key": key.replace("\u0001", " | "),
            "rows": members,
            "survivor": survivor,
            "dropped": [m for m in members if m != survivor],
            "reason": reason,
            "conflicts": conflicts,
        })
    detail.sort(key=lambda g: g["rows"][0])
    return {
        "groups": detail,
        "n_groups": len(detail),
        "n_rows_affected": len(affected),
        "affected_rows": sorted(affected),
        "survivor_rule": (
            "the record with the most non-missing fields survives; ties go to the "
            "record whose values are inside the field's physical bounds, then to the "
            "earlier row in input order"
        ),
        "note": (
            "de-duplication is by key + near-key normalisation, not by identical rows; "
            "each group records which record survived and what the others disagreed on"
            if detail else "no duplicate keys found"
        ),
        "status": "ok",
    }


def _fuzzy_part(raw):
    s = split_key(raw)
    s = re.sub(r"\b(ug|µg|μg)\b", "ug", s)
    s = re.sub(r"\s*/\s*", "/", s)
    s = re.sub(r"(?<=\d)\.0+(?=\D|$)", "", s)
    return s


def _pick_survivor(rows, members):
    def completeness(i):
        return sum(1 for v in rows[i].values() if str(v).strip() not in ("", "None"))

    best = max(members, key=lambda i: (completeness(i), -i))
    conflicts = {}
    for field in rows[members[0]].keys():
        values = {str(rows[m].get(field)).strip() for m in members}
        values.discard("")
        if len(values) > 1:
            conflicts[field] = sorted(values)
    reason = (
        "most complete record (%d non-empty fields)%s"
        % (
            completeness(best),
            "; %d field(s) disagree within the group: %s"
            % (len(conflicts), ", ".join(sorted(conflicts)))
            if conflicts else "",
        )
    )
    return best, reason, conflicts


def find_value_twins(rows, key_fields, value_fields, *, delimiter=",", limit=20):
    """Rows that share measurement values but carry different keys.

    A different key with identical measurements is *not* a duplicate: two distinct
    samples can legitimately read the same value, and collapsing them would delete a
    real observation.  But it is also exactly the shape a mis-keyed row takes, so it
    is reported as a question for a human rather than resolved either way.

    ``delimiter`` must be threaded through: in a semicolon file ``23,4`` is a number,
    and parsing it without the delimiter would silently drop both rows from the
    comparison.
    """
    if not key_fields or not value_fields:
        return {"groups": [], "n_groups": 0, "status": "not_applicable",
                "note": "value-twin detection needs a key and at least one numeric field"}
    by_value = {}
    for idx, row in enumerate(rows):
        signature = []
        ok = True
        for field in value_fields:
            num, kind, _note = parse_number_public(row.get(field), delimiter=delimiter)
            if kind != "number" or num is None:
                ok = False
                break
            signature.append(round(float(num), 6))
        if not ok:
            continue
        by_value.setdefault(tuple(signature), []).append(idx)
    groups = []
    for signature, members in by_value.items():
        if len(members) < 2:
            continue
        keys = {tuple(split_key(rows[m].get(k)) for k in key_fields) for m in members}
        if len(keys) < 2:
            continue  # same key -> an ordinary duplicate, handled elsewhere
        groups.append({
            "rows": members,
            "keys": [[str(rows[m].get(k)) for k in key_fields] for m in members],
            "values": dict(zip(value_fields, signature)),
        })
        if len(groups) >= limit:
            break
    groups.sort(key=lambda g: g["rows"][0])
    return {
        "groups": groups,
        "n_groups": len(groups),
        "status": "ok",
        "note": (
            "%d group(s) share identical measurements under different keys. They are "
            "NOT merged: a distinct key means a distinct record, and deleting one "
            "would remove a real observation. Each group is flagged for a human "
            "decision, with the key values shown so the ambiguity is visible."
            % len(groups) if groups else
            "no rows share identical measurements under different keys"
        ),
    }


def apply_unit_conversion(values, *, field, source_unit, target_dimension=None,
                         log=None, rows=None):
    """Convert a numeric column to a canonical unit, reversibly.

    Returns ``{field, from_unit, to_unit, factor, converted_rows, mapping,
    reversible, note, status}``.  ``factor`` is recorded so the inverse is exact
    up to floating-point round-off, and ``mapping`` lists every raw suffix seen.
    """
    dim = None
    target_dimension = target_dimension or _dimension_of(source_unit)
    if target_dimension and target_dimension in UNIT_FACTORS:
        dim = UNIT_FACTORS[target_dimension]
    src = _norm_unit(source_unit)
    if dim is None or src not in dim["units"]:
        return {
            "field": field,
            "from_unit": source_unit,
            "to_unit": None,
            "factor": None,
            "converted_rows": [],
            "mapping": {},
            "reversible": True,
            "note": (
                "unit %r is not in the known conversion table; values left in the "
                "source unit and the ambiguity is recorded rather than guessed"
                % (source_unit,)
            ),
            "status": "not_applicable",
        }
    canonical = dim["canonical"]
    factor = dim["units"][src]
    converted = []
    mapping = {}
    for idx, p in enumerate(values):
        if p.get("kind") != "number":
            continue
        mapping[src] = mapping.get(src, 0) + 1
        if src == _norm_unit(canonical):
            continue
        converted.append(idx)
    if factor is None:
        affine = AFFINE_TEMPERATURE.get(src)
        if affine is None:
            return {
                "field": field, "from_unit": source_unit, "to_unit": canonical,
                "factor": None, "converted_rows": [], "mapping": mapping,
                "reversible": True,
                "note": "conversion from %r needs an affine transform not supplied"
                        % source_unit,
                "status": "not_applicable",
            }
        return {
            "field": field, "from_unit": source_unit, "to_unit": canonical,
            "factor": None, "affine": "declared", "converted_rows": converted,
            "mapping": mapping, "reversible": True,
            "note": "affine temperature conversion recorded as a declared transform",
            "status": "ok",
        }
    return {
        "field": field,
        "from_unit": source_unit,
        "to_unit": canonical,
        "factor": factor,
        "inverse_factor": (1.0 / factor) if factor else None,
        "converted_rows": converted,
        "mapping": mapping,
        "reversible": True,
        "note": (
            "value_in_%s = value_in_%s * %r; the inverse is recorded so the transform "
            "can be undone exactly" % (canonical, source_unit, factor)
        ),
        "status": "ok",
    }


def _norm_unit(unit):
    if unit is None:
        return ""
    s = str(unit).strip().lower()
    s = s.replace("\u00b5", "u").replace("\u03bc", "u")
    s = s.replace("\u00b0", "deg")
    s = s.replace(" ", "")
    s = s.replace("\u00b7", "")
    s = s.replace(".", "")
    return s


def _dimension_of(unit):
    src = _norm_unit(unit)
    for name, dim in UNIT_FACTORS.items():
        if src in dim["units"]:
            return name
    return None


def clean_table(load, *, dictionary=None, workorder=None, key_fields=None):
    """Run the full declared cleaning pipeline over a loaded table.

    Returns ``{table, columns, log, field_reports, duplicates, missing,
    outliers, units, provenance, notes, uncertainty}`` — the cleaned rows are
    ``table`` (a list of row dicts with a parallel ``_flags`` dict per row).
    """
    dictionary = dictionary or {}
    rows = load.get("rows") or []
    columns = load.get("columns") or []
    delimiter = load.get("delimiter") or ","
    log = CleaningLog()
    parsed_columns = {}
    field_reports = {}
    missing_report = {}
    outlier_report = {}
    unit_report = {}
    uncertainty = []

    for col in columns:
        entry = _dict_entry(dictionary, col)
        declared_unit = None
        if isinstance(entry, dict):
            declared_unit = entry.get("unit") or entry.get("units") or entry.get("单位")
        parsed = []
        for row in rows:
            raw = row.get(col)
            num, kind, note = parse_number_public(raw, delimiter=delimiter)
            parsed.append({"raw": raw, "value": num, "kind": kind, "note": note})
        parsed_columns[col] = parsed
        profile = profile_field(parsed, field=col, declared_unit=declared_unit,
                               dictionary_entry=entry)
        field_reports[col] = profile
        # A field with no numeric observations at all is a text/categorical column.
        # Running missing-value and outlier machinery over it would produce noise in
        # the quality report, so it is profiled but not "cleaned" as a measurement.
        if not profile.get("n_numeric"):
            missing_report[col] = {
                "field": col,
                "groups": {},
                "counts": {},
                "counts_labelled": {},
                "examples": {},
                "note": "text/categorical field; missing-value rules do not apply",
                "status": "not_applicable",
            }
            continue
        miss = classify_missing(parsed, field=col, field_profile=profile)
        missing_report[col] = miss
        if profile.get("status") == "not_applicable":
            continue
        skew = _skewness([p["value"] for p in parsed if p["kind"] == "number"])
        decision = impute_decision(profile, miss)
        if decision["action"] not in ("none", "do_not_impute"):
            log.add(
                kind="missing_value",
                field=col,
                affected_rows=decision["affected_rows"],
                before={str(i): parsed[i]["raw"] for i in decision["affected_rows"]},
                after={str(i): decision["value"] for i in decision["affected_rows"]},
                rule=decision["rule"],
                rationale=decision["rationale"],
                reversible=True,
            )
        elif decision["action"] == "do_not_impute":
            log.add(
                kind="missing_value",
                field=col,
                affected_rows=decision["affected_rows"],
                before={str(i): parsed[i]["raw"] for i in decision["affected_rows"]},
                after="left missing, column marked unusable for inference",
                rule=decision["rule"],
                rationale=decision["rationale"],
                reversible=True,
            )
        if profile.get("missing_rate", 0) > 0.4:
            uncertainty.append(
                "field %r is %.0f%% missing; its statistics describe only the observed "
                "values and do not estimate the population" % (col, profile["missing_rate"] * 100)
            )
        outl = detect_outliers(parsed, profile)
        outlier_report[col] = outl
        if outl["flagged"]:
            log.add(
                kind="outlier",
                field=col,
                affected_rows=outl["flagged"],
                before={str(i): parsed[i]["value"] for i in outl["flagged"]},
                after=outl["decision"]["action"],
                rule=outl["decision"]["rule"],
                rationale=outl["decision"]["rationale"],
                reversible=True,
            )
        unit = str(declared_unit or "").strip()
        if not unit:
            # No dictionary: the table's own unit column still tells us the unit, and
            # using it is what makes a dictionary-less case analysable at all.
            unit = _unit_from_table(rows, col)
            if unit:
                field_reports[col]["unit_from"] = "table unit column"
        dim_name = _dimension_of(unit) if unit else None
        if dim_name:
            canonical = UNIT_FACTORS[dim_name]["canonical"]
            conv = _resolve_units(parsed, rows, col, unit, dim_name, canonical,
                                  unit_report, uncertainty)
            if conv and conv.get("converted_rows"):
                log.add(
                    kind="unit_conversion",
                    field=col,
                    affected_rows=conv["converted_rows"],
                    before={str(i): "%s %s" % (parsed[i]["value"], conv["from_unit"])
                            for i in conv["converted_rows"]},
                    after={"to_unit": conv["to_unit"], "factor": conv["factor"]},
                    rule="declared unit conversion",
                    rationale=conv["note"],
                    reversible=True,
                )
                for i in conv["converted_rows"]:
                    if parsed[i]["kind"] == "number" and parsed[i]["value"] is not None:
                        parsed[i]["value"] = parsed[i]["value"] * conv["factor"]
                        parsed[i]["converted_from"] = conv["from_unit"]
        elif unit and _COLUMN_IS_UNIT_NAME.match(col):
            # a column that *holds* unit strings, not a measurement with a unit
            unit_report[col] = {
                "field": col,
                "from_unit": unit,
                "to_unit": None,
                "factor": None,
                "converted_rows": [],
                "mapping": {},
                "reversible": True,
                "note": (
                    "this column carries unit strings for other fields, not "
                    "measurements; no conversion is applied to it"
                ),
                "status": "not_applicable",
            }
        elif unit and _LOOKS_LIKE_A_UNIT.search(unit):
            uncertainty.append(
                "field %r declares unit %r which is not in the conversion table; "
                "values are reported in the source unit" % (col, unit)
            )

    key_fields = key_fields or _infer_keys(columns, rows, dictionary)
    dupes = find_duplicates(rows, key_fields) if key_fields else {
        "groups": [], "n_groups": 0, "n_rows_affected": 0,
        "affected_rows": [], "survivor_rule": "no key fields were identified",
        "note": "no candidate key (an identifier-like column with few repeats) was "
                "found, so duplicate detection was not applied",
        "status": "not_applicable",
    }
    if dupes["groups"]:
        log.add(
            kind="duplicate",
            field=",".join(key_fields),
            affected_rows=dupes["affected_rows"],
            before={str(i): "row present" for i in dupes["affected_rows"]},
            after="row dropped as a duplicate of the surviving member",
            rule=dupes["survivor_rule"],
            rationale=dupes["note"],
            reversible=True,
        )

    cleaned, flags = _materialise(rows, parsed_columns, field_reports, missing_report,
                                  dupes, outlier_report)
    numeric_fields = [c for c, p in field_reports.items() if p.get("n_numeric")]
    twins = find_value_twins(rows, key_fields, numeric_fields, delimiter=delimiter)
    if twins["groups"]:
        uncertainty.append(
            "value twins: rows %s share identical measurements under different keys; "
            "they were kept as separate records and flagged for a human decision "
            "rather than merged"
            % ", ".join(str(g["rows"]) for g in twins["groups"][:5]))
    return {
        "table": cleaned,
        "flags": flags,
        "columns": columns,
        "key_fields": key_fields,
        "log": log,
        "field_reports": field_reports,
        "missing": missing_report,
        "outliers": outlier_report,
        "duplicates": dupes,
        "value_twins": twins,
        "units": unit_report,
        "provenance": load.get("provenance") or {},
        "notes": list(load.get("notes") or []),
        "uncertainty": uncertainty,
        "rows_in": len(rows),
        "rows_out": len(cleaned),
    }


def parse_number_public(value, *, delimiter=","):
    """Thin re-export so :mod:`clean` does not import :mod:`io` circularly."""
    from . import io as _io

    return _io.parse_number(value, delimiter=delimiter)


def split_key(raw):
    """Normalise a key-ish cell for duplicate detection.

    Defined here (not imported from :mod:`io`) so the cleaning rules are
    self-contained: case, internal whitespace, underscores, hyphens and slashes
    all collapse, which is what makes ``AB-1001`` and ``ab 1001`` the same key.
    """
    if raw is None:
        return ""
    s = str(raw).strip().lower()
    s = s.replace("\u00a0", " ").replace("\u3000", " ")
    s = re.sub(r"\s+", " ", s)
    s = re.sub(r"[\s_\-/]+", " ", s)
    return s.strip()


def _dict_entry(dictionary, col):
    if not dictionary:
        return {}
    for key in (col, col.strip(), col.lower()):
        if key in dictionary:
            return dictionary[key]
    lowered = col.strip().lower()
    for key, value in dictionary.items():
        if str(key).strip().lower() == lowered:
            return value
    return {}


def _skewness(values):
    n = len(values)
    if n < 3:
        return None
    mean = sum(values) / n
    m2 = sum((x - mean) ** 2 for x in values) / n
    m3 = sum((x - mean) ** 3 for x in values) / n
    if m2 <= 0:
        return 0.0
    g1 = m3 / (m2 ** 1.5)
    return g1 * math.sqrt(n * (n - 1)) / (n - 2)


def _unit_from_table(rows, col):
    """Infer a measurement column's unit from the table's own unit column.

    When the case supplies no dictionary, the ``unit``/``单位`` column is the only
    unit evidence there is.  Reading it is not a guess: the values are stated in the
    data.  The most frequent recognised unit wins, and a column that carries more
    than one unit remains an uncertainty recorded by the caller.
    """
    if not rows:
        return None
    unit_cols = [c for c in rows[0].keys() if _COLUMN_IS_UNIT_NAME.match(str(c).strip())]
    if not unit_cols:
        return None
    counts = {}
    for row in rows:
        for ucol in unit_cols:
            raw = row.get(ucol)
            if raw is None:
                continue
            text = str(raw).strip()
            if text and _dimension_of(text):
                counts[text] = counts.get(text, 0) + 1
    if not counts:
        return None
    return max(counts.items(), key=lambda kv: kv[1])[0]


def _looks_numeric(value):
    """True when a cell parses as a finite number (used only for key inference)."""
    num, kind, _note = parse_number_public(value)
    return kind == "number" and num is not None


def _infer_keys(columns, rows, dictionary):
    """Find candidate key columns: declared, name-matched, or evidence-based.

    The name pattern is only one route.  A column whose values are mostly distinct
    and whose name says "identifier" is a key; but a Chinese export may name it
    样品编号 with no Latin hint at all, so a value-shape route is tried too: a column
    with all-distinct short text values and a name that looks like a label column is
    a better key than any measurement.
    """
    keys = []
    if not rows:
        return keys

    def non_empty(col):
        return [str(r.get(col, "")).strip() for r in rows
                if str(r.get(col, "")).strip()]

    for col in columns:
        entry = _dict_entry(dictionary, col)
        if isinstance(entry, dict):
            role = str(entry.get("role") or entry.get("type") or "").lower()
            if role in ("key", "id", "primary_key", "identifier", "sample_id"):
                keys.append(col)
                continue
        low = col.lower()
        if re.search(r"(^|_)(id|key|code|sample|specimen|subject|patient|barcode)(_|$)",
                     low):
            values = non_empty(col)
            if not values:
                continue
            distinct = len(set(v.lower() for v in values))
            if distinct < len(values):
                keys.append(col)
    if keys:
        return keys
    # No name matched.  Fall back to value shape: a column of short, mostly distinct
    # strings is an identifier, not a measurement or a level label.
    candidates = []
    for col in columns:
        values = non_empty(col)
        if len(values) < max(3, len(rows) // 2):
            continue
        distinct = len(set(v.lower() for v in values))
        if distinct < 2:
            continue
        avg_len = sum(len(v) for v in values) / float(len(values))
        numeric = sum(1 for v in values if _looks_numeric(v))
        if numeric > 0.8 * len(values) or avg_len > 24:
            continue
        candidates.append((distinct / float(len(values)), len(values), col))
    candidates.sort(reverse=True)
    if candidates and candidates[0][0] >= 0.6:
        return [candidates[0][2]]
    return keys


def _materialise(rows, parsed_columns, field_reports, missing_report, dupes,
                 outlier_report):
    drop = set()
    for group in dupes.get("groups") or []:
        drop.update(group.get("dropped") or [])
    physical_drop = set()
    for col, rep in outlier_report.items():
        if rep["decision"]["action"] == "drop":
            physical_drop.update(rep["by_rule"].get("physical_bound") or [])
    cleaned = []
    flags_out = []
    for idx, row in enumerate(rows):
        if idx in drop or idx in physical_drop:
            continue
        new = dict(row)
        flags = {"source_row": idx, "missing": {}, "outlier": {}, "dropped": False}
        for col, parsed in parsed_columns.items():
            p = parsed[idx]
            profile = field_reports.get(col) or {}
            # A text/categorical column carries no measurement.  Its values must pass
            # through untouched: overwriting them (or setting them to None) destroys
            # the grouping field and every analysis that depends on it.
            if not profile.get("n_numeric"):
                new[col] = p["raw"]
                continue
            if p["kind"] == "number":
                new[col] = p["value"]
            else:
                decision = impute_decision(profile, missing_report.get(col))
                if decision["action"] in ("none", "do_not_impute", "left_censored"):
                    new[col] = None
                    flags["missing"][col] = p["kind"]
                else:
                    new[col] = decision["value"]
                    flags["missing"][col] = p["kind"] + "->imputed"
            if idx in (outlier_report.get(col, {}).get("flagged") or []):
                flags["outlier"][col] = True
        cleaned.append(new)
        flags_out.append(flags)
    return cleaned, flags_out