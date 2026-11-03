from durations.format import format_minutes
from durations.parse import parse


def test_round_trip():
    assert format_minutes(parse("1h30m")) == "1h30m"
