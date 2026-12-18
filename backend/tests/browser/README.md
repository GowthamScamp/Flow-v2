# backend/tests/browser

Tests of Flow's browser ([`../../app/browser/`](../../app/browser/README.md)) and its tools. No real
browser runs: `fake_cdp.py` is a DevTools endpoint on 127.0.0.1, and `fake_page.py` a one-tab Edge
whose pages each test writes. They cover the client, the launcher, which addresses may load,
downloads, password fields and the risk of each step.
