"""Typed, immutable settings and the RAG constants (DESIGN 6.1, 8, 12.3, 13).

`Settings.from_env` reads environment variables named like the fields in upper case
(`llm_backend` -> `LLM_BACKEND`). Unsupported settings fail closed with a `ConfigError` that
names the variable; nothing falls back silently. The RAG constants are fitted values and are
deliberately not readable from the environment.
"""

import re
from collections.abc import Mapping
from pathlib import Path
from typing import Any, Literal, Self
from urllib.parse import urlsplit

from pydantic import BaseModel, ConfigDict, Field, ValidationError, field_validator, model_validator
from pydantic_core import ErrorDetails

LlmBackend = Literal["ollama", "mock"]
AppMode = Literal["normal", "demo", "loadtest", "test"]
HwProfile = Literal["low", "default", "high"]

_MOCK_MODES: frozenset[str] = frozenset({"test", "demo", "loadtest"})


class ConfigError(Exception):
    """An unsupported or malformed setting; the message is for the operator."""


class _Frozen(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid", allow_inf_nan=False)


class FusionWeights(_Frozen):
    """Weights of the three ranked lists in the weighted RRF fusion."""

    bm25_hu: float
    bm25_en: float
    dense: float


class RagConstants(_Frozen):
    """Fitted RAG constants from DESIGN 6.1 (sources: R1, M1, ADR-004, ADR-006, ADR-013).

    Never refit on the evaluation set (STATUS Q25).
    """

    occupation_fusion: FusionWeights = FusionWeights(bm25_hu=0.1, bm25_en=0.1, dense=1)
    skill_fusion: FusionWeights = FusionWeights(bm25_hu=0.5, bm25_en=0.5, dense=1)
    rrf_k: int = 20
    list_depth: int = 100
    tau_low_occupation: float = 0.856
    tau_low_skill: float = 0.851
    tau_low_skill_filtered: float = 0.835
    max_attempts_occupation: int = 2
    max_attempts_skill: int = 1
    offered_candidates: int = 5


class Settings(_Frozen):
    """All run-time settings; defaults are the measured reference configuration."""

    llm_backend: LlmBackend = "mock"
    app_mode: AppMode = "demo"
    hw_profile: HwProfile = "default"
    embedder_precision: Literal["fp32"] = "fp32"

    llm_model: str = "gemma3:4b-it-q4_K_M"
    llm_digest: str = Field(
        default="68ceab7e468a31c988b44d5a4984a0e21f58c4f7158c6ce29c1804babac38df7",
        pattern=r"^[0-9a-f]{64}$",
    )
    temperature: float = Field(default=0, ge=0)
    seed: int = 42
    num_ctx: int = Field(default=4096, gt=0)
    num_thread: int = Field(default=4, gt=0)
    ollama_num_parallel: int = Field(default=1, gt=0)
    llama_arg_cache_ram: int = Field(default=0, ge=0)
    use_mmap: bool | None = None

    max_message_chars: int = Field(default=3000, gt=0)
    max_cv_chars: int = Field(default=6000, gt=0)
    max_cvs: int = Field(default=5, gt=0, le=5)  # the aliases are the letters A to E
    recursion_limit: int = Field(default=25, gt=0)
    session_ttl_hours: int = Field(default=24, gt=0)
    prefill_tokens_per_s: float = Field(default=36, gt=0)
    decode_tokens_per_s: float = Field(default=8.8, gt=0)

    # Not "localhost": on Windows it tries IPv6 first, which costs 2 s per new connection, and the
    # Qdrant client opens one for every request to a local host (measured: 2 070 ms against 3 ms).
    ollama_url: str = "http://127.0.0.1:11434"
    qdrant_url: str = "http://127.0.0.1:6333"
    data_dir: Path = Path("./data")
    state_dir: Path = Path("./app-state")
    extraction_cache: Literal["on", "off"] = "on"

    rag: RagConstants = RagConstants()

    @field_validator("ollama_url", "qdrant_url")
    @classmethod
    def _http_url(cls, value: str) -> str:
        parts = urlsplit(value)
        if parts.scheme not in ("http", "https") or not parts.hostname:
            raise ValueError("http:// vagy https:// kezdetű cím kell, gépnévvel")
        if "@" in parts.netloc:
            raise ValueError("a címben nem lehet felhasználónév vagy jelszó")
        return value

    @field_validator("hw_profile")
    @classmethod
    def _supported_profile(cls, value: str) -> str:
        if value == "high":
            raise ValueError("nem támogatott profil: a high beállításait nem mértük; low | default")
        return value

    @model_validator(mode="after")
    def _consistent_combination(self) -> Self:
        if self.llm_backend == "mock" and self.app_mode not in _MOCK_MODES:
            raise ConfigError(
                f"LLM_BACKEND=mock csak ezekben az APP_MODE módokban indulhat: "
                f"{', '.join(sorted(_MOCK_MODES))}; APP_MODE={self.app_mode}. "
                "Normál módhoz LLM_BACKEND=ollama kell."
            )
        if self.hw_profile == "low" and self.llm_backend == "ollama":
            raise ConfigError(
                "HW_PROFILE=low mellé nincs modell, ezért LLM_BACKEND=ollama nem állítható; "
                "használd az LLM_BACKEND=mock értéket."
            )
        return self

    @classmethod
    def from_env(cls, env: Mapping[str, str]) -> Self:
        """Build the settings from environment variables; raise `ConfigError` if unsupported."""
        values: dict[str, Any] = {
            name: env[name.upper()] for name in cls._env_fields() if name.upper() in env
        }
        empty = [name.upper() for name, value in values.items() if not value.strip()]
        if empty:
            raise ConfigError(
                f"Üres érték: {', '.join(empty)}. Adj meg értéket, vagy töröld a változót."
            )
        try:
            return cls.model_validate(values)
        except ValidationError as error:
            raise ConfigError(_describe(error.errors())) from None

    @classmethod
    def _env_fields(cls) -> list[str]:
        return [name for name in cls.model_fields if name != "rag"]


def _describe(errors: list[ErrorDetails]) -> str:
    return "; ".join(_describe_one(error) for error in errors)


def _describe_one(error: ErrorDetails) -> str:
    variable = str(error["loc"][0]).upper()
    # Whatever stands before an `@` may be a password: never repeat it.
    value = re.sub(r"\S*@", "***@", str(error["input"]))
    if error["type"] == "literal_error":
        reason = f"megengedett értékek: {error.get('ctx', {}).get('expected')}"
    else:
        reason = error["msg"].removeprefix("Value error, ")
    return f"{variable}={value!r}: {reason}"
