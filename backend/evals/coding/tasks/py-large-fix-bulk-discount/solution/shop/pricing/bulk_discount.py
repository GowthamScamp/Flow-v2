"""The discount for buying in bulk."""

BULK_THRESHOLD = 100
BULK_RATE = 0.10


def discounted_total(quantity: int, unit_price: float) -> float:
    total = quantity * unit_price
    if quantity >= BULK_THRESHOLD:
        total *= 1 - BULK_RATE
    return round(total, 2)
