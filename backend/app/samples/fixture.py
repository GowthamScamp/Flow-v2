"""
Materializes a tiny, self-contained sample repo with a known bug and a test that
catches it — used by the coding-mode demo and the end-to-end test.

The "test suite" is a plain ``run_tests.py`` script that uses ``assert`` and a
non-zero exit on failure, so it runs under a bare ``python`` with **no pytest or
other dependency** — which keeps the end-to-end test hermetic and lets it run in
the local sandbox even on a machine without pytest on PATH.

The bug: ``bank.Account.withdraw`` doesn't check for sufficient funds and lets the
balance go negative. The failing test asserts an overdraft is rejected.
"""

from __future__ import annotations

from pathlib import Path

_BANK_PY = '''\
class InsufficientFunds(Exception):
    pass


class Account:
    def __init__(self, balance=0):
        self.balance = balance

    def deposit(self, amount):
        self.balance += amount
        return self.balance

    def withdraw(self, amount):
        # BUG: no funds check — this lets the balance go negative.
        self.balance -= amount
        return self.balance
'''

_RUN_TESTS_PY = '''\
"""Dependency-free test runner: exits non-zero on the first failure."""
from bank import Account, InsufficientFunds


def test_deposit():
    a = Account(100)
    assert a.deposit(50) == 150


def test_withdraw_ok():
    a = Account(100)
    assert a.withdraw(40) == 60


def test_overdraft_rejected():
    a = Account(100)
    try:
        a.withdraw(500)
    except InsufficientFunds:
        pass
    else:
        raise AssertionError("overdraft should raise InsufficientFunds")
    assert a.balance == 100, "balance must be unchanged after a rejected withdrawal"


if __name__ == "__main__":
    for name, fn in sorted(globals().items()):
        if name.startswith("test_") and callable(fn):
            fn()
            print(f"PASS {name}")
    print("ALL TESTS PASSED")
'''

_README = '''\
# bank

A tiny account library. Run the tests with:

    python run_tests.py
'''


def materialize_sample(dest: str | Path) -> Path:
    """Write the sample repo into ``dest`` (created if needed) and return its path."""
    root = Path(dest)
    root.mkdir(parents=True, exist_ok=True)
    (root / "bank.py").write_text(_BANK_PY, encoding="utf-8")
    (root / "run_tests.py").write_text(_RUN_TESTS_PY, encoding="utf-8")
    (root / "README.md").write_text(_README, encoding="utf-8")
    return root
