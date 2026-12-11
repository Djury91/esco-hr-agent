"""PreToolUse hook: block edits to protected files.

Exit code 2 blocks the edit; the stderr text reaches the agent as the reason.
`private/` is not listed here on purpose: the orchestrator writes the dev log there. It is kept
out of git by .gitignore and the pre-commit hook instead.
"""

import json
import sys
from pathlib import PurePath

PROTECTED_NAMES = {".env"}
PROTECTED_PARTS = {".git"}

sys.stderr.reconfigure(encoding="utf-8")  # type: ignore[attr-defined]  # Windows: not cp1252

data = json.load(sys.stdin)
raw = data.get("tool_input", {}).get("file_path", "")
path = PurePath(raw)

if path.name in PROTECTED_NAMES or PROTECTED_PARTS & set(path.parts):
    print(
        f"Protected file: {raw}. Agents must not edit it; ask the orchestrator.",
        file=sys.stderr,
    )
    sys.exit(2)
