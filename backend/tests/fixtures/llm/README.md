# Provider stream recordings

These versioned JSON fixtures contain provider-neutral stream events and request
structure. They contain no prompt bodies, adapter headers or credential references.
Each recording explicitly declares its origin:

- `live`: captured from the named real adapter and model.
- `adapter_fixture`: the real adapter parsed a synthetic transport response.
- `scripted`: hand-authored neutral events, used only in regression tests.

The Ollama fixtures use the installed `qwen3.5:2b` model. The Code case calls the
real read-only `read_file` tool in a temporary workspace. The Research case calls
`web_search` with the existing canned Mona Lisa corpus, labeling its limited
sources. It does not verify live web search. The synthetic OpenRouter Research
case instead covers an unconfigured search provider. The error case requests a deliberately
missing model without downloading it.

The OpenRouter fixtures are **synthetic adapter fixtures**, not live captures.
No OpenRouter profile is configured in the checkout's settings database; live
plain/reasoning/Code/Research/error capture remains an explicit prerequisite.
Credentials must enter through Settings and the credential store. The total
authorized OpenRouter test budget remains US$5; current spend is US$0.

Reproduce the fixtures from the repository root:

```powershell
backend/.venv/Scripts/python.exe backend/scripts/record-ollama-fixtures.py --model qwen3.5:2b
backend/.venv/Scripts/python.exe backend/scripts/record-adapter-fixtures.py
backend/.venv/Scripts/python.exe -m pytest backend/tests/test_llm_recordings.py -q
```

Start the existing Ollama daemon first; the harness does not download models.
Review captures and run the secret scan before committing. The recorder accepts
known secret values for exact redaction, detects split text/reasoning credentials,
and redacts structured authorization, credential and account fields. It preserves
signed reasoning continuation data unless that data contains a secret.

Playback checks request roles and advertised tool names. It consumes each call
once, rejects mismatches/exhaustion, preserves missing usage and yields to
cancellation between events. Interrupted/raised calls cannot become successful
answers. Ordinary event boundaries and tool-argument strings remain unchanged.

Fixtures are limited to 8 MiB, 64 calls and 20,000 events per call. Publishing uses
a temporary file and replacement so an incomplete write cannot replace a valid
prior fixture. These limits bound development recordings, not application usage.
