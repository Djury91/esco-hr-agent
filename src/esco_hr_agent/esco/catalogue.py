"""The read-only SQLite ESCO catalogue (DESIGN 6.1, 7, 10.2, 13; ADR-004).

It answers URI checks (`exists`, `get_*`), relation queries (`skills_of`) and the exact label
match of DESIGN 6.1 (`exact_matches`). It is built once from the records (`build_catalogue`)
and opened read-only (`Catalogue.open`); the API never writes to it.

One open `Catalogue` may be read from several threads: every query runs under one lock on the
single connection (the workload is a handful of primary-key lookups, so there is no need for
more).
"""

import os
import sqlite3
import tempfile
import threading
import unicodedata
from collections import Counter
from collections.abc import Collection, Iterable
from pathlib import Path
from types import TracebackType
from typing import Any, NamedTuple, Self

from pydantic import ValidationError

from esco_hr_agent.esco.models import Kind, Occupation, Skill, parse_record, record_to_line

# `WITHOUT ROWID` stores each row once, inside its primary key; on the full release it makes the
# file much smaller.
_SCHEMA = """
CREATE TABLE meta (key TEXT PRIMARY KEY, value TEXT NOT NULL);
CREATE TABLE concept (
    uri TEXT PRIMARY KEY,
    kind TEXT NOT NULL,
    record TEXT NOT NULL
);
CREATE TABLE label (
    kind TEXT NOT NULL,
    norm TEXT NOT NULL,
    uri TEXT NOT NULL REFERENCES concept (uri),
    preferred INTEGER NOT NULL,
    PRIMARY KEY (kind, norm, uri)
) WITHOUT ROWID;
CREATE TABLE relation (
    occupation_uri TEXT NOT NULL REFERENCES concept (uri),
    skill_uri TEXT NOT NULL,
    essential INTEGER NOT NULL,
    position INTEGER NOT NULL,
    PRIMARY KEY (occupation_uri, skill_uri)
) WITHOUT ROWID;
"""

# Hyphens and dashes (U+2010 to U+2015, the minus sign) are "-"; the zero-width characters, the
# byte order mark and the soft hyphen are nothing.
_SAME_CHARACTER: dict[int, str | None] = {
    **dict.fromkeys([*range(0x2010, 0x2016), 0x2212], "-"),
    **dict.fromkeys([0x00AD, 0x200B, 0x200C, 0x200D, 0x2060, 0xFEFF]),
}
# Includes the Hungarian and typographic quotes (the last two are the single ones), because a
# user may well write „szakács”.
_EDGE_PUNCTUATION = " .,;:!?\"'()[]-–—…„”“»«\u2018\u2019"


class CatalogueError(Exception):
    """Base of the catalogue errors that make the service not ready (DESIGN 13)."""


class CatalogueMissing(CatalogueError):  # noqa: N818 (name fixed by the task card)
    """The catalogue file does not exist."""


class CatalogueReleaseError(CatalogueError):
    """The catalogue was built from another ESCO release than the expected one."""


class CatalogueLayoutError(CatalogueError):
    """The catalogue was built by an older version of the code: its tables lack a column."""


class CatalogueCorruptError(CatalogueError):
    """The file is not a catalogue (not SQLite, or no meta table), or its content is damaged."""


class CatalogueClosedError(CatalogueError):
    """A query reached a catalogue that has been closed."""


class UnknownUri(Exception):  # noqa: N818 (name fixed by the task card and DESIGN 7)
    """The URI is not in the catalogue (the `esco_lookup` error, DESIGN 7)."""

    def __init__(self, uri: str, kind: Kind | None = None) -> None:
        what = "ESCO-fogalom" if kind is None else f"ESCO-{kind}"
        super().__init__(f"Ismeretlen {what}-URI: {uri}")
        self.uri = uri
        self.kind = kind


class SkillLinks(NamedTuple):
    """The skills of one occupation, in snapshot order."""

    essential: tuple[str, ...]
    optional: tuple[str, ...]


def normalise_label(text: str) -> str:
    """The key of the exact label match: NFC, casefold, one space, no edge punctuation.

    Every hyphen and dash becomes "-" and invisible characters are dropped: ESCO writes 223
    Hungarian skill names with a non-breaking hyphen, which nobody types.
    """
    folded = unicodedata.normalize("NFC", text).casefold().translate(_SAME_CHARACTER)
    return " ".join(folded.split()).strip(_EDGE_PUNCTUATION)


def _label_keys(record: Occupation | Skill) -> dict[str, bool]:
    """The normalised labels of a record; the value is true for a primary (preferred) label."""
    primary = [record.preferred_label.hu, record.preferred_label.en]
    alternative = [*record.alt_labels.hu, *record.alt_labels.en]
    keys = {normalise_label(text): False for text in alternative if text}
    keys.update({normalise_label(text): True for text in primary if text})
    keys.pop("", None)
    return keys


def _paired_names(record: Occupation | Skill) -> tuple[str, ...]:
    """Both halves of a paired occupation name ("pincér/pincérnő"), normalised, or nothing.

    Only two single words are a pair: in "üzemek irányítója/vezetője" the second half alone is
    no name.
    """
    if not isinstance(record, Occupation):
        return ()
    halves = tuple(normalise_label(half) for half in record.preferred_label.hu.split("/"))
    if len(halves) != 2 or any(not half or " " in half for half in halves):
        return ()
    return halves


def _label_rows(records: list[Occupation | Skill]) -> list[tuple[str, str, str, int]]:
    """The rows of the label table: kind, normalised label, URI, primary or not.

    Half of a paired name counts as a primary name when no other occupation has it as any label
    (STATUS Q97). ESCO names 13 occupations this way; without this, "pincér" would be only an
    alternative label and the user would be asked for no reason.
    """
    labels = {record.uri: _label_keys(record) for record in records}
    pairs = {record.uri: _paired_names(record) for record in records}
    for uri, halves in pairs.items():
        for half in halves:
            labels[uri].setdefault(half, False)
    holders = Counter(
        key for record in records if record.kind == "occupation" for key in labels[record.uri]
    )
    for uri, halves in pairs.items():
        labels[uri].update({half: True for half in halves if holders[half] == 1})
    return [
        (record.kind, key, record.uri, int(primary))
        for record in records
        for key, primary in labels[record.uri].items()
    ]


def _insert_all(
    connection: sqlite3.Connection, records: list[Occupation | Skill], release: str
) -> None:
    uris = [record.uri for record in records]
    if len(set(uris)) != len(uris):
        raise ValueError("A katalógus rekordjai között ismétlődő URI van.")
    connection.execute("INSERT INTO meta VALUES ('release', ?)", (release,))
    connection.executemany(
        "INSERT INTO concept VALUES (?, ?, ?)",
        [(record.uri, record.kind, record_to_line(record)) for record in records],
    )
    connection.executemany("INSERT INTO label VALUES (?, ?, ?, ?)", _label_rows(records))
    skill_uris = {record.uri for record in records if isinstance(record, Skill)}
    for record in records:
        if isinstance(record, Occupation):
            _insert_relations(connection, record, skill_uris)


def _insert_relations(
    connection: sqlite3.Connection, occupation: Occupation, skill_uris: set[str]
) -> None:
    """Every relation must point to a skill of the same snapshot, once."""
    both = set(occupation.essential_skills) & set(occupation.optional_skills)
    if both:
        raise ValueError(
            f"{occupation.uri}: a készség kötelező és opcionális is ({', '.join(sorted(both))})."
        )
    links = [(uri, 1) for uri in occupation.essential_skills]
    links += [(uri, 0) for uri in occupation.optional_skills]
    linked = {uri for uri, _ in links}
    if len(linked) != len(links):
        raise ValueError(f"{occupation.uri}: ugyanaz a készség kétszer szerepel a listában.")
    if linked - skill_uris:
        unknown = ", ".join(sorted(linked - skill_uris))
        raise ValueError(f"{occupation.uri}: ismeretlen készségre mutat ({unknown}).")
    connection.executemany(
        "INSERT INTO relation VALUES (?, ?, ?, ?)",
        [(occupation.uri, uri, flag, number) for number, (uri, flag) in enumerate(links)],
    )


def build_catalogue(records: Iterable[Occupation | Skill], path: Path, release: str) -> None:
    """Build the catalogue file; a failed build leaves no file a later start could accept.

    The database is written to a temporary file next to the target and then moved over it.
    """
    items = list(records)
    path.parent.mkdir(parents=True, exist_ok=True)
    handle, name = tempfile.mkstemp(dir=path.parent, prefix=f".{path.name}.", suffix=".tmp")
    os.close(handle)
    temporary = Path(name)
    try:
        connection = sqlite3.connect(temporary)
        try:
            connection.executescript(_SCHEMA)
            with connection:
                _insert_all(connection, items, release)
        finally:
            connection.close()
        os.replace(temporary, path)
    except BaseException:
        temporary.unlink(missing_ok=True)
        raise


class Catalogue:
    """A read-only view of a built catalogue; close it (or use `with`) when done."""

    def __init__(self, connection: sqlite3.Connection, release: str) -> None:
        self._connection: sqlite3.Connection | None = connection
        self._lock = threading.Lock()
        self.release = release

    @classmethod
    def open(cls, path: Path, *, expected_release: str) -> Self:
        """Open read-only; a missing, foreign or other-release file raises a `CatalogueError`."""
        if not path.is_file():
            raise CatalogueMissing(f"A katalógus hiányzik: {path}. Futtasd az adatbetöltést.")
        connection = sqlite3.connect(
            f"{path.resolve().as_uri()}?mode=ro", uri=True, check_same_thread=False
        )
        try:
            release = cls._read_release(connection, path)
            if release != expected_release:
                raise CatalogueReleaseError(
                    f"A katalógus más kiadású: {release} van, {expected_release} kell ({path})."
                )
            cls._check_layout(connection, path)
        except BaseException:
            connection.close()
            raise
        return cls(connection, release)

    @staticmethod
    def _read_release(connection: sqlite3.Connection, path: Path) -> str:
        try:
            row = connection.execute("SELECT value FROM meta WHERE key = 'release'").fetchone()
        except sqlite3.DatabaseError as error:
            raise CatalogueCorruptError(
                f"A fájl nem ESCO-katalógus (nem SQLite vagy hiányzik a meta tábla): {path}."
            ) from error
        if row is None:
            raise CatalogueCorruptError(f"A katalógus meta táblájában nincs kiadás: {path}.")
        return str(row[0])

    @staticmethod
    def _check_layout(connection: sqlite3.Connection, path: Path) -> None:
        """Refuse a file built before the `label.preferred` column existed (never misread it).

        A missing `label` table is damage, not an old layout: the first query reports it.
        """
        columns = {row[1] for row in connection.execute("PRAGMA table_info(label)")}
        if columns and "preferred" not in columns:
            raise CatalogueLayoutError(
                f"A katalógus régebbi felépítésű (hiányzik a label.preferred oszlop): {path}. "
                "Építsd újra az adatbetöltéssel."
            )

    def close(self) -> None:
        """Close the connection; calling it again does nothing."""
        with self._lock:
            if self._connection is not None:
                self._connection.close()
                self._connection = None

    def __enter__(self) -> Self:
        return self

    def __exit__(
        self,
        exc_type: type[BaseException] | None,
        exc: BaseException | None,
        traceback: TracebackType | None,
    ) -> None:
        self.close()

    def _query(self, sql: str, parameters: tuple[str, ...] = ()) -> list[tuple[Any, ...]]:
        with self._lock:
            if self._connection is None:
                raise CatalogueClosedError("A katalógus le van zárva.")
            try:
                return self._connection.execute(sql, parameters).fetchall()
            except sqlite3.DatabaseError as error:
                raise CatalogueCorruptError(f"A katalógus sérült: {error}.") from error

    def _record(self, uri: str, kind: Kind) -> Occupation | Skill:
        rows = self._query("SELECT record FROM concept WHERE uri = ? AND kind = ?", (uri, kind))
        if not rows:
            raise UnknownUri(uri, kind)
        try:
            return parse_record(rows[0][0])
        except ValidationError as error:
            raise CatalogueCorruptError(f"A katalógus sérült rekordja: {uri}.") from error

    def get_occupation(self, uri: str) -> Occupation:
        """The occupation record; a missing URI or a skill URI raises `UnknownUri`."""
        record = self._record(uri, "occupation")
        assert isinstance(record, Occupation)
        return record

    def get_skill(self, uri: str) -> Skill:
        """The skill record; a missing URI or an occupation URI raises `UnknownUri`."""
        record = self._record(uri, "skill")
        assert isinstance(record, Skill)
        return record

    def exists(self, uri: str, kind: Kind | None = None) -> bool:
        """Whether the URI is a concept (of the given kind, if any)."""
        if kind is None:
            rows = self._query("SELECT 1 FROM concept WHERE uri = ?", (uri,))
        else:
            rows = self._query("SELECT 1 FROM concept WHERE uri = ? AND kind = ?", (uri, kind))
        return bool(rows)

    def uris_of(self, kind: Kind) -> tuple[str, ...]:
        """Every URI of the kind, sorted (the document order of the BM25 indexes)."""
        rows = self._query("SELECT uri FROM concept WHERE kind = ? ORDER BY uri", (kind,))
        return tuple(uri for (uri,) in rows)

    def skills_of(self, occupation_uri: str) -> SkillLinks:
        """The essential and optional skill URIs of an occupation, in snapshot order."""
        if not self.exists(occupation_uri, "occupation"):
            raise UnknownUri(occupation_uri, "occupation")
        rows = self._query(
            "SELECT skill_uri, essential FROM relation WHERE occupation_uri = ? ORDER BY position",
            (occupation_uri,),
        )
        return SkillLinks(
            essential=tuple(uri for uri, flag in rows if flag == 1),
            optional=tuple(uri for uri, flag in rows if flag == 0),
        )

    def exact_matches(
        self,
        kind: Kind,
        text: str,
        within: Collection[str] | None = None,
        *,
        preferred_only: bool = False,
    ) -> frozenset[str]:
        """The concepts of the kind that have the normalised text as a label (DESIGN 6.1).

        With `preferred_only` only the primary labels count: the Hungarian and English preferred
        ones, and the halves of a paired name that no other occupation has (STATUS Q97).
        """
        key = normalise_label(text)
        if not key:
            return frozenset()
        sql = "SELECT uri FROM label WHERE kind = ? AND norm = ?"
        if preferred_only:
            sql += " AND preferred = 1"
        rows = self._query(sql, (kind, key))
        found = frozenset(uri for (uri,) in rows)
        return found if within is None else found & frozenset(within)

    def display_name(self, uri: str) -> tuple[str, str]:
        """The label to show and its language; English only when Hungarian is missing."""
        rows = self._query("SELECT kind FROM concept WHERE uri = ?", (uri,))
        if not rows:
            raise UnknownUri(uri)
        kind: Kind = "occupation" if rows[0][0] == "occupation" else "skill"
        record = self._record(uri, kind)
        language = "en" if "preferred_label" in record.lang_fallback else "hu"
        return record.preferred_label.hu, language
