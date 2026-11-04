from shop.orders.checkout import order_total


def test_a_small_order_pays_full_price():
    assert order_total([(5, 2.0)]) == 10.0
