import importlib.util
import json
import sys
import traceback
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from sheet_tests import TESTS_P1, TESTS_P2


def load_sheet(path):
    spec = importlib.util.spec_from_file_location("candidate", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module.Sheet


def main():
    phase = int(sys.argv[2]) if len(sys.argv) > 2 else 1
    tests = TESTS_P1 + (TESTS_P2 if phase >= 2 else [])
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
    print(json.dumps({"passed": passed, "total": len(tests), "failures": failures, "errors": errors[:6]}))


if __name__ == "__main__":
    main()