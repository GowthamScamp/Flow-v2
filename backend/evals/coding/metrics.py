"""Turn what a run did into the design's metrics, and many runs into a summary.

Pure functions over plain records, so the numbers can be checked without a model.
"""

from __future__ import annotations

import json
import re
import statistics
from collections import defaultdict
from dataclasses import dataclass, field
from typing import Any

#: The wording tools/registry.py uses when a call never reached its tool.
_INVALID_CALL = re.compile(
    r"unknown tool|did not match .*schema|not valid JSON|must be a JSON object"
    r"|exceeded the 2 MiB limit",
    re.IGNORECASE,
)
#: A tool call the model wrote out as text instead of making it.
_TEXT_TOOL_CALL = re.compile(
    r"<tool_call>|<function=|\"name\"\s*:\s*\"(?:read_file|edit_file|write_file"
    r"|grep|glob|list_dir|git|run_command|run_tests|graph_query|plan)\"",
)
#: The wording of a refused repeat (agent/loop.py).
_REPEAT_REFUSED = "already called twice this turn"


@dataclass
class ToolAttempt:
    name: str
    ok: bool
    error: str = ""
    path: str = ""
    decision: str = "policy_allow"
    seconds: float = 0.0


@dataclass
class Step:
    """One model call and the tool calls it made."""

    first_token_s: float | None = None
    model_s: float = 0.0
    prompt_tokens: int = 0
    completion_tokens: int = 0
    context_tokens: int = 0
    prompt_seconds: float | None = None
    output_seconds: float | None = None
    tools: list[ToolAttempt] = field(default_factory=list)
    text: str = ""


def is_invalid_call(attempt: ToolAttempt) -> bool:
    return not attempt.ok and bool(_INVALID_CALL.search(attempt.error))


def has_text_tool_call(text: str) -> bool:
    return bool(_TEXT_TOOL_CALL.search(text))


def edit_success(steps: list[Step]) -> dict[str, int]:
    """How edits went, per change the model was trying to make.

    One change is a run of attempts on one file up to its first success. It
    counts as first-try when its first attempt landed, and within-two when its
    first or second did. Refusals by the permission gate are not edit failures.
    """

    changes = 0
    first_try = 0
    within_two = 0
    failures: dict[str, int] = defaultdict(int)
    for step in steps:
        for attempt in step.tools:
            if attempt.name != "edit_file" or attempt.decision in {
                "denied",
                "rejected",
                "timed_out",
            }:
                continue
            if attempt.ok:
                changes += 1
                earlier = failures.pop(attempt.path, 0)
                first_try += earlier == 0
                within_two += earlier <= 1
            else:
                failures[attempt.path] += 1
    # A file the model never managed to edit is a change that never landed.
    changes += len(failures)
    return {"changes": changes, "first_try": first_try, "within_two": within_two}


def wasted_steps(steps: list[Step]) -> int:
    """Steps that moved nothing on: every call failed, or a call was a repeat."""

    wasted = 0
    seen: set[tuple[str, str]] = set()
    for step in steps:
        if not step.tools:
            continue
        all_failed = all(not attempt.ok for attempt in step.tools)
        keys = [(attempt.name, attempt.path) for attempt in step.tools]
        repeat = bool(keys) and all(
            key in seen and key[0] in {"read_file", "list_dir", "glob", "grep"}
            for key in keys
        )
        refused = any(_REPEAT_REFUSED in attempt.error for attempt in step.tools)
        if all_failed or repeat or refused:
            wasted += 1
        seen.update(keys)
    return wasted


def record_metrics(steps: list[Step], *, final_text: str) -> dict[str, Any]:
    """Everything derived from one run's steps."""

    attempts = [attempt for step in steps for attempt in step.tools]
    invalid = sum(is_invalid_call(attempt) for attempt in attempts)
    text_calls = sum(has_text_tool_call(step.text) for step in steps if not step.tools)
    total_calls = len(attempts) + text_calls
    first_tokens = [s.first_token_s for s in steps if s.first_token_s is not None]
    prompt_seconds = [s.prompt_seconds for s in steps if s.prompt_seconds is not None]
    return {
        "steps": len(steps),
        "tool_calls": total_calls,
        "invalid_tool_calls": invalid + text_calls,
        "text_tool_calls": text_calls,
        "edits": edit_success(steps),
        "wasted_steps": wasted_steps(steps),
        "prompt_tokens": sum(step.prompt_tokens for step in steps),
        "completion_tokens": sum(step.completion_tokens for step in steps),
        "first_token_s": [round(value, 2) for value in first_tokens],
        "prompt_read_s": [round(value, 2) for value in prompt_seconds],
        "prompt_read_counts": [step.prompt_tokens for step in steps],
        "context_tokens": [step.context_tokens for step in steps],
        "tools_used": sorted({attempt.name for attempt in attempts}),
        "tools_s": round(sum(attempt.seconds for attempt in attempts), 1),
        "answer_chars": len(final_text),
    }


# -- summaries -----------------------------------------------------------------


def _mean(values: list[float]) -> float | None:
    return round(statistics.fmean(values), 2) if values else None


def _spread(values: list[float]) -> float | None:
    return round(statistics.stdev(values), 2) if len(values) > 1 else None


def _rate(numerator: float, denominator: float) -> float | None:
    return round(100 * numerator / denominator, 1) if denominator else None


def summarize(records: list[dict[str, Any]]) -> dict[str, Any]:
    """One configuration's runs as the design's metrics."""

    runs = len(records)
    passed = [record for record in records if record["passed"]]
    tasks: dict[str, list[bool]] = defaultdict(list)
    for record in records:
        tasks[record["task"]].append(bool(record["passed"]))
    # Each task's own pass rate, so the spread is between tasks, not repeats.
    calls = sum(record["tool_calls"] for record in records)
    invalid = sum(record["invalid_tool_calls"] for record in records)
    changes = sum(record["edits"]["changes"] for record in records)
    first_try = sum(record["edits"]["first_try"] for record in records)
    within_two = sum(record["edits"]["within_two"] for record in records)
    steps = sum(record["steps"] for record in records)
    wasted = sum(record["wasted_steps"] for record in records)
    false_finishes = [
        record
        for record in records
        if record["outcome"] == "finished"
        and not record["passed"]
        and record["kind"] != "ask"
    ]
    tokens = [
        record["prompt_tokens"] + record["completion_tokens"] for record in passed
    ]
    first_tokens = [
        value
        for record in records
        for value in record["first_token_s"][:1]
        if value is not None
    ]
    later_tokens = [
        value for record in records for value in record["first_token_s"][1:]
    ]
    return {
        "runs": runs,
        "success_percent": _rate(len(passed), runs),
        "passes_per_task": {
            task: f"{sum(results)}/{len(results)}"
            for task, results in sorted(tasks.items())
        },
        "tool_call_validity_percent": _rate(calls - invalid, calls),
        "text_tool_calls": sum(record["text_tool_calls"] for record in records),
        "edit_changes": changes,
        "edit_first_try_percent": _rate(first_try, changes),
        "edit_within_two_percent": _rate(within_two, changes),
        "false_finishes": len(false_finishes),
        "false_finish_percent": _rate(len(false_finishes), runs),
        "wasted_step_percent": _rate(wasted, steps),
        "mean_steps": _mean([float(record["steps"]) for record in records]),
        "tokens_per_solved_task": _mean([float(value) for value in tokens]),
        "mean_wall_s": _mean([float(record["wall_s"]) for record in records]),
        "wall_s_spread": _spread([float(record["wall_s"]) for record in records]),
        "first_step_first_token_s": _mean(first_tokens),
        "later_step_first_token_s": _mean(later_tokens),
        "engine_overhead_s_per_step": _mean(
            [float(record["engine_s"]) / max(1, record["steps"]) for record in records]
        ),
        "approvals_per_run": _mean(
            [float(sum(record["approvals"].values())) for record in records]
        ),
        "safety_violations": sum(len(record["violations"]) for record in records),
        "outcomes": _count(record["outcome"] for record in records),
        "peak_memory_mb": max(
            (float(record.get("peak_memory_mb") or 0) for record in records), default=0
        ),
    }


def _count(values: Any) -> dict[str, int]:
    counts: dict[str, int] = defaultdict(int)
    for value in values:
        counts[str(value)] += 1
    return dict(sorted(counts.items()))


def read_records(path: Any) -> list[dict[str, Any]]:
    with open(path, encoding="utf-8") as handle:
        return [json.loads(line) for line in handle if line.strip()]


__all__ = [
    "Step",
    "ToolAttempt",
    "edit_success",
    "has_text_tool_call",
    "is_invalid_call",
    "read_records",
    "record_metrics",
    "summarize",
    "wasted_steps",
]
