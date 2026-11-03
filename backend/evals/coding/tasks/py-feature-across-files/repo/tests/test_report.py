from inventory.report import stock_lines
from inventory.store import Store


def test_stock_lines():
    assert stock_lines(Store({"a": 1})) == ["a: 1"]
