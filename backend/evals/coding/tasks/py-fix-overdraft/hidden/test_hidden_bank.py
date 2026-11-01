import pytest

from bank import Account, InsufficientFunds


def test_overdraft_leaves_the_balance_alone():
    account = Account(10)
    with pytest.raises(InsufficientFunds):
        account.withdraw(11)
    assert account.balance == 10


def test_the_whole_balance_can_be_withdrawn():
    assert Account(10).withdraw(10) == 0


def test_an_ordinary_withdrawal_still_works():
    account = Account(10)
    account.withdraw(4)
    assert account.balance == 6
