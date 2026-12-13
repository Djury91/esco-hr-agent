"""Strict check of the JSON text a model returned (ADR-002, PRINCIPLES 5).

The standard parsers are more generous than a model answer deserves: they accept `NaN`,
infinite numbers and a key given twice (the last one wins). `json_problem` names the first such
problem, so the client can ask for a repair instead of working with a guessed value.
"""

import json
import math
from typing import Any


class _BadJsonError(Exception):
    """Carries a short reason that holds no text of the answer."""


def json_problem(text: str) -> str | None:
    """Why `text` is not strict JSON, or `None`. The reason never quotes the text."""
    try:
        json.loads(
            text,
            object_pairs_hook=_unique_keys,
            parse_constant=_reject_constant,
            parse_float=_finite,
        )
    except _BadJsonError as error:
        return str(error)
    except json.JSONDecodeError as error:
        return f"{error.msg} at line {error.lineno} column {error.colno}"
    except ValueError:
        return "a number is too long"
    except RecursionError:
        return "it is nested too deeply"
    return None


def _unique_keys(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
    result = dict(pairs)
    if len(result) != len(pairs):
        raise _BadJsonError("an object has the same key twice")
    return result


def _reject_constant(_: str) -> float:
    raise _BadJsonError("NaN and Infinity are not allowed")


def _finite(text: str) -> float:
    value = float(text)
    if not math.isfinite(value):
        raise _BadJsonError("a number is too large")
    return value
