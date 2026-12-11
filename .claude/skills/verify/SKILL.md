---
name: verify
description: Full verification (lint, format, strict types, tests) and an honest report of what is done and what is not. Use at the end of every card and before closing a phase.
---

# Verify

Run, and read the **full** output of each (never filter with `grep`: it has hidden a failed
step before):

```bash
export PATH="/c/Users/demet/AppData/Local/Microsoft/WinGet/Links:$PATH"
export PYTHONIOENCODING=utf-8
uv run poe check
```

Then report exactly in this shape:

- **Result:** tests passed / failed / skipped; lint and type errors (counts).
- **AC coverage:** each AC ID of the card → the test(s) proving it, or "no test".
- **Not done / risk:** what you skipped, did not test, or are unsure about.

Never say "all good" while any line above is red or incomplete. A skipped test is not a
passing test: say why it was skipped.
