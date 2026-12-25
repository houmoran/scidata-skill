# -*- coding: utf-8 -*-
"""Command-line entry point: read a case, clean, analyse, chart, report, emit result.json.

Usage
-----
``python scripts/run.py --case /input/case.json --out /app/output``

Everything the platform needs lands under ``--out``:

    result.json          the structured result, contract fields resolved
    report.md            the analysis report, numbers verified against result.json
    quality_report.md    the field-level data quality report
    tables/cleaned.csv   the cleaned table
    tables/quality.csv   the field-level quality table as data
    figures/*.svg        the figures, publication SVG
    logs/run.log         the run log
    provenance.json      what was read, hashed, and decided

Exit codes: ``0`` complete, ``1`` partial (a result is still written and its limits
are named), ``2`` fatal (no result could be produced).

The Skill never fabricates: a step that could not run is recorded as
``not_applicable`` or ``failed`` with its reason, and the contract field it would
have filled is emitted as an explicit ``not_produced`` object.
"""

import json
import os
import platform
import shutil
import sys
import tempfile
import time
import traceback

# The Skill ships as a fixed set of text files inside a hard file-count limit, and a
# run must not add to it: a __pycache__ directory would both breach the limit and turn
# a text-only package into one containing binaries.  Setting this before the first
# import of :mod:`scid` keeps the package exactly as submitted.
sys.dont_write_bytecode = True

HERE = os.path.dirname(os.path.abspath(__file__))
if HERE not in sys.path:
    sys.path.insert(0, HERE)

from scid import analyze as _analyze          # noqa: E402
from scid import clean as _clean              # noqa: E402
from scid import contract as _contract        # noqa: E402
from scid import io as _io                    # noqa: E402
from scid import report as _report            # noqa: E402

try:
    from scid import svgplot as _svgplot
    _SVG_ERROR = None
except Exception as _exc:  # pragma: no cover
    _svgplot = None
    _SVG_ERROR = str(_exc)

__all__ = ["main", "run_case", "find_case_file"]

#: Directories that are this run's own output and must not be read as input.
EXCLUDE_DIRS = []
VERSION = "2.0.0"


def log(lines, message):
    stamp = time.strftime("%H:%M:%S")
    lines.append("[%s] %s" % (stamp, message))
    return lines


def find_case_file(case_path):
    """Resolve the case argument: a file, or a directory containing case.json."""
    if case_path and os.path.isdir(case_path):
        for name in ("case.json", "input.json", "case_input.json"):
            candidate = os.path.join(case_path, name)
            if os.path.exists(candidate):
                return candidate
        raise ValueError("directory %s holds no case.json" % case_path)
    if case_path and os.path.exists(case_path):
        return case_path
    for candidate in ("/input/case.json", "input/case.json", "./case.json"):
        if os.path.exists(candidate):
            return candidate
    raise ValueError(
        "no case file found; pass --case explicitly (looked at %r and the usual "
        "platform locations)" % case_path
    )


def _input_dir(case, case_path):
    """Find where the case's material lives.

    Search order: an explicit absolute path in the case, then paths relative to the
    case file, then the skill root and the working directory.  The last two matter
    because a harness may copy only ``case.json`` into ``/input`` while leaving the
    material where the Skill was staged; failing to look there would report "no
    table" on a case that has one.

    A case that names ``input_dir`` but whose directory is empty at every candidate
    location falls through to the conventional locations rather than silently
    returning an empty directory.
    """
    skill_root = os.path.dirname(HERE)

    def has_material(path):
        try:
            for name in os.listdir(path):
                if os.path.isfile(os.path.join(path, name)):
                    return True
        except OSError:
            return False
        return False

    for key in ("input_dir", "inputDir", "input_path", "material_dir", "data_dir"):
        value = case.get(key)
        if not isinstance(value, str) or not value:
            continue
        if os.path.isabs(value) and os.path.isdir(value):
            return value
        base = os.path.dirname(os.path.abspath(case_path))
        for root in (base, skill_root, os.getcwd()):
            candidate = os.path.normpath(os.path.join(root, value))
            if os.path.isdir(candidate) and has_material(candidate):
                return candidate
    for key in ("input", "inputs"):
        child = case.get(key)
        if isinstance(child, dict):
            for sub in ("dir", "path", "root"):
                value = child.get(sub)
                if isinstance(value, str) and os.path.isdir(value):
                    return value
    base = os.path.dirname(os.path.abspath(case_path))
    candidates = [os.path.join(base, "input"), os.path.join(base, "..", "input"),
                  "/input", os.path.join(skill_root, "input"),
                  os.path.join(os.getcwd(), "input"), base]
    for candidate in candidates:
        if os.path.isdir(candidate) and has_material(candidate):
            return os.path.abspath(candidate)
    for candidate in candidates:
        if os.path.isdir(candidate):
            return os.path.abspath(candidate)
    return base


def _read_workorder(inputs, case):
    """Concatenate any task text the case provides, so the goal can be inferred."""
    parts = []
    for key in ("workorder", "work_order", "task", "question", "instructions",
                "cleaning_workorder", "request", "prompt"):
        value = case.get(key)
        if isinstance(value, str) and value.strip():
            parts.append(value)
        elif isinstance(value, dict):
            for sub, inner in value.items():
                if isinstance(inner, str) and inner.strip():
                    parts.append("%s: %s" % (sub, inner))
    for key in ("workorder_text", "task_md", "task_description"):
        value = case.get(key)
        if isinstance(value, str) and value.strip():
            parts.append(value)
    for meta in inputs.get("workorders") or []:
        try:
            text, _prov = _io.read_text(meta["path"])
            parts.append(text)
        except Exception:
            continue
    for name in ("task.md", "workorder.md", "instruction.md", "README.md"):
        path = os.path.join(_safe_dir(inputs), name)
        if os.path.exists(path):
            try:
                text, _p = _io.read_text(path)
                parts.append(text)
            except Exception:
                continue
    return "\n\n".join(parts)


def _collect_inputs(input_dir, case_path):
    """Inventory the input directory, plus the case file's own directory.

    Two layouts are normal and both must work: the platform's ``/input/`` holding
    ``case.json`` next to the material, and a downloaded challenge folder whose
    ``case.json`` sits beside its CSVs.  Merging the two inventories (de-duplicated
    by absolute path) means neither layout is assumed.
    """
    merged = _io.discover_inputs(input_dir, None, exclude=EXCLUDE_DIRS)
    case_dir = os.path.dirname(os.path.abspath(case_path))
    if os.path.normcase(os.path.abspath(input_dir)) != os.path.normcase(case_dir):
        other = _io.discover_inputs(case_dir, None, exclude=EXCLUDE_DIRS)
        seen = {os.path.normcase(f["path"]) for f in merged["files"]}
        extra_notes = []
        for meta in other["files"]:
            key = os.path.normcase(meta["path"])
            if key in seen:
                continue
            name_low = meta["name"].lower()
            if name_low == "case.json":
                continue
            merged["files"].append(meta)
            seen.add(key)
        for role in ("tables", "dictionaries", "workorders", "databases", "papers",
                     "figures"):
            known = {os.path.normcase(f["path"]) for f in merged[role]}
            for meta in other[role]:
                if os.path.normcase(meta["path"]) not in known:
                    merged[role].append(meta)
                    known.add(os.path.normcase(meta["path"]))
        if other["files"]:
            extra_notes.append(
                "the case file's own directory also supplied %d file(s)"
                % len(other["files"]))
        merged["notes"].extend(extra_notes)
        merged["notes"].append(
            "inventory after merging both locations: %d file(s), %d table(s), "
            "%d dictionary(ies)"
            % (len(merged["files"]), len(merged["tables"]),
               len(merged["dictionaries"])))
    return merged


def _safe_dir(inputs):
    files = inputs.get("files") or []
    if not files:
        return "."
    return os.path.dirname(files[0]["path"])


def _merge_dictionaries(inputs):
    """Merge every dictionary file into one field map, recording each contribution."""
    merged = {}
    notes = []
    for meta in inputs.get("dictionaries") or []:
        try:
            entries, prov = _io.read_dictionary(meta["path"])
        except Exception as exc:
            notes.append("dictionary %s unreadable: %s" % (meta["rel"], exc))
            continue
        for key, value in entries.items():
            if key not in merged:
                merged[key] = value
        notes.append("dictionary %s contributed %d field entries"
                     % (meta["rel"], len(entries)))
    return merged, notes


def _load_primary_table(inputs, case):
    """Load the case's main table, recording every rejected alternative."""
    attempts = []
    tables = inputs.get("tables") or []
    ordered = sorted(
        tables,
        key=lambda m: (
            0 if m["ext"] in (".csv", ".tsv") else 1,
            0 if not any(k in m["name"].lower() for k in ("dict", "schema")) else 1,
            -m["bytes"],
        ),
    )
    primary = None
    for meta in ordered:
        if not any(k in meta["name"].lower() for k in ("dict", "schema", "codebook")):
            primary = meta
            break
    candidates = ([primary] if primary else []) + [
        m for m in ordered if m is not primary
    ]
    for meta in candidates:
        try:
            load = _io.read_table_any(meta["path"], table=case.get("table"))
        except Exception as exc:
            attempts.append({"path": meta["rel"], "status": "failed", "error": str(exc)})
            continue
        if not load.get("rows"):
            attempts.append({"path": meta["rel"], "status": "empty"})
            continue
        is_dictionary = any(k in meta["name"].lower() for k in ("dict", "schema", "codebook"))
        if is_dictionary and primary is not None and meta is not primary:
            cols = [c.lower() for c in (load.get("columns") or [])]
            if any(c in ("description", "desc", "说明", "含义") for c in cols):
                attempts.append({"path": meta["rel"], "status": "skipped",
                                 "reason": "this file is the data dictionary, not the table"})
                continue
        attempts.append({"path": meta["rel"], "status": "used",
                         "rows": len(load["rows"]), "columns": len(load["columns"])})
        load["source_rel"] = meta["rel"]
        return load, attempts
    return None, attempts


def _rank_comparisons(comps):
    """Order comparisons by effect size, then by the corrected p value.

    The primary figure is the one with the largest effect size; ties go to the
    smaller Holm-adjusted p.  Only comparisons that already carry those numbers are
    ranked, so the ordering adds no new statistic to the result.
    """
    def key(comp):
        result = comp.get("result") or {}
        effect = result.get("effect_size") or {}
        value = effect.get("value")
        try:
            magnitude = abs(float(value)) if value is not None else -1.0
        except (TypeError, ValueError):
            magnitude = -1.0
        adjusted = comp.get("p_adjusted")
        try:
            padj = float(adjusted) if adjusted is not None else 1.0
        except (TypeError, ValueError):
            padj = 1.0
        return (-magnitude, padj, str(comp.get("value_field") or ""))

    return sorted(comps, key=key)


def _charts(cleaned, state, out_dir):
    """Draw the figures the analysis justifies, recording refusals."""
    figures = {}
    if _svgplot is None:
        return figures, {"status": "not_applicable",
                         "notes": "the SVG engine could not be imported: %s" % _SVG_ERROR}
    fig_dir = os.path.join(out_dir, "figures")
    os.makedirs(fig_dir, exist_ok=True)
    rendered = []
    # Render every comparison, but rank them first.  A visualization case asks for
    # one figure that carries the finding, not one figure per column: the ranking is
    # computed from the effect size and the corrected p already in the result, so the
    # choice is reproducible rather than a matter of taste.
    comps = [c for c in (state.get("comparisons") or [])
             if c.get("status") == "ok" and len(c.get("groups") or []) >= 2]
    comps = _rank_comparisons(comps)
    primary = comps[0].get("value_field") if comps else None
    for comp in comps:
        comp["_is_primary"] = (comp.get("value_field") == primary)
        if comp.get("status") != "ok":
            continue
        groups = [
            {"label": str(g["level"]), "values": _values_for(cleaned, comp, g["level"])}
            for g in comp.get("groups") or []
        ]
        groups = [g for g in groups if g["values"]]
        if len(groups) < 2:
            continue
        unit = comp.get("unit") or ""
        field = comp.get("value_field")
        # The chart helper appends the unit itself, so only the bare name goes here;
        # formatting it twice produced "flavanoids (AU) (AU)" on the axis.
        ylabel = field
        foot = (
            "Boxes show the median, quartiles and 1.5x IQR whiskers; points beyond the "
            "whiskers are individual observations. n is printed under each box. "
            "Test: %s (p=%s)."
            % (comp.get("test"), _fmt_p(comp.get("p")))
        )
        try:
            fig = _svgplot.boxplot(
                groups,
                title="%s by %s" % (field, comp.get("group_field")),
                ylabel=ylabel, unit=unit, footnote=foot,
            )
        except Exception as exc:
            rendered.append({"figure": "boxplot_%s" % field, "status": "failed",
                             "error": str(exc)})
            continue
        name = "boxplot_%s.svg" % _slug(field)
        path = os.path.join(fig_dir, name)
        with open(path, "w", encoding="utf-8") as fh:
            fh.write(fig["svg"])
        fig["path"] = os.path.relpath(path, out_dir).replace("\\", "/")
        fig["status"] = "ok"
        figures[name] = fig
        rendered.append({"figure": name, "status": "ok", "chart": fig.get("chart")})
    desc = state.get("descriptives") or {}
    numeric = [f for f, d in desc.items() if (d.get("n") or 0) >= 3]
    for field in numeric[:2]:
        values = _numbers_for_field(cleaned, field)
        if len(values) < 3:
            continue
        unit = (desc[field].get("unit") or "")
        # The chart helper appends the unit itself, so only the bare name goes here;
        # formatting it twice produced "flavanoids (AU) (AU)" on the axis.
        ylabel = field
        try:
            fig = _svgplot.histogram(
                values, xlabel=ylabel, ylabel="count",
                title="Distribution of %s" % field,
                footnote="n=%d; bin width by the Freedman-Diaconis rule. "
                         "A histogram is used rather than a bar chart because the field "
                         "is continuous." % len(values),
            )
        except Exception as exc:
            rendered.append({"figure": "hist_%s" % field, "status": "failed",
                             "error": str(exc)})
            continue
        name = "histogram_%s.svg" % _slug(field)
        path = os.path.join(fig_dir, name)
        with open(path, "w", encoding="utf-8") as fh:
            fh.write(fig["svg"])
        fig["path"] = os.path.relpath(path, out_dir).replace("\\", "/")
        fig["status"] = "ok"
        figures[name] = fig
        rendered.append({"figure": name, "status": "ok", "chart": fig.get("chart")})
    for cor in (state.get("correlations") or []):
        xs = _numbers_for_field(cleaned, cor.get("x"))
        ys = _numbers_for_field(cleaned, cor.get("y"))
        n = min(len(xs), len(ys))
        if n < 3:
            continue
        xs, ys = xs[:n], ys[:n]
        try:
            fig = _svgplot.scatter(
                xs, ys, xlabel=str(cor.get("x")), ylabel=str(cor.get("y")),
                show_fit=True,
                title="%s versus %s" % (cor.get("y"), cor.get("x")),
                footnote="n=%d; %s coefficient %s. A scatter plot is used because both "
                         "variables are continuous and the question is about association."
                         % (n, cor.get("recommended"),
                            _fmt_p((cor.get(cor.get("recommended")) or {}).get(
                                "r", (cor.get(cor.get("recommended")) or {}).get("rho")))),
            )
        except Exception as exc:
            rendered.append({"figure": "scatter", "status": "failed", "error": str(exc)})
            continue
        name = "scatter_%s_%s.svg" % (_slug(cor.get("x")), _slug(cor.get("y")))
        path = os.path.join(fig_dir, name)
        with open(path, "w", encoding="utf-8") as fh:
            fh.write(fig["svg"])
        fig["path"] = os.path.relpath(path, out_dir).replace("\\", "/")
        fig["status"] = "ok"
        figures[name] = fig
        rendered.append({"figure": name, "status": "ok", "chart": fig.get("chart")})
    status = "ok" if figures else "not_applicable"
    note = (
        "%d figure(s) rendered as standalone SVG" % len(figures)
        if figures else
        "no figure was justified by the data shape; a figure is only drawn when the "
        "analysis it would show was actually performed"
    )
    return figures, {"status": status, "backend": "scid.svgplot (pure SVG, no external "
                     "renderer)", "ok": bool(figures), "notes": note,
                     "previews": [f["path"] for f in figures.values()] if figures else [],
                     "attempts": rendered}


def _values_for(cleaned, comp, level):
    rows = cleaned.get("table") or []
    field = comp.get("value_field")
    group_field = comp.get("group_field")
    out = []
    for row in rows:
        if str(row.get(group_field, "")).strip() != str(level).strip():
            continue
        v = row.get(field)
        if isinstance(v, (int, float)) and not isinstance(v, bool) and v == v:
            out.append(float(v))
    return out


def _numbers_for_field(cleaned, field):
    out = []
    for row in cleaned.get("table") or []:
        v = row.get(field)
        if isinstance(v, (int, float)) and not isinstance(v, bool) and v == v:
            out.append(float(v))
    return out


def _slug(text):
    safe = "".join(ch if (ch.isalnum() or ch in "-_") else "_" for ch in str(text))
    return safe.strip("_")[:40] or "field"


def _fmt_p(x):
    if x is None:
        return "n/a"
    if isinstance(x, float):
        if x < 1e-4:
            return "%.2e" % x
        return "%.4g" % x
    return str(x)


def _fatal(out_dir, result, logs, message):
    """Record a fatal input problem and leave a diagnosable file beside the result.

    Both early exits (no case file, unreadable case file) come through here so the
    promise in SKILL.md -- a fatal run leaves ``run_error.json`` -- holds for every
    fatal path, not only the unhandled-exception one.
    """
    log(logs, "FATAL: %s" % message)
    result["status"] = "failed"
    result["uncertainty"].append(message)
    _write(out_dir, result, logs, None, None)
    try:
        os.makedirs(out_dir, exist_ok=True)
        with open(os.path.join(out_dir, "run_error.json"), "w", encoding="utf-8") as fh:
            json.dump({"case_id": result.get("case_id"), "status": "failed",
                       "error": message, "note": "fixed before any analysis ran"},
                      fh, ensure_ascii=False, indent=1)
    except Exception:
        pass
    return 2, result


def run_case(case_path, out_dir, *, work_dir=None):
    """Execute the whole chain for one case.  Returns ``(exit_code, result)``."""
    started = time.time()
    logs = []
    log(logs, "scid %s starting" % VERSION)
    os.makedirs(out_dir, exist_ok=True)
    work_dir = work_dir or os.path.join(out_dir, "work")
    os.makedirs(work_dir, exist_ok=True)

    result = {
        "case_id": None,
        "status": "partial",
        "generated_at": time.strftime("%Y-%m-%dT%H:%M:%S%z"),
        "skill": {"name": "scid-scientific-data-analysis", "version": VERSION},
        "runtime": {"python": platform.python_version(), "platform": platform.platform()},
        "sources": [],
        "evidence": [],
        "change_log": [],
        "uncertainty": [],
        "provenance": {},
        "fault_diagnosis": [],
        "main_result": {},
    }
    change_log = result["change_log"]

    try:
        path = find_case_file(case_path)
    except ValueError as exc:
        return _fatal(out_dir, result, logs, str(exc))
    log(logs, "case file: %s" % path)

    try:
        case, case_prov = _contract.load_case(path)
    except ValueError as exc:
        return _fatal(out_dir, result, logs, str(exc))

    result["case_id"] = (case.get("case_id") or case.get("id") or
                         case.get("caseId") or os.path.splitext(os.path.basename(path))[0])
    log(logs, "case_id: %s" % result["case_id"])
    result["sources"].append({
        "kind": "case",
        "path": case_prov["path"],
        "sha256_short": _io._sha256_short(open(path, "rb").read()),
        "encoding": case_prov["encoding"],
        "role": "the platform's case input, including the output contract",
    })

    contract = _contract.resolve_contract(case)
    log(logs, "contract source=%s fields=%s"
        % (contract["source"], ",".join(contract["fields"])))

    input_dir = _input_dir(case, path)
    log(logs, "input dir: %s" % input_dir)
    # Everything this run writes goes under out_dir; if out_dir sits inside the input
    # tree (common when a case is run in place), it must be skipped or a second run
    # would read the first run's products and stop being reproducible.
    EXCLUDE_DIRS[:] = [os.path.abspath(out_dir)]
    inputs = _collect_inputs(input_dir, path)
    for meta in inputs["files"]:
        result["sources"].append({
            "kind": "input",
            "path": meta["rel"],
            "bytes": meta["bytes"],
            "role": _role_of(meta, inputs),
        })
    change_log.append({
        "step": "inventory",
        "detail": "found %d file(s): %d table(s), %d dictionary(ies), %d workorder(s)"
                  % (len(inputs["files"]), len(inputs["tables"]),
                     len(inputs["dictionaries"]), len(inputs["workorders"])),
    })

    dictionary, dict_notes = _merge_dictionaries(inputs)
    result["uncertainty"].extend(dict_notes)
    log(logs, "dictionary entries: %d" % len(dictionary))

    workorder = _read_workorder(inputs, case)
    if workorder:
        result["sources"].append({
            "kind": "workorder",
            "chars": len(workorder),
            "role": "the cleaning/analysis workorder text used to infer the goal",
        })

    load, attempts = _load_primary_table(inputs, case)
    result["provenance"]["table_selection"] = attempts
    if load is None:
        log(logs, "no usable table; producing an honest partial result")
        result["status"] = "partial"
        result["uncertainty"].append(
            "no readable tabular input was found; the cleaning and analysis steps could "
            "not run, so result.json documents the attempt rather than inventing data"
        )
        result["main_result"] = {
            "status": "not_applicable",
            "note": "this case supplied no table the Skill could read",
            "attempts": attempts,
        }
        _finalise(result, contract, out_dir, logs, None, None, None, contract,
                  inputs, workorder, started)
        return 1, result
    log(logs, "loaded %s: %d rows x %d columns (delimiter %r)"
        % (load.get("source_rel"), len(load["rows"]), len(load["columns"]),
           load.get("delimiter")))
    for note in load.get("notes") or []:
        change_log.append({"step": "read", "field": load.get("source_rel"),
                           "detail": note})
    result["evidence"].append({
        "kind": "raw_snapshot",
        "path": load.get("source_rel"),
        "sha256_short": (load.get("provenance") or {}).get("sha256_short"),
        "rows": len(load["rows"]),
        "columns": len(load["columns"]),
        "encoding": (load.get("provenance") or {}).get("encoding"),
    })

    key_fields = case.get("key_fields") or case.get("key") or None
    if isinstance(key_fields, str):
        key_fields = [key_fields]
    cleaned = _clean.clean_table(load, dictionary=dictionary, workorder=workorder,
                                 key_fields=key_fields)
    log(logs, "cleaned: %d -> %d rows; %d action(s)"
        % (cleaned["rows_in"], cleaned["rows_out"],
           cleaned["log"].summary()["total_actions"]))
    result["fault_diagnosis"] = _faults(cleaned)
    change_log.extend(cleaned["log"].to_list())
    result["uncertainty"].extend(cleaned.get("uncertainty") or [])

    units = {}
    for field, conv in (cleaned.get("units") or {}).items():
        if conv.get("to_unit"):
            units[field] = conv["to_unit"]
        elif (cleaned.get("field_reports") or {}).get(field, {}).get("declared_unit"):
            units[field] = cleaned["field_reports"][field]["declared_unit"]
    for field, prof in (cleaned.get("field_reports") or {}).items():
        if field not in units and prof.get("declared_unit"):
            units[field] = prof["declared_unit"]

    question = _analyze.detect_question(
        dict(case, _rows=cleaned["table"]), workorder, cleaned["columns"],
        cleaned["field_reports"])
    log(logs, "goal=%s group=%s values=%s"
        % (question.get("goal"), question.get("group_field"),
           ",".join(question.get("value_fields") or [])))
    state = _analyze.analyse(cleaned, question=question, units=units, alpha=0.05)
    state["notes"].extend(q for q in (load.get("notes") or []))

    quality = _report.build_quality_table(cleaned, state)
    figures, rendering = _charts(cleaned, state, out_dir)
    log(logs, "figures: %d" % len(figures))

    tables_dir = os.path.join(out_dir, "tables")
    os.makedirs(tables_dir, exist_ok=True)
    cleaned_csv = os.path.join(tables_dir, "cleaned.csv")
    _write_csv(cleaned_csv, cleaned["columns"], cleaned["table"])
    quality_csv = os.path.join(tables_dir, "quality.csv")
    _write_csv(quality_csv, list((quality["fields"][0].keys() if quality["fields"]
                                  else ["field"])), quality["fields"])
    rule_table = os.path.join(tables_dir, "rules.csv")
    _write_csv(rule_table, ["seq", "kind", "field", "n_affected", "rule", "rationale"],
               [{"seq": a["seq"], "kind": a["kind"], "field": a["field"],
                 "n_affected": a["n_affected"], "rule": a["rule"],
                 "rationale": a["rationale"]} for a in cleaned["log"].to_list()])

    result["main_result"] = {
        "table": {
            "source": load.get("source_rel"),
            "rows_in": cleaned["rows_in"],
            "rows_out": cleaned["rows_out"],
            "columns": cleaned["columns"],
            "key_fields": cleaned.get("key_fields"),
            "cleaned_csv": os.path.relpath(cleaned_csv, out_dir).replace("\\", "/"),
        },
        "descriptives": state.get("descriptives") or {},
        "question": question,
        "comparisons": state.get("comparisons") or [],
        "multiplicity": state.get("multiplicity") or {},
        "correlations": state.get("correlations") or [],
        "associations": state.get("associations") or [],
        "quality": quality,
        "figures": {k: {"chart": v.get("chart"), "path": v.get("path"),
                        "why": v.get("why"), "note": v.get("note")}
                    for k, v in figures.items()},
        "steps": state.get("steps") or [],
    }
    result["rendering"] = rendering
    result["evidence"].extend(_evidence(cleaned, state, quality, figures, out_dir))

    report_md = _report.render_markdown(
        state, cleaned, question=question, provenance=result["provenance"],
        figures=figures)
    quality_md = _report.render_quality_markdown(quality, cleaned)

    report_path = os.path.join(out_dir, "report.md")
    with open(report_path, "w", encoding="utf-8") as fh:
        fh.write(report_md)
    quality_path = os.path.join(out_dir, "quality_report.md")
    with open(quality_path, "w", encoding="utf-8") as fh:
        fh.write(quality_md)
    result["main_result"]["report"] = os.path.relpath(report_path, out_dir).replace("\\", "/")
    result["main_result"]["quality_report"] = os.path.relpath(
        quality_path, out_dir).replace("\\", "/")

    exit_code = 0
    if state.get("uncertainty"):
        exit_code = 0  # uncertainty is recorded, not a failure
    if not (state.get("comparisons") or state.get("correlations")):
        result["uncertainty"].append(
            "no inferential test was run for this case: the data did not present a "
            "grouping field or a variable pair the declared rules could test"
        )
        exit_code = 1 if not state.get("descriptives") else 0
    result["status"] = "ok" if exit_code == 0 else "partial"

    _finalise(result, contract, out_dir, logs, report_md, quality_md, cleaned,
              contract, inputs, workorder, started)
    return exit_code, result


def _role_of(meta, inputs):
    if meta in (inputs.get("dictionaries") or []):
        return "data dictionary"
    if meta in (inputs.get("workorders") or []):
        return "workorder"
    if meta in (inputs.get("tables") or []):
        return "input table"
    if meta in (inputs.get("databases") or []):
        return "database"
    if meta in (inputs.get("papers") or []):
        return "reference document"
    return "input file"


def _evidence(cleaned, state, quality, figures, out_dir):
    out = []
    out.append({"kind": "rule_table", "path": "tables/rules.csv",
                "actions": len(cleaned["log"].to_list()),
                "rule": "every action carries its affected row indices, the rule applied "
                        "and the rationale"})
    out.append({"kind": "quality_table", "path": "tables/quality.csv",
                "fields": len(quality["fields"]),
                "rule": "recomputed from the cleaned table, never transcribed"})
    out.append({"kind": "cleaned_table", "path": "tables/cleaned.csv",
                "rows": cleaned["rows_out"]})
    for name, fig in figures.items():
        out.append({"kind": "figure", "path": fig.get("path"), "chart": fig.get("chart")})
    if state.get("descriptives"):
        out.append({"kind": "statistics", "path": "main_result.descriptives",
                    "fields": len(state["descriptives"])})
    return out


def _faults(cleaned):
    out = []
    for field, miss in (cleaned.get("missing") or {}).items():
        for kind, rows in (miss.get("groups") or {}).items():
            if not rows:
                continue
            out.append({
                "field": field,
                "kind": kind,
                "n": len(rows),
                "rows": rows[:50],
                "label": miss.get("counts_labelled", {}).get(kind),
                "note": miss.get("note"),
            })
    for field, outl in (cleaned.get("outliers") or {}).items():
        if not outl.get("flagged"):
            continue
        out.append({
            "field": field,
            "kind": "outlier",
            "n": outl["n_flagged"],
            "rows": outl["flagged"][:50],
            "by_rule": {k: len(v) for k, v in (outl.get("by_rule") or {}).items()},
            "decision": outl.get("decision"),
            "note": outl.get("note"),
        })
    dupes = cleaned.get("duplicates") or {}
    if dupes.get("groups"):
        out.append({
            "field": ",".join(cleaned.get("key_fields") or []),
            "kind": "duplicate",
            "n": dupes["n_groups"],
            "rows": dupes.get("affected_rows", [])[:50],
            "groups": [{"key": g["key"], "rows": g["rows"], "survivor": g["survivor"],
                        "reason": g["reason"]} for g in dupes["groups"][:20]],
            "note": dupes.get("note"),
        })
    twins = cleaned.get("value_twins") or {}
    if twins.get("groups"):
        out.append({
            "field": ",".join(cleaned.get("key_fields") or []),
            "kind": "value_twin",
            "n": twins["n_groups"],
            "rows": sorted({i for g in twins["groups"] for i in g["rows"]})[:50],
            "groups": twins["groups"][:20],
            "decision": {
                "action": "keep_and_flag",
                "rationale": twins["note"],
            },
            "note": twins["note"],
        })
    for field, conv in (cleaned.get("units") or {}).items():
        converted = len(conv.get("converted_rows") or [])
        factors = conv.get("factors") or {}
        # Mixed units carry one factor per spelling instead of a single factor, and
        # those are the cases the fault list has to expose.
        if factors and len(factors) > 1 and converted:
            out.append({"field": field, "kind": "unit_conversion",
                        "from": conv.get("from_unit"), "to": conv.get("to_unit"),
                        "factors": factors,
                        "inverse_factors": conv.get("inverse_factors"),
                        "n": converted, "mapping": conv.get("mapping"),
                        "note": conv.get("note")})
        elif conv.get("factor") and conv.get("factor") != 1.0 \
                and conv.get("from_unit") != conv.get("to_unit"):
            out.append({"field": field, "kind": "unit_conversion",
                        "from": conv.get("from_unit"), "to": conv.get("to_unit"),
                        "factor": conv.get("factor"), "n": converted,
                        "note": conv.get("note")})
    return out


def _write_csv(path, columns, rows):
    import csv

    with open(path, "w", encoding="utf-8", newline="") as fh:
        writer = csv.DictWriter(fh, fieldnames=list(columns), extrasaction="ignore")
        writer.writeheader()
        for row in rows:
            writer.writerow({k: ("" if row.get(k) is None else row.get(k)) for k in columns})


def _finalise(result, contract, out_dir, logs, report_md, quality_md, cleaned,
              contract_obj, inputs, workorder, started):
    """Project the contract, write the logs, and write result.json last."""
    result["provenance"].update({
        "skill": "scid-scientific-data-analysis",
        "skill_version": VERSION,
        "python": platform.python_version(),
        "platform": platform.platform(),
        "started_at": time.strftime("%Y-%m-%dT%H:%M:%S%z", time.localtime(started)),
        # elapsed_s is recorded in the run log only.  It is a wall-clock measurement,
        # so keeping it in the machine-readable result would make two runs of the same
        # case differ by construction -- and reproducibility is a deliverable here.
        "deterministic": True,
        "seeds": {"bootstrap": 0},
        "input_files": len(inputs.get("files") or []),
        "workorder_chars": len(workorder or ""),
        "contract_source": contract_obj.get("source"),
    })
    logs.append("[%s] elapsed %.2fs" % (time.strftime("%H:%M:%S"), time.time() - started))
    if report_md:
        consistency = _report.verify_numbers(report_md, result)
        result["evidence"].append({
            "kind": "report_consistency_check",
            "path": "report.md",
            "ok": consistency["ok"],
            "checked": consistency["checked"],
            "n_unsupported": consistency["n_unsupported"],
            "note": consistency["note"],
        })
        if not consistency["ok"]:
            result["uncertainty"].append(
                "the rendered report quotes %d number(s) that do not resolve to the "
                "result table (%s); the table is authoritative and the prose is the "
                "defect" % (consistency["n_unsupported"],
                            ", ".join(consistency["unsupported"][:8]))
            )
    if quality_md:
        qconsistency = _report.verify_numbers(quality_md, result)
        result["evidence"].append({
            "kind": "quality_report_consistency_check",
            "path": "quality_report.md",
            "ok": qconsistency["ok"],
            "checked": qconsistency["checked"],
            "n_unsupported": qconsistency["n_unsupported"],
            "note": qconsistency["note"],
        })

    _contract.project(result, contract["fields"])
    coverage = _contract.coverage(result, contract)
    result["contract_coverage"] = coverage
    if not coverage["all_present"]:
        result["uncertainty"].append(
            "the contract requires field(s) %s which were not produced"
            % ", ".join(coverage["missing"])
        )
        if result["status"] == "ok":
            result["status"] = "partial"

    logs.append("[%s] exit=%s contract all_present=%s"
                % (time.strftime("%H:%M:%S"), result["status"], coverage["all_present"]))
    _write(out_dir, result, logs, report_md, cleaned)


def _write(out_dir, result, logs, report_md, cleaned):
    logs_dir = os.path.join(out_dir, "logs")
    os.makedirs(logs_dir, exist_ok=True)
    log_path = os.path.join(logs_dir, "run.log")
    with open(log_path, "w", encoding="utf-8") as fh:
        fh.write("\n".join(logs) + "\n")
    result["evidence"].append({"kind": "run_log", "path": "logs/run.log",
                               "lines": len(logs)})
    prov_path = os.path.join(out_dir, "provenance.json")
    with open(prov_path, "w", encoding="utf-8") as fh:
        json.dump(result.get("provenance") or {}, fh, ensure_ascii=False, indent=1,
                  default=str)
    rj = os.path.join(out_dir, "result.json")
    with open(rj, "w", encoding="utf-8") as fh:
        json.dump(result, fh, ensure_ascii=False, indent=1, default=_json_default)
    return rj


def _json_default(obj):
    if isinstance(obj, float):
        if obj != obj or obj in (float("inf"), float("-inf")):
            return None
        return obj
    if isinstance(obj, (set, tuple)):
        return list(obj)
    return str(obj)


def main(argv=None):
    argv = list(sys.argv[1:] if argv is None else argv)
    case_path = None
    out_dir = None
    work_dir = None
    for i, arg in enumerate(argv):
        if arg == "--case" and i + 1 < len(argv):
            case_path = argv[i + 1]
        elif arg == "--out" and i + 1 < len(argv):
            out_dir = argv[i + 1]
        elif arg == "--work" and i + 1 < len(argv):
            work_dir = argv[i + 1]
        elif arg in ("-h", "--help"):
            print(__doc__)
            return 0
        elif arg == "--version":
            print(VERSION)
            return 0
    if out_dir is None:
        out_dir = os.environ.get("SCID_OUT", "/app/output")
    if case_path is None:
        case_path = os.environ.get("SCID_CASE", "/input/case.json")
    try:
        code, result = run_case(case_path, out_dir, work_dir=work_dir)
    except Exception:
        traceback.print_exc()
        try:
            os.makedirs(out_dir, exist_ok=True)
            payload = {
                "case_id": os.path.basename(str(case_path)),
                "status": "failed",
                "error": traceback.format_exc()[-2000:],
                "note": "the run raised an unhandled exception; no result was computed",
            }
            with open(os.path.join(out_dir, "result.json"), "w", encoding="utf-8") as fh:
                json.dump(payload, fh, ensure_ascii=False, indent=1)
            # A fatal run also leaves the traceback beside the outputs, because the
            # result.json is the artifact a reader opens first and it is terse.
            trace = traceback.format_exc()
            with open(os.path.join(out_dir, "run_error.json"), "w",
                      encoding="utf-8") as fh:
                json.dump({"case_id": payload["case_id"], "status": "failed",
                           "case_path": os.path.abspath(str(case_path)),
                           "out_dir": os.path.abspath(out_dir),
                           "traceback": trace[-8000:]}, fh, ensure_ascii=False,
                          indent=1)
        except Exception:
            pass
        return 2
    print(json.dumps({
        "case_id": result.get("case_id"),
        "status": result.get("status"),
        "contract_all_present": (result.get("contract_coverage") or {}).get("all_present"),
        "rows_in": ((result.get("main_result") or {}).get("table") or {}).get("rows_in"),
        "rows_out": ((result.get("main_result") or {}).get("table") or {}).get("rows_out"),
        "figures": len(((result.get("rendering") or {}).get("previews")) or []),
        "out": os.path.abspath(out_dir),
    }, ensure_ascii=False, indent=1))
    return code


if __name__ == "__main__":
    sys.exit(main())