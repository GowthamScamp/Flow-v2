"""
A minimal JSON-Schema validator covering the subset this project's tool schemas
actually use: object/string/number/integer/boolean/array, with ``required``,
``enum``, and nested ``properties``/``items``.

It exists to catch malformed or hallucinated tool-call arguments before they
reach a tool's ``execute`` — a smaller model in particular will occasionally
supply the wrong type or omit a required field, and a clear validation error fed
back to it is far more recoverable than a downstream ``KeyError``.
"""

from __future__ import annotations

import math
import re
from dataclasses import dataclass
from typing import Any


@dataclass
class ValidationError:
    path: str
    message: str


def validate_against_schema(
    schema: dict[str, Any], value: Any
) -> list[ValidationError]:
    errors: list[ValidationError] = []
    _validate_node(schema, value, "$", errors, depth=0)
    return errors


def _type_of(v: Any) -> str:
    if v is None:
        return "null"
    if isinstance(v, bool):
        return "boolean"
    if isinstance(v, (int, float)):
        return "number"
    if isinstance(v, str):
        return "string"
    if isinstance(v, list):
        return "array"
    if isinstance(v, dict):
        return "object"
    return type(v).__name__


def _validate_node(
    schema: Any,
    value: Any,
    path: str,
    errors: list[ValidationError],
    *,
    depth: int,
) -> None:
    if len(errors) >= 100:
        return
    if depth > 20:
        errors.append(ValidationError(path, "maximum nesting depth is 20"))
        return
    if not isinstance(schema, dict):
        # A schema may be a plain yes or no: ``true`` takes anything.
        if schema is False:
            errors.append(ValidationError(path, "nothing is allowed here"))
        return

    branches = schema.get("anyOf")
    if isinstance(branches, list) and branches:
        matched = False
        for branch in branches[:20]:
            if not isinstance(branch, (dict, bool)):
                continue
            branch_errors: list[ValidationError] = []
            _validate_node(branch, value, path, branch_errors, depth=depth + 1)
            if not branch_errors:
                matched = True
                break
        if not matched:
            errors.append(
                ValidationError(path, "did not match any allowed argument shape")
            )

    expected = schema.get("type")

    if expected is None:
        if isinstance(value, dict):
            for key in schema.get("required", []):
                if key not in value:
                    errors.append(
                        ValidationError(f"{path}.{key}", "required property missing")
                    )
        return

    if expected == "object":
        if not isinstance(value, dict):
            errors.append(
                ValidationError(path, f"expected object, got {_type_of(value)}")
            )
            return
        for key in schema.get("required", []):
            if key not in value:
                errors.append(
                    ValidationError(f"{path}.{key}", "required property missing")
                )
        for key, prop_schema in schema.get("properties", {}).items():
            if key in value:
                _validate_node(
                    prop_schema,
                    value[key],
                    f"{path}.{key}",
                    errors,
                    depth=depth + 1,
                )
        if schema.get("additionalProperties") is False:
            allowed = set(schema.get("properties", {}))
            for key in value.keys() - allowed:
                errors.append(ValidationError(f"{path}.{key}", "unknown property"))
        maximum = schema.get("maxProperties")
        if isinstance(maximum, int) and len(value) > maximum:
            errors.append(ValidationError(path, f"maximum {maximum} properties"))
        return

    if expected == "array":
        if not isinstance(value, list):
            errors.append(
                ValidationError(path, f"expected array, got {_type_of(value)}")
            )
            return
        item_schema = schema.get("items")
        if item_schema:
            for i, item in enumerate(value):
                _validate_node(
                    item_schema,
                    item,
                    f"{path}[{i}]",
                    errors,
                    depth=depth + 1,
                )
        _check_length(schema, value, path, errors)
        return

    if expected == "string":
        if not isinstance(value, str):
            errors.append(
                ValidationError(path, f"expected string, got {_type_of(value)}")
            )
            return
        enum = schema.get("enum")
        if enum is not None and value not in enum:
            errors.append(ValidationError(path, f"expected one of {enum}"))
        _check_length(schema, value, path, errors)
        pattern = schema.get("pattern")
        if isinstance(pattern, str):
            # Anywhere in the text, as JSON Schema has it: a pattern for the
            # whole value says so with ^ and $. One written for JavaScript that
            # Python cannot read is left to the server to check.
            try:
                matches = re.search(pattern, value) is not None
            except re.error:
                matches = True
            if not matches:
                errors.append(
                    ValidationError(path, "value does not match required pattern")
                )
        return

    if expected in ("number", "integer"):
        # bool is a subclass of int in Python — exclude it, a flag isn't a number.
        # Reject NaN/inf too: they're floats but unusable as a tool argument and
        # would otherwise slip through to execute().
        if isinstance(value, bool) or not isinstance(value, (int, float)):
            errors.append(
                ValidationError(path, f"expected a number, got {_type_of(value)}")
            )
            return
        if isinstance(value, float) and not math.isfinite(value):
            errors.append(ValidationError(path, "expected a finite number"))
            return
        if (
            expected == "integer"
            and isinstance(value, float)
            and not value.is_integer()
        ):
            errors.append(ValidationError(path, "expected an integer"))
        minimum = schema.get("minimum")
        maximum = schema.get("maximum")
        if isinstance(minimum, (int, float)) and value < minimum:
            errors.append(ValidationError(path, f"minimum is {minimum}"))
        if isinstance(maximum, (int, float)) and value > maximum:
            errors.append(ValidationError(path, f"maximum is {maximum}"))
        return

    if expected == "boolean":
        if not isinstance(value, bool):
            errors.append(
                ValidationError(path, f"expected boolean, got {_type_of(value)}")
            )
        return

    # Unknown/absent type: accept. The registry still parsed it as valid JSON.


def _check_length(
    schema: dict[str, Any],
    value: str | list[Any],
    path: str,
    errors: list[ValidationError],
) -> None:
    minimum = schema.get("minLength", schema.get("minItems"))
    maximum = schema.get("maxLength", schema.get("maxItems"))
    if isinstance(minimum, int) and len(value) < minimum:
        errors.append(ValidationError(path, f"minimum length is {minimum}"))
    if isinstance(maximum, int) and len(value) > maximum:
        errors.append(ValidationError(path, f"maximum length is {maximum}"))
