import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from durations.format import format_minutes
from durations.parse import parse


def test_parse():
    assert parse("1h30m") == 90
    assert parse("45m") == 45
    assert parse("2h") == 120


def test_format():
    assert format_minutes(90) == "1h30m"
    assert format_minutes(45) == "45m"
    assert format_minutes(120) == "2h"
