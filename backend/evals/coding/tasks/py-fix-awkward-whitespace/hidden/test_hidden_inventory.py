from pathlib import Path

from inventory import Inventory


def test_low_stock_includes_the_level_itself():
    stock = Inventory()
    stock.add("a", 5)
    stock.add("b", 6)
    stock.add("c", 1)
    assert stock.low_stock() == ["a", "c"]


def test_the_rest_of_the_class_still_works():
    stock = Inventory()
    stock.add("a", 3)
    stock.remove("a", 1)
    assert stock.items["a"] == 2


def test_the_file_keeps_its_windows_line_endings():
    raw = Path("inventory.py").read_bytes()
    assert raw.count(b"\r\n") == raw.count(b"\n")
