# docs/evals

Reports from the coding agent evaluation (`backend/evals/coding/`) and Work mode's evaluation
(`backend/evals/work/`), each on a real local model, and the release checks around them.
The raw results they cite are written to `qa-artifacts/evals/`, which is not committed.

| Report                                                                     | What it measured                                                                   |
| -------------------------------------------------------------------------- | ---------------------------------------------------------------------------------- |
| [2026-11-01-coding-baseline.md](2026-11-01-coding-baseline.md)             | The baseline on `qwen3.5:2b`                                                       |
| [2026-11-05-coding-comparison.md](2026-11-05-coding-comparison.md)         | Harness settings compared, which set what ships                                    |
| [2026-11-09-coding-check.md](2026-11-09-coding-check.md)                   | The owner's final-review changes checked for any loss                              |
| [2026-11-15-revisit-check.md](2026-11-15-revisit-check.md)                 | The check for files put back as they were (B-207)                                  |
| [2026-11-16-3.0-baseline.md](2026-11-16-3.0-baseline.md)                   | Flow 2.1.3 measured before any 3.0 change                                          |
| [2026-12-12-phase1-engine.md](2026-12-12-phase1-engine.md)                 | The Pi-style engine (ADR-062), and `edits[]` against what ships                    |
| [2026-12-12-work-computer-use.md](2026-12-12-work-computer-use.md)         | Work mode's computer use on a simulated desktop, and the fixes it led to           |
| [2026-12-15-3.0-release-candidate.md](2026-12-15-3.0-release-candidate.md) | The coding agent on 3.0.0-beta.1, against Phase 1                                  |
| [2026-12-19-release-checks.md](2026-12-19-release-checks.md)               | Work, research and the upgrade from every 2.x release, on the last verified build  |
| [2026-12-19-safeguard-ablations.md](2026-12-19-safeguard-ablations.md)     | Repeat guard, recovery, edit matching and stuck detection, each switched off alone |
