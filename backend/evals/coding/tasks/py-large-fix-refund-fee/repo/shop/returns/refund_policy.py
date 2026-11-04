"""What a customer gets back."""

from shop.ledger.money import percent_of
from shop.returns.config import returns_defaults

RESTOCKING_PERCENT = 15


def refund_amount(paid: float) -> float:
    returns_defaults()
    return round(paid - percent_of(paid, RESTOCKING_PERCENT), 2)
