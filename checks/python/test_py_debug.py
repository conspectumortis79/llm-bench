import importlib.util
import json
import sys
import traceback
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from sheet_tests import TESTS_P1, TESTS_P2, BUG_PROBES


def load_sheet(path):
    spec = importlib.util.spec_from_file_location("candidate", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module.Sheet


def main():
    tests = TESTS_P1 + TESTS_P2
    passed = 0
    failures = []
    errors = []
    try:
        sheet = load_sheet(sys.argv[1])
    except Exception:
        sheet = None
        errors.append(traceback.format_exc(limit=3)[-600:])
    for name, fn in tests:
        if sheet is None:
            failures.append(name)
            continue
        try:
            fn(load_sheet(sys.argv[1]))
            passed += 1
        except AssertionError:
            failures.append(name)
        except Exception:
            failures.append(name)
            errors.append(f"{name}: " + traceback.format_exc(limit=2)[-300:])
    bugs_fixed = []
    for name, fn in BUG_PROBES:
        if sheet is None:
            continue
        try:
            fn(load_sheet(sys.argv[1]))
            bugs_fixed.append(name)
        except Exception:
            pass
    print(json.dumps({
        "passed": passed,
        "total": len(tests),
        "failures": failures,
        "errors": errors[:6],
        "bugs_fixed": bugs_fixed,
        "bugs_total": len(BUG_PROBES),
    }))


if __name__ == "__main__":
    main()