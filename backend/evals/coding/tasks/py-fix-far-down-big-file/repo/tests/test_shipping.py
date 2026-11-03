from shipping import shipping_cost


def test_an_ordinary_order():
    assert shipping_cost(0, 10) == 2.5
