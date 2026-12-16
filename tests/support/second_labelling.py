"""The blind second labelling of the C and D gold and its reconciliation (STATUS Q137, Q182-Q184).

A second person got every C and D CV with numbered lines and a list of candidate skills
(`data/synthetic/eval/second_labelling/items.json`: the gold skills mixed with skills of the same
occupation that the CV does not prove, without saying which is which). For each candidate they
wrote the lines that prove it, `-` for none, or a line with `?` for "yes, but not sure" (Q182: that
is a yes). This module compares the answers with the gold as it stood when the sheet was filled and
writes the Hungarian report; it changes no gold. The rule the gold follows afterwards: a gold skill
stays when both people say it is proven, whichever line each named (Q183); a skill only one of them
saw proven is not gold (Q137, Q184).

Run: `uv run python tests/support/second_labelling.py ANSWERS KEY GOLD` prints the report.

It lives outside `src` on purpose: the tree of `src` is part of the hardware profile of an eval run
(`loadtest/hardware.py`), and a tool for the gold must not make the parts of one run look like
they ran on different code.
"""

import json
import re
import sys
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Final, Literal

from esco_hr_agent.evaluation.questions import ROOT, GoldSkill, QuestionSetError, load_gold_skills

SECOND_LABELLING_DIR: Final = ROOT / "data" / "synthetic" / "eval" / "second_labelling"
KEY_PATH: Final = SECOND_LABELLING_DIR / "items.json"
ANSWERS_PATH: Final = SECOND_LABELLING_DIR / "answers.json"
#: the dashes a phone keyboard or a document editor types for "none"
_NONE: Final = frozenset({"-", chr(0x2011), chr(0x2013), chr(0x2014)})
_CELL: Final = re.compile(r"[\d,\s?]+")

CellKind = Literal["lines", "none", "empty"]
Outcome = Literal["agree", "other_line", "not_proven", "added", "both_no", "empty"]


@dataclass(frozen=True)
class Cell:
    """One answer of the sheet: the proving lines, `-` (`none`) or nothing (`empty`)."""

    kind: CellKind
    lines: frozenset[int] = frozenset()
    unsure: bool = False

    @property
    def proven(self) -> bool:
        return self.kind == "lines"

    def text(self) -> str:
        if self.kind == "empty":
            return "üres"
        if self.kind == "none":
            return "–"
        return ", ".join(str(n) for n in sorted(self.lines)) + ("?" if self.unsure else "")


def parse_cell(raw: str) -> Cell:
    """The answer in one cell; a cell that is neither lines, `-`, `?` nor empty is an error.

    A bare `?` names no line, so it proves nothing (the sheet asked for the line).
    """
    text = raw.replace("\\", "").strip()
    if not text:
        return Cell("empty")
    if text in _NONE:
        return Cell("none")
    if not _CELL.fullmatch(text):
        raise ValueError(f"unreadable cell: {raw!r}")
    numbers = frozenset(int(n) for n in re.findall(r"\d+", text))
    if not numbers:
        return Cell("none", unsure=True)
    return Cell("lines", numbers, unsure="?" in text)


@dataclass(frozen=True)
class Candidate:
    n: int
    uri: str
    label: str


@dataclass(frozen=True)
class SheetCv:
    question: str
    cv_id: str
    candidates: tuple[Candidate, ...]


def load_key(path: Path = KEY_PATH) -> tuple[SheetCv, ...]:
    """The CVs of the sheet in their order, each with its numbered candidates."""
    data = json.loads(path.read_text(encoding="utf-8"))
    return tuple(
        SheetCv(
            question=str(cv["question"]),
            cv_id=str(cv["cv_id"]),
            candidates=tuple(
                Candidate(n=int(c["n"]), uri=str(c["uri"]), label=str(c["label"]))
                for c in cv["candidates"]
            ),
        )
        for cv in data["cvs"]
    )


def load_answers(path: Path = ANSWERS_PATH) -> dict[str, dict[int, Cell]]:
    """`{"eval-c1": {"1": "9", "2": "-", ...}}`: the cells by CV and row number of the sheet."""
    data = json.loads(path.read_text(encoding="utf-8"))
    return {
        str(cv_id): {int(n): parse_cell(str(raw)) for n, raw in cells.items()}
        for cv_id, cells in data.items()
    }


@dataclass(frozen=True)
class Row:
    """One decision of the sheet beside the gold: `gold_line` is `None` for a skill not in it."""

    question: str
    cv_id: str
    n: int
    label: str
    gold_line: int | None
    cell: Cell

    @property
    def outcome(self) -> Outcome:
        if self.cell.kind == "empty":
            return "empty"
        if self.gold_line is None:
            return "added" if self.cell.proven else "both_no"
        if not self.cell.proven:
            return "not_proven"
        return "agree" if self.gold_line in self.cell.lines else "other_line"


def rows(
    key: Sequence[SheetCv], gold: Iterable[GoldSkill], answers: Mapping[str, Mapping[int, Cell]]
) -> list[Row]:
    """Every decision of the sheet; a CV whose answers miss or add a row is an error."""
    lines = {(skill.cv_id, skill.uri): skill.line for skill in gold}
    found: list[Row] = []
    for cv in key:
        cells = answers.get(cv.cv_id, {})
        numbers = {candidate.n for candidate in cv.candidates}
        if set(cells) != numbers:
            raise ValueError(f"{cv.cv_id}: the answers do not have exactly the rows of the sheet")
        found.extend(
            Row(
                question=cv.question,
                cv_id=cv.cv_id,
                n=candidate.n,
                label=candidate.label,
                gold_line=lines.get((cv.cv_id, candidate.uri)),
                cell=cells[candidate.n],
            )
            for candidate in cv.candidates
        )
    return found


def off_sheet(key: Sequence[SheetCv], gold: Iterable[GoldSkill]) -> list[str]:
    """Gold skills of the sheet's CVs that are not among its candidates (the sheet missed them)."""
    listed = {(cv.cv_id, c.uri) for cv in key for c in cv.candidates}
    sheet_cvs = {cv.cv_id for cv in key}
    return [
        f"{skill.cv_id}: {skill.label}"
        for skill in gold
        if skill.cv_id in sheet_cvs and (skill.cv_id, skill.uri) not in listed
    ]


@dataclass(frozen=True)
class Agreement:
    same: int
    total: int
    kappa: float


def agreement(found: Sequence[Row], *, unsure_is_yes: bool) -> Agreement:
    """Proven or not, gold against the second person; Cohen's kappa. Empty cells are left out."""
    pairs = [
        (row.gold_line is not None, row.cell.proven and (unsure_is_yes or not row.cell.unsure))
        for row in found
        if row.cell.kind != "empty"
    ]
    n = len(pairs)
    if n == 0:
        raise ValueError("no answered decision")
    same = sum(a == b for a, b in pairs)
    observed = same / n
    pa = sum(a for a, _ in pairs) / n
    pb = sum(b for _, b in pairs) / n
    expected = pa * pb + (1 - pa) * (1 - pb)
    kappa = 1.0 if expected == 1 else (observed - expected) / (1 - expected)
    return Agreement(same=same, total=n, kappa=kappa)


def _number(value: float, digits: int) -> str:
    return f"{value:.{digits}f}".replace(".", ",")


def _item(row: Row) -> str:
    where = f"{row.question} `{row.cv_id}` {row.n}. „{row.label}”"
    gold = "nem gold" if row.gold_line is None else f"gold {row.gold_line}. sor"
    return f"- {where}: {gold}, a második címkéző: {row.cell.text()}"


_SECTIONS: Final[tuple[tuple[Outcome, str], ...]] = (
    ("agree", "Gold készség, ugyanazzal a sorral (marad)"),
    ("other_line", "Gold készség, más bizonyító sorral (Q183: marad, a gold sorával)"),
    ("not_proven", "Gold készség, a második címkéző szerint nem bizonyított (Q137: kikerül)"),
    ("added", "Nem gold készség, a második címkéző szerint bizonyított (Q184: nem kerül be)"),
    ("empty", "Kitöltetlen (nem gold, a goldot nem érinti)"),
)


def render(found: Sequence[Row]) -> str:
    """The Hungarian report: both readings of `?`, then every decision that is not a double no."""
    loose = agreement(found, unsure_is_yes=True)
    strict = agreement(found, unsure_is_yes=False)
    answered = sum(row.cell.kind != "empty" for row in found)
    out = [
        "# A C és D gold vak második címkézése: egyeztetés",
        "",
        f"- Döntés: {len(found)}, kitöltve: {answered}.",
        f"- Bizonyít / nem bizonyít egyezés, a „?” igen (Q182): {loose.same}/{loose.total} "
        f"({_number(100 * loose.same / loose.total, 1)}%), Cohen-féle kappa "
        f"{_number(loose.kappa, 2)}.",
        f"- Ugyanez szigorúan, a „?” nem: {strict.same}/{strict.total} "
        f"({_number(100 * strict.same / strict.total, 1)}%), kappa {_number(strict.kappa, 2)}.",
        f"- Mindkettő szerint nem bizonyított (zavaró készség): "
        f"{sum(row.outcome == 'both_no' for row in found)}.",
    ]
    for outcome, title in _SECTIONS:
        items = [row for row in found if row.outcome == outcome]
        out += ["", f"## {title}: {len(items)}", ""]
        out += [_item(row) for row in items] or ["Nincs."]
    return "\n".join(out) + "\n"


def main(argv: Sequence[str] | None = None) -> int:
    args = list(sys.argv[1:] if argv is None else argv)
    if len(args) != 3:
        print("használat: ANSWERS KEY GOLD", file=sys.stderr)
        return 2
    answers_path, key_path, gold_path = (Path(arg) for arg in args)
    try:
        key = load_key(key_path)
        gold = load_gold_skills(gold_path)
        missed = off_sheet(key, gold)
        if missed:
            raise ValueError("gold skills missing from the sheet: " + "; ".join(missed))
        report = render(rows(key, gold, load_answers(answers_path)))
    except (OSError, ValueError, KeyError, QuestionSetError) as error:
        print(f"hiba: {error}", file=sys.stderr)
        return 2
    sys.stdout.write(report)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
