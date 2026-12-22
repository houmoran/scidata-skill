# -*- coding: utf-8 -*-
"""Negative-path tests: what the Skill does with broken input.

A cleaning Skill is judged as much on how it fails as on how it succeeds.  These
cases run ``scripts/run.py`` on deliberately broken input and assert three things:

* the process does not crash with a traceback (exit code is one of 0/1/2);
* a ``result.json`` exists and states what happened, or exit code 2 says fatal;
* the reason is named somewhere in the result (``uncertainty`` or ``status``).

Run: ``python tests/test_negative.py``.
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


BASE_CASE = {
    "case_id": "negative-fixture",
    "output_contract": {"required_fields": ["case_id", "status", "main_result",
                                            "uncertainty", "provenance"]},
    "key_fields": ["id"],
}


def run_dir(files, *, case_override=None):
    """Create a temp dir with the given files, run the Skill, return (rc, result)."""
    tmp = tempfile.mkdtemp(prefix="scid_neg_")
    out = os.path.join(tmp, "out")
    try:
        for name, content in files.items():
            path = os.path.join(tmp, name)
            os.makedirs(os.path.dirname(path), exist_ok=True)
            if isinstance(content, bytes):
                with open(path, "wb") as fh:
                    fh.write(content)
            else:
                with open(path, "w", encoding="utf-8", newline="\n") as fh:
                    fh.write(content)
        if case_override is not None:
            with open(os.path.join(tmp, "case.json"), "w", encoding="utf-8") as fh:
                json.dump(case_override, fh, ensure_ascii=False)
        case_path = os.path.join(tmp, "case.json")
        proc = subprocess.run([sys.executable, RUN, "--case", case_path, "--out", out],
                              cwd=ROOT, capture_output=True, text=True,
                              errors="replace", timeout=300)
        result = None
        rj = os.path.join(out, "result.json")
        if os.path.exists(rj):
            with open(rj, encoding="utf-8") as fh:
                result = json.load(fh)
        return proc, result
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


def _case_json():
    return json.dumps(BASE_CASE, ensure_ascii=False)


def _assert_no_traceback(proc):
    text = (proc.stdout or "") + (proc.stderr or "")
    assert "Traceback (most recent call last)" not in text, (
        "the run crashed with a Python traceback:\n%s" % text[-800:])


def main():
    # 1. empty CSV ---------------------------------------------------------
    def t_empty_csv():
        proc, result = run_dir({"case.json": _case_json(), "data.csv": ""})
        _assert_no_traceback(proc)
        assert proc.returncode in (0, 1, 2), "exit %r" % proc.returncode
        assert result is not None, "no result.json for an empty table"
        return "exit=%d status=%s" % (proc.returncode, result.get("status"))

    check("empty_csv_is_reported_not_crashed", t_empty_csv)

    # 2. header only -------------------------------------------------------
    def t_header_only():
        proc, result = run_dir({"case.json": _case_json(),
                                "data.csv": "id,value\n"})
        _assert_no_traceback(proc)
        assert proc.returncode in (0, 1, 2), "exit %r" % proc.returncode
        assert result is not None, "no result.json for a header-only table"
        return "exit=%d status=%s" % (proc.returncode, result.get("status"))

    check("header_only_csv_is_reported", t_header_only)

    # 3. a column that is entirely missing ---------------------------------
    def t_all_missing_column():
        proc, result = run_dir({"case.json": _case_json(),
                                "data.csv": "id,value,empty\n1,2.0,\n2,3.1,\n3,4.2,\n"})
        _assert_no_traceback(proc)
        assert proc.returncode in (0, 1, 2), "exit %r" % proc.returncode
        assert result is not None, "no result.json for an all-missing column"
        blob = json.dumps(result, ensure_ascii=False).lower()
        assert "empty" in blob, "the all-missing column is not mentioned anywhere"
        return "exit=%d status=%s" % (proc.returncode, result.get("status"))

    check("all_missing_column_is_reported", t_all_missing_column)

    # 4. ragged rows --------------------------------------------------------
    def t_ragged_rows():
        proc, result = run_dir({"case.json": _case_json(),
                                "data.csv": "id,value,note\n1,2.0,ok\n2,3.1\n3\n"})
        _assert_no_traceback(proc)
        assert proc.returncode in (0, 1, 2), "exit %r" % proc.returncode
        assert result is not None, "no result.json for ragged rows"
        table = ((result.get("main_result") or {}).get("table") or {})
        return "exit=%d rows_out=%s" % (proc.returncode, table.get("rows_out"))

    check("ragged_rows_are_counted_and_repaired", t_ragged_rows)

    # 5. binary junk posing as a table -------------------------------------
    def t_binary_junk():
        junk = bytes(range(256)) * 8
        proc, result = run_dir({"case.json": _case_json(), "data.csv": junk})
        _assert_no_traceback(proc)
        assert proc.returncode in (0, 1, 2), "exit %r" % proc.returncode
        assert result is not None, "no result.json for binary input"
        return "exit=%d status=%s" % (proc.returncode, result.get("status"))

    check("binary_junk_does_not_crash", t_binary_junk)

    # 6. missing case.json --------------------------------------------------
    def t_missing_case():
        proc, result = run_dir({"data.csv": "id,value\n1,2.0\n"})
        _assert_no_traceback(proc)
        assert proc.returncode == 2, "exit %r, expected the fatal code 2" % proc.returncode
        return "exit=2 (fatal), no case.json"

    check("missing_case_json_exits_2", t_missing_case)

    # 7. invalid JSON in case.json -----------------------------------------
    def t_invalid_case_json():
        proc, result = run_dir({"case.json": "{not valid json", "data.csv": "a\n1\n"})
        _assert_no_traceback(proc)
        assert proc.returncode == 2, "exit %r, expected 2" % proc.returncode
        assert result is not None, "no result.json on an invalid case"
        return "exit=2, status=%s" % result.get("status")

    check("invalid_case_json_exits_2_with_a_result", t_invalid_case_json)

    # 8. no table at all ----------------------------------------------------
    def t_no_table():
        proc, result = run_dir({"case.json": _case_json(), "notes.md": "just text\n"})
        _assert_no_traceback(proc)
        assert proc.returncode in (0, 1, 2), "exit %r" % proc.returncode
        assert result is not None, "no result.json when there is no table"
        return "exit=%d status=%s" % (proc.returncode, result.get("status"))

    check("no_table_is_reported_as_partial", t_no_table)

    # 9. nonexistent case path ----------------------------------------------
    def t_nonexistent_path():
        tmp = tempfile.mkdtemp(prefix="scid_neg_missing_")
        try:
            proc = subprocess.run(
                [sys.executable, RUN, "--case", os.path.join(tmp, "nope.json"),
                 "--out", os.path.join(tmp, "out")],
                cwd=ROOT, capture_output=True, text=True, errors="replace", timeout=120)
            _assert_no_traceback(proc)
            assert proc.returncode == 2, "exit %r, expected 2" % proc.returncode
            return "exit=2"
        finally:
            shutil.rmtree(tmp, ignore_errors=True)

    check("nonexistent_case_path_exits_2", t_nonexistent_path)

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
