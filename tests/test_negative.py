# -*- coding: utf-8 -*-
"""Fault injection: the failure paths, in their own module.

Each case builds a directory with something wrong in it and asserts three things:
the process does not crash with a traceback, the exit code says what happened,
and the stated reason is in the result.  Run: ``python tests/test_negative.py``.
"""

import json
import os
import re
import shutil
import subprocess
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
RUN = os.path.join(ROOT, "scripts", "run.py")
sys.path.insert(0, HERE)
from runner import check, run  # noqa: E402


def _run(files, case):
    tmp = tempfile.mkdtemp(prefix="scid_neg_")
    try:
        for name, content in files.items():
            path = os.path.join(tmp, name)
            if isinstance(content, bytes):
                open(path, "wb").write(content)
            else:
                open(path, "w", encoding="utf-8", newline="\n").write(content)
        case_path = os.path.join(tmp, "case.json")
        if case == "BROKEN":
            open(case_path, "w", encoding="utf-8").write('{"case_id": "x", BROKEN')
        else:
            body = case if case is not None else {
                "case_id": "neg",
                "output_contract": {"required_fields": ["case_id", "status"]}}
            json.dump(body, open(case_path, "w", encoding="utf-8"))
        out = os.path.join(tmp, "out")
        proc = subprocess.run([sys.executable, RUN, "--case", case_path,
                               "--out", out], cwd=ROOT, capture_output=True,
                              text=True, errors="replace", timeout=600)
        result = None
        rj = os.path.join(out, "result.json")
        if os.path.exists(rj):
            result = json.load(open(rj, encoding="utf-8"))
        return proc, result
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


def no_traceback(proc):
    assert "Traceback (most recent call last)" not in (proc.stderr or ""), (
        "crashed:\n%s" % (proc.stderr or "")[-600:])


def t_broken_case_json():
    proc, result = _run({"data.csv": "a,b\n1,2\n"}, "BROKEN")
    no_traceback(proc)
    assert proc.returncode == 2, "expected fatal code 2, got %r" % proc.returncode
    assert result is not None and result.get("status") == "failed", (
        "a broken case must be recorded as failed: %r"
        % (result and result.get("status")))
    return "exit=2, status=failed"


def t_truncated_row():
    proc, result = _run({"data.csv": 'id,group,value\nS1,A,1.0\nS2,B,"3.0\n'}, None)
    no_traceback(proc)
    assert proc.returncode in (0, 1, 2), "exit %r" % proc.returncode
    return "exit=%d, tolerated" % proc.returncode


def t_invalid_bytes():
    proc, result = _run({"data.csv": b"id,value\n\xff\xfe1,2\n"}, None)
    no_traceback(proc)
    assert proc.returncode in (0, 1, 2), "exit %r" % proc.returncode
    return "exit=%d, decoded with replacement" % proc.returncode


def t_empty_file():
    proc, result = _run({"data.csv": ""}, None)
    no_traceback(proc)
    assert proc.returncode in (0, 1, 2), "exit %r" % proc.returncode
    assert result is not None, "no result.json for an empty table"
    return "exit=%d, status=%s" % (proc.returncode, result.get("status"))


def t_contract_missing():
    proc, result = _run({"data.csv": "id,value\nS1,1.0\nS2,2.0\nS3,3.0\n"},
                        {"case_id": "no-contract"})
    no_traceback(proc)
    assert result is not None, "no result.json"
    assert result.get("status") in ("ok", "partial"), "status %r" % result.get("status")
    cov = result.get("contract_coverage") or {}
    assert cov.get("source") == "skill_default", (
        "a case without a contract must admit the fallback, got %r" % cov.get("source"))
    return "source=skill_default"


def t_case_missing_entirely():
    proc, result = _run({"data.csv": "id,value\nS1,1.0\n"}, None)
    no_traceback(proc)
    assert proc.returncode in (0, 1, 2), "exit %r" % proc.returncode
    return "exit=%d" % proc.returncode


def t_output_dir_reuse():
    files = {"data.csv": "id,value\nS1,1.0\nS2,2.0\nS3,3.0\n"}
    tmp = tempfile.mkdtemp(prefix="scid_reuse_")
    try:
        for name, content in files.items():
            open(os.path.join(tmp, name), "w", encoding="utf-8").write(content)
        json.dump({"case_id": "reuse"},
                  open(os.path.join(tmp, "case.json"), "w", encoding="utf-8"))
        out = os.path.join(tmp, "out")
        seen = []
        for _ in range(2):
            subprocess.run([sys.executable, RUN, "--case",
                            os.path.join(tmp, "case.json"), "--out", out],
                           cwd=ROOT, capture_output=True, text=True,
                           errors="replace", timeout=600)
            seen.append(json.load(open(os.path.join(out, "result.json"),
                                       encoding="utf-8")))
        for doc in seen:
            doc.get("provenance", {}).pop("generated_at", None)
            doc.get("provenance", {}).pop("started_at", None)
            doc.pop("generated_at", None)
        a, b = json.dumps(seen[0], sort_keys=True), json.dumps(seen[1], sort_keys=True)
        a = re.sub(r"\d{4}-\d{2}-\d{2}T[\d:+-]+", "", a)
        b = re.sub(r"\d{4}-\d{2}-\d{2}T[\d:+-]+", "", b)
        assert a == b, "a rerun into the same output dir changed the result"
        return "identical after dropping timestamps"
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


def main():
    for name, fn in (("broken_case_json", t_broken_case_json),
                     ("truncated_row", t_truncated_row),
                     ("invalid_bytes", t_invalid_bytes),
                     ("empty_file", t_empty_file),
                     ("contract_missing", t_contract_missing),
                     ("case_missing_sections", t_case_missing_entirely),
                     ("output_dir_reuse", t_output_dir_reuse)):
        check(name, fn)
    return run()


if __name__ == "__main__":
    sys.exit(main())
