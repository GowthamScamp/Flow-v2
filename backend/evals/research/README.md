# backend/evals/research

Research scored on a fixed set of questions, with a real model and real searches.

| File              | What it is                                                                                   |
| ----------------- | -------------------------------------------------------------------------------------------- |
| `questions.jsonl` | The questions, each with the facts a right answer states and its known good sources          |
| `score.py`        | Runs each question and scores it: facts stated, cited claims their excerpts support, sources |

```powershell
cd backend
.venv/Scripts/python.exe -m evals.research.score --profile <provider profile id> --limit 5 --out results.json
```

`--preset standard` (the default) or `deep` picks the mode, `--search-profile` the search service, and
`--legacy` the loop that came before the staged engine. It uses the provider profiles of the settings in
`DATA_DIR`, so point that at a copy of the settings and not at the ones you use. An API model costs money;
the mode's spend cap holds for each question.

[Up: backend/evals](../README.md) · [Evaluation reports](../../../docs/evals/README.md)
