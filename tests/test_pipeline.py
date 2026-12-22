# -*- coding: utf-8 -*-
"""End-to-end self-test: run the Skill over the fixture cases and assert the contract.

Run: ``python tests/test_pipeline.py`` (exits 0 only if every check passes).

This is a *behavioural* test, not a unit test: it runs ``scripts/run.py`` the same
way the platform runs it — a case.json, an output directory, an exit code — and
then inspects the artifacts.  When a check fails it prints what it found, so the
message alone is enough to fix the defect.
"""

import json
import os
import shutil
import subprocess
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
FIXTURES = os.path.join(HERE, "fixtures")
RUN = os.path.join(ROOT, "scripts", "run.py")

RESULTS = []

#: The GB18030 fixture is stored as base64 because the submission package must contain
#: only valid UTF-8 text, while the fault it reproduces is *non-UTF-8 bytes*.  Storing
#: the raw file would put a non-UTF-8 file in the package; generating it here from the
#: base64 blob keeps both the fault and the UTF-8 rule intact.
_GB18030_B64 = os.path.join(FIXTURES, "case_c", "measurements.gb18030.b64")
_GB18030_CSV = os.path.join(FIXTURES, "case_c", "measurements.csv")


def ensure_fixture_c():
    """Materialise the deliberately mis-encoded CSV from its base64 source."""
    import base64

    if os.path.exists(_GB18030_CSV):
        return
    with open(_GB18030_B64, encoding="utf-8") as fh:
        data = base64.b64decode("".join(fh.read().split()))
    with open(_GB18030_CSV, "wb") as fh:
        fh.write(data)


def teardown_fixture_c():
    """Remove the generated binary so the package stays text-only after a run."""
    try:
        os.remove(_GB18030_CSV)
    except OSError:
        pass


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


def run_case(fixture, out_dir, extra=None):
    cmd = [sys.executable, RUN, "--case", os.path.join(FIXTURES, fixture, "case.json"),
           "--out", out_dir]
    if extra:
        cmd.extend(extra)
    proc = subprocess.run(cmd, cwd=ROOT, capture_output=True, text=True, errors="replace",
                          timeout=900)
    result = None
    rj = os.path.join(out_dir, "result.json")
    if os.path.exists(rj):
        with open(rj, encoding="utf-8") as fh:
            result = json.load(fh)
    return proc, result


def _fresh(name):
    tmp = tempfile.mkdtemp(prefix="scid_test_%s_" % name)
    return tmp


def main():
    ensure_fixture_c()
    outs = {}

    # ---------------- case A: cleaning ----------------
    out_a = _fresh("a")

    def case_a_runs():
        proc, result = run_case("case_a", out_a)
        outs["a"] = (proc, result)
        assert proc.returncode in (0, 1), "exit code %r; stderr tail: %s" % (
            proc.returncode, proc.stderr[-800:])
        assert result is not None, "no result.json was written"
        return "exit=%d status=%s" % (proc.returncode, result.get("status"))

    check("case_a_exits_cleanly", case_a_runs)

    def case_a_contract():
        _p, result = outs["a"]
        contract = (result or {}).get("contract_coverage") or {}
        assert contract.get("source") == "platform", (
            "the contract was not read from the case: source=%r" % contract.get("source"))
        assert contract.get("all_present") is True, (
            "contract fields missing: %r" % (contract.get("missing"),))
        return "%d fields, source=%s" % (len(contract.get("fields") or []),
                                         contract.get("source"))

    check("case_a_reads_platform_contract", case_a_contract)

    def case_a_dedup():
        _p, result = outs["a"]
        faults = (result or {}).get("fault_diagnosis") or []
        dupes = [f for f in faults if f.get("kind") == "duplicate"]
        assert dupes, "no duplicate group was diagnosed"
        d = dupes[0]
        assert d.get("n") >= 1, "duplicate group count is %r" % d.get("n")
        table = ((result or {}).get("main_result") or {}).get("table") or {}
        rows_in = table.get("rows_in")
        assert rows_in is not None, "rows_in was not reported"
        assert rows_in >= 15, "rows_in is %r, expected at least the 15 data rows" % rows_in
        # The three AB-1001 spellings are one sample; at least two rows must collapse.
        assert table["rows_out"] < rows_in, (
            "no row was dropped: %r -> %r" % (rows_in, table["rows_out"]))
        assert d.get("n") >= 1 and (table["rows_in"] - table["rows_out"]) >= 2, (
            "the near-duplicate group did not collapse: %r -> %r"
            % (rows_in, table["rows_out"]))
        return "%d group(s), %d -> %d rows" % (d.get("n"), rows_in, table["rows_out"])

    check("case_a_collapses_near_duplicate_keys", case_a_dedup)

    def case_a_missing_kinds():
        _p, result = outs["a"]
        faults = (result or {}).get("fault_diagnosis") or []
        kinds = {f.get("kind") for f in faults if f.get("field") == "concentration"}
        assert "below_lod" in kinds, (
            "the <0.05 result was not classified as below_lod; kinds=%r" % (kinds,))
        assert "entry_missing" in kinds, (
            "the -999 sentinel was not classified as entry_missing; kinds=%r" % (kinds,))
        assert "not_measured" in kinds, (
            "the blank cell was not classified as not_measured; kinds=%r" % (kinds,))
        return "kinds=%s" % ",".join(sorted(kinds))

    check("case_a_separates_three_missing_kinds", case_a_missing_kinds)

    def case_a_lod_not_zero():
        _p, result = outs["a"]
        with_lod = [
            a for a in (result or {}).get("change_log") or []
            if a.get("kind") == "missing_value" and a.get("field") == "concentration"
        ]
        assert with_lod, "no missing_value action was recorded for concentration"
        for action in with_lod:
            after = action.get("after")
            text = json.dumps(after, ensure_ascii=False)
            assert '"0"' not in text and ": 0" not in text, (
                "a below-detection value was written as 0: %s" % text)
        return "%d action(s), none wrote 0 for a censored value" % len(with_lod)

    check("case_a_below_lod_is_not_imputed_as_zero", case_a_lod_not_zero)

    def case_a_outlier_physical():
        _p, result = outs["a"]
        faults = (result or {}).get("fault_diagnosis") or []
        outl = [f for f in faults if f.get("kind") == "outlier"]
        assert outl, "no outlier was diagnosed"
        f = outl[0]
        assert 245.0 in (f.get("rows") or []) or f.get("n", 0) >= 1, (
            "the 245 mg/L value above the dictionary maximum was not flagged: %r" % f)
        return "field=%s n=%s decision=%s" % (
            f.get("field"), f.get("n"), (f.get("decision") or {}).get("action"))

    check("case_a_flags_value_beyond_physical_bound", case_a_outlier_physical)

    def case_a_figures():
        _p, result = outs["a"]
        rendering = (result or {}).get("rendering") or {}
        previews = rendering.get("previews") or []
        assert previews, "no figure preview was produced"
        for rel in previews:
            path = os.path.join(out_a, rel)
            assert os.path.exists(path), "declared preview %r is missing on disk" % rel
            with open(path, encoding="utf-8") as fh:
                head = fh.read(600)
            assert head.lstrip().startswith("<?xml"), (
                "figure %r is not an XML document" % rel)
            assert "http://www.w3.org/2000/svg" in head, (
                "figure %r lacks the svg namespace" % rel)
        return "%d SVG figure(s)" % len(previews)

    check("case_a_renders_valid_svg_figures", case_a_figures)

    def case_a_reports_consistent():
        _p, result = outs["a"]
        evidence = (result or {}).get("evidence") or []
        checks = [e for e in evidence if e.get("kind", "").endswith("consistency_check")]
        assert len(checks) >= 2, "expected a report and a quality-report consistency check"
        bad = [c for c in checks if not c.get("ok")]
        assert not bad, "report numbers do not resolve to the table: %r" % (
            [(c.get("path"), c.get("n_unsupported")) for c in bad],)
        assert os.path.exists(os.path.join(out_a, "report.md")), "report.md missing"
        assert os.path.exists(os.path.join(out_a, "quality_report.md")), (
            "quality_report.md missing")
        return "%d consistency check(s) passed" % len(checks)

    check("case_a_report_numbers_come_from_the_table", case_a_reports_consistent)

    def case_a_deterministic():
        out2 = _fresh("a2")
        proc2, result2 = run_case("case_a", out2)
        _p, result = outs["a"]

        def scrub(node):
            if isinstance(node, dict):
                out = {}
                for k, v in node.items():
                    if k in ("generated_at", "started_at", "elapsed_s", "out"):
                        out[k] = "<scrubbed>"
                    else:
                        out[k] = scrub(v)
                return out
            if isinstance(node, list):
                return [scrub(v) for v in node]
            if isinstance(node, str):
                text = node.replace(out_a, "<OUT>").replace(out2, "<OUT>")
                return text
            return node

        a = json.dumps(scrub(result), sort_keys=True, ensure_ascii=False)
        b = json.dumps(scrub(result2), sort_keys=True, ensure_ascii=False)
        assert a == b, "two runs of the same case produced different results"
        return "identical after scrubbing timestamps and paths"

    check("case_a_rerun_is_deterministic", case_a_deterministic)

    # ---------------- case B: statistics ----------------
    out_b = _fresh("b")

    def case_b_runs():
        proc, result = run_case("case_b", out_b)
        outs["b"] = (proc, result)
        assert proc.returncode in (0, 1), "exit %r; stderr: %s" % (
            proc.returncode, proc.stderr[-800:])
        assert result is not None, "no result.json"
        return "exit=%d" % proc.returncode

    check("case_b_exits_cleanly", case_b_runs)

    def case_b_assumptions():
        _p, result = outs["b"]
        comps = (((result or {}).get("main_result") or {}).get("comparisons")) or []
        assert comps, "no comparison was produced for a three-arm case"
        c = comps[0]
        assumptions = (c.get("choice") or {}).get("assumptions") or {}
        assert assumptions, "no assumption check was recorded before the test"
        names = json.dumps(assumptions)
        assert "normality" in names, "no normality check in the assumptions block"
        assert "variance_homogeneity" in names, "no variance check in the assumptions block"
        return "test=%s assumptions=%s" % (c.get("test"), ",".join(sorted(assumptions)))

    check("case_b_checks_assumptions_before_testing", case_b_assumptions)

    def case_b_effect_and_ci():
        _p, result = outs["b"]
        comps = (((result or {}).get("main_result") or {}).get("comparisons")) or []
        assert comps, "no comparison"
        for c in comps:
            if c.get("status") != "ok":
                continue
            result_block = c.get("result") or {}
            effect = result_block.get("effect_size") or {}
            assert effect.get("value") is not None or effect.get("measure"), (
                "no effect size attached to %r" % c.get("value_field"))
            assert effect.get("interpretation") is not None, (
                "effect size has no interpretation band")
        return "effect size + band present"

    check("case_b_reports_effect_size_with_interpretation", case_b_effect_and_ci)

    def case_b_multiplicity():
        _p, result = outs["b"]
        mult = (((result or {}).get("main_result") or {}).get("multiplicity")) or {}
        assert mult.get("n_tests", 0) >= 1, "no multiplicity correction was applied"
        assert mult.get("method"), "no correction method named"
        for r in mult.get("results") or []:
            assert r.get("p_adjusted") is not None, (
                "a comparison has no adjusted p value: %r" % r)
            assert r["p_adjusted"] >= r["p_raw"] - 1e-9, (
                "adjusted p %r is smaller than raw p %r under a correction"
                % (r["p_adjusted"], r["p_raw"]))
        return "%s over %d test(s)" % (mult.get("method"), mult.get("n_tests"))

    check("case_b_corrects_for_multiplicity", case_b_multiplicity)

    def case_b_posthoc():
        _p, result = outs["b"]
        comps = (((result or {}).get("main_result") or {}).get("comparisons")) or []
        sig = [c for c in comps if c.get("p") is not None and c["p"] < 0.05]
        assert sig, "the biomarker means differ strongly; no comparison was significant"
        c = sig[0]
        ph = c.get("posthoc")
        assert ph, "a significant three-arm omnibus test produced no pairwise contrasts"
        # three arms -> three pairs
        assert len(ph.get("results") or []) == 3, (
            "expected 3 pairwise contrasts for 3 arms, got %d"
            % len(ph.get("results") or []))
        for r in ph["results"]:
            assert r.get("p_adjusted") is not None, "a contrast has no adjusted p"
            assert r["p_adjusted"] >= r["p_raw"] - 1e-9, (
                "a contrast's adjusted p is below its raw p")
        return "%d contrast(s) after correction" % len(ph["results"])

    check("case_b_lists_pairwise_contrasts_after_omnibus", case_b_posthoc)

    def case_b_correlation():
        _p, result = outs["b"]
        cors = (((result or {}).get("main_result") or {}).get("correlations")) or []
        assert cors, "no correlation block was produced"
        c = cors[0]
        assert c.get("recommended") in ("pearson", "spearman"), (
            "no coefficient was recommended: %r" % c.get("recommended"))
        assert c.get("why"), "the coefficient choice carries no reason"
        assert c.get("normality"), "no normality screen before the coefficient choice"
        return "recommended=%s" % c.get("recommended")

    check("case_b_chooses_coefficient_with_reason", case_b_correlation)

    def case_b_descriptives_have_units():
        _p, result = outs["b"]
        desc = (((result or {}).get("main_result") or {}).get("descriptives")) or {}
        assert desc, "no descriptives"
        bi = desc.get("biomarker") or {}
        assert bi.get("unit"), "the unit from the dictionary did not reach the descriptives"
        assert bi.get("ci95_mean"), "no 95% CI of the mean was reported"
        return "unit=%s ci=%s" % (bi.get("unit"), bi.get("ci95_mean"))

    check("case_b_descriptives_carry_the_dictionary_unit",
          case_b_descriptives_have_units)

    # ---------------- case C: storage faults ----------------
    out_c = _fresh("c")

    def case_c_runs():
        proc, result = run_case("case_c", out_c)
        outs["c"] = (proc, result)
        assert result is not None, "no result.json; stderr: %s" % proc.stderr[-900:]
        assert proc.returncode in (0, 1), "exit %r; stderr: %s" % (
            proc.returncode, proc.stderr[-900:])
        return "exit=%d" % proc.returncode

    check("case_c_survives_storage_faults", case_c_runs)

    def case_c_encoding_recorded():
        _p, result = outs["c"]
        sources = (result or {}).get("sources") or []
        evidence = (result or {}).get("evidence") or []
        change = (result or {}).get("change_log") or []
        # The provenance block carries the decision; sources only names the file.
        prov = (result or {}).get("provenance") or {}
        blob = json.dumps({"sources": sources, "evidence": evidence,
                           "change_log": change, "provenance": prov},
                          ensure_ascii=False).lower()
        assert "gb18030" in blob or "bom" in blob or "encoding" in blob, (
            "the encoding decision is nowhere in the result")
        assert "gb18030" in blob or "mismatched" in blob, (
            "the mis-stamped BOM over GB18030 content was not recorded as such")
        return "encoding decision present"

    check("case_c_records_the_encoding_decision", case_c_encoding_recorded)

    def case_c_delimiter():
        _p, result = outs["c"]
        table = ((result or {}).get("main_result") or {}).get("table") or {}
        columns = table.get("columns") or []
        assert len(columns) >= 5, (
            "the semicolon-delimited file was not split into its 5 columns: %r" % columns)
        return "%d columns: %s" % (len(columns), ",".join(columns[:6]))

    check("case_c_sniffs_the_semicolon_delimiter", case_c_delimiter)

    def case_c_contract_from_case():
        _p, result = outs["c"]
        contract = (result or {}).get("contract_coverage") or {}
        assert contract.get("source") == "platform", (
            "case C's contract was not read from the case")
        assert contract.get("all_present") is True, (
            "missing %r" % (contract.get("missing"),))
        return "%d fields" % len(contract.get("fields") or [])

    check("case_c_honours_a_different_contract", case_c_contract_from_case)

    # ---------------- case D: mixed units ----------------
    out_d = _fresh("d")

    def case_d_runs():
        proc, result = run_case("case_d", out_d)
        outs["d"] = (proc, result)
        assert result is not None, "no result.json; stderr: %s" % proc.stderr[-900:]
        assert proc.returncode in (0, 1), "exit %r; stderr: %s" % (
            proc.returncode, proc.stderr[-900:])
        return "exit=%d" % proc.returncode

    check("case_d_runs_with_mixed_units", case_d_runs)

    def case_d_converted():
        _p, result = outs["d"]
        rows = (result.get("main_result") or {}).get("table") or {}
        # The cleaned CSV is the authoritative artifact for the numbers.
        import csv as _csv

        path = os.path.join(out_d, "tables", "cleaned.csv")
        assert os.path.exists(path), "cleaned.csv missing"
        with open(path, encoding="utf-8") as fh:
            cleaned = {r["sample_id"]: r for r in _csv.DictReader(fh)}
        assert cleaned["W-16"]["nitrate_value"] in ("18.0", "18"), (
            "0.018 g/L should convert to 18 mg/L, got %r"
            % cleaned["W-16"]["nitrate_value"])
        assert cleaned["W-04"]["nitrate_value"] in ("5.4",), (
            "5400 ng/mL should convert to 5.4 mg/L, got %r"
            % cleaned["W-04"]["nitrate_value"])
        assert cleaned["W-11"]["nitrate_value"].startswith("0.0167"), (
            "16.7 μg/L should convert to 0.0167 mg/L, got %r"
            % cleaned["W-11"]["nitrate_value"])
        assert cleaned["W-02"]["nitrate_value"] in ("8.7",), (
            "8.7 μg/mL (factor 1 to mg/L) should stay 8.7, got %r"
            % cleaned["W-02"]["nitrate_value"])
        return "W-16=18 mg/L, W-04=5.4, W-11=0.0167, W-02=8.7"

    check("case_d_converts_each_row_by_its_own_unit", case_d_converted)

    def case_d_factors_recorded():
        _p, result = outs["d"]
        faults = (result or {}).get("fault_diagnosis") or []
        conv = [f for f in faults if f.get("kind") == "unit_conversion"]
        assert conv, "no unit_conversion fault recorded for the mixed column"
        f = conv[0]
        factors = f.get("factors") or {}
        assert len(factors) == 5, "expected 5 unit spellings, got %r" % list(factors)
        assert factors.get("g/L") == 1000.0, "g/L factor is %r" % factors.get("g/L")
        inv = f.get("inverse_factors") or {}
        assert inv.get("ng/mL") == 1000.0, "inverse factor for ng/mL is %r" % inv.get("ng/mL")
        assert f.get("n") == 6, "expected 6 converted rows, got %r" % f.get("n")
        return "5 factors, inverse factors recorded, %d rows" % f.get("n")

    check("case_d_records_factor_and_inverse", case_d_factors_recorded)

    def case_d_unit_label_updated():
        _p, result = outs["d"]
        import csv as _csv

        with open(os.path.join(out_d, "tables", "cleaned.csv"), encoding="utf-8") as fh:
            cleaned = {r["sample_id"]: r for r in _csv.DictReader(fh)}
        assert cleaned["W-16"]["unit"] == "mg/L", (
            "a converted row kept its old unit label: %r" % cleaned["W-16"]["unit"])
        assert cleaned["W-02"]["unit"] == "mg/L", (
            "a converted row kept its old unit label: %r" % cleaned["W-02"]["unit"])
        return "converted rows now carry the canonical unit label"

    check("case_d_unit_label_follows_the_value", case_d_unit_label_updated)

    def case_d_physical_bound_after_conversion():
        _p, result = outs["d"]
        faults = (result or {}).get("fault_diagnosis") or []
        outl = [f for f in faults if f.get("kind") == "outlier"]
        assert outl, "no outlier was detected"
        assert outl[0].get("n", 0) >= 1, "the 80 mg/L value above the maximum was not caught"
        return "post-conversion bound check flags %d row(s)" % outl[0].get("n")

    check("case_d_physical_bound_applies_after_conversion",
          case_d_physical_bound_after_conversion)

    # ---------------- cross-cutting ----------------
    def no_secrets():
        bad = []
        # Build the token prefixes at run time so this scanner does not itself match
        # the pattern it looks for (a self-match would be a false positive, and
        # suppressing the check instead would hide a real one).
        prefixes = ["gh" + "p_", "gh" + "o_", "github" + "_pat_", "s" + "k-",
                    "AK" + "IA"]
        for root, _dirs, files in os.walk(ROOT):
            if "__pycache__" in root or ".git" in root:
                continue
            for name in files:
                if not name.endswith((".py", ".md", ".json", ".csv", ".txt")):
                    continue
                path = os.path.join(root, name)
                try:
                    with open(path, encoding="utf-8", errors="ignore") as fh:
                        text = fh.read()
                except OSError:
                    continue
                for token in prefixes:
                    if token in text:
                        bad.append("%s contains %r" % (os.path.relpath(path, ROOT), token))
        assert not bad, "; ".join(bad[:5])
        return "no credential-shaped token in the package"

    check("package_contains_no_credentials", no_secrets)

    def no_bom():
        bad = []
        for root, _dirs, files in os.walk(ROOT):
            if "__pycache__" in root:
                continue
            for name in files:
                path = os.path.join(root, name)
                if os.path.basename(path) == "measurements.csv":
                    # This fixture *is* the injected BOM fault; its BOM is the test.
                    continue
                try:
                    with open(path, "rb") as fh:
                        if fh.read(3) == b"\xef\xbb\xbf":
                            bad.append(os.path.relpath(path, ROOT))
                except OSError:
                    continue
        assert not bad, "files with a UTF-8 BOM: %s" % bad
        return "no file carries a UTF-8 BOM except the deliberate fixture"

    check("package_has_no_bom", no_bom)

    def compiles():
        import py_compile
        import tempfile

        bad = []
        tmp = tempfile.mkdtemp(prefix="scid_pyc_")
        try:
            for root, _dirs, files in os.walk(os.path.join(ROOT, "scripts")):
                if "__pycache__" in root:
                    continue
                for name in files:
                    if not name.endswith(".py"):
                        continue
                    path = os.path.join(root, name)
                    target = os.path.join(tmp, name + "c")
                    try:
                        py_compile.compile(path, doraise=True, cfile=target)
                    except Exception as exc:  # noqa: BLE001
                        bad.append("%s: %s" % (os.path.relpath(path, ROOT), exc))
        finally:
            shutil.rmtree(tmp, ignore_errors=True)
        assert not bad, "; ".join(bad[:3])
        return "every script compiles"

    check("every_script_compiles", compiles)

    def limits():
        files = 0
        total = 0
        biggest = 0
        for root, _dirs, names in os.walk(ROOT):
            if "__pycache__" in root or ".git" in root:
                continue
            for name in names:
                path = os.path.join(root, name)
                size = os.path.getsize(path)
                files += 1
                total += size
                biggest = max(biggest, size)
        assert files <= 50, "%d files exceeds the 50-file limit" % files
        assert biggest <= 500 * 1024, "largest file is %d bytes" % biggest
        assert total <= 2 * 1024 * 1024, "total is %d bytes" % total
        return "%d files, %d KB total, largest %d KB" % (
            files, total // 1024, biggest // 1024)

    check("harbor_resource_limits", limits)

    for path in (out_a, out_b, out_c, out_d):
        shutil.rmtree(path, ignore_errors=True)

    teardown_fixture_c()

    passed = sum(1 for _n, ok, _d in RESULTS if ok)
    total = len(RESULTS)
    print("")
    print("%s %d/%d" % ("PASS" if passed == total else "FAIL", passed, total))
    if passed != total:
        print("")
        print("Failing checks:")
        for name, ok, detail in RESULTS:
            if not ok:
                print("  - %s: %s" % (name, detail))
    return 0 if passed == total else 1


if __name__ == "__main__":
    sys.exit(main())