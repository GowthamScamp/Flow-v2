from shop.returns.refund_policy import refund_amount


def test_a_refund_keeps_the_restocking_fee():
    assert refund_amount(100.0) == 85.0
