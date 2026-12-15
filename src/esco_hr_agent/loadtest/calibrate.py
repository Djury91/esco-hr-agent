"""`calibrate`: the speed of this machine, measured and recorded (T-37, DESIGN 16.3, ADR-012).

A fixed series of calls runs on the real model: a long prompt with a one-token answer (prefill)
and a short prompt with a long answer (decode). The speeds come from the model server's own
counters (`prompt_eval_count` over `prompt_eval_duration`, `eval_count` over `eval_duration`),
never from wall time; the value is the median of the samples. The embedder gets fixed texts and
the speed is documents per second. The result is `data/index/calibration.json`, with the hardware
profile, the model digest, the time and the number of samples. The time limit of a call reads it
(`llm/ollama.py`).

Fail closed: without a real model (the mock backend, or an Ollama that does not answer or holds
another model) nothing is written and the exit code is not 0; a mock number is never recorded as
a measurement. The run holds the run lock (one real-model run at a time) and obeys the host memory
guard (Q72); a run that stops or fails leaves the earlier file as it was.
"""

import asyncio
import datetime as dt
import json
import statistics
import time
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Protocol

from esco_hr_agent.config import Settings
from esco_hr_agent.llm.base import LlmError, LlmRequest, RawChat
from esco_hr_agent.llm.ollama import calibration_path
from esco_hr_agent.loadtest.hardware import HardwareSource, hardware_profile
from esco_hr_agent.loadtest.runguard import (
    AlreadyRunning,
    HostMemory,
    RunLock,
    format_duration,
    host_guard,
)
from esco_hr_agent.retrieval.embedder import Vectors
from esco_hr_agent.retrieval.model_files import ModelFileError

PREFILL_PROMPT_NAME = "calibrate.prefill"
DECODE_PROMPT_NAME = "calibrate.decode"
PREFILL_SAMPLES = 3
DECODE_SAMPLES = 3
EMBED_SAMPLES = 3
#: a long prompt, a one-token answer: the time is the prefill
PREFILL_NUM_PREDICT = 1
#: a short prompt, a long answer that never stops early: the time is the decode
DECODE_TOKENS = 128
#: the series takes about 3 minutes on the reference machine (3 x 35 s prefill, 3 x 15 s decode)
ESTIMATED_SECONDS = 240.0
SCHEMA_VERSION = 1
NANOSECONDS = 1_000_000_000
EXIT_OK = 0
EXIT_FAILED = 1
EXIT_STOPPED = 2
NO_REAL_MODEL = "Nincs valódi modell"

_SYSTEM = "Válaszolj magyarul, tömören."
_PREFILL_TASK = "Olvasd el az alábbi szöveget, és válaszolj egyetlen szóval: kész."
_DECODE_TASK = (
    "({n}. kérés) Sorold fel részletesen, számozott listában, legalább 40 pontban, mit csinál "
    "egy raktári dolgozó egy átlagos munkanapon; minden ponthoz írj két teljes mondatot."
)
_SENTENCES = (
    "A raktárban az érkező árut a kiszállítás előtt mennyiség és állapot szerint ellenőrizzük.",
    "A targoncavezető a tárolóhelyeket a leltárrendszer sorszámai alapján keresi meg.",
    "A beszállítói szerződés az átvétel időpontját és a minőségi követelményeket is rögzíti.",
    "A készletgazdálkodó hetente összeveti a tényleges darabszámot a nyilvántartott értékkel.",
    "Az élelmiszereket a lejárati idő szerint, a régebbit előre rakva tároljuk a polcokon.",
    "A vevői rendelések összekészítése előtt a komissiózó kinyomtatja a szállítólevelet.",
    "A csomagoláshoz szükséges anyagokat a műszak elején a gyűjtőpontról kell elhozni.",
    "A munkavédelmi oktatás évente ismétlődik, és kiterjed a tűzvédelmi szabályokra is.",
    "A sérült árut külön helyre tesszük, és jegyzőkönyvet készítünk a beszállítónak.",
    "A műszakvezető minden nap rövid megbeszélésen osztja ki a feladatokat a csapatnak.",
    "A hűtött áruk átvételénél a hőmérsékletet mérni és a naplóban rögzíteni kell.",
    "A rakodási tervet úgy készítjük, hogy a nehéz tételek mindig alulra kerüljenek.",
)
_PREFILL_SENTENCES = 36
_EMBED_COUNT = 64
_EMBED_WARM_UP = 8
_OCCUPATIONS = (
    "Raktári dolgozó",
    "Targoncavezető",
    "Készletgazdálkodó",
    "Bolti eladó",
    "Szakács",
    "Könyvelő",
    "Fodrász",
    "Gépkocsivezető",
)


def _embed_texts() -> tuple[str, ...]:
    """The fixed passages of the embedding measurement: a label and a description each."""
    count = len(_SENTENCES)
    return tuple(
        f"{_OCCUPATIONS[n % len(_OCCUPATIONS)]} ({n}). "
        f"{_SENTENCES[n % count]} {_SENTENCES[(3 * n + 1) % count]} "
        f"{_SENTENCES[(5 * n + 2) % count]}"
        for n in range(_EMBED_COUNT)
    )


EMBED_TEXTS = _embed_texts()


class CalibrationError(Exception):
    """A counter is missing or not usable; nothing is recorded."""


class _RefusedError(Exception):
    """The run does not start or stops (no real model, memory guard); the message says why."""


class CalibrationBackend(Protocol):
    """The part of the Ollama backend that `calibrate` uses."""

    @property
    def model(self) -> str: ...

    @property
    def digest(self) -> str: ...

    def not_ready_reason(self) -> str | None: ...

    async def warm_up(self) -> None: ...

    async def chat(self, request: LlmRequest, json_schema: dict[str, Any] | None) -> RawChat: ...


class PassageEmbedder(Protocol):
    def embed_passages(self, texts: Sequence[str], batch_size: int = 32) -> Vectors: ...


@dataclass(frozen=True)
class Tools:
    """What the command talks to; the tests replace all of it."""

    backend: CalibrationBackend
    embedder: Callable[[], PassageEmbedder]
    hardware: HardwareSource
    host: Callable[[], HostMemory]
    emit: Callable[[str], None] = print
    clock: Callable[[], float] = time.perf_counter
    now: Callable[[], dt.datetime] = lambda: dt.datetime.now(dt.UTC)


# --------------------------------------------------------------------------------- the formulas


def tokens_per_second(tokens: int, nanoseconds: int) -> float:
    """Tokens over a duration given in nanoseconds (the unit of the Ollama counters)."""
    if tokens <= 0 or nanoseconds <= 0:
        raise CalibrationError("A modellszerver számlálója hiányzik vagy nulla, nincs sebesség.")
    return tokens / (nanoseconds / NANOSECONDS)


def prefill_speed(answer: RawChat) -> float:
    return tokens_per_second(answer.prompt_tokens, answer.prompt_eval_duration)


def decode_speed(answer: RawChat) -> float:
    """A one-token answer is no decode: its single token also carries the prefill."""
    if answer.output_tokens <= 1:
        raise CalibrationError("A decode-hívás legfeljebb egy tokent adott, nincs sebesség.")
    return tokens_per_second(answer.output_tokens, answer.eval_duration)


def median(values: Sequence[float]) -> float:
    return float(statistics.median(values))


# ------------------------------------------------------------------------------- the measurement


def _prefill_request(sample: int) -> LlmRequest:
    """A different first line for every sample, so that no prompt cache can answer."""
    body = " ".join(
        f"{number + 1}. {_SENTENCES[number % len(_SENTENCES)]}"
        for number in range(_PREFILL_SENTENCES)
    )
    user = f"({sample}. mérés) {_PREFILL_TASK}\n\n{body}"
    return LlmRequest(PREFILL_PROMPT_NAME, _SYSTEM, user, PREFILL_NUM_PREDICT)


def _decode_request(sample: int) -> LlmRequest:
    return LlmRequest(DECODE_PROMPT_NAME, _SYSTEM, _DECODE_TASK.format(n=sample), DECODE_TOKENS)


def measure_embedding(embedder: PassageEmbedder, clock: Callable[[], float]) -> list[float]:
    """Documents per second of `EMBED_TEXTS`, after one short run that loads the caches."""
    embedder.embed_passages(EMBED_TEXTS[:_EMBED_WARM_UP])
    speeds: list[float] = []
    for _ in range(EMBED_SAMPLES):
        started = clock()
        embedder.embed_passages(EMBED_TEXTS)
        elapsed = clock() - started
        if elapsed <= 0:
            raise CalibrationError("A beágyazás mért ideje nem pozitív, nincs sebesség.")
        speeds.append(len(EMBED_TEXTS) / elapsed)
    return speeds


@dataclass(frozen=True)
class Samples:
    prefill: tuple[float, ...]
    decode: tuple[float, ...]
    embed: tuple[float, ...]


def _check_host(tools: Tools) -> None:
    host = tools.host()
    if host.windows_free_gb is None or host.commit_fraction is None:
        raise _RefusedError(
            "A gazdagép memóriaőre nem tudja olvasni a szabad memóriát és a commitot: csak "
            "Windowson olvas (STATUS Q134), ezért a mérés nem indul. Semmi nem íródott."
        )
    if not host_guard(host):
        raise _RefusedError(
            "A gazdagép memóriaőre nem engedi a mérést: legalább 1,5 GB szabad memória és 90% "
            "alatti commit kell (STATUS Q72). Semmi nem íródott."
        )


async def _call(tools: Tools, request: LlmRequest) -> RawChat:
    _check_host(tools)
    return await tools.backend.chat(request, None)


async def _measure_model(tools: Tools) -> tuple[list[float], list[float]]:
    await tools.backend.warm_up()
    reason = tools.backend.not_ready_reason()
    if reason is not None:
        raise _RefusedError(f"{NO_REAL_MODEL}: {reason} Semmi nem íródott.")
    prefill = [
        prefill_speed(await _call(tools, _prefill_request(sample + 1)))
        for sample in range(PREFILL_SAMPLES)
    ]
    decode = [
        decode_speed(await _call(tools, _decode_request(sample + 1)))
        for sample in range(DECODE_SAMPLES)
    ]
    return prefill, decode


def _measure(tools: Tools) -> Samples:
    embedder = tools.embedder()
    prefill, decode = asyncio.run(_measure_model(tools))
    return Samples(tuple(prefill), tuple(decode), tuple(measure_embedding(embedder, tools.clock)))


# ----------------------------------------------------------------------------------- the record


def calibration_record(tools: Tools, samples: Samples, profile: dict[str, Any]) -> dict[str, Any]:
    return {
        "schema": SCHEMA_VERSION,
        "prefill_tps": round(median(samples.prefill), 2),
        "decode_tps": round(median(samples.decode), 2),
        "embed_dps": round(median(samples.embed), 2),
        "model_tag": tools.backend.model,
        "model_digest": tools.backend.digest,
        "measured_at": tools.now().isoformat(timespec="seconds"),
        "samples": {
            "prefill": len(samples.prefill),
            "decode": len(samples.decode),
            "embed": len(samples.embed),
        },
        "sample_values": {
            "prefill_tps": [round(value, 2) for value in samples.prefill],
            "decode_tps": [round(value, 2) for value in samples.decode],
            "embed_dps": [round(value, 2) for value in samples.embed],
        },
        "hardware_profile": profile,
    }


def write_calibration(path: Path, record: dict[str, Any]) -> None:
    """Write the file in one step: a run that is cut off never leaves half of it."""
    path.parent.mkdir(parents=True, exist_ok=True)
    staging = path.with_suffix(".tmp")
    text = json.dumps(record, ensure_ascii=False, indent=2, sort_keys=True) + "\n"
    staging.write_text(text, encoding="utf-8", newline="\n")
    staging.replace(path)


def _hungarian(number: float) -> str:
    return f"{number:.1f}".replace(".", ",")


def _summary(record: dict[str, Any], path: Path) -> str:
    return (
        f"Kalibráció kész: prefill {_hungarian(record['prefill_tps'])} token/s, "
        f"decode {_hungarian(record['decode_tps'])} token/s, "
        f"beágyazás {_hungarian(record['embed_dps'])} doc/s. Fájl: {path}"
    )


# ----------------------------------------------------------------------------------- the command


def run_calibrate(settings: Settings, tools: Tools) -> int:
    """Measure and write `calibration.json`; the exit code is 0 only after a written file."""
    if settings.llm_backend != "ollama":
        tools.emit(
            f"{NO_REAL_MODEL}: a mock háttér számát nem rögzítjük mérésként "
            "(LLM_BACKEND=ollama kell). Semmi nem íródott."
        )
        return EXIT_STOPPED
    tools.emit(
        f"A kalibráció becsült ideje: kb. {format_duration(ESTIMATED_SECONDS)} "
        "(valódi modellel, egyedül futva)."
    )
    try:
        with RunLock.for_settings(settings, "calibrate"):
            return _measure_and_write(settings, tools)
    except AlreadyRunning as error:
        tools.emit(str(error))
        return EXIT_STOPPED


def _measure_and_write(settings: Settings, tools: Tools) -> int:
    try:
        _check_host(tools)
        profile = hardware_profile(tools.hardware, settings)
        record = calibration_record(tools, _measure(tools), profile)
        path = calibration_path(settings)
        write_calibration(path, record)
    except _RefusedError as refused:
        tools.emit(str(refused))
        return EXIT_STOPPED
    except (CalibrationError, LlmError, ModelFileError, OSError) as error:
        tools.emit(f"A kalibráció nem sikerült, semmi nem íródott: {error}")
        return EXIT_FAILED
    tools.emit(_summary(record, path))
    return EXIT_OK
