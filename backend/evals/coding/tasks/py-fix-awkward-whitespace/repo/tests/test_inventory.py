from inventory import Inventory


def test_exactly_at_the_level_needs_a_reorder():
    stock = Inventory()
    stock.add("a", 5)
    assert stock.needs_reorder("a")


def test_above_the_level_does_not():
    stock = Inventory()
    stock.add("a", 6)
    assert not stock.needs_reorder("a")
