"""What the UI remembers between the reruns of the script.

Streamlit runs the whole script again on every click, so the memory is one `UiData` object in
`st.session_state["ui"]`. Everything that can change a request is in it: the pending request, the
open question, the chosen occupation. The two ids (`session_id`, `thread_id`) are secrets (whoever
knows one reaches the session): they live here and nowhere else, never in the URL, a log line, an
exception text or the page.
"""

from collections.abc import MutableMapping
from dataclasses import dataclass, field
from typing import Any, Literal, Self

from esco_hr_agent.ui.panels import RagLog, StepLog
from esco_hr_agent.ui.payload import dict_of, strings_of, text_of

STATE_KEY = "ui"
CLIENT_KEY = "api_client"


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
    """A CV of the session as the upload answered: no file name, no text."""

    cv_id: str
    alias: str
    estimated_seconds: int


@dataclass
class ChatEntry:
    """One line of the conversation. `answer` is the `final` event of an assistant answer."""

    role: Literal["user", "assistant"]
    text: str
    answer: dict[str, Any] | None = None
    is_error: bool = False


@dataclass(frozen=True)
class Pending:
    """A request the next drawing will send (the second step of a submit)."""

    kind: Literal["message", "resume"]
    body: dict[str, Any]


@dataclass(frozen=True)
class Occupation:
    uri: str
    label: str
    lang: str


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
    ready: ReadyInfo | None = None
    job_form_open: bool = False
    field_serial: int = 0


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
    data.thread_id = None


def forget_session(data: UiData) -> None:
    """Everything that belongs to the session; used for a new session and for an expired one."""
    data.session_id = None
    data.cvs = []
    data.occupation = None
    data.occupation_message = None
    data.turn_message = None
    data.job_form_open = False
    data.field_serial += 1
    reset_turn(data)
