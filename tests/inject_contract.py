# -*- coding: utf-8 -*-
"""Contract-injection self-test: prove the contract is read, not hardcoded.

The platform puts ``output_contract`` in ``/input/case.json`` at run time.  A Skill
that hardcodes the field list passes on the day it is written and silently drops
fields when the platform changes the contract.  This test proves the difference:

1. Take a fixture case.
2. Inject a required field the Skill has never heard of (``provenance_v2_field``),
   plus one it knows (``case_id``).
3. Run the Skill.
4. Assert the unknown field **appears** in ``result.json`` — emitted as an explicit
   ``not_produced`` object, never fabricated — and that ``contract_coverage``
   reports it.

A Skill that hardcodes its output fields fails step 4, because the injected field
cannot appear in a list it never read.
"""

import json
import os
import shutil
import subprocess
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
RUN = os.path.join(ROOT, "scripts", "run.py")
FIXTURES = os.path.join(HERE, "fixtures")

RESULTS = []


def check(name, fn):
    try:
        detail = fn()
        RESULTS.append((name, True, detail or ""))
        print("PASS %s%s" % (name, (" -- " + str(detail)) if detail else ""))
    except AssertionError as exc:
        RESULTS.append((name, False, str(exc)))
        print("FAIL %s: %s" % (name, exc))
    except Exception as exc:  # noqa: BLE001
        RESULTS.append((name, False, "%s: %s" % (type(exc).__name__, exc)))
        print("FAIL %s: %s: %s" % (name, type(exc).__name__, exc))


INJECTED = ["case_id", "status", "provenance_v2_field", "a_field_from_the_future"]


def stage(fixture):
    """Copy a fixture into a temp dir and rewrite its contract."""
    tmp = tempfile.mkdtemp(prefix="scid_inject_")
    for name in os.listdir(os.path.join(FIXTURES, fixture)):
        src = os.path.join(FIXTURES, fixture, name)
        dst = os.path.join(tmp, name)
        if os.path.isdir(src):
            shutil.copytree(src, dst)
        else:
            shutil.copy2(src, dst)
    case_path = os.path.join(tmp, "case.json")
    with open(case_path, encoding="utf-8") as fh:
        case = json.load(fh)
    case["output_contract"] = {"required_fields": list(INJECTED)}
    with open(case_path, "w", encoding="utf-8") as fh:
        json.dump(case, fh, ensure_ascii=False, indent=1)
    return tmp, case_path


def run(case_path, out_dir):
    proc = subprocess.run([sys.executable, RUN, "--case", case_path, "--out", out_dir],
                          cwd=ROOT, capture_output=True, text=True, errors="replace",
                          timeout=900)
    rj = os.path.join(out_dir, "result.json")
    result = None
    if os.path.exists(rj):
        with open(rj, encoding="utf-8") as fh:
            result = json.load(fh)
    return proc, result


def main():
    tmp, case_path = stage("case_b")
    out_dir = tempfile.mkdtemp(prefix="scid_inject_out_")
    try:
        holder = {}

        def runs():
            proc, result = run(case_path, out_dir)
            holder["proc"] = proc
            holder["result"] = result
            assert proc.returncode in (0, 1), "exit %r; stderr: %s" % (
                proc.returncode, proc.stderr[-900:])
            assert result is not None, "no result.json"
            return "exit=%d" % proc.returncode

        check("injected_contract_run_completes", runs)

        def unknown_field_present():
            result = holder["result"]
            for name in INJECTED:
                assert name in result, (
                    "contract field %r is absent from result.json; the Skill did not "
                    "read the injected contract" % name)
            return "all %d injected fields present" % len(INJECTED)

        check("every_injected_field_appears", unknown_field_present)

        def unknown_field_marked_not_produced():
            result = holder["result"]
            block = result.get("provenance_v2_field")
            assert isinstance(block, dict), (
                "the unknown field is %r, not the explicit not_produced object" % type(block))
            assert block.get("status") == "not_produced", (
                "the unknown field claims to be produced: %r" % block.get("status"))
            assert block.get("reason"), "the not_produced object carries no reason"
            return "status=%s" % block.get("status")

        check("unknown_field_is_marked_not_produced", unknown_field_marked_not_produced)

        def coverage_is_computed():
            result = holder["result"]
            cov = result.get("contract_coverage") or {}
            assert cov.get("source") == "platform", (
                "coverage source is %r, expected platform" % cov.get("source"))
            assert cov.get("all_present") is True, (
                "injected fields missing from coverage: %r" % (cov.get("missing"),))
            assert set(INJECTED).issubset(set(cov.get("fields") or [])), (
                "coverage fields %r do not include the injected set" % (cov.get("fields"),))
            produced = set(cov.get("genuinely_produced") or [])
            assert "provenance_v2_field" not in produced, (
                "the unknown field is listed as genuinely produced")
            assert "case_id" in produced, (
                "a field the Skill really produced is not listed as genuinely produced")
            return "source=%s, %d fields, genuinely produced %d" % (
                cov.get("source"), len(cov.get("fields") or []), len(produced))

        check("coverage_is_computed_not_asserted", coverage_is_computed)

        def no_hardcoded_all_present():
            scripts = os.path.join(ROOT, "scripts")
            offenders = []
            for root, _dirs, files in os.walk(scripts):
                for name in files:
                    if not name.endswith(".py"):
                        continue
                    path = os.path.join(root, name)
                    with open(path, encoding="utf-8", errors="ignore") as fh:
                        text = fh.read()
                    for line_no, line in enumerate(text.splitlines(), 1):
                        if line.strip().startswith("#"):
                            continue
                        if '"all_present": True' in line or "'all_present': True" in line:
                            offenders.append("%s:%d" % (
                                os.path.relpath(path, ROOT), line_no))
            assert not offenders, (
                "all_present is written as a literal True at %r" % (offenders,))
            return "no literal all_present in any script"

        check("all_present_is_never_literal_true", no_hardcoded_all_present)

        def absent_contract_falls_back_honestly():
            tmp2, case_path2 = stage("case_a")
            try:
                with open(case_path2, encoding="utf-8") as fh:
                    case = json.load(fh)
                del case["output_contract"]
                with open(case_path2, "w", encoding="utf-8") as fh:
                    json.dump(case, fh, ensure_ascii=False, indent=1)
                out2 = tempfile.mkdtemp(prefix="scid_inject_out2_")
                try:
                    proc, result = run(case_path2, out2)
                    assert result is not None, "no result.json for the contract-less case"
                    cov = result.get("contract_coverage") or {}
                    assert cov.get("source") == "skill_default", (
                        "a case with no contract reported source %r; it must admit the "
                        "fallback" % cov.get("source"))
                    return "source=skill_default, %d default fields" % len(
                        cov.get("fields") or [])
                finally:
                    shutil.rmtree(out2, ignore_errors=True)
            finally:
                shutil.rmtree(tmp2, ignore_errors=True)

        check("contract_less_case_admits_the_fallback",
              absent_contract_falls_back_honestly)
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
        shutil.rmtree(out_dir, ignore_errors=True)

    passed = sum(1 for _n, ok, _d in RESULTS if ok)
    total = len(RESULTS)
    print("")
    print("%s %d/%d" % ("PASS" if passed == total else "FAIL", passed, total))
    if passed != total:
        print("")
        for name, ok, detail in RESULTS:
            if not ok:
                print("  - %s: %s" % (name, detail))
    return 0 if passed == total else 1


if __name__ == "__main__":
    sys.exit(main())