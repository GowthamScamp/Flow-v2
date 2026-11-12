# backend/app/settings

Settings, provider and workspace profiles, and credentials. Secrets never go into SQLite: they
are kept in the operating system's credential store (Windows Credential Manager, or a keyring on
Linux) and referenced by name.

| Module       | What it does                                                     |
| ------------ | ---------------------------------------------------------------- |
| `models.py`  | Validated, API-safe settings models                              |
| `service.py` | Settings and profile operations shared by REST and agent startup |
| `store.py`   | Versioned SQLite storage for non-secret configuration            |
| `secrets.py` | Credential storage that never writes plaintext to the database   |
