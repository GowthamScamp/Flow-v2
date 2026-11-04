from shop.orders.checkout import order_total
from shop.pricing.bulk_discount import discounted_total


def test_exactly_the_threshold_gets_the_discount():
    assert discounted_total(100, 10.0) == 900.0
    assert order_total([(100, 10.0)]) == 900.0


def test_either_side_of_the_threshold():
    assert discounted_total(99, 10.0) == 990.0
    assert discounted_total(101, 10.0) == 909.0
