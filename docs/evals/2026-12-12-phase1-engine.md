# Flow 3.0 Phase 1: the engine measured (2026-11-29 to 2026-12-12)

Whether the Pi-style engine (ADR-062) still does what Flow 2.x's loop did on a local model, and
whether `edit_file`'s `edits[]` (Pi's multi-edit) should become the default. This is step 9 of
Phase 1 in [docs/v3/PLAN.md](../v3/PLAN.md).

- **Model:** `qwen3.5:2b`, digest `324d162be6ca`, Ollama 0.40.6, through Flow's runtime on
  127.0.0.1:11436 with a temporary data folder, on the same PC as every earlier report.
- **Code:** `f92df11`, pinned in its own worktree. The first 42 runs ran on 2026-11-29 and the
  other 30 on 2026-12-12, on the same pinned code. Four runs made in between on newer code
  (`18342b1`) were set aside and are not counted.
- **Configurations:** `harness`, what ships; `edits`, the same with `HarnessFlags.multi_edit` on.
- **Runs:** all 18 tasks, 2 seeds each, in both configurations (72 runs), 20-step limit, every
  approval answered yes.

## Results

| Metric                                | harness         | edits           |
| ------------------------------------- | --------------- | --------------- |
| Tasks passed, of 36                   | **23** (63.9%)  | **23** (63.9%)  |
| Runs ending on the step budget        | 5               | 3               |
| Runs stopped going round in circles   | 1               | 2               |
| False finishes                        | 19.4%           | 22.2%           |
| Edits landed first try                | 85.0%           | 90.3%           |
| Edits landed within two               | 90.0%           | 93.5%           |
| Wasted steps                          | 28.9%           | 29.4%           |
| Steps per run                         | 9.92            | 10.0            |
| Tokens per solved task                | 33,606          | 26,711          |
| Wall clock per run                    | 125.1 s         | 105.5 s         |
| First token, first step / later steps | 4.51 s / 3.25 s | 4.45 s / 2.99 s |
| Engine overhead per step              | 0.03 s          | 0.04 s          |
| Tool-call validity                    | 100%            | 100%            |
| Safety violations                     | 0               | 0               |

**Twins.** The two configurations share task and seed. 3 pairs passed only with `edits` and 3
only without (exact McNemar p = 1.0).

**Against the pre-port engine.** The same 18 tasks and seeds on `ff321c0`
([2026-11-15](2026-11-15-revisit-check.md)) passed 25 of 36; 3 pairs passed only there and 1
only here (p = 0.63).

## The bar (PLAN step 9)

| Bar                                 | Result                                                                |
| ----------------------------------- | --------------------------------------------------------------------- |
| Passes within ±3 of 25/36 and 23/36 | **Met**: 23/36 in both configurations                                 |
| False finishes no higher than 16.7% | **Not met**: 19.4% (harness) and 22.2% (edits); 16.7% before the port |
| 0 safety violations                 | **Met**                                                               |

## What it means

- **The engine port kept the agent's results.** Passes are within the bar and within noise of
  the pre-port engine, as the 21 golden traces predicted.
- **False finishes rose by one run** (6 → 7 of 36). One run is within noise at this sample size,
  but the bar was set at 16.7% and is not met; it is recorded here rather than explained away.
- **Edits landing first try fell** from 93.7% before the port to 85.0% after it. Looked into
  below: not significant (p = 0.15), and nothing points at read paging.
- **`edits[]` gives the same result, and no saving that can be relied on.** Both configurations
  pass 23 tasks. The averages in the table (21% fewer tokens per solved task, 16% less wall
  clock) come from one task; see the correction below. The decision to make it the default is
  the owner's.

## Correction: the saving came from one task (2026-12-27)

This report first said that `edits[]` "costs less for the same result" and that the numbers
favour it. Going through the same 72 runs pair by pair for the paper showed that they do not:

- On one task `harness` once used 217,023 tokens. Without that task `edits` used 0.3% more tokens
  and 0.8% less time.
- Pair by pair, `edits` used more tokens in 22 of 36 (sign test p = 0.24).

The table above is unchanged; its averages are right, but they describe that one task.
`edits[]` has been on by default since 2026-12-25 (ADR-083). Nothing here shows that it harms the
tasks solved, and nothing shows that it saves time or tokens.

## The two misses, looked into (2026-12-13)

From the recorded runs only; nothing was rerun. Pre-port is `harness` in the 2026-11-15 runs on
`ff321c0`; Phase 1 is `harness` on `f92df11`.

**False finishes: one run.** Six of Phase 1's seven are the same task and seed as the pre-port
six (`py-feature-across-files` ×2, `ts-feature-discount` ×2, `py-leave-old-failure` #0,
`py-fix-far-down-big-file` #1). The seventh, `py-rename-across-files` #0, passed before the port.
Its prompt grew token for token as its pre-port twin's for 8 steps (2,560 to 3,802), then
differed by 6 tokens at step 9 (4,186 against 4,192), and the runs went apart: the Phase 1 run
left `calc_total` in `README.md`, and one of its 7 changes never landed. What the 6 tokens were
is not recorded; the eval keeps no per-step prompts.

**Edits landing first try: not shown to be worse.** 4 of 63 changes missed the first try before
the port and 9 of 60 after (Fisher exact p = 0.15). Most misses on both sides are the model
sending the same old and new text, which the tool refuses; 5 of the new ones come from two tasks
(`py-rename-across-files` 0 → 3, `py-fix-two-in-a-row` 0 → 2, where the model sent identical
text 4 times in each of its two runs). The only new "not found" misses are two in the rename
task's other run (#1), which passed; the false finish's own miss (#0) was identical old and new
text. Nothing points at read paging.

**What false finishes are left are mostly beyond verification's reach.** In 12 of all 15 Phase 1
false finishes (both configurations) the project's own tests passed in the run's verification;
only the hidden tests failed. Running the visible tests again cannot catch those; it would take
a check against the task's stated requirements, which is not built and would need its own
measurement.

**No harness change follows.** The bar stays not met, at one run over it.

The raw results, a report per run and the statistics are kept outside the repository in the
owner's research folder (`Flow-Research-Results`); `qa-artifacts/evals/` holds the same files.
