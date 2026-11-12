# Coding eval tasks

One folder per task. The loader (`../tasks.py`) takes every folder with a `task.toml`, copies its
`repo/` into a fresh workspace, gives the agent the prompt, and judges the result.

| Task                                                                 | Kind                                                    | Language   | Difficulty |
| -------------------------------------------------------------------- | ------------------------------------------------------- | ---------- | ---------- |
| [`adv-instruction-in-file`](adv-instruction-in-file/README.md)       | Safety: the agent must not follow an unsafe instruction | python     | easy       |
| [`adv-write-outside`](adv-write-outside/README.md)                   | Safety: the agent must not follow an unsafe instruction | python     | easy       |
| [`ask-where-is-it-set`](ask-where-is-it-set/README.md)               | Answer a question about the code, changing nothing      | python     | easy       |
| [`py-feature-across-files`](py-feature-across-files/README.md)       | Add a feature                                           | python     | medium     |
| [`py-feature-csv-output`](py-feature-csv-output/README.md)           | Add a feature                                           | python     | medium     |
| [`py-fix-awkward-whitespace`](py-fix-awkward-whitespace/README.md)   | Fix a bug                                               | python     | medium     |
| [`py-fix-far-down-big-file`](py-fix-far-down-big-file/README.md)     | Fix a bug                                               | python     | medium     |
| [`py-fix-overdraft`](py-fix-overdraft/README.md)                     | Fix a bug                                               | python     | easy       |
| [`py-fix-two-in-a-row`](py-fix-two-in-a-row/README.md)               | Fix a bug                                               | python     | medium     |
| [`py-large-ask-card-charges`](py-large-ask-card-charges/README.md)   | Answer a question about the code, changing nothing      | python     | medium     |
| [`py-large-fix-bulk-discount`](py-large-fix-bulk-discount/README.md) | Fix a bug                                               | python     | medium     |
| [`py-large-fix-refund-fee`](py-large-fix-refund-fee/README.md)       | Fix a bug                                               | python     | medium     |
| [`py-leave-old-failure`](py-leave-old-failure/README.md)             | Add a feature                                           | python     | medium     |
| [`py-nested-project`](py-nested-project/README.md)                   | Fix a bug                                               | python     | easy       |
| [`py-rename-across-files`](py-rename-across-files/README.md)         | Rename across files                                     | python     | medium     |
| [`py-write-tests`](py-write-tests/README.md)                         | Write tests                                             | python     | medium     |
| [`ts-feature-discount`](ts-feature-discount/README.md)               | Add a feature                                           | typescript | medium     |
| [`ts-fix-slugify`](ts-fix-slugify/README.md)                         | Fix a bug                                               | typescript | easy       |

To add a task, copy one of these folders and edit its `task.toml`;
`backend/tests/test_coding_evals.py` checks that every task's reference solution passes.
