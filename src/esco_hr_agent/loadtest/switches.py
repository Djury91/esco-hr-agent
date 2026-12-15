"""The rule of the two open switches, fixed before the measurement (ADR-012, STATUS Q88; T-46).

`decide_cache_switch` (`LLAMA_ARG_CACHE_RAM=1024`, O2) and `decide_mmap_switch` (`use_mmap: true`)
are plain functions of the measured numbers. The thresholds below are the ones of the ADR; they are
never changed after the run. A number that is missing (`None`, or no request time at all) does not
meet its condition: the answer is then to stay with the current setting.

A `Decision` is a proposal with its reasons. Nothing here reads or writes a setting: the change is
approved by the orchestrator and made by a separate card or ADR amendment (PRINCIPLES 8).
"""

from collections.abc import Sequence
from dataclasses import dataclass
from typing import Final

CACHE_SETTING: Final = "LLAMA_ARG_CACHE_RAM=1024"
MMAP_SETTING: Final = "use_mmap: true"
#: the mean request time must fall by at least this many percent
CACHE_MIN_IMPROVEMENT_PERCENT: Final = 15
#: the Windows free memory must stay above this (GB) ...
CACHE_MIN_FREE_GB: Final = 1.5
#: ... and the commit below this share
CACHE_MAX_COMMIT: Final = 0.90
#: the decode may slow down by at most this many percent
MMAP_MAX_SLOWDOWN_PERCENT: Final = 5
#: the container must use at least this much less memory (GiB)
MMAP_MIN_SAVING_GB: Final = 1.0
NOT_A_PROPOSAL: Final = (
    "Ez javaslat: a kód a konfigurációt nem módosítja. A váltást a vezénylő hagyja jóvá, és külön "
    "kártya vagy ADR-módosítás végzi."
)


def hungarian(value: float, digits: int = 1) -> str:
    """A number with a decimal comma."""
    return f"{value:.{digits}f}".replace(".", ",")


@dataclass(frozen=True)
class Condition:
    """One condition of a rule: whether it held, and in numbers why."""

    name: str
    met: bool
    detail: str


@dataclass(frozen=True)
class Decision:
    """The outcome of a rule: switch or stay, with every condition and the reason in words."""

    setting: str
    switch: bool
    conditions: tuple[Condition, ...]

    @property
    def reason(self) -> str:
        """Which conditions held and which did not, in Hungarian."""
        verdict = "átáll" if self.switch else "marad"
        parts = [
            f"{'teljesült' if condition.met else 'nem teljesült'}: {condition.name} "
            f"({condition.detail})"
            for condition in self.conditions
        ]
        return f"{self.setting}: {verdict}; " + "; ".join(parts)


def _decision(setting: str, conditions: tuple[Condition, ...]) -> Decision:
    return Decision(setting, all(condition.met for condition in conditions), conditions)


def mean(values: Sequence[float]) -> float | None:
    return sum(values) / len(values) if values else None


def _time_condition(t3_10: Sequence[float], t6_10: Sequence[float]) -> Condition:
    name = "a kérések átlagos ideje legalább 15%-kal csökken"
    before, after = mean(t3_10), mean(t6_10)
    if before is None or after is None or before <= 0:
        return Condition(name, False, "nincs mért kérésidő")
    met = (before - after) * 100 >= CACHE_MIN_IMPROVEMENT_PERCENT * before
    change = (before - after) / before
    detail = f"{hungarian(before)} s -> {hungarian(after)} s, csökkenés {hungarian(change * 100)}%"
    return Condition(name, met, detail)


def _free_condition(windows_free_gb: float | None) -> Condition:
    name = "a Windows szabad memóriája 1,5 GB felett marad"
    if windows_free_gb is None:
        return Condition(name, False, "nincs adat")
    return Condition(
        name, windows_free_gb > CACHE_MIN_FREE_GB, f"{hungarian(windows_free_gb, 2)} GB"
    )


def _commit_condition(commit_fraction: float | None) -> Condition:
    name = "a commit 90% alatt marad"
    if commit_fraction is None:
        return Condition(name, False, "nincs adat")
    return Condition(
        name, commit_fraction < CACHE_MAX_COMMIT, f"{hungarian(commit_fraction * 100)}%"
    )


def decide_cache_switch(
    t3_10: Sequence[float],
    t6_10: Sequence[float],
    windows_free_gb: float | None,
    commit_fraction: float | None,
) -> Decision:
    """`LLAMA_ARG_CACHE_RAM=1024` if the mean time of the same 10 requests falls by at least 15%
    (`t3_10`: seconds with the cache off, `t6_10`: with it on) and, with it on, the Windows free
    memory stays above 1.5 GB and the commit below 90% (the worst values of the run)."""
    return _decision(
        CACHE_SETTING,
        (
            _time_condition(t3_10, t6_10),
            _free_condition(windows_free_gb),
            _commit_condition(commit_fraction),
        ),
    )


def _decode_condition(default_tps: float | None, mmap_tps: float | None) -> Condition:
    name = "a decode legfeljebb 5%-kal lassul"
    if default_tps is None or mmap_tps is None or default_tps <= 0:
        return Condition(name, False, "nincs mért decode-sebesség")
    met = (default_tps - mmap_tps) * 100 <= MMAP_MAX_SLOWDOWN_PERCENT * default_tps
    slowdown = (default_tps - mmap_tps) / default_tps
    detail = (
        f"{hungarian(default_tps)} -> {hungarian(mmap_tps)} token/s, "
        f"lassulás {hungarian(slowdown * 100)}%"
    )
    return Condition(name, met, detail)


def _memory_condition(default_gb: float | None, mmap_gb: float | None) -> Condition:
    name = "a konténer memóriája legalább 1 GB-tal kisebb"
    if default_gb is None or mmap_gb is None:
        return Condition(name, False, "nincs adat")
    saving = default_gb - mmap_gb
    detail = (
        f"{hungarian(default_gb, 2)} -> {hungarian(mmap_gb, 2)} GB, "
        f"különbség {hungarian(saving, 2)} GB"
    )
    return Condition(name, saving >= MMAP_MIN_SAVING_GB, detail)


def decide_mmap_switch(
    decode_tps_default: float | None,
    decode_tps_mmap: float | None,
    container_mem_default_gb: float | None,
    container_mem_mmap_gb: float | None,
) -> Decision:
    """`use_mmap: true` if the decode slows down by at most 5% and the container uses at least
    1 GB (GiB) less memory."""
    return _decision(
        MMAP_SETTING,
        (
            _decode_condition(decode_tps_default, decode_tps_mmap),
            _memory_condition(container_mem_default_gb, container_mem_mmap_gb),
        ),
    )
