"""PostToolUse hook: format and lint the Python file that was just edited.

Claude Code passes the hook input as JSON on stdin; the edited path is `tool_input.file_path`.
If ruff finds an error it cannot fix, exit code 2 sends the message (stderr) back to the agent
so it fixes it. Without uv the hook does nothing rather than block the edit.
"""

import json
import subprocess
import sys

from _uv import find_uv

sys.stderr.reconfigure(encoding="utf-8")  # type: ignore[attr-defined]  # Windows: not cp1252

data = json.load(sys.stdin)
path = data.get("tool_input", {}).get("file_path", "")
uv = find_uv()
if not path.endswith(".py") or uv is None:
    sys.exit(0)

subprocess.run([uv, "run", "ruff", "format", path], capture_output=True)
check = subprocess.run(
    [uv, "run", "ruff", "check", "--fix", path],
    capture_output=True,
    text=True,
    encoding="utf-8",  # Windows: the default cp1252 cannot decode ruff's UTF-8 output
    errors="replace",
)
if check.returncode != 0:
    print(f"ruff found a problem in {path}:\n{check.stdout}{check.stderr}", file=sys.stderr)
    sys.exit(2)
