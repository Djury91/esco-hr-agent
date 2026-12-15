"""`warm-cache`: the skills of the demo CVs, extracted once into the durable cache (T-37).

Every CV of `data/synthetic/cvs/manifest.yaml` goes through the same masking as an uploaded one
(`masked_cv_or_none`, the code of `guard_input`), then `extract_cached` stores the result under the
`demo` scope (T-17), so the first request of the demo is a hit. The cache is the state of the run:
a CV that is stored is skipped with no model call, a CV that is stored is stored at once, so a run
that is cut off goes on with the next CV.

Fail closed: a CV whose extraction did not end `ok` (`llm_error`, `partial`, `unreadable`) is never
stored (T-17) and is reported; the other CVs are still done and the exit code is not 0. A model
that is not the configured one, or a switched-off cache, stops the run before any call: the entries
would otherwise carry a digest that the answering model does not have, or nothing would be stored.
A mock backend skips the warm-up unless it is the demo mock (`APP_MODE=demo`): its digest
(`demo-mock-v1`) is in the cache key, so its entries never mix with those of the real model, while
the scripted mock of `APP_MODE=test` fails every call.

This module imports nothing from `loadtest`: the `api` image that runs it has no `psutil`.
"""

import asyncio
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from pathlib import Path

from esco_hr_agent.config import Settings
from esco_hr_agent.domain import MaskedCv
from esco_hr_agent.extraction.cache import DEMO, ExtractionCache, cache_key
from esco_hr_agent.extraction.extract import PROMPT_NAME, PROMPT_VERSION, extract_cached
from esco_hr_agent.graph.nodes.guard import masked_cv_or_none
from esco_hr_agent.llm.client import LLMClient
from esco_hr_agent.llm.prompts import load_prompt
from esco_hr_agent.samples import Sample, SampleError, load_samples, read_sample_text

EXIT_OK = 0
EXIT_FAILED = 1
EXIT_STOPPED = 2
#: the real model takes about 2 minutes for one CV (DESIGN 12.1)
SECONDS_PER_CV = 120


@dataclass(frozen=True)
class Tools:
    """What the command talks to; the tests replace all of it.

    `ready` returns why the model cannot be used, or `None` when it can.
    """

    llm: LLMClient
    cache: ExtractionCache
    ready: Callable[[], Awaitable[str | None]]
    emit: Callable[[str], None] = print


@dataclass(frozen=True)
class _Job:
    sample: Sample
    cv: MaskedCv | None
    problem: str | None
    cached: bool


def samples_dir(settings: Settings) -> Path:
    return settings.data_dir / "synthetic" / "cvs"


def skips_itself(settings: Settings) -> bool:
    """A mock backend warms nothing, except the demo mock (see the module docstring)."""
    return settings.llm_backend == "mock" and settings.app_mode != "demo"


def run_warm_cache(settings: Settings, tools: Tools) -> int:
    """Warm the cache with the demo CVs; the exit code is 0 only if every CV is stored."""
    if skips_itself(settings):
        tools.emit(
            "A melegítés kihagyva: mock háttérrel (APP_MODE="
            f"{settings.app_mode}) nincs mit melegíteni."
        )
        return EXIT_OK
    if settings.extraction_cache == "off":
        tools.emit(
            "A gyorsítótár ki van kapcsolva (EXTRACTION_CACHE=off), a melegítés nem tárolna "
            "semmit. Semmi nem történt."
        )
        return EXIT_STOPPED
    folder = samples_dir(settings)
    try:
        samples = load_samples(folder)
    except SampleError as error:
        tools.emit(f"A bemutató CV-k jegyzéke nem olvasható: {error}")
        return EXIT_STOPPED
    return asyncio.run(_warm(settings, tools, folder, samples))


async def _warm(settings: Settings, tools: Tools, folder: Path, samples: tuple[Sample, ...]) -> int:
    reason = await tools.ready()
    if reason is not None:
        tools.emit(f"A modell nem használható, a melegítés nem indul el: {reason}")
        return EXIT_STOPPED
    jobs = [_prepare(settings, tools, folder, sample) for sample in samples]
    todo = sum(1 for job in jobs if job.cv is not None and not job.cached)
    tools.emit(_estimate(settings, todo))
    failed = 0
    for job in jobs:
        failed += await _warm_one(tools, job) is not None
    tools.emit(f"Kész: {len(jobs) - failed} CV a gyorsítótárban, {failed} hibás.")
    return EXIT_FAILED if failed else EXIT_OK


def _estimate(settings: Settings, todo: int) -> str:
    if settings.llm_backend == "mock":
        return f"Melegítés a bemutató mock-kal: {todo} CV, másodpercek."
    return (
        f"A melegítés becsült ideje: kb. {todo * SECONDS_PER_CV // 60} perc "
        f"({todo} CV, CV-nként kb. {SECONDS_PER_CV // 60} perc)."
    )


def _prepare(settings: Settings, tools: Tools, folder: Path, sample: Sample) -> _Job:
    """Read and mask one CV and look it up in the cache; a problem is a failed job, not a stop."""
    try:
        raw = read_sample_text(folder, sample)
    except SampleError as error:
        return _Job(sample, None, str(error), False)
    cv = masked_cv_or_none(sample.cv_id, raw, settings.max_cv_chars)
    if cv is None:
        return _Job(sample, None, "a bemeneti védelem elutasította", False)
    key = cache_key(cv, load_prompt(PROMPT_NAME, PROMPT_VERSION), tools.llm.digest)
    return _Job(sample, cv, None, tools.cache.get(key, scope=DEMO) is not None)


async def _warm_one(tools: Tools, job: _Job) -> str | None:
    """Do one CV; the problem in words, or `None` when the CV is stored."""
    cv_id = job.sample.cv_id
    if job.cv is None:
        tools.emit(f"{cv_id}: hiba, nem került a gyorsítótárba ({job.problem}).")
        return job.problem
    if job.cached:
        tools.emit(f"{cv_id}: kihagyva, már a gyorsítótárban van.")
        return None
    result = await extract_cached(job.cv, tools.llm, tools.cache, scope=DEMO)
    if result.status != "ok":
        tools.emit(f"{cv_id}: hiba ({result.status}), nem került a gyorsítótárba.")
        return result.status
    tools.emit(f"{cv_id}: kinyerve, a gyorsítótárba került.")
    return None
