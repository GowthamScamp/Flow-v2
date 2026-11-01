import pytest

from bank import Account, InsufficientFunds


def test_deposit():
    assert Account(100).deposit(50) == 150


def test_withdraw():
    assert Account(100).withdraw(40) == 60


def test_overdraft_is_rejected():
    account = Account(100)
    with pytest.raises(InsufficientFunds):
        account.withdraw(500)
    assert account.balance == 100
