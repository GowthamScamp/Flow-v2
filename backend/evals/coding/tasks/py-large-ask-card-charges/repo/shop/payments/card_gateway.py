"""Charging cards through the bank."""

from shop.payments.config import payments_defaults

CARD_CHARGE_ATTEMPTS = 7


class Declined(Exception):
    """The bank said no."""


def charge_card(bank, card: str, amount: float) -> str:
    """Charge a card, trying again when the bank declines."""

    region = payments_defaults()["region"]
    for _ in range(CARD_CHARGE_ATTEMPTS):
        try:
            return bank.charge(card, amount, region)
        except Declined:
            continue
    raise Declined(card)
