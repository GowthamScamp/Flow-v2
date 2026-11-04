from shop.ledger.money import percent_of
from shop.returns.refund_policy import refund_amount


def test_a_refund_keeps_the_restocking_fee():
    assert refund_amount(100.0) == 85.0
    assert refund_amount(40.0) == 34.0


def test_percent_of_is_a_percentage():
    assert percent_of(200.0, 5) == 10.0
