"""The skill confirmation table, the second half of `cv_match` (DESIGN 11.3; T-27).

The run ends with a list; the user decides at their own pace and saves in batches. The page
counts nothing and decides nothing: the rows, the states, the coverage and the comparison are what
the API sent (`TableState`), and a save replaces them with the answer of the `PUT`. What the page
keeps itself is what the user pressed since the last save (`TableState.choices`): only `has` and
`has_not` are kept, "Később" is the absence of a choice and is never sent.

Foreign text (a skill name, a CV line, an alias) is drawn with `st.text` or `plain`. Nothing here
suggests an order before every required row of every candidate is decided: the tabs are in upload
order, the rows show no percentage and no colour.

The rows stand in groups (T-57): the ones that wait for a decision open on top, the settled ones
(`confirmed`, `not_found`) folded below them, their buttons on the state the API gave. Only a
waiting row starts on "Később", and nothing is set for the user (STATUS Q204). A row stays in its
group until a save: a click does not move it.
"""

from typing import Any

import streamlit as st

from esco_hr_agent.ui import comparison, cv_view, texts
from esco_hr_agent.ui.chat import handle_error, note_failure, request_message
from esco_hr_agent.ui.client import ApiClient, BatchRejectedError, Problem
from esco_hr_agent.ui.errors import ApiError
from esco_hr_agent.ui.payload import dicts_of, list_of, text_of
from esco_hr_agent.ui.safe_text import plain
from esco_hr_agent.ui.state import Choice, CvText, TableState, UiData, fresh_serial

type RowKey = tuple[str, str]
DECISIONS = ("has", "has_not", "later")
#: the buttons of a settled row: it shows its state, and "later" would mean nothing there
SETTLED_DECISIONS = ("has", "has_not")
#: the decision that a settled state already is
_SETTLED = {"confirmed": "has", "not_found": "has_not"}
#: the kinds of a refused batch that mean "this list is out of date", not "fix an item"
_OTHER_OCCUPATION = "other_occupation"
_NOT_ASSESSED = "not_assessed"
#: the order of a candidate's rows: waiting first, then without evidence, then confirmed
_STATE_ORDER = {"pending": 0, "not_found": 1, "confirmed": 2}


# --- the keys of the widgets ---------------------------------------------------------------------


def widget_key(table: TableState, kind: str, cv_id: str, skill_uri: str = "") -> str:
    """The key of a widget. The serial is in it, so a save or a bulk change gives every widget a
    fresh state that `choices` then fills."""
    return f"{kind}-{table.serial}-{cv_id}-{skill_uri}"


# --- what is ready to be saved --------------------------------------------------------------------


def is_ready(choice: Choice, cv: CvText | None) -> bool:
    """Whether a choice can be sent: `has_not` always, `has` with a line the CV has (when the CV
    is known; if it is not, the server checks the line)."""
    if choice.decision == "has_not":
        return True
    if choice.decision != "has" or choice.line is None:
        return False
    return cv is None or not cv.lines or choice.line in cv.lines


def _rows_of(candidate: dict[str, Any]) -> list[dict[str, Any]]:
    return dicts_of(candidate.get("rows"))


def build_items(table: TableState, only_cv: str | None = None) -> list[dict[str, Any]]:
    """The batch: one item per ready choice, in the order of the candidates and their rows."""
    items = []
    for candidate in table.candidates:
        cv_id = text_of(candidate.get("cv_id"))
        if only_cv not in (None, cv_id):
            continue
        for row in _rows_of(candidate):
            uri = text_of(row.get("uri"))
            choice = table.choices.get((cv_id, uri))
            if choice is not None and is_ready(choice, table.cv_texts.get(cv_id)):
                line = choice.line if choice.decision == "has" else None
                items.append(
                    {"cv_id": cv_id, "skill_uri": uri, "decision": choice.decision, "line": line}
                )
    return items


def reviewed_counts(table: TableState, candidate: dict[str, Any]) -> tuple[int, int]:
    """The required rows that need no decision any more, and all of them: a row that waits counts
    as reviewed once the user has a complete choice on it."""
    cv_id = text_of(candidate.get("cv_id"))
    required = comparison.required_rows(candidate)
    waiting = 0
    for row in required:
        choice = table.choices.get((cv_id, text_of(row.get("uri"))))
        decided = choice is not None and is_ready(choice, table.cv_texts.get(cv_id))
        waiting += row.get("state") == "pending" and not decided
    return len(required) - waiting, len(required)


# --- the callbacks of the widgets ----------------------------------------------------------------


def _on_decision(
    table: TableState, key: RowKey, widget: str, default_line: int | None, settled: str | None
) -> None:
    """A click on a row. Turning a settled row back to its state is no decision."""
    value = st.session_state[widget]
    if value not in ("has", "has_not") or value == settled:
        table.choices.pop(key, None)
        return
    before = table.choices.get(key)
    line = default_line if before is None or before.line is None else before.line
    table.choices[key] = Choice(value, line if value == "has" else None)


def _on_line(table: TableState, key: RowKey, widget: str) -> None:
    value = st.session_state[widget]
    choice = table.choices.get(key)
    if choice is not None and choice.decision == "has":
        table.choices[key] = Choice("has", value if isinstance(value, int) else None)


def _rest_not_proven(table: TableState, candidate: dict[str, Any]) -> None:
    """ "A többi nem bizonyított": `has_not` on the required rows that still wait and that the user
    has not touched. It saves nothing."""
    cv_id = text_of(candidate.get("cv_id"))
    for row in _waiting_untouched(table, candidate):
        table.choices[(cv_id, text_of(row.get("uri")))] = Choice("has_not")
    table.serial = fresh_serial()


def _waiting_untouched(table: TableState, candidate: dict[str, Any]) -> list[dict[str, Any]]:
    cv_id = text_of(candidate.get("cv_id"))
    return [
        row
        for row in comparison.required_rows(candidate)
        if row.get("state") == "pending" and (cv_id, text_of(row.get("uri"))) not in table.choices
    ]


# --- the save ------------------------------------------------------------------------------------


def save(client: ApiClient, data: UiData, only_cv: str | None = None) -> None:
    """Send the ready choices (of one candidate, or of all) in one batch; replace the table with
    the answer. A refused or failed save changes nothing but the message."""
    table = data.table
    if table is None or table.stale or data.busy or data.pending is not None:
        return
    items = build_items(table, only_cv)
    if not items or data.session_id is None:
        return
    table.notice, table.error, table.problems = None, None, []
    try:
        answer = client.put_confirmations(data.session_id, table.occupation_uri, items)
    except BatchRejectedError as refused:
        _refuse(table, refused, items)
    except ApiError as error:
        _fail(data, table, error)
    else:
        _accept(table, answer, items)


def _fail(data: UiData, table: TableState, error: ApiError) -> None:
    if error.kind == "not_found":
        handle_error(data, error)
        return
    note_failure(data, error)
    table.error = error.message


def _accept(table: TableState, answer: dict[str, Any], items: list[dict[str, Any]]) -> None:
    candidates = dicts_of(answer.get("candidates"))
    if not candidates:  # a save with items always lists the candidates it was made for
        table.error = texts.PROTOCOL
        return
    saved = {(text_of(item["cv_id"]), text_of(item["skill_uri"])) for item in items}
    table.candidates = candidates
    rows = answer.get("comparison")
    table.comparison = dicts_of(rows) if isinstance(rows, list) else None
    for key in saved:
        table.choices.pop(key, None)
    table.warnings = (table.warnings - saved) | {
        (text_of(entry.get("cv_id")), text_of(entry.get("skill_uri")))
        for entry in dicts_of(answer.get("warnings"))
    }
    table.serial = fresh_serial()
    table.notice = texts.saved(len(items))


def _refuse(table: TableState, refused: BatchRejectedError, items: list[dict[str, Any]]) -> None:
    kinds = {problem.kind for problem in refused.problems}
    if _OTHER_OCCUPATION in kinds:
        table.stale = texts.STALE_OCCUPATION
    elif _NOT_ASSESSED in kinds:
        table.stale = texts.STALE_NOT_ASSESSED
    elif refused.problems:
        table.error = texts.SAVE_REFUSED
        table.problems = [_problem_text(table, problem, items) for problem in refused.problems]
    else:
        table.error = refused.message


def _problem_text(table: TableState, problem: Problem, items: list[dict[str, Any]]) -> str:
    said = texts.BATCH_PROBLEMS.get(problem.kind, texts.UNKNOWN_PROBLEM)
    if problem.index is None or not 0 <= problem.index < len(items):
        return said
    item = items[problem.index]
    cv_id, uri = text_of(item.get("cv_id")), text_of(item.get("skill_uri"))
    alias, label = "", ""
    for candidate in table.candidates:
        if text_of(candidate.get("cv_id")) == cv_id:
            alias = text_of(candidate.get("alias"))
            label = next(
                (text_of(r.get("label")) for r in _rows_of(candidate) if r.get("uri") == uri), ""
            )
    return texts.problem_line(alias, label, said)


# --- drawing -------------------------------------------------------------------------------------


def render(client: ApiClient, data: UiData, *, enabled: bool) -> None:
    """The whole table under the chat, or nothing when there is none."""
    table = data.table
    if table is None:
        return
    st.divider()
    st.subheader(texts.TABLE_HEADER)
    st.text(texts.found_intro(len(table.candidates), table.found_total))
    st.caption(texts.TABLE_NOTE)
    _render_messages(data, table, enabled)
    live = enabled and table.stale is None
    st.button(
        texts.SAVE_ALL,
        key=widget_key(table, "save-all", ""),
        disabled=not live or not build_items(table),
        on_click=save,
        args=(client, data),
    )
    unsaved = len(build_items(table))
    st.caption(texts.unsaved(unsaved))
    if unsaved:
        st.caption(texts.UNSAVED_LOST)
    tabs = st.tabs([plain(text_of(c.get("alias"))) for c in table.candidates], key="table-tabs")
    for tab, candidate in zip(tabs, table.candidates, strict=True):
        with tab:
            _render_candidate(client, data, table, candidate, live)
    comparison.render(table)


def _render_messages(data: UiData, table: TableState, enabled: bool) -> None:
    if table.notice:
        st.text(table.notice)
    if table.error:
        st.error(plain(table.error))
    for line in table.problems:
        st.text(line)
    if table.stale:
        st.warning(table.stale)
        _new_match_button(data, "stale", enabled)


def _new_match_button(data: UiData, where: str, enabled: bool) -> None:
    st.button(
        texts.NEW_MATCH,
        key=f"new-match-{where}",
        disabled=not enabled or data.occupation is None,
        on_click=request_message,
        args=(data, texts.MATCH_MESSAGE),
        kwargs={"intent_hint": "cv_match"},
    )


def _render_candidate(
    client: ApiClient, data: UiData, table: TableState, candidate: dict[str, Any], live: bool
) -> None:
    if comparison.standing(candidate) == "blocked":
        st.text(texts.CANDIDATE_BLOCKED)
        _new_match_button(data, text_of(candidate.get("cv_id")), live)
        return
    cv_id = text_of(candidate.get("cv_id"))
    done, total = reviewed_counts(table, candidate)
    unsaved = len(build_items(table, cv_id))
    st.text(texts.candidate_status(text_of(candidate.get("alias")), done, total, unsaved))
    _render_buttons(client, data, table, candidate, live)
    # two panes of one height, each scrolling inside: the rows and the CV stay side by side
    rows, cv_pane = st.columns([3, 2])
    with rows, st.container(height=cv_view.CV_HEIGHT):
        _render_groups(client, data, table, candidate, live)
    with cv_pane:
        cv_view.render(client, data, table, candidate)
    _render_outcome(candidate)


def _render_groups(
    client: ApiClient, data: UiData, table: TableState, candidate: dict[str, Any], live: bool
) -> None:
    """The waiting rows open on top; the settled ones and the optional ones folded below."""
    cv_id = text_of(candidate.get("cv_id"))
    cv = cv_view.cv_text_of(client, data, table, cv_id)
    required = [row for row in _rows_of(candidate) if row.get("required") is True]
    missing = [row for row in required if row.get("state") == "not_found"]
    found = [row for row in required if row.get("state") == "confirmed"]
    waiting = [row for row in required if row.get("state") not in _SETTLED]
    st.markdown(f"**{texts.waiting_header(len(waiting))}**")
    if not waiting:
        st.caption(texts.NONE_WAITING)
    for row in waiting:
        _render_row(table, cv_id, row, cv, live)
    for header, note, group in (
        (texts.not_found_header(len(missing)), texts.NOT_FOUND_NOTE, missing),
        (texts.confirmed_header(len(found)), texts.CONFIRMED_NOTE, found),
    ):
        if group:
            with st.expander(header):
                st.caption(note)
                for row in group:
                    _render_row(table, cv_id, row, cv, live)
    optional = sorted(
        (row for row in _rows_of(candidate) if row.get("required") is not True),
        key=lambda row: _STATE_ORDER.get(text_of(row.get("state")), 3),
    )
    if optional:
        with st.expander(texts.optional_header(len(optional))):
            st.caption(texts.OPTIONAL_NOTE)
            for row in optional:
                _render_row(table, cv_id, row, cv, live)


def _render_buttons(
    client: ApiClient, data: UiData, table: TableState, candidate: dict[str, Any], live: bool
) -> None:
    cv_id = text_of(candidate.get("cv_id"))
    count = len(build_items(table, cv_id))
    first, second, third = st.columns(3)
    first.button(
        texts.REST_NOT_PROVEN,
        key=widget_key(table, "rest", cv_id),
        help=texts.REST_HELP,
        disabled=not live or not _waiting_untouched(table, candidate),
        on_click=_rest_not_proven,
        args=(table, candidate),
    )
    second.button(
        texts.SAVE,
        key=widget_key(table, "save", cv_id),
        disabled=not live or not count,
        on_click=save,
        args=(client, data, cv_id),
    )
    third.caption(texts.unsaved(count))


def _render_row(table: TableState, cv_id: str, row: dict[str, Any], cv: CvText, live: bool) -> None:
    """One row in a frame: the name, its state, the lines, then the question with its buttons."""
    uri, label = text_of(row.get("uri")), text_of(row.get("label"))
    english = text_of(row.get("lang")) not in ("", "hu")
    name = f"{label} ({texts.ENGLISH_NAME})" if english else label
    state = text_of(row.get("state"))
    evidence = [number for number in list_of(row.get("evidence_lines")) if isinstance(number, int)]
    with st.container(border=True):
        st.markdown(f"**{plain(name)}**")
        st.caption(texts.STATE_LABELS.get(state, ""))
        for number in evidence:
            st.text(texts.evidence_line(number, cv.lines.get(number, "")))
        _render_decision(table, (cv_id, uri), evidence, cv, live, _SETTLED.get(state))


def _render_decision(
    table: TableState,
    key: RowKey,
    evidence: list[int],
    cv: CvText,
    live: bool,
    settled: str | None,
) -> None:
    cv_id, uri = key
    choice = table.choices.get(key)
    widget = widget_key(table, "decision", cv_id, uri)
    options = DECISIONS if settled is None else SETTLED_DECISIONS
    current = choice.decision if choice is not None else settled or "later"
    st.radio(
        texts.ROW_QUESTION,
        options,
        index=options.index(current) if current in options else 0,
        format_func=texts.DECISION_LABELS.__getitem__,
        key=widget,
        horizontal=True,
        disabled=not live,
        on_change=_on_decision,
        args=(table, key, widget, evidence[0] if evidence else None, settled),
    )
    if choice is not None and choice.decision == "has":
        _render_line(table, key, choice, evidence, cv, live)
    if key in table.warnings or is_suspect(choice, cv):
        st.warning(texts.LINE_SUSPECT)


def is_suspect(choice: Choice | None, cv: CvText) -> bool:
    return choice is not None and choice.decision == "has" and choice.line in cv.injection_lines


def _render_line(
    table: TableState, key: RowKey, choice: Choice, evidence: list[int], cv: CvText, live: bool
) -> None:
    widget = widget_key(table, "line", *key)
    if len(evidence) > 1:
        st.selectbox(
            texts.LINE_LABEL,
            evidence,
            index=evidence.index(choice.line) if choice.line in evidence else 0,
            format_func=lambda number: f"{number}.",
            key=widget,
            disabled=not live,
            on_change=_on_line,
            args=(table, key, widget),
        )
    else:
        st.number_input(
            texts.LINE_LABEL,
            min_value=1,
            value=choice.line,
            step=1,
            key=widget,
            disabled=not live,
            on_change=_on_line,
            args=(table, key, widget),
        )
    if choice.line is None:
        st.caption(texts.LINE_MISSING)
    elif cv.lines and choice.line not in cv.lines:
        st.caption(texts.LINE_UNKNOWN)


def _render_outcome(candidate: dict[str, Any]) -> None:
    """The coverage once nothing waits, and the question of every skill without evidence; else the
    reason that there is no number. While a row waits the page says nothing about it."""
    kind = comparison.standing(candidate)
    if kind == "ready":
        st.text(comparison.coverage_text(candidate))
        _render_questions(candidate)
    elif kind == "unread":
        st.text(texts.unread_note(len(list_of(candidate.get("unread_lines")))))
    elif kind == "no_skill":
        st.text(texts.NO_SKILL_NOTE)


def _render_questions(candidate: dict[str, Any]) -> None:
    missing = [
        row for row in comparison.required_rows(candidate) if row.get("state") == "not_found"
    ]
    if not missing:
        return
    st.caption(texts.NOT_FOUND_QUESTIONS)
    for row in missing:  # one frame a skill: its name stands out, its question under it
        with st.container(border=True):
            st.markdown(f"**{plain(text_of(row.get('label')))}**")
            question = row.get("question")
            if isinstance(question, str) and question:
                st.text(question)
