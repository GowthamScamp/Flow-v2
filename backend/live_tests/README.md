# Opt-in live integration tests

These tests contact real services and are intentionally outside `backend/tests`,
so normal offline verification neither runs nor reports them as skipped.

Enable only the service being tested with `CODECHAT_RUN_LIVE_<SERVICE>=1` and
provide the corresponding variables documented in `.env.example`. Each test is
bounded, uses a minimal request, and never prints credentials. Run all configured
services from `backend` with:

```powershell
.release-venv/Scripts/python.exe -m pytest live_tests -q -p no:cacheprovider
```
