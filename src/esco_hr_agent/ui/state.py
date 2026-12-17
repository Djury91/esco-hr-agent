"""What the UI remembers between the reruns of the script.

Streamlit runs the whole script again on every click, so the memory is one `UiData` object in
`st.session_state["ui"]`. Everything that can change a request is in it: the pending request, the
open question, the chosen occupation. The two ids (`session_id`, `thread_id`) are secrets (whoever
knows one reaches the session): they live here and nowhere else, never in the URL, a log line, an
exception text or the page.
"""

from collections.abc import MutableMapping, Sequence
from dataclasses import dataclass, field
from itertools import count
from typing import Any, Literal, Self

from esco_hr_agent.ui.panels import RagLog, SessionUsage, StepLog
from esco_hr_agent.ui.payload import dict_of, dicts_of, strings_of, text_of

STATE_KEY = "ui"
_SERIALS = count(1)
CLIENT_KEY = "api_client"
#: the API refuses more highlighted skills than this; the page stops earlier (T-36 AC-5)
MAX_HIGHLIGHTED = 5
DEFAULT_DURATION_MIN = 60


@dataclass(frozen=True)
class ReadyInfo:
    """The parts of `/ready` the page uses."""

    ready: bool
    reasons: list[str]
    mock: bool
    features: frozenset[str]
    model_label: str
    model_digest: str
    hw_profile: str

    @classmethod
    def parse(cls, body: dict[str, Any]) -> Self:
        model = dict_of(body.get("model"))
        return cls(
            ready=body.get("ready") is True,
            reasons=strings_of(body.get("reasons")),
            # a body that does not say it is not mock is shown as mock: the badge errs loudly
            mock=body.get("mock") is not False,
            features=frozenset(strings_of(body.get("features"))),
            model_label=text_of(model.get("label")),
            model_digest=text_of(model.get("digest")),
            hw_profile=text_of(body.get("hw_profile")),
        )


@dataclass
class CvEntry:
    """A CV of the session as the upload answered: no file name, no text. `sample` is the title
    of a demo sample the user picked from the list (T-57): it stays in the page, so the user knows
    which letter the sample got; it is never sent anywhere."""

    cv_id: str
    alias: str
    estimated_seconds: int
    sample: str | None = None


@dataclass
class ChatEntry:
    """One line of the conversation. `answer` is the `final` event of an assistant answer."""

    role: Literal["user", "assistant"]
    text: str
    answer: dict[str, Any] | None = None
    is_error: bool = False


@dataclass(frozen=True)
class DecisionNote:
    """What came of the last decision on a letter: the refusal of the API or the answer of the
    run. The page draws it beside the letter too, where the button was clicked (T-58)."""

    text: str
    failed: bool


@dataclass(frozen=True)
class Pending:
    """A request the next drawing will send (the second step of a submit)."""

    kind: Literal["message", "resume"]
    body: dict[str, Any]


@dataclass(frozen=True)
class Occupation:
    """The chosen occupation. `essential` are its required skills as `(uri, label)` pairs, the
    candidates of the highlighted skills of an interview."""

    uri: str
    label: str
    lang: str
    essential: tuple[tuple[str, str], ...] = ()


@dataclass
class InterviewSettings:
    """What the sidebar has set for the interview; it goes out with the interview button only."""

    interviewers: list[str] = field(default_factory=list)
    duration_min: int = DEFAULT_DURATION_MIN
    highlighted: list[str] = field(default_factory=list)
    candidate: str | None = None

    def extras(self) -> dict[str, Any]:
        """The fields of the request that the settings fill. The options are left out while they
        say what the server does anyway; at most five highlights ever go out."""
        extras: dict[str, Any] = {}
        highlighted = list(dict.fromkeys(self.highlighted))[:MAX_HIGHLIGHTED]
        if self.interviewers or self.duration_min != DEFAULT_DURATION_MIN or highlighted:
            extras["interview_options"] = {
                "interviewers": list(self.interviewers),
                "duration_min": self.duration_min,
                "highlighted": highlighted,
            }
        if self.candidate is not None:
            extras["cv_ids"] = [self.candidate]
        return extras


Decision = Literal["has", "has_not", "later"]


@dataclass
class Choice:
    """The button state of one row that is not saved yet. `later` is the absence of a choice and
    is never stored; `line` is the CV line a `has` rests on."""

    decision: Decision
    line: int | None = None


def fresh_serial() -> int:
    """A number no table and no widget key of this process has had: a new table must not meet
    the widget states of an old one."""
    return next(_SERIALS)


@dataclass
class CvText:
    """The masked CV of one candidate as the API sent it, or why it could not be had."""

    lines: dict[int, str] = field(default_factory=dict)
    injection_lines: frozenset[int] = frozenset()
    problem: str | None = None


@dataclass
class TableState:
    """The skill confirmation table: what the last `cv_match` run (or the last save) answered, and
    what the user has pressed since. It outlives the questions asked in between: only a save, a new
    match, a new or expired session or another occupation ends it.

    `serial` is part of every widget key; a new value (`fresh_serial`) gives every widget a fresh
    state, which is how the buttons are set from `choices` after a save or a bulk change, and what
    keeps a new table from meeting the widget states of an old one.
    """

    occupation_uri: str
    candidates: list[dict[str, Any]]
    comparison: list[dict[str, Any]] | None
    found_total: int
    warnings: set[tuple[str, str]] = field(default_factory=set)
    choices: dict[tuple[str, str], Choice] = field(default_factory=dict)
    cv_texts: dict[str, CvText] = field(default_factory=dict)
    serial: int = field(default_factory=fresh_serial)
    notice: str | None = None
    problems: list[str] = field(default_factory=list)
    error: str | None = None
    stale: str | None = None

    @classmethod
    def of(
        cls,
        occupation_uri: str,
        candidates: Sequence[dict[str, Any]],
        comparison: list[dict[str, Any]] | None,
        upload_order: Sequence[str],
    ) -> Self:
        """The table of a finished `cv_match` run. The candidates arrive in the order they were
        ready; the page shows them in upload order. `found_total` is the number the introduction
        names: the required rows that have evidence lines, counted once, when the table opens."""
        place = {cv_id: number for number, cv_id in enumerate(upload_order)}
        ordered = sorted(candidates, key=lambda c: place.get(text_of(c.get("cv_id")), len(place)))
        found = sum(
            1
            for candidate in ordered
            for row in dicts_of(candidate.get("rows"))
            if row.get("required") is True and row.get("evidence_lines")
        )
        return cls(occupation_uri, ordered, comparison, found)


@dataclass
class UiData:
    """The whole memory of the page; see the module text."""

    session_id: str | None = None
    thread_id: str | None = None
    cvs: list[CvEntry] = field(default_factory=list)
    messages: list[ChatEntry] = field(default_factory=list)
    pending: Pending | None = None
    busy: bool = False
    error: str | None = None
    question: dict[str, Any] | None = None
    question_serial: int = 0
    occupation: Occupation | None = None
    occupation_message: str | None = None
    turn_message: str | None = None
    plan: dict[str, Any] | None = None
    candidates: list[dict[str, Any]] = field(default_factory=list)
    final: dict[str, Any] | None = None
    steps: StepLog = field(default_factory=StepLog)
    rag: RagLog = field(default_factory=RagLog)
    usage: SessionUsage = field(default_factory=SessionUsage)
    table: TableState | None = None
    ready: ReadyInfo | None = None
    ready_stale: bool = False
    job_form_open: bool = False
    field_serial: int = 0
    last_message: dict[str, Any] | None = None
    approval: dict[str, Any] | None = None
    approval_serial: int = 0
    decision_note: DecisionNote | None = None
    interviewers: list[str] | None = None
    interviewers_problem: str | None = None
    interview: InterviewSettings = field(default_factory=InterviewSettings)
    outbox: list[dict[str, Any]] | None = None
    outbox_problem: str | None = None
    outbox_stale: bool = False
    skill_texts: dict[str, CvText] = field(default_factory=dict)


def ui_data(store: MutableMapping[Any, Any]) -> UiData:
    """The memory of this browser session, created on first use."""
    data = store.get(STATE_KEY)
    if not isinstance(data, UiData):
        data = UiData()
        store[STATE_KEY] = data
    return data


def reset_turn(data: UiData) -> None:
    """A new run starts: its panels, candidates and answer begin empty."""
    data.steps = StepLog()
    data.rag = RagLog()
    data.plan = None
    data.candidates = []
    data.final = None
    data.question = None
    data.approval = None
    data.thread_id = None


def forget_session(data: UiData) -> None:
    """Everything that belongs to the session; used for a new session and for an expired one."""
    data.session_id = None
    data.cvs = []
    data.occupation = None
    data.occupation_message = None
    data.turn_message = None
    data.table = None
    data.job_form_open = False
    data.field_serial += 1
    data.last_message = None
    data.interview.candidate = None
    data.skill_texts = {}
    data.usage = SessionUsage()
    reset_turn(data)
