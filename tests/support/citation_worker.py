"""A worker process for the hostile-input tests of T-20.

A quadratic loop in the splitter does not fail a test, it hangs it for minutes, and a call in
this process cannot be interrupted (a regular expression holds the GIL until it returns). So the
long texts are run in a child process that the test can stop: the child sends one message per
text, the test waits for it with a limit, and a child that is too slow is terminated.
"""

import multiprocessing
import time
from multiprocessing.connection import Connection
from typing import Any

from support.citation_cases import FACTS, SHAPES


def _job_many_sentences(check_summary: Any) -> str:
    """25 000 cited sentences: all kept, and the joined text is built in one pass."""
    result = check_summary("Jó vezető [2]. " * 25_000, FACTS)
    if len(result.kept) != 25_000 or result.dropped:
        return f"{len(result.kept)} kept, {len(result.dropped)} dropped"
    return "" if result.kept_text == " ".join(result.kept) else "kept_text is not the joined kept"


def _job_huge_numbers(check_summary: Any) -> str:
    """20 000 numbers in the sentence against 20 000 numbers in the fact: a lookup, not a scan."""
    numbers = " ".join(str(i) for i in range(20_000))
    facts = {1: numbers, 2: "nincs szám"}
    result = check_summary(f"A számok: {numbers} [1].", facts)
    miss = check_summary(f"A számok: {numbers} 99999 [1].", facts)
    if len(result.kept) != 1:
        return "the sentence whose numbers are all in the fact was not kept"
    if miss.kept or [d.reason for d in miss.dropped] != ["unsupported_number"]:
        return "a number that is not in the fact was not found"
    return ""


def _job_huge_fact(check_summary: Any) -> str:
    """A fact of 240 000 characters cited 5 000 times."""
    text = "A jelölt nyolc éve dolgozik [1]. " * 5_000
    result = check_summary(text, {1: "nyolc " * 40_000})
    return "" if len(result.kept) == 5_000 else f"{len(result.kept)} kept of 5000"


def _job_huge_citation(check_summary: Any) -> str:
    """A citation with 400 000 digits: unknown, no crash (the int conversion limit)."""
    result = check_summary("A jelölt jó [" + "9" * 400_000 + "].", FACTS)
    reasons = [d.reason for d in result.dropped]
    return "" if not result.kept and reasons == ["unknown_citation"] else f"got {reasons!r}"


JOBS = {
    "many_sentences": _job_many_sentences,
    "huge_numbers": _job_huge_numbers,
    "huge_fact": _job_huge_fact,
    "huge_citation": _job_huge_citation,
}


def _work(conn: Connection, names: list[str]) -> None:
    from esco_hr_agent.guards.citations import check_summary, split_sentences

    for name in names:
        try:
            if name in JOBS:
                start = time.perf_counter()
                error = JOBS[name](check_summary)
                conn.send((name, 0.0, time.perf_counter() - start, error))
                continue
            text = SHAPES[name]
            start = time.perf_counter()
            split_sentences(text)
            split_time = time.perf_counter() - start
            start = time.perf_counter()
            check_summary(text, FACTS)
            check_time = time.perf_counter() - start
            conn.send((name, split_time, check_time, ""))
        except Exception as error:  # reported to the test, which fails with the text
            conn.send((name, 0.0, 0.0, repr(error)[:300]))
    conn.close()


class Worker:
    """Runs `split_sentences` and `check_summary` on every text of `SHAPES` and the `JOBS`."""

    def __init__(self) -> None:
        context = multiprocessing.get_context("spawn")
        self._parent, child = context.Pipe(duplex=False)
        self._process: Any = context.Process(
            target=_work, args=(child, [*sorted(SHAPES), *JOBS]), daemon=True
        )
        self._process.start()
        child.close()
        self._results: dict[str, tuple[float, float, str]] = {}
        self._stopped = ""

    def result(self, name: str, wait: float) -> tuple[float, float, str]:
        """(split seconds, check seconds, error) of one text; waits at most `wait` seconds for it.

        On a timeout the child is stopped and every later call reports that."""
        deadline = time.monotonic() + wait
        while name not in self._results:
            if self._stopped:
                raise TimeoutError(self._stopped)
            remaining = deadline - time.monotonic()
            if remaining <= 0 or not self._parent.poll(remaining):
                self.stop()
                self._stopped = f"no answer within {wait:.0f} s on '{name}' (a quadratic loop?)"
                raise TimeoutError(self._stopped)
            try:
                got = self._parent.recv()
            except EOFError:
                self._stopped = "the worker ended without an answer (it crashed?)"
                raise TimeoutError(self._stopped) from None
            self._results[got[0]] = (got[1], got[2], got[3])
        return self._results[name]

    def stop(self) -> None:
        if self._process.is_alive():
            self._process.terminate()
        self._process.join(timeout=5)
