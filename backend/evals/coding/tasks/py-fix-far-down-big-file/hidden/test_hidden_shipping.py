import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from shipping import rate_for_zone_119, shipping_cost


def test_free_over_the_limit():
    assert shipping_cost(3, 600) == 0.0


def test_charged_at_the_limit():
    assert shipping_cost(0, 500) == 125.0


def test_the_rates_were_left_alone():
    assert rate_for_zone_119(1) == 30.0
