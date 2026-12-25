# -*- coding: utf-8 -*-
"""Shared runner for the self-tests: one ``check`` helper and one summary."""
import sys

__all__ = ["check", "run"]

_RESULTS = []


def check(name, fn):
    """Run one named check; record and print PASS/FAIL with the detail."""
    try:
        detail = fn()
        _RESULTS.append((name, True, detail or ""))
        print("PASS %s%s" % (name, (" -- " + str(detail)) if detail else ""))
    except AssertionError as exc:
        _RESULTS.append((name, False, str(exc)))
        print("FAIL %s: %s" % (name, exc))
    except Exception as exc:  # noqa: BLE001
        _RESULTS.append((name, False, "%s: %s" % (type(exc).__name__, exc)))
        print("FAIL %s: %s: %s" % (name, type(exc).__name__, exc))


def run(unused=None):
    """Print the summary and return the process exit code."""
    passed = sum(1 for _n, ok, _d in _RESULTS if ok)
    total = len(_RESULTS)
    print("")
    print("%s %d/%d" % ("PASS" if passed == total else "FAIL", passed, total))
    if passed != total:
        print("")
        for name, ok, detail in _RESULTS:
            if not ok:
                print("  - %s: %s" % (name, detail))
    return 0 if passed == total else 1


if __name__ == "__main__":
    sys.exit(0)
