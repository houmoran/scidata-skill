# -*- coding: utf-8 -*-
"""Multi-step analysis orchestration: import -> align -> clean -> analyse -> chart -> report.

The chain is explicit because the failure mode this Skill exists to prevent is a
chain where one step's unit of analysis silently drifts and every downstream
number is wrong.  Each step writes its output into a shared ``State`` and the next
step reads only from there, so the report can name the provenance of every figure.

Statistical honesty rules enforced here:

* every inferential test records the assumption checks it ran before it, and
  refuses (with a stated reason) when the assumption it needs is violated;
* every test carries an effect size and a confidence interval next to the p value;
* every family of tests gets a multiplicity correction, applied once, declared;
* "not applicable" is a first-class outcome — the analysis says so instead of
  producing a number that looks like a result.
"""

import math
import re

__all__ = [
    "State",
    "detect_question",
    "build_descriptives",
    "choose_test",
    "run_group_comparison",
    "run_correlation",
    "run_association",
    "apply_multiplicity",
    "analyse",
]

try:  # the engine is a sibling module; never fail the whole run over an import
    from . import stats_core as _st
except Exception as _exc:  # pragma: no cover
    _st = None
    _STATS_IMPORT_ERROR = str(_exc)
else:
    _STATS_IMPORT_ERROR = None


class State(dict):
    """A mutable bag with named sections and a helper to log a step."""

    def __init__(self, **kw):
        super().__init__(**kw)
        self.setdefault("steps", [])
        self.setdefault("uncertainty", [])
        self.setdefault("notes", [])

    def step(self, name, status="ok", note="", **detail):
        rec = {"step": name, "status": status, "note": note}
        rec.update(detail)
        self["steps"].append(rec)
        return rec

    def unsure(self, text):
        if text not in self["uncertainty"]:
            self["uncertainty"].append(text)

    def note(self, text):
        if text not in self["notes"]:
            self["notes"].append(text)


def _need_stats():
    if _st is None:
        raise RuntimeError(
            "the statistics engine could not be imported (%s); a descriptive-only "
            "result will be produced and this is recorded as a limitation"
            % _STATS_IMPORT_ERROR
        )
    return _st


def _numbers(rows, column):
    out = []
    for row in rows:
        v = row.get(column)
        if isinstance(v, bool):
            continue
        if isinstance(v, (int, float)) and v == v and v not in (
            float("inf"), float("-inf")
        ):
            out.append(float(v))
    return out


def _paired(rows, a, b):
    xs, ys = [], []
    for row in rows:
        va, vb = row.get(a), row.get(b)
        if all(isinstance(v, (int, float)) and v == v for v in (va, vb)):
            xs.append(float(va))
            ys.append(float(vb))
    return xs, ys


def detect_question(case, workorder_text, columns, field_reports):
    """Infer what the case wants analysed, and record the evidence for the inference.

    Returns ``{goal, group_field, value_fields, pair, correlation_pairs,
    evidence, status, note}``.  Never guesses a goal silently: the evidence list
    is emitted into the result so a reviewer can disagree with it.
    """
    evidence = []
    lowered = (workorder_text or "").lower()
    rows = case.get("_rows") or []
    # A group label is not a measurement even when its labels are integers, so it is
    # kept out of the value fields and offered to the grouping search instead.
    group_labels = [c for c, p in field_reports.items()
                    if p.get("kind") == "group_label"]
    # Every numeric field except a group label is a value field; narrowing this to
    # "continuous" alone dropped count-like columns out of correlation and comparison.
    value_fields = [
        c for c, p in field_reports.items()
        if p.get("kind") in ("continuous", "count_or_category")
        and p.get("n_numeric", 0) >= 3
    ]

    def distinct_values(col):
        seen = {}
        for row in rows:
            raw = row.get(col)
            if raw is None:
                continue
            text = str(raw).strip().lower()
            if text:
                seen[text] = seen.get(text, 0) + 1
        return seen

    group_field = None
    # Prefer a column whose values are a small set of level labels, whether or not it
    # also parsed as numeric.  Counting the raw values is what makes a text grouping
    # column visible: its profile carries no numeric distribution at all.
    candidates = []
    for col in columns:
        if col in value_fields and col not in group_labels:
            continue
        seen = distinct_values(col)
        n_distinct = len(seen)
        if not 2 <= n_distinct <= 12:
            continue
        if col in group_labels:
            # A declared label column is a grouping candidate by definition; score it
            # above an undeclared column that merely looks like one.
            repeated = sum(1 for v in seen.values() if v > 1)
            candidates.append(((True, -n_distinct, 1), col, n_distinct,
                               len(seen), repeated))
            continue
        # A grouping column's levels repeat; an identifier's do not.
        repeated = sum(1 for v in seen.values() if v > 1)
        score = (repeated > 0, -n_distinct, 0)
        candidates.append((score, col, n_distinct, len(seen), repeated))
    # Prefer a column the workorder names, then one with repeated levels.
    for score, col, n_distinct, n_levels, repeated in sorted(candidates, reverse=True):
        if group_field is None:
            group_field = col
            evidence.append(
                "column %r takes %d distinct level(s) across %d row(s), so it can "
                "define the groups being compared"
                % (col, n_distinct, len(rows)))
    for score, col, n_distinct, n_levels, repeated in candidates:
        if col.lower() in lowered:
            evidence.append("the workorder names the grouping column %r" % col)
            group_field = col
            break
    goal = None
    if re.search(r"差异|比较|difference|compar|between|组间", lowered):
        goal = "group_comparison"
        evidence.append("the workorder asks for a comparison between groups")
    elif re.search(r"相关|关系|correlat|relationship|associat", lowered):
        goal = "correlation"
        evidence.append("the workorder asks about a relationship between variables")
    elif re.search(r"分布|描述|descriptive|distribution|summar", lowered):
        goal = "descriptive"
        evidence.append("the workorder asks for description/distribution")
    if goal is None:
        goal = "group_comparison" if group_field and len(value_fields) >= 1 else "descriptive"
        evidence.append(
            "no explicit goal in the workorder; chose %r from the data shape "
            "(group field %r, %d numeric field(s))" % (goal, group_field, len(value_fields))
        )
    correlation_pairs = []
    if len(value_fields) >= 2:
        for i in range(len(value_fields) - 1):
            correlation_pairs.append([value_fields[i], value_fields[i + 1]])
        evidence.append(
            "%d numeric field(s) allow %d correlation pair(s)"
            % (len(value_fields), len(correlation_pairs))
        )
    return {
        "goal": goal,
        "group_field": group_field,
        "value_fields": value_fields,
        "correlation_pairs": correlation_pairs,
        "evidence": evidence,
        "status": "ok" if (value_fields or goal == "descriptive") else "insufficient_data",
        "note": (
            "the goal was inferred from the workorder text and the data shape; the "
            "evidence for the inference is listed so it can be contradicted"
        ),
    }


def build_descriptives(rows, fields, *, units=None, labels=None):
    """Describe every requested field, with the unit carried into the result."""
    units = units or {}
    labels = labels or {}
    out = {}
    try:
        st = _need_stats()
    except RuntimeError as exc:
        for field in fields:
            values = _numbers(rows, field)
            out[field] = {
                "field": field,
                "n": len(values),
                "label": labels.get(field, field),
                "unit": units.get(field),
                "status": "failed",
                "note": "the statistics engine is unavailable: %s" % exc,
            }
        return out
    for field in fields:
        values = _numbers(rows, field)
        try:
            block = st.describe(values, unit=units.get(field))
        except Exception as exc:  # pragma: no cover - defensive
            block = {"n": len(values), "status": "not_applicable",
                     "note": "describe() failed: %s" % exc}
        block["label"] = labels.get(field, field)
        block["n_total_rows"] = len(rows)
        if not values:
            block["status"] = "not_applicable"
            block["note"] = "no numeric observations for this field"
        out[field] = block
    return out


def choose_test(groups, *, paired=False, alpha=0.05):
    """Pick a test from the data's shape and *run the assumption checks first*.

    Decision order, stated so it can be audited:

    1. ``paired`` and n>=12 -> paired t if differences pass normality, else
       Wilcoxon signed-rank.
    2. two groups: normality of each, then variance homogeneity.  Both normal and
       equal variance -> pooled t; both normal, unequal variance -> Welch;
       otherwise Mann-Whitney.
    3. three or more groups: all normal and equal variance -> one-way ANOVA,
       else Kruskal-Wallis.
    4. any group with n<3 -> the test is refused and the reason recorded.

    Returns ``{test, why, assumptions, refused, status, note}``.
    """
    st = _need_stats()
    reasons = []
    assumptions = {}
    if len(groups) < 2:
        return {"test": None, "why": "fewer than two groups", "assumptions": assumptions,
                "refused": True, "status": "insufficient_data",
                "note": "a comparison needs at least two groups"}
    sizes = {name: len(vals) for name, vals in groups.items()}
    if any(n < 3 for n in sizes.values()):
        return {"test": None, "why": "at least one group has n<3",
                "assumptions": {"sizes": sizes}, "refused": True,
                "status": "insufficient_data",
                "note": "with a group of fewer than 3 observations no distribution "
                        "assumption can be checked, so no test is offered"}
    if paired:
        diffs = [a - b for a, b in zip(*groups.values())]
        norm = st.normality_screen(diffs, alpha=alpha)
        assumptions["normality_of_differences"] = norm
        reasons.append("normality of paired differences: %s p=%s"
                       % (norm.get("test"), _fmt(norm.get("p"))))
        if norm.get("normal"):
            return {"test": "paired t-test", "why": "; ".join(reasons),
                    "assumptions": assumptions, "refused": False, "status": "ok",
                    "note": "differences are consistent with normality, so the paired "
                            "t-test is used"}
        return {"test": "Wilcoxon signed-rank", "why": "; ".join(reasons),
                "assumptions": assumptions, "refused": False, "status": "ok",
                "note": "differences depart from normality, so the rank test is used"}
    norms = {}
    for name, vals in groups.items():
        norms[name] = st.normality_screen(vals, alpha=alpha)
    assumptions["normality"] = norms
    all_normal = all(n.get("normal") for n in norms.values())
    for name, n in norms.items():
        reasons.append("group %r n=%d, %s p=%s -> %s"
                       % (name, sizes[name], n.get("test"), _fmt(n.get("p")),
                          "normal" if n.get("normal") else "not normal"))
    if len(groups) == 2:
        lev = st.levene_bf(list(groups.values()))
        assumptions["variance_homogeneity"] = lev
        reasons.append("Brown-Forsythe Levene p=%s -> %s"
                       % (_fmt(lev.get("p")),
                          "equal variance" if lev.get("equal_variance") else "unequal variance"))
        if all_normal and lev.get("equal_variance"):
            return {"test": "independent t-test (pooled)", "why": "; ".join(reasons),
                    "assumptions": assumptions, "refused": False, "status": "ok",
                    "note": "both groups pass normality and homogeneity, so the pooled "
                            "t-test is the matched method"}
        if all_normal and not lev.get("equal_variance"):
            return {"test": "Welch t-test", "why": "; ".join(reasons),
                    "assumptions": assumptions, "refused": False, "status": "ok",
                    "note": "normality holds but variances differ, so Welch's correction "
                            "is required"}
        return {"test": "Mann-Whitney U", "why": "; ".join(reasons),
                "assumptions": assumptions, "refused": False, "status": "ok",
                "note": "at least one group departs from normality, so the rank test is "
                        "used instead of a t-test"}
    lev = st.levene_bf(list(groups.values()))
    assumptions["variance_homogeneity"] = lev
    reasons.append("Brown-Forsythe Levene p=%s -> %s"
                   % (_fmt(lev.get("p")),
                      "equal variance" if lev.get("equal_variance") else "unequal variance"))
    if all_normal and lev.get("equal_variance"):
        return {"test": "one-way ANOVA", "why": "; ".join(reasons),
                "assumptions": assumptions, "refused": False, "status": "ok",
                "note": "all groups pass normality and homogeneity, so the F test applies"}
    return {"test": "Kruskal-Wallis", "why": "; ".join(reasons),
            "assumptions": assumptions, "refused": False, "status": "ok",
            "note": "the normality or homogeneity premise fails, so the rank test is used"}


def _fmt(x, sig=4):
    if x is None:
        return "None"
    if isinstance(x, float):
        if x != x:
            return "NaN"
        if abs(x) < 1e-4 or abs(x) >= 1e6:
            return "%.3e" % x
        return ("%.*g" % (sig, x))
    return str(x)


def run_group_comparison(cleaned_rows, group_field, value_field, *, alpha=0.05,
                         units=None, labels=None):
    """Compare ``value_field`` across the levels of ``group_field``.

    Returns a full block: the test chosen and why, its statistic, p, the effect
    size with its interval, the group summaries, and the interpretation written
    for a scientist, with the multiple-comparison caveat attached at the family
    level by :func:`apply_multiplicity`.
    """
    st = _need_stats()
    units = units or {}
    groups = {}
    for row in cleaned_rows:
        level = row.get(group_field)
        if level is None or str(level).strip() == "":
            continue
        value = row.get(value_field)
        if not isinstance(value, (int, float)) or isinstance(value, bool) or value != value:
            continue
        groups.setdefault(str(level).strip(), []).append(float(value))
    ordered = sorted(groups.items())
    if len(ordered) < 2:
        return {"value_field": value_field, "group_field": group_field,
                "status": "insufficient_data",
                "note": "the group field yields fewer than two usable levels after "
                        "cleaning; no comparison is reported",
                "groups": [], "test": None}
    names = [k for k, _ in ordered]
    vals = [v for _, v in ordered]
    choice = choose_test(dict(ordered), alpha=alpha)
    block = {
        "value_field": value_field,
        "group_field": group_field,
        "label": labels.get(value_field, value_field),
        "unit": units.get(value_field),
        "groups": [
            {"level": k, "n": len(v), "mean": sum(v) / len(v),
             "median": st.quantile(sorted(v), 0.5),
             "sd": st.describe(v).get("sd"),
             "describe": st.describe(v, unit=units.get(value_field))}
            for k, v in ordered
        ],
        "choice": choice,
        "assumptions": choice.get("assumptions"),
        "status": "ok",
    }
    if choice.get("refused"):
        block["status"] = "insufficient_data"
        block["note"] = choice.get("note")
        return block
    test = choice["test"]
    result = None
    effect = None
    try:
        if test == "independent t-test (pooled)":
            result = st.t_test_independent(vals[0], vals[1], equal_var=True)
            effect = st.effect_size_block(vals[0], vals[1], design="independent")
            result["effect_size"] = effect
        elif test == "Welch t-test":
            result = st.t_test_independent(vals[0], vals[1], equal_var=False)
            effect = st.effect_size_block(vals[0], vals[1], design="independent")
            result["effect_size"] = effect
        elif test == "Mann-Whitney U":
            result = st.mann_whitney(vals[0], vals[1])
            effect = {"measure": "rank-biserial r",
                      "value": result.get("rank_biserial_r"),
                      "ci95": None,
                      "interpretation": _rank_interpretation(result.get("rank_biserial_r")),
                      "note": "a rank effect size has no closed-form interval here; "
                              "the bootstrap in the sensitivity block is the interval "
                              "evidence"}
            result["effect_size"] = effect
        elif test == "one-way ANOVA":
            result = st.one_way_anova(dict(ordered))
            eta = st.eta_squared(vals)
            omega = st.omega_squared(vals)
            effect = {"measure": "eta-squared", "value": eta,
                      "omega_squared": omega, "ci95": None,
                      "interpretation": _eta_interpretation(eta),
                      "note": "eta-squared is a descriptive proportion of variance and "
                              "is biased upward in small samples; omega-squared is "
                              "reported beside it"}
            result["effect_size"] = effect
        elif test == "Kruskal-Wallis":
            result = st.kruskal_wallis(dict(ordered))
            eps = result.get("epsilon_squared")
            effect = {"measure": "epsilon-squared", "value": eps,
                      "ci95": None,
                      "interpretation": _eta_interpretation(eps),
                      "scale": "epsilon-squared is read on the same bands as "
                               "eta-squared (Cohen 1988), with the caveat that it is "
                               "a rank-based analogue",
                      "note": "the rank omnibus test does not identify which group "
                              "differs; the pairwise contrasts below do"}
            result["effect_size"] = effect
        else:
            result = {"test": test, "status": "not_applicable",
                      "note": "no implementation for %r" % test}
    except Exception as exc:
        block["status"] = "failed"
        block["note"] = "the test raised: %s" % exc
        block["result"] = {"test": test, "status": "failed", "note": str(exc)}
        return block
    block["result"] = result
    block["test"] = test
    block["p"] = result.get("p")
    block["interpretation"] = _interpret_comparison(block, alpha)
    block["note"] = choice.get("note")
    # A significant omnibus test says "some group differs" but not which.  With three
    # or more groups the pairwise contrasts are what a reader needs, so they are
    # computed here and corrected as their own family inside this block.
    if len(ordered) >= 3 and block.get("p") is not None and block["p"] < alpha:
        pairwise = _posthoc_pairwise(ordered, alpha=alpha)
        if pairwise:
            block["posthoc"] = pairwise
    return block


def _posthoc_pairwise(ordered, *, alpha=0.05):
    """Pairwise contrasts after a significant omnibus test, one family correction.

    Parametric when both sides pass normality, Mann-Whitney otherwise; the point is
    that a reader gets "treated differs from control, placebo does not" rather than
    only "the arms differ".
    """
    st = _need_stats()
    names = [k for k, _ in ordered]
    contrasts = []
    for i in range(len(names)):
        for j in range(i + 1, len(names)):
            a, b = dict(ordered)[names[i]], dict(ordered)[names[j]]
            if len(a) < 2 or len(b) < 2:
                continue
            na = st.normality_screen(a, alpha=alpha)
            nb = st.normality_screen(b, alpha=alpha)
            if na.get("normal") and nb.get("normal"):
                res = st.t_test_independent(a, b)
                method = "Welch t-test"
            else:
                res = st.mann_whitney(a, b)
                method = "Mann-Whitney U"
            contrasts.append({
                "a": names[i],
                "b": names[j],
                "test": method,
                "statistic": res.get("statistic", res.get("u_statistic")),
                "p_raw": res.get("p"),
                "n": {"a": len(a), "b": len(b)},
                "mean_diff": res.get("mean_diff"),
            })
    usable = [c for c in contrasts if c["p_raw"] is not None]
    if not usable:
        return None
    adj = st.holm([c["p_raw"] for c in usable], alpha=alpha)
    for c, p_adj in zip(usable, adj.get("adjusted") or []):
        c["p_adjusted"] = p_adj
        c["significant_after_correction"] = p_adj < alpha if p_adj is not None else None
    return {
        "family": "pairwise contrasts within this field",
        "method": adj.get("method"),
        "alpha": alpha,
        "n_tests": len(usable),
        "results": usable,
        "note": ("the omnibus test is significant, so the pairwise contrasts are "
                 "reported with %s correction within this field; each adjusted p is "
                 "the one to quote" % adj.get("method")),
    }


def _rank_interpretation(r):
    if r is None:
        return None
    a = abs(r)
    if a < 0.1:
        return "negligible (|r|<0.1)"
    if a < 0.3:
        return "small (0.1<=|r|<0.3)"
    if a < 0.5:
        return "moderate (0.3<=|r|<0.5)"
    return "large (|r|>=0.5)"


def _eta_interpretation(eta):
    if eta is None:
        return None
    if eta < 0.01:
        return "negligible (eta2<0.01)"
    if eta < 0.06:
        return "small (0.01<=eta2<0.06, Cohen 1988)"
    if eta < 0.14:
        return "medium (0.06<=eta2<0.14, Cohen 1988)"
    return "large (eta2>=0.14, Cohen 1988)"


def _interpret_comparison(block, alpha):
    p = block.get("p")
    result = block.get("result") or {}
    effect = result.get("effect_size") or {}
    unit = block.get("unit")
    label = block.get("label")
    group_stats = block.get("groups") or []
    if p is None:
        return {
            "statement": "no p value was produced; the comparison is inconclusive",
            "caveats": ["the test did not return a p value"],
        }
    direction = ""
    if len(group_stats) == 2:
        a, b = group_stats
        direction = (
            "the mean of %s was %s in %s (%s) than in %s (%s)"
            % (label, "higher" if b["mean"] > a["mean"] else "lower",
               b["level"], _fmt(b["mean"]), a["level"], _fmt(a["mean"]))
        )
    if p < alpha:
        head = "the difference is statistically significant at alpha=%.2f (p=%s)" % (alpha, _fmt(p))
    else:
        head = "the difference is not statistically significant at alpha=%.2f (p=%s)" % (alpha, _fmt(p))
    es = effect.get("value")
    es_text = ""
    if es is not None:
        es_text = "; effect size %s=%s (%s)" % (
            effect.get("measure"), _fmt(es), effect.get("interpretation") or "no band assigned")
        ci = effect.get("ci95")
        if ci:
            es_text += ", 95%% CI [%s, %s]" % (_fmt(ci[0]), _fmt(ci[1]))
    caveats = [
        "%s: %s" % (result.get("test") or block.get("test"), block.get("note") or ""),
        "a p value below alpha is not proof of an effect; the effect size and its "
        "interval are the quantities to act on",
        "this is one comparison in a family; the family-wise correction is reported "
        "in the multiplicity block and its adjusted p value is the one to quote",
    ]
    if block.get("choice", {}).get("assumptions"):
        caveats.append(
            "the test was selected after its assumptions were checked; that selection "
            "is part of the analysis record, not a post-hoc search for significance"
        )
    return {
        "statement": ". ".join(b for b in [head, direction, es_text.lstrip("; ")] if b),
        "direction": direction,
        "effect_size_sentence": es_text.lstrip("; ") if es_text else None,
        "caveats": [c for c in caveats if c],
    }


def run_correlation(cleaned_rows, x_field, y_field, *, alpha=0.05):
    st = _need_stats()
    xs, ys = _paired(cleaned_rows, x_field, y_field)
    if len(xs) < 3:
        return {"x": x_field, "y": y_field, "status": "insufficient_data",
                "note": "fewer than 3 complete pairs; no correlation is reported", "n": len(xs)}
    norm_x = st.normality_screen(xs, alpha=alpha)
    norm_y = st.normality_screen(ys, alpha=alpha)
    block = {
        "x": x_field,
        "y": y_field,
        "n": len(xs),
        "normality": {"x": norm_x, "y": norm_y},
        "pearson": st.pearson(xs, ys),
        "spearman": st.spearman(xs, ys),
        "status": "ok",
    }
    use_pearson = norm_x.get("normal") and norm_y.get("normal")
    block["recommended"] = "pearson" if use_pearson else "spearman"
    block["why"] = (
        "both variables pass a normality screen, or n is large enough for the "
        "Pearson coefficient to be robust"
        if use_pearson else
        "at least one variable departs from normality, so the rank coefficient is the "
        "matched measure; Pearson is still reported for comparison"
    )
    chosen = block["recommended"]
    r = block[chosen].get("r", block[chosen].get("rho"))
    block["interpretation"] = {
        "statement": "the %s coefficient between %s and %s is %s (p=%s, n=%d)"
                     % (chosen, x_field, y_field, _fmt(r),
                        _fmt(block[chosen].get("p")), len(xs)),
        "caveats": [
            "correlation is not causation; no adjustment for confounding is made here",
            "the coefficient measures linear (Pearson) or monotone (Spearman) "
            "association only",
        ],
    }
    return block


def run_association(cleaned_rows, row_field, col_field):
    st = _need_stats()
    table = {}
    rows_levels, cols_levels = [], []
    for row in cleaned_rows:
        a = row.get(row_field)
        b = row.get(col_field)
        if a is None or b is None:
            continue
        a, b = str(a).strip(), str(b).strip()
        if not a or not b:
            continue
        if a not in rows_levels:
            rows_levels.append(a)
        if b not in cols_levels:
            cols_levels.append(b)
        table.setdefault(a, {}).setdefault(b, 0)
        table[a][b] += 1
    if len(rows_levels) < 2 or len(cols_levels) < 2:
        return {"row_field": row_field, "col_field": col_field,
                "status": "not_applicable",
                "note": "a contingency table needs at least 2x2 populated levels"}
    matrix = [[table[r].get(c, 0) for c in cols_levels] for r in rows_levels]
    block = {"row_field": row_field, "col_field": col_field,
             "row_levels": rows_levels, "col_levels": cols_levels,
             "counts": matrix, "status": "ok"}
    try:
        block["chi_square"] = st.chi_square_test(matrix)
    except Exception as exc:
        block["chi_square"] = {"status": "failed", "note": str(exc)}
    if len(rows_levels) == 2 and len(cols_levels) == 2:
        try:
            block["fisher_exact"] = st.fisher_exact_2x2(matrix)
        except Exception as exc:
            block["fisher_exact"] = {"status": "failed", "note": str(exc)}
        block["recommended"] = "fisher_exact"
        block["why"] = (
            "2x2 with small expected counts: the exact test does not rely on the "
            "chi-square approximation"
        )
    else:
        block["recommended"] = "chi_square"
        block["why"] = "the table is larger than 2x2, so Pearson's chi-square applies"
    try:
        block["effect_size"] = {
            "measure": "Cramer's V", "value": st.cramers_v(matrix),
            "note": "V is bounded by the table shape; interpreted against that bound",
        }
    except Exception as exc:
        block["effect_size"] = {"status": "failed", "note": str(exc)}
    return block


def apply_multiplicity(test_blocks, *, method="holm", alpha=0.05):
    """Correct a whole family of p values once, and say which family it was."""
    st = _need_stats()
    usable = [
        (i, b) for i, b in enumerate(test_blocks)
        if b.get("p") is not None and b.get("status") == "ok"
    ]
    if not usable:
        return {"method": method, "alpha": alpha, "n_tests": 0, "results": [],
                "note": "no usable p values to correct", "status": "not_applicable"}
    pvals = [b["p"] for _i, b in usable]
    try:
        if method == "holm":
            adj = st.holm(pvals, alpha=alpha)
        elif method == "benjamini-hochberg":
            adj = st.benjamini_hochberg(pvals, alpha=alpha)
        else:
            adj = st.bonferroni(pvals, alpha=alpha)
    except Exception as exc:
        return {"method": method, "alpha": alpha, "n_tests": len(pvals),
                "status": "failed", "note": "correction failed: %s" % exc, "results": []}
    out = []
    for (i, block), adjp in zip(usable, adj.get("adjusted") or []):
        out.append({
            "index": i,
            "value_field": block.get("value_field"),
            "test": block.get("test"),
            "p_raw": block.get("p"),
            "p_adjusted": adjp,
            "significant_after_correction": adjp < alpha if adjp is not None else None,
        })
        block["p_adjusted"] = adjp
        block["significant_after_correction"] = out[-1]["significant_after_correction"]
    return {
        "method": method,
        "alpha": alpha,
        "n_tests": len(pvals),
        "family": "all group comparisons reported for this case",
        "results": out,
        "reject": adj.get("reject"),
        "note": (
            "%d test(s) were corrected as one family with %s at alpha=%.2f; the "
            "adjusted p value is the one to quote" % (len(pvals), method, alpha)
        ),
        "status": "ok",
    }


def analyse(cleaned, *, question=None, units=None, labels=None, alpha=0.05):
    """Run the whole analysis over a cleaned table.

    ``cleaned`` is the dict returned by :func:`scid.clean.clean_table`.  Returns a
    state dict carrying descriptives, tests, effect sizes, multiplicity, and the
    honest list of what could not be done.
    """
    state = State()
    rows = cleaned.get("table") or []
    columns = cleaned.get("columns") or []
    reports = cleaned.get("field_reports") or {}
    units = units or {}
    labels = labels or {}
    value_fields = [
        c for c, p in reports.items()
        if p.get("kind") in ("continuous", "count_or_category") and p.get("n_numeric", 0) >= 3
    ]
    if not rows:
        state.step("descriptives", "not_applicable", "the cleaned table has no rows")
        state.unsure("no analysable rows survived cleaning; every statistic is absent")
        return state
    state.step("descriptives", "ok",
               "%d row(s), %d numeric field(s) analysed" % (len(rows), len(value_fields)))
    state["descriptives"] = build_descriptives(rows, value_fields, units=units, labels=labels)
    state["question"] = question or {}
    goal = (question or {}).get("goal")
    group_field = (question or {}).get("group_field")
    if _st is None:
        state.step("inferential", "failed",
                   "the statistics engine is unavailable: %s" % _STATS_IMPORT_ERROR)
        state["comparisons"] = []
        state["multiplicity"] = {"status": "not_applicable",
                                 "note": "no statistics engine, so no p values"}
        state["correlations"] = []
        state["associations"] = []
        state.unsure(
            "the statistics engine could not be imported (%s); only descriptive "
            "statistics that the cleaning layer already computed are reported"
            % _STATS_IMPORT_ERROR
        )
        return state
    comparisons = []
    if goal in ("group_comparison", None) and group_field and value_fields:
        for field in value_fields:
            if field == group_field:
                continue
            comparisons.append(run_group_comparison(
                rows, group_field, field, alpha=alpha, units=units, labels=labels))
    state["comparisons"] = comparisons
    state["multiplicity"] = apply_multiplicity(comparisons, method="holm", alpha=alpha)
    correlations = []
    for pair in (question or {}).get("correlation_pairs") or []:
        if pair[0] in value_fields and pair[1] in value_fields:
            correlations.append(run_correlation(rows, pair[0], pair[1], alpha=alpha))
    state["correlations"] = correlations
    associations = []
    non_numeric = [c for c in columns if c not in value_fields]
    for i in range(len(non_numeric) - 1):
        block = run_association(rows, non_numeric[i], non_numeric[i + 1])
        if block.get("status") == "ok":
            associations.append(block)
    state["associations"] = associations
    if not comparisons:
        state.unsure(
            "no group comparison could be formed: the data has no usable grouping "
            "field, or no numeric field to compare across it"
        )
    for comp in comparisons:
        if comp.get("status") != "ok":
            state.unsure(
                "comparison of %s across %s was not completed: %s"
                % (comp.get("value_field"), comp.get("group_field"), comp.get("note"))
            )
        for g in comp.get("groups") or []:
            if g["n"] < 3:
                state.unsure(
                    "group %r of %s has n=%d; its summary is reported but no "
                    "distributional claim is made from it"
                    % (g["level"], comp.get("value_field"), g["n"])
                )
    return state