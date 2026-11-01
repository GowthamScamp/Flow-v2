from shop.orders import order_summary
from shop.pricing import compute_total


def test_compute_total():
    assert compute_total([(10, 1)]) == 12.0


def test_order_summary():
    assert order_summary({"id": 1, "lines": [(10, 1)]}) == {"id": 1, "total": 12.0}
