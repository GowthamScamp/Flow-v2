"""What an order comes to."""

from shop.orders.config import orders_defaults
from shop.pricing.bulk_discount import discounted_total


def order_total(lines: list[tuple[int, float]]) -> float:
    orders_defaults()
    return round(sum(discounted_total(q, price) for q, price in lines), 2)
