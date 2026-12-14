"""The bodies of the answers of the API (DESIGN 11.1). None of them carries the text of a CV."""

from pydantic import BaseModel, ConfigDict


class _Body(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")


class Health(_Body):
    status: str = "ok"


class ReadyResponse(_Body):
    """`reasons` are Hungarian sentences, one per missing condition; `features` are sorted."""

    ready: bool
    reasons: list[str]
    mock: bool
    features: list[str]


class SessionCreated(_Body):
    session_id: str


class CvSummary(_Body):
    cv_id: str
    alias: str
    sha256: str


class SessionSummary(_Body):
    session_id: str
    occupation_uri: str | None
    cvs: list[CvSummary]


class CvUploaded(_Body):
    cv_id: str
    alias: str
    pages: int
    estimated_seconds: int
