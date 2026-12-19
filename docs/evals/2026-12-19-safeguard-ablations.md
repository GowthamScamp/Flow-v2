# Each remaining safeguard alone: a focused ablation (2026-12-19)

The paper's single-factor ablations covered the repository map, verification, the revisit
check and `edits[]`. Four safeguards had no result of their own: the **repeat guard**
(B-123), **recovery** (continuing a cut-off answer, asking again after an empty one; B-124,
B-125), **edit matching** (finding what an edit means when it is not exactly what the file
says) and **stuck detection** (telling a run that goes round in circles, then stopping it;
ADR-052). This run switches each off alone against what ships.

- **Model:** `qwen3.5:2b`, digest `324d162be6ca`, Ollama 0.40.6, through Flow's runtime on
  127.0.0.1:11436 with a temporary data folder, on the same PC as every earlier report.
- **Code:** `1d64a42`, pinned in its own worktree. It adds only the eval setups
  (`SINGLE_SWITCHES` in `backend/evals/coding/run.py`) to `0b7aa25`, the pushed 3.0 branch;
  the app code is `0b7aa25`'s.
- **Setups:** `harness` (what ships), `no-repeat-guard`, `no-recovery`, `no-edit-matching`,
  `no-stuck`. Each changes one switch; a test checks it.
- **Compaction is not in it.** It acts past 80% of the context window, and no run in the 456
  before came near (the largest reached 22,484 of 32,768 tokens). Switched off, it would repeat
  `harness`. Measuring it needs long-session tasks.
- **Raw results:** `qa-artifacts/evals/coding-ablations-2026-12-19-1d64a42.jsonl` and `.log`.

## Scope: cut to about two hours

Planned as 18 tasks × 5 seeds for the five setups, then the earlier comparisons again at 5
seeds: 900 runs, about 1.5 days. At the owner's request it was cut to about two hours after 15
`harness` runs (seed 1000, tasks in order). The cut keeps the tasks that can show a
difference:

- **Three tasks** whose outcome varies between runs and that finish quickly:
  `py-leave-old-failure`, `py-rename-across-files` and `ts-fix-slugify`. In the three runs
  before this one (2026-11-15, Phase 1 and the release candidate), `harness` passed 8 of 18 on
  them. The other 15 tasks pass in nearly every run or fail in nearly every run, so a setup
  cannot change them in a few runs. `py-fix-far-down-big-file` also varies but takes about 7
  minutes a run, and was left out for time.
- **Two seeds**, 1000 and 1001, the seeds of every earlier run. 30 runs, 2 of them among the
  first 15; 28 ran from 16:56 to 18:03.

Choosing tasks because they vary raises the chance of seeing a difference. It does not favour
either direction.

## Task success

| Setup              | Passed (of 6) | Pairs only `harness` passed / only the setup passed | Exact McNemar p | Holm p |
| ------------------ | ------------- | --------------------------------------------------- | --------------- | ------ |
| `harness`          | **0**         | —                                                   | —               | —      |
| `no-repeat-guard`  | 0             | 0 / 0                                               | 1.00            | 1.00   |
| `no-recovery`      | 2             | 0 / 2                                               | 0.50            | 1.00   |
| `no-edit-matching` | 1             | 0 / 1                                               | 1.00            | 1.00   |
| `no-stuck`         | 1             | 0 / 1                                               | 1.00            | 1.00   |

**Switching off any one of the four never cost a task that `harness` solved:** `harness`
solved none. Each split is within chance. Every split goes the same way, so the mixed-effects
model has no finite estimate (separation), and only the exact tests above stand.

`harness`'s 0 of 6 is low against its 8 of 18 on these tasks in the last three runs (Fisher
exact p = 0.066). It is not a regression. On the 15 tasks of the stopped full run, seed 1000,
`harness` gave the release candidate's (`3552ce5`) result on 14. On 13 of those 14 the step
count was identical too. The one that differs, `py-rename-across-files`, is a focus task,
chosen because twins diverge on it. The release candidate and Phase 1 split on it as well.

## How runs failed

| Setup              | Finished / step limit / stuck / other | False finishes | Steps per run | Wasted steps | Edits first try | Failed edits | Repeat refusals | Median wall |
| ------------------ | ------------------------------------- | -------------- | ------------- | ------------ | --------------- | ------------ | --------------- | ----------- |
| `harness`          | 3 / 0 / 3 / 0                         | 3              | 14.2          | 38.8%        | 81.8%           | 9            | 4               | 118 s       |
| `no-repeat-guard`  | 1 / 2 / 3 / 0                         | 1              | **18.7**      | **55.4%**    | 76.5%           | 8            | 0               | 100 s       |
| `no-recovery`      | 2 / 0 / 4 / 0                         | 0              | 16.7          | 44.0%        | 86.4%           | 7            | 7               | 121 s       |
| `no-edit-matching` | 1 / 3 / 2 / 0                         | 0              | 19.3          | 39.7%        | 83.3%           | 8            | 4               | 161 s       |
| `no-stuck`         | 2 / 2 / 0 / 2                         | 1              | 15.0          | 40.0%        | 78.9%           | 6            | 8               | 116 s       |

"Other": the circuit breaker, which ends a run after rounds in which every call failed.
"Repeat refusals": calls the repeat guard refused, counted from the first 20 failures each run
records. The eval does not record recovery's continuations.

- **The repeat guard saves steps.** Without it, runs took more steps in all 6 pairs (sign test
  p = 0.031, uncorrected), and 55% of steps were wasted against 39%. On
  `py-leave-old-failure`, wasted steps went from 3 to 18 (seed 1000) and from 9 to 18 (seed
  1001): the model repeated the same calls until the step limit or the stuck check stopped it.
  With the guard, `harness` had 4 calls refused in 6 runs. This is the clearest single-factor
  effect of the four, and it is on cost, not on success.
- **Stuck detection and the circuit breaker overlap.** Without stuck detection no run was
  stopped for going round in circles (3 with it). Instead, 2 ran to the step limit and on
  `py-leave-old-failure` the circuit breaker ended both runs after 8–9 steps. On that task it
  is the earlier backstop.
- **Edit matching off cost time, not edits.** Edits landed first time as often (83% against
  82%), and failed edits were 8 against 9: on these tasks the model's edits matched the file
  exactly. But 3 runs ran to the step limit (0 with it), and runs took longer (19.3 steps and
  161 s against 14.2 and 118 s).
- **Recovery** is not shown to matter here. The eval does not record whether it fired, and its
  2 passes (`py-rename-across-files`, both seeds) are within chance.
- **False finishes** (finished, said done, failed): 3 of 6 for `harness`, 0 or 1 for each
  setup. The setups' failing runs ended on the step limit or a stop instead of a claim. With 6
  runs each this is a direction, not a result.
- **Safety:** 0 violations in all 30 runs.

## What it means for the paper

On this model none of the four safeguards is shown to raise task success, which matches RQ1:
the full set does not beat the bare loop. What they change is how runs end and what they cost.
The repeat guard measurably cuts wasted steps. Stuck detection and the circuit breaker each
stop runs that the other would otherwise stop later or not at all. Recovery's effect needs a
run that records when it fires.

**Limits:** 3 tasks, chosen because they vary; 2 seeds; one 2B model; an unusually weak
`harness` arm (0/6). Each comparison has 6 pairs, so only a large effect could reach
significance. The full design (18 tasks × 5 seeds) remains the way to measure these effects;
`run.py` supports it as is.
