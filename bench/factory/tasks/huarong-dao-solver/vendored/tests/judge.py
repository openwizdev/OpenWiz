import runpy
import sys
import traceback
from pathlib import Path

tests = runpy.run_path(str(Path(__file__).with_name("test_outputs.py")), run_name="test_outputs")
names = [name for name, value in tests.items() if name.startswith("test_") and callable(value)]
failed = 0
for name in names:
    try:
        tests[name]()
    except Exception:
        failed += 1
        traceback.print_exc()
        print(f"fail {name}")
    else:
        print(f"pass {name}")
print(f"judge: {len(names) - failed} of {len(names)} passed")
sys.exit(0 if names and not failed else 1)
