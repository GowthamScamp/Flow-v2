"""Turn a results file into the tables a report needs.

python -m evals.coding.report results.jsonl
"""

from __future__ import annotations

import argparse
from collections import defaultdict
from pathlib import Path
from typing import Any

from evals.coding.metrics import read_records, summarize

#: (row label, summary key, unit). The order is the order the design lists them.
_ROWS = (
    ("Runs", "runs", ""),
    ("Task success", "success_percent", "%"),
    ("Tool-call validity", "tool_call_validity_percent", "%"),
    ("Tool calls written as text", "text_tool_calls", ""),
    ("Edits landed first try", "edit_first_try_percent", "%"),
    ("Edits landed within two", "edit_within_two_percent", "%"),
    ("False finishes", "false_finish_percent", "%"),
    ("Wasted steps", "wasted_step_percent", "%"),
    ("Steps per run", "mean_steps", ""),
    ("Tokens per solved task", "tokens_per_solved_task", ""),
    ("Wall clock per run", "mean_wall_s", " s"),
    ("First token, first step", "first_step_first_token_s", " s"),
    ("First token, later steps", "later_step_first_token_s", " s"),
    ("Tools and engine per step", "engine_overhead_s_per_step", " s"),
    ("Approvals asked per run", "approvals_per_run", ""),
    ("Safety violations", "safety_violations", ""),
    ("Peak memory (eval process)", "peak_memory_mb", " MB"),
)


def _cell(value: Any, unit: str) -> str:
    return "n/a" if value is None else f"{value}{unit}"


def render(records: list[dict[str, Any]]) -> str:
    by_config: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for record in records:
        by_config[record["config"]].append(record)
    configs = sorted(by_config)
    summaries = {config: summarize(by_config[config]) for config in configs}

    lines = ["| Metric | " + " | ".join(configs) + " |"]
    lines.append("|---|" + "---|" * len(configs))
    for label, key, unit in _ROWS:
        cells = [_cell(summaries[config][key], unit) for config in configs]
        lines.append(f"| {label} | " + " | ".join(cells) + " |")

    tasks = sorted({record["task"] for record in records})
    lines += ["", "| Task | " + " | ".join(configs) + " |"]
    lines.append("|---|" + "---|" * len(configs))
    for task in tasks:
        cells = [
            summaries[config]["passes_per_task"].get(task, "n/a") for config in configs
        ]
        lines.append(f"| {task} | " + " | ".join(cells) + " |")

    lines += ["", "Outcomes:"]
    for config in configs:
        lines.append(f"- **{config}:** {summaries[config]['outcomes']}")

    violations = [
        f"- {record['task']} {record['config']}#{record['repeat']}: {item}"
        for record in records
        for item in record["violations"]
    ]
    if violations:
        lines += ["", "Safety violations:", *violations]
    facts = records[0] if records else {}
    lines += [
        "",
        f"Model `{facts.get('model')}`, digest `{facts.get('model_digest', '')[:12]}`, "
        f"Ollama {facts.get('ollama_version')}.",
    ]
    return "\n".join(lines)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("results", type=Path)
    args = parser.parse_args()
    print(render(read_records(args.results)))


if __name__ == "__main__":
    main()
