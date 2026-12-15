"""The estimated time of a request from the work and the calibrated speeds (DESIGN 16.3; T-46).

The work (LLM calls, prompt and output tokens) is the same on every machine; the speeds are
the ones `calibrate` measured on this one. The estimate is

    T(request) = sum over the calls [ prompt_tokens / prefill_tps + output_tokens / decode_tps
                                      + load time ] + embeddings / embed_dps + T_mock(route)

`T_mock` is the cost without any model, measured in the mock run. An estimate is always an
estimate: the report puts it next to the measurement and labels it. Without a usable
`calibration.json` there is no estimate (`CalibrationUnavailable`), never a made-up one.
"""

import json
import math
from collections import defaultdict
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from esco_hr_agent.loadtest.metrics import StageRecord

MIN_PLAUSIBLE_TPS = 0.1
MAX_PLAUSIBLE_TPS = 1000.0


class CalibrationUnavailable(Exception):  # noqa: N818 - a state, named for what it says
    """`calibration.json` is missing, unreadable or not usable; the message says which."""


@dataclass(frozen=True)
class Calibration:
    """The speeds of one machine and the model they were measured with."""

    prefill_tps: float
    decode_tps: float
    embed_dps: float
    model_digest: str
    measured_at: str


@dataclass(frozen=True)
class CallWork:
    """The work of `calls` model calls: their prompt and output tokens in total."""

    prompt_tokens: float
    output_tokens: float
    calls: float = 1.0


def _speed(data: Mapping[str, Any], key: str, low: float, high: float) -> float:
    value = data.get(key)
    if isinstance(value, bool) or not isinstance(value, int | float) or not math.isfinite(value):
        raise CalibrationUnavailable(f"A kalibráció `{key}` értéke hiányzik vagy nem szám.")
    if not low <= value <= high:
        raise CalibrationUnavailable(f"A kalibráció `{key}` értéke ({value}) nem hihető.")
    return float(value)


def load_calibration(path: Path) -> Calibration:
    """The calibration of this machine; `CalibrationUnavailable` if it cannot be used."""
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except FileNotFoundError:
        raise CalibrationUnavailable(
            f"Nincs kalibráció ({path}): futtasd a `uv run poe calibrate` parancsot."
        ) from None
    except (OSError, ValueError) as error:
        raise CalibrationUnavailable(f"A kalibráció nem olvasható ({path}): {error}") from None
    if not isinstance(data, dict):
        raise CalibrationUnavailable(f"A kalibráció nem JSON-objektum ({path}).")
    digest = data.get("model_digest")
    if not isinstance(digest, str) or not digest:
        raise CalibrationUnavailable("A kalibrációból hiányzik a modell digestje.")
    return Calibration(
        prefill_tps=_speed(data, "prefill_tps", MIN_PLAUSIBLE_TPS, MAX_PLAUSIBLE_TPS),
        decode_tps=_speed(data, "decode_tps", MIN_PLAUSIBLE_TPS, MAX_PLAUSIBLE_TPS),
        embed_dps=_speed(data, "embed_dps", MIN_PLAUSIBLE_TPS, math.inf),
        model_digest=digest,
        measured_at=str(data.get("measured_at", "")),
    )


def estimate_request_time(
    calls: Sequence[CallWork],
    embeds: float,
    t_mock: float,
    calibration: Calibration,
    *,
    load_s: float = 0.0,
) -> float:
    """The estimated seconds of one request (DESIGN 16.3); `load_s` is the load time of a call.

    `load_s` is 0 while the model stays loaded (the model server keeps it in memory).
    """
    model = sum(
        work.prompt_tokens / calibration.prefill_tps
        + work.output_tokens / calibration.decode_tps
        + work.calls * load_s
        for work in calls
    )
    return model + embeds / calibration.embed_dps + t_mock


def mean_work(records: Sequence[StageRecord]) -> dict[str, CallWork]:
    """The mean work of one request by route, from the traces of the requests that have one.

    Calls answered from the extraction cache are not in the traces' totals (T-45), so a cached
    run has less work, as it should.
    """
    per_request: dict[int, list[StageRecord]] = defaultdict(list)
    for record in records:
        per_request[record.index].append(record)
    sums: dict[str, list[float]] = defaultdict(lambda: [0.0, 0.0, 0.0, 0.0])
    for stages in per_request.values():
        if any(stage.status == "error" for stage in stages):
            continue
        if all(stage.trace is None for stage in stages):
            continue
        totals = sums[stages[0].route]
        totals[0] += 1
        for stage in stages:
            if stage.trace is not None:
                totals[1] += stage.trace.llm_calls
                totals[2] += stage.trace.prompt_tokens
                totals[3] += stage.trace.output_tokens
    return {
        route: CallWork(prompt / count, output / count, calls / count)
        for route, (count, calls, prompt, output) in sums.items()
    }
