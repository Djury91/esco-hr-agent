"""The Ollama backend (DESIGN 8, 8.1, 8.2; ADR-007, ADR-012): a queue, a time limit per call, one
retry on a 5xx, warm-up and a digest check. Every failure ends in `LlmUnavailable` or
`LlmContextOverflow`; there is no fallback to the mock and no partial answer.

Privacy (DESIGN 14.1): the prompt goes to the configured address and nowhere else, so the client
ignores the proxy variables of the environment and follows no redirect. No exception, record or
log line holds a prompt, a model answer or the body of an error response: an error carries a fixed
text and the status code only.
"""

import asyncio
import json
import logging
import math
import threading
import time
from collections import deque
from collections.abc import AsyncIterator, Callable
from contextlib import asynccontextmanager
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Final

import httpx

from esco_hr_agent.config import Settings
from esco_hr_agent.llm.base import (
    LlmContextOverflow,
    LlmRequest,
    LlmUnavailable,
    RawChat,
    ServerError,
    estimate_tokens,
)

MIN_TIMEOUT_S = 30
WARM_UP_TIMEOUT_S = 120
"""The first call also loads the model from the disk: 14 s measured, more on a slow disk."""
_CONNECT_TIMEOUT_S = 10
_ATTEMPTS = 2
_TAGS_TIMEOUT_S = 10
_SERVER_ERROR_TEXT = "A modellszerver hibát adott."
_NOT_WARMED = "A modell még nem melegedett be: a bemelegítő hívás nem futott le."
_WARM_UP = LlmRequest("warm_up", "Válaszolj egyetlen szóval.", "Szia", num_predict=8)
CALIBRATION_FILE = "calibration.json"
_log = logging.getLogger(__name__)


def call_timeout_s(
    prompt_tokens: int,
    num_predict: int,
    prefill_tps: float = 36,
    decode_tps: float = 8.8,
) -> int:
    """`2 * (prompt / prefill + num_predict / decode)`, up to the next 10 s, at least 30 s."""
    seconds = 2 * (prompt_tokens / prefill_tps + num_predict / decode_tps)
    # round first: 40.000000000000004 must not become 50
    return max(MIN_TIMEOUT_S, math.ceil(round(seconds, 6) / 10) * 10)


def calibration_path(settings: Settings) -> Path:
    """Where `calibrate` writes its result (T-37) and the time limit reads it."""
    return settings.data_dir / "index" / CALIBRATION_FILE


#: the token/s a CPU measurement can give; outside it the file is wrong, not the machine fast or
#: slow (a decode of 1e6 would put every call at the floor of the time limit)
MIN_PLAUSIBLE_TPS: Final = 0.1
MAX_PLAUSIBLE_TPS: Final = 1000.0


def _speed(value: object) -> float | None:
    """A measured speed: a finite number in the plausible range (a `bool` is not one)."""
    if isinstance(value, bool) or not isinstance(value, int | float):
        return None
    plausible = math.isfinite(value) and MIN_PLAUSIBLE_TPS <= value <= MAX_PLAUSIBLE_TPS
    return float(value) if plausible else None


def _read_calibration(settings: Settings) -> tuple[float, float] | None:
    """The measured `(prefill, decode)` speeds, or `None`: no file, a broken one (a warning), or
    one measured on another model (a warning). A file is never half used."""
    path = calibration_path(settings)
    if not path.exists():
        return None
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        prefill, decode = _speed(data["prefill_tps"]), _speed(data["decode_tps"])
        digest = data["model_digest"]
    except (OSError, ValueError, KeyError, TypeError):
        prefill = decode = digest = None
    if prefill is None or decode is None or not isinstance(digest, str):
        _log.warning(
            "A kalibrációs fájl (%s) hibás, nem olvasható, vagy a sebessége %s–%s token/s "
            "tartományon kívül esik; az alapértékek maradnak.",
            path,
            MIN_PLAUSIBLE_TPS,
            MAX_PLAUSIBLE_TPS,
        )
        return None
    if digest != settings.llm_digest:
        _log.warning(
            "A kalibrációs fájl (%s) más modellre készült (digest: %s, a beállított: %s); "
            "nem használjuk, futtasd újra a calibrate parancsot.",
            path,
            digest,
            settings.llm_digest,
        )
        return None
    return prefill, decode


def calibrated_speeds(settings: Settings) -> tuple[float, float]:
    """The `(prefill, decode)` token/s of the time limit (ADR-012, T-37).

    A speed the operator set (`PREFILL_TOKENS_PER_S`, `DECODE_TOKENS_PER_S`) wins. Otherwise the
    speeds of `calibration.json` count, if the file is whole and was measured on the configured
    model digest; otherwise the settings' defaults (36 / 8.8) stay.
    """
    measured = _read_calibration(settings)
    prefill, decode = settings.prefill_tokens_per_s, settings.decode_tokens_per_s
    if measured is None:
        return prefill, decode
    explicit = settings.model_fields_set
    return (
        prefill if "prefill_tokens_per_s" in explicit else measured[0],
        decode if "decode_tokens_per_s" in explicit else measured[1],
    )


def _ms_since(started: float) -> int:
    return int((time.monotonic() - started) * 1000)


def _grant(waiter: asyncio.Future[None]) -> None:
    if not waiter.done():
        waiter.set_result(None)


class _Slots:
    """A fair queue for a number of slots. It uses a thread lock and not an asyncio one, because
    an asyncio lock never wakes a waiter of another event loop (as in `extraction/cache.py`).

    A freed slot goes straight to the oldest waiter. A waiter that is cancelled leaves the queue,
    or passes on the slot it was just given.
    """

    def __init__(self, size: int) -> None:
        self._free = size
        self._waiting: deque[asyncio.Future[None]] = deque()
        self._lock = threading.Lock()

    @asynccontextmanager
    async def hold(self) -> AsyncIterator[None]:
        await self._acquire()
        try:
            yield
        finally:
            self._release()

    async def _acquire(self) -> None:
        with self._lock:
            if self._free > 0:
                self._free -= 1
                return
            waiter = asyncio.get_running_loop().create_future()
            self._waiting.append(waiter)
        try:
            await waiter
        except asyncio.CancelledError:
            with self._lock:
                queued = waiter in self._waiting
                if queued:
                    self._waiting.remove(waiter)
            if not queued:
                self._release()
            raise

    def _release(self) -> None:
        with self._lock:
            while self._waiting:
                waiter = self._waiting.popleft()
                try:
                    waiter.get_loop().call_soon_threadsafe(_grant, waiter)
                except RuntimeError:  # the loop of that waiter is closed
                    continue
                return
            self._free += 1


class _MalformedError(ValueError):
    """A 200 answer that is not a whole chat answer."""


def _counter(data: dict[str, Any], key: str) -> int:
    value = data.get(key, 0)
    if type(value) is not int or value < 0:
        raise _MalformedError
    return value


def _raw_chat(
    body: Any, queue_ms: int, duration_ms: int, errors: tuple[ServerError, ...]
) -> RawChat:
    if not isinstance(body, dict) or body.get("done") is not True:
        raise _MalformedError
    message = body.get("message")
    content = message.get("content") if isinstance(message, dict) else None
    done_reason = body.get("done_reason")
    if not isinstance(content, str) or not (done_reason is None or isinstance(done_reason, str)):
        raise _MalformedError
    return RawChat(
        content=content,
        done_reason=done_reason,
        prompt_tokens=_counter(body, "prompt_eval_count"),
        output_tokens=_counter(body, "eval_count"),
        queue_ms=queue_ms,
        duration_ms=duration_ms,
        server_errors=errors,
        prompt_eval_duration=_counter(body, "prompt_eval_duration"),
        eval_duration=_counter(body, "eval_duration"),
        load_duration=_counter(body, "load_duration"),
    )


@dataclass(slots=True)
class _Call:
    """One call that holds a slot: sends the request, retries once on a 5xx, reads the answer."""

    http: httpx.AsyncClient
    payload: bytes
    limit_s: float
    queue_ms: int
    began: float = field(default_factory=time.monotonic)
    errors: list[ServerError] = field(default_factory=list)

    async def run(self) -> RawChat:
        for _ in range(_ATTEMPTS):
            sent = time.monotonic()
            response = await self._post()
            if response.status_code < 500:
                return self._answer(response)
            self.errors.append(
                ServerError(response.status_code, _SERVER_ERROR_TEXT, _ms_since(sent))
            )
        raise self._fail("A modellszerver kétszer is hibát adott.")

    async def _post(self) -> httpx.Response:
        headers = {"content-type": "application/json"}
        try:
            async with asyncio.timeout(self.limit_s):
                return await self.http.post("/api/chat", content=self.payload, headers=headers)
        except (TimeoutError, httpx.TimeoutException):
            raise self._fail("A modell nem válaszolt a megadott időn belül.") from None
        except httpx.HTTPError:
            raise self._fail("A modellszerver nem érhető el.") from None

    def _answer(self, response: httpx.Response) -> RawChat:
        if response.status_code != 200:
            raise self._fail(
                f"A modellszerver elutasította a kérést (HTTP {response.status_code})."
            )
        try:
            return _raw_chat(
                response.json(), self.queue_ms, _ms_since(self.began), tuple(self.errors)
            )
        except ValueError:
            raise self._fail("A modellszerver válasza hibás vagy hiányos.") from None

    def _fail(self, reason: str) -> LlmUnavailable:
        return LlmUnavailable(
            reason,
            server_errors=tuple(self.errors),
            elapsed_ms=_ms_since(self.began),
            queue_ms=self.queue_ms,
        )


class OllamaBackend:
    """The real model behind Ollama's `/api/chat`; see the module docstring."""

    def __init__(
        self,
        settings: Settings,
        transport: httpx.AsyncBaseTransport | None = None,
        *,
        estimator: Callable[[int], int] = estimate_tokens,
    ) -> None:
        self._settings = settings
        self._transport = transport
        self._estimate = estimator
        self._slots = _Slots(settings.ollama_num_parallel)
        # Read once: it takes 0.4 s and blocks the event loop, and every client needs it, also
        # for an http:// address. A given transport brings its own.
        self._tls = httpx.create_ssl_context(trust_env=False) if transport is None else True
        self._not_ready: str | None = _NOT_WARMED
        self._prefill_tps, self._decode_tps = calibrated_speeds(settings)

    @property
    def model(self) -> str:
        return self._settings.llm_model

    @property
    def digest(self) -> str:
        return self._settings.llm_digest

    def is_ready(self) -> bool:
        """True after a good `warm_up()`: the digest matches and the short call worked."""
        return self._not_ready is None

    def not_ready_reason(self) -> str | None:
        """Why the backend is not ready (Hungarian, for the API), or `None` when it is."""
        return self._not_ready

    async def warm_up(self) -> None:
        """Check the digest in `/api/tags`, then make one short call. It never raises: a failure
        leaves the backend not ready, with the reason."""
        self._not_ready = await self._check_model() or await self._warm_call()

    async def chat(self, request: LlmRequest, json_schema: dict[str, Any] | None) -> RawChat:
        """One call: refuse when it cannot fit, wait for a slot, then send under a time limit."""
        settings = self._settings
        prompt_tokens = self._estimate(request.characters())
        if prompt_tokens + request.num_predict > settings.num_ctx:
            raise LlmContextOverflow(
                request.prompt_name,
                prompt_tokens=prompt_tokens,
                num_predict=request.num_predict,
                num_ctx=settings.num_ctx,
            )
        limit_s = call_timeout_s(
            prompt_tokens, request.num_predict, self._prefill_tps, self._decode_tps
        )
        return await self._send(request, json_schema, limit_s)

    async def _send(
        self, request: LlmRequest, json_schema: dict[str, Any] | None, limit_s: float
    ) -> RawChat:
        payload = json.dumps(self._body(request, json_schema)).encode("ascii")
        queued = time.monotonic()
        async with self._slots.hold():
            queue_ms = _ms_since(queued)
            async with self._http() as http:
                return await _Call(http, payload, limit_s, queue_ms).run()

    def _http(self) -> httpx.AsyncClient:
        # One client per call: a pooled connection belongs to one event loop. No environment
        # proxy and no redirect: the prompt must reach the configured address only.
        return httpx.AsyncClient(
            base_url=self._settings.ollama_url,
            transport=self._transport,
            verify=self._tls,
            trust_env=False,
            follow_redirects=False,
            # `_Call` limits every attempt; only a host that does not answer fails sooner
            timeout=httpx.Timeout(None, connect=_CONNECT_TIMEOUT_S),
        )

    def _body(self, request: LlmRequest, json_schema: dict[str, Any] | None) -> dict[str, Any]:
        settings = self._settings
        options: dict[str, Any] = {
            "temperature": settings.temperature,
            "seed": settings.seed,
            "num_ctx": settings.num_ctx,
            "num_thread": settings.num_thread,
            "num_predict": request.num_predict,
        }
        if settings.use_mmap is not None:
            options["use_mmap"] = settings.use_mmap
        body: dict[str, Any] = {
            "model": settings.llm_model,
            "messages": request.messages(),
            "stream": False,
            "keep_alive": -1,
            "options": options,
        }
        if json_schema is not None:
            body["format"] = json_schema
        return body

    async def _check_model(self) -> str | None:
        """The reason the installed model is not the configured one, or `None` when it is."""
        label, expected = self._settings.llm_model, self._settings.llm_digest
        try:
            async with asyncio.timeout(_TAGS_TIMEOUT_S), self._http() as http:
                response = await http.get("/api/tags")
        except (TimeoutError, httpx.HTTPError):
            return "Az Ollama nem érhető el, ezért a modell digestje nem ellenőrizhető."
        if response.status_code != 200:
            return f"Az Ollama modell-listája nem kérdezhető le (HTTP {response.status_code})."
        try:
            found = [m for m in response.json()["models"] if m["name"] == label]
            actual = found[0]["digest"] if found else None
        except (ValueError, KeyError, TypeError):
            return "Az Ollama modell-listája hibás, ezért a modell digestje nem ellenőrizhető."
        if not found:
            return f"A(z) {label} modell nincs telepítve az Ollamán."
        if actual != expected:
            return (
                f"A(z) {label} címke digestje eltér: a beállított {expected}, "
                f"az Ollamán telepített {actual}."
            )
        return None

    async def _warm_call(self) -> str | None:
        try:
            await self._send(_WARM_UP, None, WARM_UP_TIMEOUT_S)
        except LlmUnavailable as error:
            return f"A bemelegítő hívás nem sikerült: {error.reason}"
        return None
