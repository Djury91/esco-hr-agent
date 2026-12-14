"""Safe reading of the dictionaries that come from the API.

The events are parsed JSON, not models (the UI imports no server code), so a field may be missing
or of another type if the server is newer or broken. These helpers give a neutral value then, so
that one odd event shows a gap and never a traceback.
"""

from typing import Any


def text_of(value: Any, default: str = "") -> str:
    return value if isinstance(value, str) else default


def int_of(value: Any, default: int = 0) -> int:
    return value if isinstance(value, int) and not isinstance(value, bool) else default


def list_of(value: Any) -> list[Any]:
    return value if isinstance(value, list) else []


def dicts_of(value: Any) -> list[dict[str, Any]]:
    return [item for item in list_of(value) if isinstance(item, dict)]


def dict_of(value: Any) -> dict[str, Any]:
    return value if isinstance(value, dict) else {}


def strings_of(value: Any) -> list[str]:
    return [item for item in list_of(value) if isinstance(item, str)]
