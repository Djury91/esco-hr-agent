"""The fixed request mix of the load test (DESIGN 16.1; T-45 AC-1).

40% `job_profile`, 30% `cv_match` (3 CVs), 15% `cv_skills` (1 CV), 10% `interview_prep` (1 CV, with
an automatic approval) and 5% `out_of_scope`. `build_requests(n, seed)` is deterministic: the same
`n` and `seed` give the same requests in the same order. The counts are rounded by the largest
remainder method; on equal remainders the earlier route of `ROUTES` gets the extra request.

The CVs are the built-in synthetic ones (`samples.py`): a `cv_match` request gets the three CVs of
the first group of the manifest, the other CV routes go through the CVs one after the other.
The messages never carry a button hint: the `plan` call is part of the measurement.
"""

import random
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from typing import Final, Literal

from esco_hr_agent.loadtest.jobtexts import BUILT_IN_SEEDS, OccupationSeed, job_text
from esco_hr_agent.samples import Sample, default_samples_dir, load_samples

Route = Literal["job_profile", "cv_match", "cv_skills", "interview_prep", "out_of_scope"]

#: the routes in the order that settles a tie, with their share of 100
SHARES: Final[Mapping[Route, int]] = {
    "job_profile": 40,
    "cv_match": 30,
    "cv_skills": 15,
    "interview_prep": 10,
    "out_of_scope": 5,
}
ROUTES: Final[tuple[Route, ...]] = tuple(SHARES)
MATCH_CVS: Final = 3

_CV_SKILLS_MESSAGES: Final = (
    "Milyen készségei vannak a feltöltött jelöltnek? Nézd meg az önéletrajzát.",
    "Kérlek, sorold fel, mihez ért a jelölt az önéletrajza alapján, készségek szerint.",
    "Mit tud a jelentkező? Az önéletrajzból a készségeire vagyok kíváncsi.",
)
_INTERVIEW_MESSAGES: Final = (
    "Szeretném meghívni interjúra a jelöltet: készíts kérdéseket, és javasolj időpontot "
    "jövő hét keddre.",
    "Kérlek, készíts elő egy interjút a jelölttel, és találj neki egy szabad időpontot "
    "jövő hét keddre.",
)
_MATCH_MESSAGES: Final = (
    "Hasonlítsd össze a feltöltött jelölteket a(z) {title} munkakörre.",
    "Melyik jelölt illik a legjobban a(z) {title} munkakörre? Kérlek, rangsorold őket.",
)
_OUT_OF_SCOPE_MESSAGES: Final = (
    "Milyen idő lesz holnap Szegeden?",
    "Ajánlj egy jó könyvet a hétvégére.",
    "Hogyan kell kiszámolni a kör kerületét?",
    "Mesélj egy viccet a macskákról.",
    "Ki nyerte az utolsó labdarúgó-világbajnokságot?",
)


@dataclass(frozen=True)
class PlannedRequest:
    """One request of the mix. `cv_ids` are ids of the built-in CVs, in upload order."""

    index: int
    route: Route
    message: str
    cv_ids: tuple[str, ...]
    auto_approve: bool


def route_counts(total: int) -> dict[Route, int]:
    """How many requests each route gets out of `total` (largest remainder method)."""
    if total < 0:
        raise ValueError("a negative number of requests")
    counts: dict[Route, int] = {route: total * share // 100 for route, share in SHARES.items()}
    by_remainder = sorted(ROUTES, key=lambda route: -(total * SHARES[route] % 100))
    for route in by_remainder[: total - sum(counts.values())]:
        counts[route] += 1
    return counts


def build_requests(
    total: int,
    seed: int,
    *,
    seeds: Sequence[OccupationSeed] = BUILT_IN_SEEDS,
    samples: Sequence[Sample] | None = None,
) -> tuple[PlannedRequest, ...]:
    """The `total` requests of the mix in a fixed order that `seed` decides."""
    cvs = tuple(samples) if samples is not None else load_samples(default_samples_dir())
    group = _match_group(cvs)
    rng = random.Random(seed)
    routes = [route for route, count in route_counts(total).items() for _ in range(count)]
    rng.shuffle(routes)
    seen = dict.fromkeys(ROUTES, 0)
    planned: list[PlannedRequest] = []
    for index, route in enumerate(routes):
        planned.append(_request(index, route, seen[route], rng, seeds, cvs, group))
        seen[route] += 1
    return tuple(planned)


def _match_group(samples: Sequence[Sample]) -> tuple[Sample, ...]:
    """The first group of the manifest that has `MATCH_CVS` CVs."""
    groups: dict[str, list[Sample]] = {}
    for sample in samples:
        if sample.group is not None:
            groups.setdefault(sample.group, []).append(sample)
    for members in groups.values():
        if len(members) == MATCH_CVS:
            return tuple(members)
    raise ValueError(f"no group of {MATCH_CVS} CVs in the samples")


def _request(
    index: int,
    route: Route,
    nth: int,
    rng: random.Random,
    seeds: Sequence[OccupationSeed],
    cvs: Sequence[Sample],
    group: Sequence[Sample],
) -> PlannedRequest:
    single = (cvs[nth % len(cvs)].cv_id,)
    if route == "job_profile":
        return PlannedRequest(index, route, job_text(rng.choice(seeds), rng), (), False)
    if route == "cv_match":
        title = group[0].occupation_label
        message = rng.choice(_MATCH_MESSAGES).format(title=title)
        return PlannedRequest(index, route, message, tuple(s.cv_id for s in group), False)
    if route == "cv_skills":
        return PlannedRequest(index, route, rng.choice(_CV_SKILLS_MESSAGES), single, False)
    if route == "interview_prep":
        return PlannedRequest(index, route, rng.choice(_INTERVIEW_MESSAGES), single, True)
    return PlannedRequest(index, route, rng.choice(_OUT_OF_SCOPE_MESSAGES), (), False)
