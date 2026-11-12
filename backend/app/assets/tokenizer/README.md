# backend/app/assets/tokenizer

The o200k tokenizer (`o200k_base.tiktoken`), vendored so token counting never needs the network.
`backend/app/agent/tokens.py` loads it and checks its SHA-256 before use, and the frozen
backend's `--self-check` loads it too. `LICENSE.tiktoken` is its MIT licence.

Refresh it only with `backend/scripts/vendor-tokenizer.py`, which verifies the checksum before
writing anything. This folder is bundled into the app.
