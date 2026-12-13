---
name: task-workflow
description: How task cards are written, picked up, handed over and closed in this repo (docs/tasks/, docs/STATUS.md), and the exact handoff format. Use when writing or splitting cards, starting or finishing a card, or writing any agent handoff.
---

# Task workflow

## Where things live

- `docs/tasks/T-NN-short-name.md`: one card per file, in Hungarian, from `template.md` in this
  skill folder. `NN` is two digits, in dependency order.
- `docs/STATUS.md`: the board. One row per card: ID, title, size, depends on, status, branch,
  last handoff.
- Statuses: `new` → `tests-ready` → `implemented` → `reviewed` → `done`; or `blocked` (with
  the reason in the card's log).

## The life of a card (orchestrated by the main session)

1. **test-engineer** writes failing tests for the acceptance criteria → status `tests-ready`.
   (Skipped for `solo` cards: the implementer writes the tests first.)
2. **implementer** (M cards) or the **orchestrator** (S cards) makes them pass and
   `uv run poe check` green → `implemented`.
3. **code-reviewer** reviews the whole work package in one pass (`docs/tasks/README.md`) →
   `reviewed`. The orchestrator fixes the findings.
4. **orchestrator** re-runs `poe check`, merges the package's one PR, sets its cards `done`, and
   appends the outcome to the card's log.

Each step appends a dated entry to the card's `## Napló` section: who, what, result, and the
weakest point they named.

## Rules for cards

- Acceptance criteria are testable statements with IDs (`AC-1`, …). "Works well" is not a
  criterion; "returns `needs_clarification` when two occupations score within 0.05" is.
- A card declares the files it may touch. Touching others needs a follow-up or a new card.
- Size S (under ~150 lines changed) or M (under ~400). Split anything larger.
- Every fail-closed rule in the design gets a negative test in some card.

## Handoff format

Every agent ends with the handoff shape defined in its agent file. The common core:

- **Card / status**
- **What changed** (files)
- **Evidence** (the last lines of the command output, never a paraphrase)
- **Weakest point** and a fix
- **Follow-ups**, each with a landing place (card, ADR, README section)

Never report "done" without the evidence lines.
