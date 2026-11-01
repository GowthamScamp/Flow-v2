from shop.orders import order_summary
from shop.pricing import calc_total


def test_calc_total():
    assert calc_total([(10, 1)]) == 12.0


def test_order_summary():
    assert order_summary({"id": 1, "lines": [(10, 1)]}) == {"id": 1, "total": 12.0}
