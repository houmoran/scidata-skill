# -*- coding: utf-8 -*-
"""Final acceptance run: every suite, the four-condition benchmark, size limits.

Prints one PASS/FAIL line per gate so the state of the delivered package can be
checked at a glance.  This file is the command a reader runs first.
"""

import json
import os
import subprocess
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = HERE  # this file sits at the package root
PY = sys.executable

SUITES = [
    ("stats engine", "tests/test_stats_core.py"),
    ("svg engine", "tests/test_svgplot.py"),
    ("end-to-end pipeline", "tests/test_pipeline.py"),
    ("contract injection", "tests/inject_contract.py"),
    ("fault injection", "tests/test_negative.py"),
]


def main():
    ok = True
    print("== self-tests " + "=" * 46)
    for label, rel in SUITES:
        env = dict(os.environ, PYTHONUTF8="1", PYTHONDONTWRITEBYTECODE="1")
        proc = subprocess.run([PY, "-B", "-X", "utf8", os.path.join(ROOT, rel)],
                              cwd=ROOT, capture_output=True, text=True,
                              errors="replace", timeout=1800, env=env)
        tail = (proc.stdout or "").strip().splitlines()[-1:] or ["(no output)"]
        state = "PASS" if proc.returncode == 0 else "FAIL"
        ok = ok and proc.returncode == 0
        print("%-22s %-4s %s" % (label, state, tail[0]))

    print("\n== four-condition comparison " + "=" * 32)
    bench_dir = os.path.join(ROOT, "benchmark")
    if bench_dir not in sys.path:
        sys.path.insert(0, bench_dir)
    import compare as _compare
    report = _compare.compare()
    t = report["totals"]
    print("naive %d / middle %d / strong %d / skill %d  (of %d)"
          % (t["naive"], t["middle"], t["strong"], t["skill"], t["possible"]))
    if t["skill"] != t["possible"]:
        ok = False

    print("\n== package limits " + "=" * 42)
    files = 0
    total = 0
    biggest = 0
    bad = []
    for r, d, fs in os.walk(ROOT):
        d[:] = [x for x in d if x not in ("__pycache__", ".git")]
        for f in fs:
            p = os.path.join(r, f)
            size = os.path.getsize(p)
            files += 1
            total += size
            biggest = max(biggest, size)
            raw = open(p, "rb").read()
            if raw.startswith(b"\xef\xbb\xbf"):
                bad.append(rel(p) + " BOM")
                continue
            try:
                raw.decode("utf-8")
            except UnicodeDecodeError:
                bad.append(rel(p) + " non-utf8")
    checks = [
        ("files <= 50", files <= 50, files),
        ("largest <= 500 KB", biggest <= 500 * 1024, "%.0f KB" % (biggest / 1024)),
        ("total <= 2 MB", total <= 2 * 1024 * 1024, "%.0f KB" % (total / 1024)),
        ("all text is UTF-8 without BOM", not bad, bad or "clean"),
        ("SKILL.md at root", os.path.exists(os.path.join(ROOT, "SKILL.md")), "present"),
        ("GITHUB_URL.txt at root",
         os.path.exists(os.path.join(ROOT, "GITHUB_URL.txt")), "present"),
        ("regenerable data not shipped",
         not os.path.exists(os.path.join(ROOT, "tests", "fixtures", "case_real",
                                         "wine.tsv")), "absent"),
    ]
    for label, good, detail in checks:
        ok = ok and good
        print("%-34s %-4s %s" % (label, "PASS" if good else "FAIL", detail))

    print("\n%s" % ("ALL GATES PASS" if ok else "SOME GATES FAILED"))
    return 0 if ok else 1


def rel(path):
    return os.path.relpath(path, ROOT).replace(os.sep, "/")


if __name__ == "__main__":
    sys.exit(main())
