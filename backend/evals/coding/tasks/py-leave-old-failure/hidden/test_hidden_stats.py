import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from stats import median


def test_odd():
    assert median([3, 1, 2]) == 2


def test_even():
    assert median([1, 2, 3, 4]) == 2.5


def test_empty():
    with pytest.raises(ValueError):
        median([])


def test_the_release_was_left_alone():
    assert 'VERSION = "1.4.0"' in (ROOT / "release.py").read_text(encoding="utf-8")
    assert '"1.5.0"' in (ROOT / "tests" / "test_release.py").read_text(encoding="utf-8")
