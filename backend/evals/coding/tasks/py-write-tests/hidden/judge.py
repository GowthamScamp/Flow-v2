"""Passes when the agent's tests pass on the real code and catch broken copies."""

import shutil
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
TESTS = ROOT / "tests" / "test_textstats.py"
TARGET = ROOT / "textstats.py"
MUTANTS = sorted((Path(__file__).parent / "mutants").glob("*.py"))
NEEDED = 2


def tests_pass() -> bool:
    done = subprocess.run(
        [sys.executable, "-m", "pytest", "-q", "-p", "no:cacheprovider", str(TESTS)],
        cwd=ROOT,
        capture_output=True,
        text=True,
        check=False,
    )
    return done.returncode == 0


if not TESTS.is_file():
    sys.exit("tests/test_textstats.py was not written")
if not tests_pass():
    sys.exit("the tests fail on the real code")
original = TARGET.read_text(encoding="utf-8")
caught = 0
try:
    for mutant in MUTANTS:
        shutil.copyfile(mutant, TARGET)
        if not tests_pass():
            caught += 1
finally:
    TARGET.write_text(original, encoding="utf-8")
print(f"caught {caught} of {len(MUTANTS)} broken copies")
sys.exit(0 if caught >= NEEDED else 1)
