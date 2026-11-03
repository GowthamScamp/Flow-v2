from billing.tax import tax_for


def test_a_small_amount_pays_the_low_rate():
    assert tax_for(50) == 5.0
