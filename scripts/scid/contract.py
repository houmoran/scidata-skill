# -*- coding: utf-8 -*-
"""Platform output-contract resolution.

The platform hands each case an ``output_contract`` inside ``/input/case.json``.
It is *authoritative*: the fields listed there are the fields ``result.json``
must carry.  This module never invents a field list and never asserts coverage
it has not computed.

Two rules drive everything here:

1. The contract is read from the **input case object**, not from our own output.
2. ``all_present`` is the result of comparing the emitted result against the
   resolved contract.  It is never written as a literal ``True``.
"""

import json
import os

__all__ = [
    "CONTRACT_KEYS",
    "FIELD_SYNONYMS",
    "DEFAULT_FIELDS",
    "resolve_contract",
    "field_aliases",
    "coverage",
    "project",
    "load_case",
]

#: Spellings of the contract key seen in case files.
CONTRACT_KEYS = (
    "output_contract",
    "outputContract",
    "output-contract",
    "delivery_contract",
    "result_contract",
)

#: Names the contract may use for its list of required fields.
FIELD_LIST_KEYS = ("required_fields", "requiredFields", "required", "fields", "outputs")

#: Canonical output field -> accepted spellings in a contract.
FIELD_SYNONYMS = {
    "case_id": ("case_id", "caseId", "id"),
    "status": ("status", "run_status", "state"),
    "main_result": (
        "main_result",
        "mainResult",
        "results",
        "result",
        "analysis_result",
        "findings",
    ),
    "sources": ("sources", "source", "inputs", "input_sources", "data_sources"),
    "evidence": (
        "evidence",
        "quality_evidence",
        "reproducibility_evidence",
        "artifacts",
    ),
    "change_log": (
        "change_log",
        "changelog",
        "change_records",
        "changes",
        "modifications",
    ),
    "uncertainty": (
        "uncertainty",
        "uncertainties",
        "uncertainty_notes",
        "limitations",
        "caveats",
    ),
    "provenance": (
        "provenance",
        "lineage",
        "run_provenance",
        "execution_provenance",
    ),
    "fault_diagnosis": (
        "fault_diagnosis",
        "faults",
        "data_quality_issues",
        "anomalies",
    ),
    "contract_coverage": (
        "contract_coverage",
        "output_contract",
        "coverage",
        "contract",
    ),
    "rendering": ("rendering", "figures", "previews", "visuals"),
    "cleaned_table": (
        "cleaned_table",
        "cleaned_data",
        "clean_table",
        "dataset",
    ),
    "statistics": ("statistics", "stats", "statistical_results"),
    "figures": ("figures", "plots", "charts"),
    "report": ("report", "report_path", "markdown_report"),
}

#: Emitted when the case carries no contract at all.  Documented in SKILL.md as
#: our own superset; results produced against it are marked
#: ``contract_source: "skill_default"`` so nobody mistakes it for the platform's.
DEFAULT_FIELDS = (
    "case_id",
    "status",
    "main_result",
    "sources",
    "evidence",
    "change_log",
    "uncertainty",
    "provenance",
    "contract_coverage",
)


def _as_dict(value):
    return value if isinstance(value, dict) else None


def _iter_candidates(case, depth=0):
    """Yield every dict that could be the contract, breadth-first, bounded."""
    if depth > 3 or not isinstance(case, dict):
        return
    for key in CONTRACT_KEYS:
        if key in case:
            found = _as_dict(case[key])
            if found is not None:
                yield key, found
            elif isinstance(case[key], (list, tuple)):
                yield key, {"required_fields": list(case[key])}
    for key, value in case.items():
        if isinstance(key, str) and key.lower().replace("-", "_") in {
            k.lower().replace("-", "_") for k in CONTRACT_KEYS
        }:
            found = _as_dict(value)
            if found is not None:
                yield key, found
    for key in ("input", "inputs", "case", "payload", "request", "meta", "task"):
        child = _as_dict(case.get(key))
        if child is not None:
            for item in _iter_candidates(child, depth + 1):
                yield item


def resolve_contract(case):
    """Return ``{fields, source, raw, notes}`` for the platform contract.

    ``source`` is ``"platform"`` when the contract came from the case, or
    ``"skill_default"`` when the case carried none.  ``fields`` preserves the
    contract's order and de-duplicates.
    """
    notes = []
    for key, found in _iter_candidates(case):
        for list_key in FIELD_LIST_KEYS:
            value = found.get(list_key)
            if isinstance(value, (list, tuple)) and value:
                fields = []
                for item in value:
                    if isinstance(item, str) and item.strip():
                        name = item.strip()
                        if name not in fields:
                            fields.append(name)
                    elif isinstance(item, dict):
                        name = item.get("name") or item.get("field") or item.get("key")
                        if isinstance(name, str) and name.strip():
                            name = name.strip()
                            if name not in fields:
                                fields.append(name)
                        else:
                            notes.append(
                                "a contract entry is an object without a name/field/key; skipped"
                            )
                if fields:
                    notes.append(
                        "contract located at key %r via %r" % (key, list_key)
                    )
                    return {
                        "fields": fields,
                        "source": "platform",
                        "raw": found,
                        "notes": notes,
                    }
                notes.append("contract key %r carried an empty field list" % key)
    notes.append(
        "the input case carried no readable output_contract; "
        "falling back to the Skill's documented default field set"
    )
    return {
        "fields": list(DEFAULT_FIELDS),
        "source": "skill_default",
        "raw": None,
        "notes": notes,
    }


def field_aliases(name):
    """Return the accepted spellings for a contract field, canonical first."""
    lowered = name.strip().lower().replace("-", "_").replace(" ", "_")
    for canonical, spellings in FIELD_SYNONYMS.items():
        if lowered == canonical or lowered in {
            s.lower().replace("-", "_").replace(" ", "_") for s in spellings
        }:
            return (canonical,) + tuple(spellings)
    return (name,)


def _is_placeholder(value):
    """True when a value is the not_produced marker rather than real content."""
    return isinstance(value, dict) and value.get("status") == "not_produced"


def project(result, fields):
    """Ensure every contract field is present in ``result``.

    A field we genuinely did not produce is emitted as an explicit
    ``not_produced`` object naming the reason.  Emitting a placeholder is
    honest; silently claiming the field was produced would not be.

    Crucially, a field the Skill *did* produce is never replaced: an externally
    injected contract must not overwrite real content with a placeholder.
    """
    filled = []
    for name in fields:
        if name in result and not _is_placeholder(result[name]):
            continue
        alias = None
        for candidate in field_aliases(name):
            if candidate in result and not _is_placeholder(result[candidate]):
                alias = candidate
                break
        if alias is not None:
            result[name] = result[alias]
            filled.append({"field": name, "filled_from": alias})
            continue
        if name in result and _is_placeholder(result[name]):
            filled.append({"field": name, "filled_from": None, "kept": "placeholder"})
            continue
        result[name] = {
            "status": "not_produced",
            "reason": (
                "this case does not require or supply the inputs for %r; "
                "emitted explicitly rather than fabricated" % name
            ),
        }
        filled.append({"field": name, "filled_from": None})
    return filled


def coverage(result, contract):
    """Compute contract coverage honestly.

    Returns ``{fields, present, missing, all_present, source, filled, notes}``
    where ``all_present`` is the computed boolean, never a literal.
    """
    fields = list(contract.get("fields") or [])
    present = [f for f in fields if f in result]
    missing = [f for f in fields if f not in result]
    genuinely = [
        f
        for f in present
        if not (
            isinstance(result.get(f), dict)
            and result[f].get("status") == "not_produced"
        )
    ]
    return {
        "fields": fields,
        "present": present,
        "missing": missing,
        "all_present": bool(fields) and not missing,
        "genuinely_produced": genuinely,
        "not_produced": [f for f in present if f not in genuinely],
        "source": contract.get("source"),
        "notes": contract.get("notes") or [],
    }


def load_case(path):
    """Read a case.json from disk, tolerating BOM and a couple of shapes."""
    with open(path, "rb") as fh:
        raw = fh.read()
    for encoding in ("utf-8-sig", "utf-8", "gb18030", "cp1252", "latin-1"):
        try:
            text = raw.decode(encoding)
        except UnicodeDecodeError:
            continue
        break
    else:  # pragma: no cover - latin-1 never fails
        text = raw.decode("latin-1", "replace")
        encoding = "latin-1"
    try:
        data = json.loads(text)
    except ValueError as exc:
        raise ValueError("case file %s is not valid JSON: %s" % (path, exc))
    if not isinstance(data, dict):
        raise ValueError("case file %s must contain a JSON object" % path)
    return data, {"encoding": encoding, "bytes": len(raw), "path": os.path.abspath(path)}