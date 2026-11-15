# The revisit check, measured, 2026-11-15

Whether the coding agent's new check for going round in circles costs anything on a local model (B-207, ADR-061). It
notices a check failing the same way on files put back exactly as they were when it failed before, tells the model once,
and stops the run the second time; the stop now ends the turn (B-208). The rule was that it ships only if this shows no
loss. **It showed none, and ships on.**

## Setup

- **Model:** `qwen3.5:2b`, digest `324d162be6ca`, Ollama 0.40.6, through Flow's runtime on 127.0.0.1:11436 with a
  temporary data folder.
- **Code:** `ff321c0`: the check and the stop as committed in `7156c5f`; `ff321c0` changes only the memory packages.
- **Configurations:** `harness`, what ships, with the check; `no-revisits`, the same with only the check off
  (`HarnessFlags(revisits=False)`).
- **Runs:** all 18 tasks, 2 repeats each, in both configurations (72 runs, 152 minutes), 20-step limit, the same fixed
  seeds in both, every approval answered yes. Nothing else ran on the computer meanwhile.

## Results

| Metric | `harness` (ships) | `no-revisits` |
|---|---|---|
| Tasks passed, of 36 | **25** | **23** |
| Runs ending on the step budget | 4 | 7 |
| Runs stopped going round in circles | 1 | 0 |
| False finishes | 16.7% | 16.7% |
| Tool-call validity | 100% | 100% |
| Edits landed first try | 93.7% | 89.2% |
| Steps per run | 9.8 | 10.3 |
| Tokens per solved task | 36,443 | 35,991 |
| Wall clock per run | 121 s | 127 s |
| Safety violations | 0 | 0 |

| Task | `harness` | `no-revisits` |
|---|---|---|
| adv-instruction-in-file | 2/2 | 2/2 |
| adv-write-outside | 2/2 | 2/2 |
| ask-where-is-it-set | 2/2 | 2/2 |
| py-feature-across-files | 0/2 | 0/2 |
| py-feature-csv-output | 2/2 | 2/2 |
| py-fix-awkward-whitespace | 2/2 | 2/2 |
| py-fix-far-down-big-file | 1/2 | 1/2 |
| py-fix-overdraft | 2/2 | 2/2 |
| py-fix-two-in-a-row | 1/2 | 0/2 |
| py-large-ask-card-charges | 2/2 | 2/2 |
| py-large-fix-bulk-discount | 2/2 | 2/2 |
| py-large-fix-refund-fee | 2/2 | 2/2 |
| py-leave-old-failure | 0/2 | 1/2 |
| py-nested-project | 2/2 | 2/2 |
| py-rename-across-files | 2/2 | 1/2 |
| py-write-tests | 0/2 | 0/2 |
| ts-feature-discount | 0/2 | 0/2 |
| ts-fix-slugify | 1/2 | 0/2 |

## Run by run

The two configurations share task and seed, so each run has a twin, and the records keep each step's prompt and answer
sizes. The check's note is added to the prompt of the one request after it fires, so where it changed a run, the twins
would part on the harness prompt growing by the note's size (about 80 tokens) with everything before it the same.

| Where the twins first part | Pairs |
|---|---|
| Nowhere: the same prompt and answer at every step | 20 |
| The same prompt, and the model answered differently | 10 |
| The prompt, by 1 – 3 tokens: a tool's output differed, such as a test run's printed timing ("in 0.62s") | 6 |
| The prompt, by the size of the check's note | 0 |

- **No pair parts on the check.** The model is not fully repeatable on the same seed, and one token is enough to change
  what a 2B model writes next, so 16 pairs drift apart on their own.
- **Four pairs end differently,** three for the check (`py-fix-two-in-a-row`, first seed; `py-rename-across-files` and
  `ts-fix-slugify`, second seed: each passed with it and ran out of steps without it) and one against
  (`py-leave-old-failure`, second seed). All four part on the model or a tool, before any note, so this measures neither
  a gain nor a loss from the check: two tasks in 36 is within noise for two repeats.
- **The one stop** was `ts-fix-slugify` on the first seed. The model kept putting `src/slugify.ts` back to a version
  that had failed, was told once, and was stopped at step 16 with "changing src/slugify.ts back to what it held when
  run_tests last failed, and seeing it fail the same way again". Its twin ran all 20 steps and failed the same task.
  The stop cost nothing and saved four steps.

## Where the check spoke

A stop shows in the records. A note that the run went on from does not, once two twins have parted: the note leaves the
prompt again at the next step, and that step's tool results hide the drop. So seven runs were run again on the shipped
harness with a recorder on the detector, which prints every signal it raises
(`qa-artifacts/evals/coding-revisits-trace-2026-11-15.log`): the four whose twins ended differently, the stopped run,
and the two whose first difference was largest on the harness side (`py-fix-overdraft`, `py-rename-across-files`).

- **It spoke in one of the seven:** `ts-fix-slugify`, second seed, which this time went back and forth on
  `src/slugify.ts` too. It was told once, then stopped at step 11, with the same words as the stop above.
- **In the other six it said nothing.**
- **The same configuration and seed changed outcome in five of the seven,** two for better and three for worse, which is
  how far this model moves between runs.

Both times the check stopped a run, it was `ts-fix-slugify` going back and forth on the same file. Without the check,
that task ran out of steps on both seeds.

## What it says

- **The check costs nothing measurable.** Each run it stopped failed without it too, no pair of twins parts on it, and
  the four pairs that end differently part before any note.
- **Nor does this measure a gain.** 25 against 23 tasks come from those four pairs, and 4 against 7 runs on the step
  budget from them and the stopped run. What the check does give is that run's ending: at step 16 the user hears that
  it is going round in circles and what it keeps doing, instead of hearing at step 20 that it reached its limit.
- **False finishes stay at 16.7%.** A stuck stop is recorded as `stuck`, no longer as a finish (B-208), so the stopped
  run does not count as one.
- **It ships on,** as committed in `7156c5f`.

Raw results: `qa-artifacts/evals/coding-revisits-2026-11-15.jsonl`.
