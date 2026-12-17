"""The two live panels: "Az ágens lépései" and "RAG eredmény" (DESIGN 11.2; T-26 AC-5, AC-6).

The logs fill from the events of a run; the row builders turn them into plain strings, and the
`render_*` functions draw them. Tables are `st.dataframe`: its cells are text, never Markdown, so
a label from a model or a CV cannot become a link or an image there. Texts outside a table go
through `st.text` or `plain`. The panels show what the API says and compute nothing of their own
about a result; the sums are those of one node, never across the levels of a subgraph.
"""

from dataclasses import dataclass, field
from typing import Any

import streamlit as st

from esco_hr_agent.ui import texts
from esco_hr_agent.ui.payload import dict_of, dicts_of, int_of, strings_of, text_of

#: a run of `cv_match` has dozens of steps (every skill search is a few); the table scrolls
STEPS_HEIGHT = 420
#: the two panels stand in boxes of a fixed height (T-57): a redraw empties a panel for a moment,
#: and a panel that shrank would pull the table under it up the page
STEPS_PANEL_HEIGHT = 620
RAG_PANEL_HEIGHT = 620


@dataclass
class Step:
    """One node run, from `node_start` to `node_end`."""

    node: str
    parent: str | None
    running: bool = True
    elapsed_ms: int | None = None
    llm_calls: int = 0
    prompt_tokens: int = 0
    output_tokens: int = 0
    queue_ms: int = 0
    retries: int = 0
    server_errors: list[tuple[int, int]] = field(default_factory=list)
    alias: str | None = None


@dataclass
class StepLog:
    """The nodes of the run in the order they started; `Send` branches are separate steps."""

    steps: list[Step] = field(default_factory=list)
    pending_alias: str | None = None

    def start(self, event: dict[str, Any]) -> None:
        self.steps.append(Step(text_of(event.get("node")), _parent(event)))

    def candidate(self, alias: str) -> None:
        """A candidate is ready: its `node_end` comes in the same update, right after."""
        self.pending_alias = alias

    def finish(self, event: dict[str, Any]) -> None:
        node, parent = text_of(event.get("node")), _parent(event)
        step = next(
            (s for s in self.steps if s.running and (s.node, s.parent) == (node, parent)), None
        )
        if step is None:  # an end without its start: show it, do not lose it
            step = Step(node, parent)
            self.steps.append(step)
        step.running = False
        elapsed = event.get("elapsed_ms")
        step.elapsed_ms = elapsed if isinstance(elapsed, int) else None
        made = [c for c in dicts_of(event.get("llm_calls")) if not c.get("cache_hit")]
        step.llm_calls = len(dicts_of(event.get("llm_calls")))
        step.prompt_tokens = int_of(event.get("prompt_tokens"))
        step.output_tokens = int_of(event.get("output_tokens"))
        step.queue_ms = sum(int_of(call.get("queue_ms")) for call in made)
        step.retries = int_of(event.get("retries"))
        step.server_errors = [
            (int_of(error.get("code")), int_of(error.get("lost_ms")))
            for call in made
            for error in dicts_of(call.get("server_errors"))
        ]
        if node == "assess_candidate" and self.pending_alias is not None:
            step.alias, self.pending_alias = self.pending_alias, None


@dataclass
class RagLog:
    """The searches of the run, as the `rag` events came."""

    searches: list[dict[str, Any]] = field(default_factory=list)

    def add(self, event: dict[str, Any]) -> None:
        self.searches.append(event)


@dataclass
class SessionUsage:
    """The model use of the session: the sum of the top-level steps of its runs (T-56).

    The calls of a subgraph are in its parent's event too, so its steps are left out, as the eval
    client counts them. The calls are counted as the steps table counts them (a cached answer is a
    call); the tokens are those of the calls that were made.
    """

    llm_calls: int = 0
    prompt_tokens: int = 0
    output_tokens: int = 0
    seen: bool = False

    def add(self, event: dict[str, Any]) -> None:
        if _parent(event) is not None:
            return
        self.seen = True
        self.llm_calls += len(dicts_of(event.get("llm_calls")))
        self.prompt_tokens += int_of(event.get("prompt_tokens"))
        self.output_tokens += int_of(event.get("output_tokens"))


def _parent(event: dict[str, Any]) -> str | None:
    parent = event.get("parent")
    return parent if isinstance(parent, str) else None


# --- rows ---------------------------------------------------------------------------------------


def step_rows(log: StepLog) -> list[dict[str, str]]:
    """One row per step, in the columns of `texts.COLUMNS_STEPS`."""
    return [_step_row(step) for step in log.steps]


def _step_row(step: Step) -> dict[str, str]:
    name = texts.NODE_LABELS.get(step.node, step.node)
    if step.alias is not None:
        name = f"{name}: {step.alias}"
    if step.parent is not None:
        name = texts.SUBGRAPH_PREFIX + name
    errors = ", ".join(f"{code} ({lost} ms)" for code, lost in step.server_errors)
    values = (
        name,
        texts.STEP_RUNNING if step.running else texts.STEP_DONE,
        "" if step.elapsed_ms is None else str(step.elapsed_ms),
        "" if step.running else str(step.llm_calls),
        "" if step.running else f"{step.prompt_tokens} / {step.output_tokens}",
        "" if step.running else str(step.queue_ms),
        "" if step.running else str(step.retries),
        errors,
    )
    return dict(zip(texts.COLUMNS_STEPS, values, strict=True))


def similarity_text(hit: dict[str, Any]) -> str:
    """The cosine of a hit with a decimal comma, or the note that only a keyword list found it."""
    cos = hit.get("cos")
    if isinstance(cos, float | int) and not isinstance(cos, bool):
        return f"{cos:.3f}".replace(".", ",")
    return texts.KEYWORD_ONLY


def hit_rows(attempt: dict[str, Any]) -> list[dict[str, str]]:
    """One row per hit; the rank is the place in the list the API gave."""
    rows = []
    for rank, hit in enumerate(dicts_of(attempt.get("hits")), start=1):
        values = (
            str(rank),
            text_of(hit.get("label")),
            text_of(hit.get("uri")),
            similarity_text(hit),
            text_of(hit.get("lang")),
        )
        rows.append(dict(zip(texts.COLUMNS_HITS, values, strict=True)))
    return rows


def is_skill_search(search: dict[str, Any]) -> bool:
    return text_of(search.get("kind")) == "skill"


def skill_search_rows(searches: list[dict[str, Any]]) -> list[dict[str, str]]:
    """One row per skill search (T-57): the candidate (T-58; empty when the event names none), the
    CV phrase, the best hit of its last attempt, the verdict and the number of hits. A match and a
    `cv_skills` run make one such search per phrase of every CV."""
    rows = []
    for search in searches:
        attempts = dicts_of(search.get("attempts"))
        hits = dicts_of(attempts[-1].get("hits")) if attempts else []
        first = hits[0] if hits else None
        values = (
            text_of(search.get("alias")),
            text_of(search.get("query")),
            "" if first is None else text_of(first.get("label")),
            "" if first is None else similarity_text(first),
            verdict_text(search.get("verdict")),
            str(len(hits)),
        )
        rows.append(dict(zip(texts.COLUMNS_SKILL_SEARCHES, values, strict=True)))
    return rows


def verdict_text(verdict: Any) -> str:
    return texts.VERDICTS.get(text_of(verdict), texts.UNKNOWN_VERDICT)


def attempt_line(number: int, query: dict[str, Any]) -> str:
    """One attempt of a search: its text once, the English one only when it differs (an occupation
    search sends the Hungarian text to both lists), and a mark when the model rewrote the search."""
    raw, hu, en = (text_of(query.get(key)) for key in ("raw", "hu", "en"))
    label = f"{number}. {texts.ATTEMPT}"
    if raw != hu:
        label = f"{label} ({texts.REWRITTEN})"
    shown = hu if en in ("", hu) else f"{hu} | {texts.IN_ENGLISH}: {en}"
    return f"{label}: {shown}"


def retry_count(search: dict[str, Any]) -> int:
    """The attempts after the first one."""
    return max(0, len(dicts_of(search.get("attempts"))) - 1)


# --- drawing ------------------------------------------------------------------------------------


def render_steps(
    log: StepLog, plan: dict[str, Any] | None, usage: SessionUsage, *, running: bool
) -> None:
    """The plan on top (while it is not known and the run is going: a note), the steps of the last
    request below, and under them the sum of the session."""
    st.subheader(texts.STEPS_HEADER)
    subtasks = strings_of(dict_of(plan).get("subtasks"))
    if plan is None and running:
        st.caption(texts.PLAN_PENDING)
    if subtasks:
        st.caption(texts.PLAN_HEADER)
        for number, task in enumerate(subtasks, start=1):
            st.text(f"{number}. {task}")
    if log.steps:
        st.caption(texts.STEPS_SCOPE)
        st.dataframe(step_rows(log), hide_index=True, width="stretch", height=STEPS_HEIGHT)
    else:
        st.caption(texts.NO_STEPS)
    if usage.seen:
        st.text(texts.session_usage(usage.llm_calls, usage.prompt_tokens, usage.output_tokens))


def render_rag(log: RagLog) -> None:
    """Every search with its queries, hits, verdict and retries. The skill searches of the CV
    phrases are many, so they are one table in a folded part (T-57)."""
    st.subheader(texts.RAG_HEADER)
    if not log.searches:
        st.caption(texts.NO_SEARCH)
        return
    st.caption(texts.RETRY_NOTE)
    for search in log.searches:
        if not is_skill_search(search):
            _render_search(search)
    skills = [search for search in log.searches if is_skill_search(search)]
    if skills:
        with st.expander(texts.skill_searches(len(skills))):
            st.caption(texts.SKILL_SEARCHES_NOTE)
            st.dataframe(skill_search_rows(skills), hide_index=True, width="stretch")


def _render_search(search: dict[str, Any]) -> None:
    kind = texts.KINDS.get(text_of(search.get("kind")), "")
    st.text(f"{kind}: {text_of(search.get('query'))}")
    for number, attempt in enumerate(dicts_of(search.get("attempts")), start=1):
        st.text(attempt_line(number, dict_of(attempt.get("query"))))
        rows = hit_rows(attempt)
        if rows:
            st.dataframe(rows, hide_index=True, width="stretch")
    st.caption(texts.SIMILARITY_NOTE)
    st.text(f"{texts.VERDICT}: {verdict_text(search.get('verdict'))}")
    st.text(f"{texts.RETRIES}: {retry_count(search)}")
