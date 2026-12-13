"""JSON schema for Ollama's `format` field: a Pydantic schema with every `$ref` inlined."""

import copy
from typing import Any

from pydantic import BaseModel

_DEFS_PREFIX = "#/$defs/"


class RecursiveSchemaError(ValueError):
    """The model refers to itself, so its `$ref`s cannot be inlined."""


def ollama_schema(model: type[BaseModel]) -> dict[str, Any]:
    """The JSON schema of `model` without `$defs`; sibling keys of a `$ref` are kept.

    Raises `RecursiveSchemaError` for a recursive model and `ValueError` for a `$ref` outside
    `#/$defs/`.
    """
    schema = model.model_json_schema()
    defs: dict[str, Any] = schema.pop("$defs", {})
    resolved: dict[str, Any] = _inline(schema, defs, ())
    return resolved


def _inline(node: Any, defs: dict[str, Any], active: tuple[str, ...]) -> Any:
    if isinstance(node, list):
        return [_inline(item, defs, active) for item in node]
    if not isinstance(node, dict):
        return node
    if "$ref" not in node:
        return {key: _inline(value, defs, active) for key, value in node.items()}
    name = _definition_name(node["$ref"], defs)
    if name in active:
        raise RecursiveSchemaError(f"recursive model cannot be inlined: {' -> '.join(active)}")
    target = _inline(copy.deepcopy(defs[name]), defs, (*active, name))
    siblings = {key: _inline(value, defs, active) for key, value in node.items() if key != "$ref"}
    return {**target, **siblings}


def _definition_name(ref: Any, defs: dict[str, Any]) -> str:
    if not isinstance(ref, str) or not ref.startswith(_DEFS_PREFIX):
        raise ValueError(f"unsupported $ref: {ref!r}")
    name = ref.removeprefix(_DEFS_PREFIX)
    if name not in defs:
        raise ValueError(f"unknown $ref: {ref!r}")
    return name
