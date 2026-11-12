# backend/app/samples

`fixture.py` writes a tiny sample repository with a known bug: `bank.Account.withdraw` lets the
balance go negative, and its test catches it. The coding demo and the end-to-end tests use it.
Its test suite is a plain script with no dependencies, so it runs in any sandbox.
