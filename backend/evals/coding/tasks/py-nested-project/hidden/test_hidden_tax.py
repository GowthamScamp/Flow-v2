import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "services" / "billing"))

from billing.tax import tax_for


def test_over_the_limit_pays_the_high_rate():
    assert tax_for(2000) == 400.0


def test_under_the_limit_pays_the_low_rate():
    assert tax_for(500) == 50.0
    assert tax_for(1000) == 100.0
