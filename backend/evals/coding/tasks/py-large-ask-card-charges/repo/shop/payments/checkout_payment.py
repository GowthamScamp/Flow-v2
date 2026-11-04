"""Taking payment when an order is placed."""

from shop.payments.card_gateway import charge_card


def take_payment(bank, order: dict[str, object]) -> str:
    return charge_card(bank, str(order["card"]), float(str(order["total"])))
