"""Smoke test: the package imports and the toolchain (pytest, mypy, ruff) runs end to end."""

import esco_hr_agent


def test_package_has_version() -> None:
    assert esco_hr_agent.__version__ == "0.1.0"
