# Opt-in live integration tests

These tests contact real services and are intentionally outside `backend/tests`,
so normal offline verification neither runs nor reports them as skipped.

| File                    | What it does                                                                                                     |
| ----------------------- | ---------------------------------------------------------------------------------------------------------------- |
| `test_live_services.py` | OpenRouter, Ollama, Tavily, Qdrant and FastEmbed, one small request each                                         |
| `test_live_browser.py`  | Flow's browser against the real Edge, on a page served from this computer                                        |
| `research_timeline.py`  | A script, not a test: Standard and Deep runs with their times and spend, within the limits its ledger file keeps |

Enable only the service being tested with `CODECHAT_RUN_LIVE_<SERVICE>=1` and
provide the corresponding variables documented in `.env.example`. The browser
test reads `CODECHAT_RUN_LIVE_BROWSER=1` from the environment only. Each test is
bounded, uses a minimal request, and never prints credentials. Run all configured
services from `backend` with:

```powershell
.release-venv/Scripts/python.exe -m pytest live_tests -q -p no:cacheprovider
```

[Up: backend](../README.md) · [Verification](../../docs/VERIFICATION.md)
