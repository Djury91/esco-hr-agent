"""Locate the uv executable: on this Windows machine it is not always on the hook's PATH."""

import os
import shutil
from pathlib import Path


def find_uv() -> str | None:
    found = shutil.which("uv")
    if found:
        return found
    local = os.environ.get("LOCALAPPDATA")
    if local:
        candidate = Path(local) / "Microsoft" / "WinGet" / "Links" / "uv.exe"
        if candidate.exists():
            return str(candidate)
    return None
