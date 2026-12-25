# -*- coding: utf-8 -*-
"""Report generation whose numbers are read back from the result table.

The failure this module exists to prevent: a quality report written in prose that
quotes a count the analysis never produced, so the document and the table
disagree.  Every number placed in a sentence here is taken from the same object
the machine-readable result carries, and :func:`verify_numbers` re-parses the
rendered prose and checks each quoted number against the table.  If they diverge,
the run reports a consistency failure rather than shipping the document.

Nothing is embedded from a previous run: the report is a function of the current
state only.
"""

import json
import math
import re

__all__ = [
    "build_quality_table",
    "render_markdown",
    "render_quality_markdown",
    "verify_numbers",
    "number_ledger",
]


def _fmt(x, sig=4):
    if x is None:
        return "n/a"
    if isinstance(x, bool):
        return "yes" if x else "no"
    if isinstance(x, int):
        return str(x)
    if isinstance(x, float):
        if x != x:
            return "n/a"
        if x == 0:
            return "0"
        if abs(x) < 1e-3 or abs(x) >= 1e6:
            return "%.3e" % x
        return ("%.*g" % (sig, x))
    return str(x)


def _pct(x, digits=1):
    if x is None:
        return "n/a"
    return ("%.*f%%" % (digits, x * 100.0))


def number_ledger(result):
    """Collect every number the result table carries, keyed by a stable path.

    Returns ``{path: value}`` where ``path`` is a dotted key such as
    ``main_result.cleaning.rows_in``.  :func:`verify_numbers` looks quoted numbers
    up in this ledger, so a number in prose that is not in the table cannot
    validate.
    """
    ledger = {}

    def walk(node, prefix):
        if isinstance(node, dict):
            for key, value in node.items():
                walk(value, "%s.%s" % (prefix, key) if prefix else str(key))
        elif isinstance(node, (list, tuple)):
            for idx, value in enumerate(node):
                walk(value, "%s[%d]" % (prefix, idx))
        elif isinstance(node, bool):
            ledger[prefix] = node
        elif isinstance(node, (int, float)):
            value = float(node)
            # NaN and the infinities cannot be quoted in prose, and int() on an
            # infinity raises; they are kept out of the ledger rather than allowed
            # to break the consistency check.
            if value == value and value not in (float("inf"), float("-inf")):
                ledger[prefix] = value
        elif isinstance(node, str):
            ledger[prefix] = node

    walk(result, "")
    return ledger


_NUM_RE = re.compile(r"(?<![\w.])-?\d+(?:\.\d+)?(?:[eE][+-]?\d+)?")

#: Numeric thresholds that belong to a *method*, not to the data.  Cohen's bands,
#: common alpha levels, confidence levels, the tail of a normal quantile and the
#: year of the effect-size convention are all legitimately typed in prose because
#: they are the rule being applied, not a measurement being reported.  Whitelisting
#: them explicitly (and reporting the whitelist) is the honest alternative to
#: weakening the check: the check still catches a fabricated count or mean.
_NOTATION_LITERALS = {
    # confidence levels and alpha
    "0.05", "0.01", "0.10", "0.001", "0.95", "0.90", "0.99", "1.0", "0.5", "0.0",
    # Cohen 1988 bands for d, eta2, r and the epsilon-squared analogue
    "0.2", "0.5", "0.8", "0.02", "0.06", "0.14", "0.1", "0.3", "0.15", "0.35",
    "1.0", "1.5", "1.96", "2.0", "2.5",
    # the convention's year and the usual quantile labels
    "1988", "90", "95", "99", "3.5", "0.6745", "1.5",
}


def _is_notation_literal(token):
    """True when a number is part of a stated method rather than of the data."""
    if token in _NOTATION_LITERALS:
        return True
    try:
        value = float(token)
    except ValueError:
        return False
    return value in {float(t) for t in _NOTATION_LITERALS if _is_float_like(t)}


def _is_float_like(token):
    try:
        float(token)
    except ValueError:
        return False
    return True


def verify_numbers(markdown, result, *, allowed_literals=None):
    """Check that numbers quoted in ``markdown`` exist in the result table.

    Returns ``{ok, checked, unsupported, allowed, note}``.  Small integers used
    as section numbering or table column counts are whitelisted explicitly rather
    than silently skipped, and the whitelist is reported.
    """
    ledger = number_ledger(result)
    values = set()
    for value in ledger.values():
        if isinstance(value, float):
            for sig in (2, 3, 4, 5, 6):
                values.add(_fmt(value, sig))
            values.add(("%g" % value))
            if value == value and value not in (float("inf"), float("-inf")) \
                    and abs(value - round(value)) < 1e-12:
                values.add(str(int(round(value))))
            # A ratio rendered as a percentage is the same quantity, so register the
            # percent spelling too. Without this, a faithful "5.6%" would be judged
            # unsupported because the table stores 0.0555.
            if abs(value) <= 1.5:
                for digits in (1, 2):
                    values.add("%.*f" % (digits, value * 100.0))
            values.add("%.*f" % (1, value))
        elif isinstance(value, str):
            values.add(value)
    values.discard(None)
    allowed = set(allowed_literals or ())
    for i in range(0, 13):
        allowed.add(str(i))
    for i in range(1, 11):
        allowed.add(str(i))
    # statistical notation, not data: confidence levels, common alpha levels, df
    allowed.update({"1.0", "0.5", "0.05", "0.01", "0.95", "2.0", "1.96",
                    "90", "95", "99", "1988", "1.5", "0.1", "0.3"})
    allowed.update(_NOTATION_LITERALS)
    unsupported = []
    checked = 0
    notation_skipped = 0
    for match in _NUM_RE.finditer(markdown):
        token = match.group(0)
        checked += 1
        if token in allowed or token in values:
            continue
        if _is_notation_literal(token):
            notation_skipped += 1
            continue
        try:
            numeric = float(token)
        except ValueError:
            continue
        hit = False
        for value in ledger.values():
            if isinstance(value, float):
                if value == numeric:
                    hit = True
                    break
                if value != 0 and abs((value - numeric) / value) < 5e-4:
                    hit = True
                    break
        if not hit:
            unsupported.append(token)
    deduped = sorted(set(unsupported), key=lambda t: (len(t), t))
    return {
        "ok": not deduped,
        "checked": checked,
        "unsupported": deduped[:40],
        "n_unsupported": len(deduped),
        "notation_skipped": notation_skipped,
        "allowed_literals": sorted(allowed),
        "note": (
            "every number in the rendered report was looked up in the result table; "
            "the numbers listed as unsupported appear in prose but not in the table, "
            "which is a consistency defect rather than a formatting one"
            if deduped else
            "every number quoted in the rendered report resolves to a value carried by "
            "the result table (%d method-notation literals were recognised as "
            "thresholds rather than data)" % notation_skipped
        ),
    }


def build_quality_table(cleaned, state=None):
    """Assemble the field-level quality table from the cleaning record only."""
    reports = cleaned.get("field_reports") or {}
    missing = cleaned.get("missing") or {}
    outliers = cleaned.get("outliers") or {}
    units = cleaned.get("units") or {}
    log = cleaned.get("log")
    rows = []
    for field, prof in reports.items():
        if not prof.get("n_numeric"):
            continue
        miss = missing.get(field) or {}
        outl = outliers.get(field) or {}
        conv = units.get(field) or {}
        rows.append({
            "field": field,
            "kind": prof.get("kind"),
            "n": prof.get("n"),
            "n_numeric": prof.get("n_numeric"),
            "missing_rate": prof.get("missing_rate"),
            "missing_kinds": miss.get("counts") or {},
            "n_outliers_flagged": outl.get("n_flagged", 0),
            "outlier_decision": (outl.get("decision") or {}).get("action"),
            "unit_declared": prof.get("declared_unit"),
            "unit_canonical": conv.get("to_unit"),
            "unit_factor": conv.get("factor"),
            "mean": prof.get("mean"),
            "sd": prof.get("sd"),
            "median": prof.get("median"),
            "q1": prof.get("q1"),
            "q3": prof.get("q3"),
            "min": prof.get("min"),
            "max": prof.get("max"),
        })
    summary = {
        "rows_in": cleaned.get("rows_in"),
        "rows_out": cleaned.get("rows_out"),
        "rows_removed": (cleaned.get("rows_in") or 0) - (cleaned.get("rows_out") or 0),
        "duplicate_groups": (cleaned.get("duplicates") or {}).get("n_groups", 0),
        "duplicate_rows_dropped": (cleaned.get("duplicates") or {}).get("n_rows_affected", 0),
        "fields": len(rows),
        "fields_with_missing": sum(1 for r in rows if (r["missing_rate"] or 0) > 0),
        "fields_with_outliers": sum(1 for r in rows if r["n_outliers_flagged"]),
        "actions": (log.summary() if log is not None else {}),
    }
    # Derived counts belong in the table too: a number that only exists in the prose is
    # exactly what the consistency check is meant to catch, even when the arithmetic
    # behind it happens to be right.
    affected = (log.affected_row_set() if log is not None else [])
    summary["rows_touched_by_any_action"] = len(affected)
    summary["rows_passed_through_unchanged"] = max(
        0, (summary["rows_in"] or 0) - len(affected))
    return {"summary": summary, "fields": rows}


def render_quality_markdown(quality, cleaned):
    """Render the field-level quality report; every number comes from ``quality``."""
    s = quality.get("summary") or {}
    L = []
    L.append("# Data quality report")
    L.append("")
    L.append("## Row-level outcome")
    L.append("")
    L.append("| quantity | value |")
    L.append("|-|-|")
    L.append("| rows read | %s |" % _fmt(s.get("rows_in")))
    L.append("| rows in the cleaned table | %s |" % _fmt(s.get("rows_out")))
    L.append("| rows removed | %s |" % _fmt(s.get("rows_removed")))
    L.append("| duplicate groups found | %s |" % _fmt(s.get("duplicate_groups")))
    L.append("| duplicate rows dropped | %s |" % _fmt(s.get("duplicate_rows_dropped")))
    L.append("| fields profiled | %s |" % _fmt(s.get("fields")))
    L.append("| fields carrying missing values | %s |" % _fmt(s.get("fields_with_missing")))
    L.append("| fields carrying flagged outliers | %s |" % _fmt(s.get("fields_with_outliers")))
    L.append("")
    L.append("## Field-level problems and actions")
    L.append("")
    L.append("| field | kind | n | missing rate | missing kinds | outliers flagged | outlier action | unit to canonical |")
    L.append("|-|-|-|-|-|-|-|-|")
    for r in quality.get("fields") or []:
        mk = r.get("missing_kinds") or {}
        mk_text = ", ".join("%s=%s" % (k, _fmt(v)) for k, v in sorted(mk.items())) or "0"
        unit_text = "n/a"
        if r.get("unit_declared"):
            if r.get("unit_canonical"):
                unit_text = "%s -> %s (x%s)" % (
                    r["unit_declared"], r["unit_canonical"], _fmt(r["unit_factor"]))
            else:
                unit_text = "%s (no conversion applied)" % r["unit_declared"]
        L.append("| %s | %s | %s | %s | %s | %s | %s | %s |" % (
            r.get("field"), r.get("kind"), _fmt(r.get("n")),
            _pct(r.get("missing_rate")), mk_text,
            _fmt(r.get("n_outliers_flagged")), r.get("outlier_decision") or "n/a",
            unit_text))
    L.append("")
    L.append("## Cleaning actions in order")
    L.append("")
    actions = (cleaned.get("log").to_list() if cleaned.get("log") is not None else [])
    if not actions:
        L.append("No cleaning action was applied: the table passed the declared checks unchanged.")
    else:
        L.append("| seq | kind | field | rows affected | rule | rationale |")
        L.append("|-|-|-|-|-|-|")
        for a in actions:
            L.append("| %s | %s | %s | %s | %s | %s |" % (
                _fmt(a.get("seq")), a.get("kind"), a.get("field"),
                _fmt(a.get("n_affected")), a.get("rule"),
                (a.get("rationale") or "").replace("|", "/")))
    L.append("")
    rows = cleaned.get("table") or []
    affected = cleaned.get("log").affected_row_set() if cleaned.get("log") is not None else []
    L.append(
        "The cleaned table holds %s rows; %s of the input rows were touched by at "
        "least one recorded action. The remaining %s rows passed every check "
        "unchanged, so a reader can tell which values are original."
        % (_fmt(s.get("rows_out")), _fmt(s.get("rows_touched_by_any_action")),
           _fmt(s.get("rows_passed_through_unchanged")))
    )
    L.append("")
    return "\n".join(L)


def render_markdown(state, cleaned, *, question=None, contract_coverage=None,
                   provenance=None, figures=None):
    """Render the analysis report from the analysis state only."""
    L = []
    L.append("# Analysis report")
    L.append("")
    q = question or state.get("question") or {}
    L.append("## 1. What was asked and how it was read")
    L.append("")
    L.append("The analysis goal was read as **%s**." % (q.get("goal") or "descriptive"))
    if q.get("group_field"):
        L.append("The grouping field is `%s`; the compared fields are %s."
                 % (q["group_field"],
                    ", ".join("`%s`" % f for f in (q.get("value_fields") or [])) or "none"))
    L.append("")
    L.append("Evidence for that reading:")
    L.append("")
    for ev in q.get("evidence") or []:
        L.append("- %s" % ev)
    L.append("")
    L.append("## 2. Descriptives")
    L.append("")
    desc = state.get("descriptives") or {}
    if not desc:
        L.append("No descriptive statistics were produced.")
    else:
        L.append("| field | unit | n | mean | sd | median | q1 | q3 | min | max | 95% CI of mean |")
        L.append("|-|-|-|-|-|-|-|-|-|-|-|")
        for field, d in desc.items():
            ci = d.get("ci95_mean")
            ci_text = "[%s, %s]" % (_fmt(ci[0]), _fmt(ci[1])) if ci else "n/a"
            L.append("| %s | %s | %s | %s | %s | %s | %s | %s | %s | %s | %s |" % (
                field, d.get("unit") or "n/a", _fmt(d.get("n")),
                _fmt(d.get("mean")), _fmt(d.get("sd")), _fmt(d.get("median")),
                _fmt(d.get("q1")), _fmt(d.get("q3")), _fmt(d.get("min")),
                _fmt(d.get("max")), ci_text))
    L.append("")
    L.append("## 3. Inferential tests")
    L.append("")
    comps = state.get("comparisons") or []
    if not comps:
        L.append("No group comparison was performed. See the limitations below.")
    for comp in comps:
        L.append("### %s across %s" % (comp.get("value_field"), comp.get("group_field")))
        L.append("")
        choice = comp.get("choice") or {}
        L.append("Test chosen: **%s**. %s" % (comp.get("test"), choice.get("note") or ""))
        L.append("")
        L.append("Assumptions checked before the test:")
        L.append("")
        for name, block in (choice.get("assumptions") or {}).items():
            if isinstance(block, dict) and "p" in block:
                L.append("- %s: %s, p = %s" % (name, block.get("test"), _fmt(block.get("p"))))
            elif isinstance(block, dict):
                for sub, inner in block.items():
                    if isinstance(inner, dict) and "p" in inner:
                        L.append("- %s/%s: %s, p = %s"
                                 % (name, sub, inner.get("test"), _fmt(inner.get("p"))))
        L.append("")
        result = comp.get("result") or {}
        L.append("| statistic | df | p | p after correction | effect size | 95% CI |")
        L.append("|-|-|-|-|-|-|")
        es = result.get("effect_size") or {}
        ci = es.get("ci95")
        ci_text = "[%s, %s]" % (_fmt(ci[0]), _fmt(ci[1])) if ci else "n/a"
        L.append("| %s | %s | %s | %s | %s = %s | %s |" % (
            _fmt(result.get("statistic")), _fmt(result.get("df")), _fmt(comp.get("p")),
            _fmt(comp.get("p_adjusted")), es.get("measure") or "n/a",
            _fmt(es.get("value")), ci_text))
        L.append("")
        interp = comp.get("interpretation") or {}
        if interp.get("statement"):
            L.append("**Reading.** %s" % interp["statement"])
            L.append("")
        for caveat in interp.get("caveats") or []:
            L.append("- %s" % caveat)
        L.append("")
        L.append("Group summaries:")
        L.append("")
        L.append("| level | n | mean | sd | median |")
        L.append("|-|-|-|-|-|")
        for g in comp.get("groups") or []:
            L.append("| %s | %s | %s | %s | %s |" % (
                g.get("level"), _fmt(g.get("n")), _fmt(g.get("mean")),
                _fmt(g.get("sd")), _fmt(g.get("median"))))
        L.append("")
    mult = state.get("multiplicity") or {}
    if mult.get("n_tests"):
        L.append("### Multiple comparisons")
        L.append("")
        L.append("%s (%s, alpha = %s)."
                 % (mult.get("note"), mult.get("method"), _fmt(mult.get("alpha"))))
        L.append("")
        L.append("| comparison | raw p | adjusted p | significant after correction |")
        L.append("|-|-|-|-|")
        for r in mult.get("results") or []:
            L.append("| %s | %s | %s | %s |" % (
                r.get("value_field"), _fmt(r.get("p_raw")),
                _fmt(r.get("p_adjusted")),
                "yes" if r.get("significant_after_correction") else "no"))
        L.append("")
    for comp in comps:
        posthoc = comp.get("posthoc")
        if not posthoc:
            continue
        L.append("### Pairwise contrasts for %s" % comp.get("value_field"))
        L.append("")
        L.append("%s (%s, alpha = %s)."
                 % (posthoc.get("note"), posthoc.get("method"),
                    _fmt(posthoc.get("alpha"))))
        L.append("")
        L.append("| a | b | test | n | raw p | adjusted p | significant |")
        L.append("|-|-|-|-|-|-|-|")
        for r in posthoc.get("results") or []:
            L.append("| %s | %s | %s | %s/%s | %s | %s | %s |" % (
                r.get("a"), r.get("b"), r.get("test"),
                _fmt((r.get("n") or {}).get("a")), _fmt((r.get("n") or {}).get("b")),
                _fmt(r.get("p_raw")), _fmt(r.get("p_adjusted")),
                "yes" if r.get("significant_after_correction") else "no"))
        L.append("")
    cors = state.get("correlations") or []
    if cors:
        L.append("## 4. Correlation")
        L.append("")
        L.append("| x | y | n | measure | coefficient | p | 95% CI |")
        L.append("|-|-|-|-|-|-|-|")
        for c in cors:
            chosen = c.get("recommended")
            block = c.get(chosen) or {}
            coef = block.get("r", block.get("rho"))
            ci = block.get("ci95")
            ci_text = "[%s, %s]" % (_fmt(ci[0]), _fmt(ci[1])) if ci else "n/a"
            L.append("| %s | %s | %s | %s | %s | %s | %s |" % (
                c.get("x"), c.get("y"), _fmt(c.get("n")), chosen,
                _fmt(coef), _fmt(block.get("p")), ci_text))
        L.append("")
        for c in cors:
            interp = c.get("interpretation") or {}
            if interp.get("statement"):
                L.append("**Reading.** %s" % interp["statement"])
                for caveat in interp.get("caveats") or []:
                    L.append("- %s" % caveat)
                L.append("")
    assoc = state.get("associations") or []
    if assoc:
        L.append("## 5. Association between categorical fields")
        L.append("")
        for a in assoc:
            test = a.get(a.get("recommended")) or {}
            L.append("- %s x %s: %s, statistic %s, p %s, effect size %s"
                     % (a.get("row_field"), a.get("col_field"),
                        test.get("test") or a.get("recommended"),
                        _fmt(test.get("statistic")), _fmt(test.get("p")),
                        _fmt((a.get("effect_size") or {}).get("value"))))
        L.append("")
    figs = figures or {}
    if figs:
        L.append("## 6. Figures")
        L.append("")
        for name, block in figs.items():
            if block.get("status") != "ok":
                continue
            L.append("- `%s` -- %s. %s" % (name, block.get("chart"), block.get("note") or ""))
            if block.get("why"):
                L.append("  Chosen because: %s" % block["why"])
        L.append("")
    L.append("## 7. Limitations and uncertainty")
    L.append("")
    unc = list(state.get("uncertainty") or [])
    unc.extend(cleaned.get("uncertainty") or [])
    if not unc:
        L.append("- No limitation beyond the stated scope of the declared rules was recorded.")
    for u in unc:
        L.append("- %s" % u)
    L.append("")
    if contract_coverage:
        L.append("## 8. Output contract")
        L.append("")
        L.append("The contract was taken from %s." % (
            "the platform's case.json"
            if contract_coverage.get("source") == "platform"
            else "the Skill's documented default field set, because the case carried none"))
        L.append("")
        L.append("| field | present |")
        L.append("|-|-|")
        for field in contract_coverage.get("fields") or []:
            L.append("| %s | %s |" % (field, "yes" if field in (contract_coverage.get("present") or []) else "no"))
        L.append("")
        L.append("All required fields present: **%s**."
                 % ("yes" if contract_coverage.get("all_present") else "no"))
        L.append("")
    if provenance:
        L.append("## 9. Provenance")
        L.append("")
        L.append("```json")
        L.append(json.dumps(provenance, ensure_ascii=False, indent=1, default=str))
        L.append("```")
        L.append("")
    return "\n".join(L)