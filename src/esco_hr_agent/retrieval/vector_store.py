"""The Qdrant collection of the dense index (DESIGN 6.3, 10.2 step 7; ADR-004; STATUS Q37, Q41).

One ESCO concept is one point: id = `uuid5(NAMESPACE_URL, uri)`, one 384-dimensional vector,
cosine distance, and a payload of metadata. The collection name carries the release, the model,
its revision, its precision and the document configuration, so a change of any of them lands in
a new collection and never mixes vectors of two models (Q41).

The search is exact (`exact=True`, Q37): the thresholds `tau_low` were fitted on exact cosines, and
the recall of the HNSW graph was never measured. A cosine this module returns is the cosine of the
stored (normalised) vector, never an estimate.

What this module can and cannot vouch for:

- `search` refuses a collection whose vector size or distance is not the expected one (checked on
  the first use, repeated until it passes). A collection with the `Dot` distance would answer with
  scores that are no cosines, and nothing else would notice.
- `compare` tells whether the points of a finished collection are exactly the records it was built
  from (by `content_hash`): missing, changed and stale points are listed. A search of this module
  never checks this; the ingest does, and `HybridRetriever` checks for missing points.
- A point's vector is trusted when its `content_hash` matches. Nothing here re-embeds to prove it.

Thread safety: a `VectorStore` keeps no state that changes except one boolean that only ever goes
from false to true (a race at most repeats the check). Searches from several threads are as safe
as the client is: the server client is thread-safe; the in-memory client (tests) only reads during
a search, so concurrent searches are safe as long as nobody writes at the same time.
"""

import hashlib
import json
import re
import uuid
from collections.abc import Collection, Iterator, Mapping, Sequence
from dataclasses import dataclass
from typing import Any

import numpy as np
import numpy.typing as npt
from qdrant_client import QdrantClient, models

from esco_hr_agent.esco.models import Kind, Occupation, Skill
from esco_hr_agent.retrieval.bm25 import Lang
from esco_hr_agent.retrieval.documents import dense_text
from esco_hr_agent.retrieval.embedder import DIM, Embedder, Vectors

DOC_CONFIG = "labels_desc"
UPSERT_BATCH = 256
_SCROLL_BATCH = 1000
_DELETE_BATCH = 1000
_REVISION_CHARS = 8
_MODEL_PREFIX = "multilingual-"
_NOT_SLUG = re.compile(r"[^a-z0-9]+")
_REVISION = re.compile(r"[0-9a-z]+")
_TIE_DIGITS = 6
_HASH_FIELDS = ["uri", "content_hash"]


class VectorStoreError(Exception):
    """The collection cannot be used; the message is for the operator and holds no user text."""


class CollectionMissing(VectorStoreError):  # noqa: N818 - a state, not an error class by name
    """The collection does not exist (nothing was ingested, or under another name)."""


class CollectionMismatch(VectorStoreError):  # noqa: N818 - a state, not an error class by name
    """The collection exists, but its vector size or distance is not the expected one."""


# Names and ids -----------------------------------------------------------------------------------


def _slug(text: str, what: str) -> str:
    slug = _NOT_SLUG.sub("_", text.lower()).strip("_")
    if not slug:
        raise ValueError(f"A gyűjteménynév {what} része nem lehet üres: {text!r}")
    return slug


def collection_name(
    release: str, model_id: str, revision: str, precision: str, doc_config: str
) -> str:
    """`esco_<release>__<model>-<revision[:8]>-<precision>-<doc_config>`.

    `v1.2.1` becomes `v1_2_1`; the model is the part of its id after the last `/`, without a
    leading `multilingual-` and without hyphens (`e5small`). Two models of different
    organisations with the same last part share that part; their revisions tell them apart.
    """
    model = _slug(model_id.rsplit("/", 1)[-1].lower().removeprefix(_MODEL_PREFIX), "modell")
    short_revision = revision.lower()[:_REVISION_CHARS]
    if not _REVISION.fullmatch(short_revision):
        raise ValueError(f"A modell-revízió nem használható a gyűjteménynévben: {revision!r}")
    return (
        f"esco_{_slug(release, 'kiadás')}__{model.replace('_', '')}-{short_revision}"
        f"-{_slug(precision, 'pontosság')}-{_slug(doc_config, 'dokumentum')}"
    )


def embedder_collection_name(release: str, embedder: Embedder) -> str:
    """The collection of this embedder's vectors of one release (document configuration fixed)."""
    return collection_name(
        release, embedder.model_id, embedder.revision, embedder.precision, DOC_CONFIG
    )


def point_id(uri: str) -> str:
    """The point id of a concept: `uuid5(NAMESPACE_URL, uri)`, so the same URI is the same point."""
    return str(uuid.uuid5(uuid.NAMESPACE_URL, uri))


# Points ------------------------------------------------------------------------------------------


@dataclass(frozen=True, slots=True, eq=False)
class PointInput:
    """One concept to store. `content_hash` says whether the stored point is still current."""

    uri: str
    kind: Kind
    preferred_label: str
    lang: Lang
    isco_code: str | None
    skill_type: str | None
    release: str
    content_hash: str
    vector: Vectors

    def payload(self) -> dict[str, Any]:
        """The metadata; `isco_code` only for an occupation, `skill_type` only for a skill."""
        payload: dict[str, Any] = {
            "uri": self.uri,
            "kind": self.kind,
            "preferred_label": self.preferred_label,
            "lang": self.lang,
            "release": self.release,
            "content_hash": self.content_hash,
        }
        if self.kind == "occupation":
            payload["isco_code"] = self.isco_code
        else:
            payload["skill_type"] = self.skill_type
        return payload


def content_hash(record: Occupation | Skill) -> str:
    """SHA-256 of everything that goes into the point: the dense text and the metadata.

    The model, its precision and the release are in the collection name, not in the hash.
    """
    material = json.dumps(
        [dense_text(record), *_metadata(record)], ensure_ascii=False, separators=(",", ":")
    )
    return hashlib.sha256(material.encode("utf-8")).hexdigest()


def point_from_record(record: Occupation | Skill, vector: Vectors, release: str) -> PointInput:
    """The point of a record and its passage vector."""
    label, lang, isco_code, skill_type = _metadata(record)
    return PointInput(
        uri=record.uri,
        kind=record.kind,
        preferred_label=label,
        lang=lang,
        isco_code=isco_code,
        skill_type=skill_type,
        release=release,
        content_hash=content_hash(record),
        vector=vector,
    )


def _metadata(record: Occupation | Skill) -> tuple[str, Lang, str | None, str | None]:
    lang: Lang = "en" if "preferred_label" in record.lang_fallback else "hu"
    if isinstance(record, Occupation):
        return record.preferred_label.hu, lang, record.isco_code, None
    return record.preferred_label.hu, lang, None, record.skill_type


@dataclass(frozen=True, slots=True)
class UpsertSummary:
    """How many points one `upsert_if_changed` wrote and how many it left alone."""

    written: int
    skipped: int


@dataclass(frozen=True, slots=True)
class CollectionReport:
    """How the stored points differ from the records they should be built from."""

    missing: tuple[str, ...]
    changed: tuple[str, ...]
    stale: tuple[str, ...]

    @property
    def is_complete(self) -> bool:
        """True when the collection holds exactly the expected points, all current."""
        return not (self.missing or self.changed or self.stale)


# The store ---------------------------------------------------------------------------------------


def connect(url: str, timeout_s: int) -> QdrantClient:
    """A client of the Qdrant server at `url`; every part of the product connects through this.

    No proxy of the environment: the queries go to the configured address only. No version check:
    it would make a request of its own that does follow the proxy, and both versions are pinned.
    """
    return QdrantClient(url=url, timeout=timeout_s, trust_env=False, check_compatibility=False)


class VectorStore:
    """One Qdrant collection of cosine vectors (384 dimensions by default), a point per concept."""

    def __init__(self, client: QdrantClient, collection: str, dim: int = DIM) -> None:
        if dim < 1:
            raise ValueError(f"A dim legalább 1 legyen, nem {dim}")
        self._client = client
        self._collection = collection
        self._dim = dim
        self._verified = False

    @property
    def collection(self) -> str:
        return self._collection

    @property
    def dim(self) -> int:
        return self._dim

    # The collection itself

    def ensure_collection(self) -> None:
        """Create the collection if it is missing; an existing one must have the right shape.

        Raises `CollectionMismatch` instead of changing or dropping a collection that is there.
        """
        if self._client.collection_exists(self._collection):
            self.check_config()
        else:
            self._client.create_collection(
                self._collection,
                vectors_config=models.VectorParams(size=self._dim, distance=models.Distance.COSINE),
            )
        # The kind filter of every search. Asked for every time, so a run that was cut between the
        # two calls is completed; creating an index that exists changes nothing.
        self._client.create_payload_index(
            self._collection, "kind", models.PayloadSchemaType.KEYWORD
        )
        self._verified = True

    def check_config(self) -> None:
        """Raise unless the collection exists with one unnamed cosine vector of the right size."""
        if not self._client.collection_exists(self._collection):
            raise CollectionMissing(f"A Qdrant-gyűjtemény nem létezik: {self._collection}")
        vectors = self._client.get_collection(self._collection).config.params.vectors
        if not isinstance(vectors, models.VectorParams):
            raise CollectionMismatch(
                f"A gyűjtemény vektorai nevesítettek, egy névtelen kell: {self._collection}"
            )
        if vectors.size != self._dim or vectors.distance != models.Distance.COSINE:
            raise CollectionMismatch(
                f"A gyűjtemény {vectors.size} dimenziós, {vectors.distance} távolságú; "
                f"{self._dim} dimenziós koszinuszos kell: {self._collection}"
            )
        self._verified = True

    # Writing

    def upsert_if_changed(
        self, points: Sequence[PointInput], batch_size: int = UPSERT_BATCH
    ) -> UpsertSummary:
        """Write the points that are new or whose `content_hash` differs; leave the rest alone.

        Every point is checked before the first write, so a bad one leaves the collection as it
        was. The comparison and the write go batch by batch, so an interrupted run leaves a
        partly filled collection that a second run completes (`compare` shows what is missing).
        """
        if batch_size < 1:
            raise ValueError(f"A batch_size legalább 1 legyen, nem {batch_size}")
        self._validate(points)
        written = 0
        for batch in _batches(points, batch_size):
            current = self._stored_hashes_of([point_id(p.uri) for p in batch])
            changed = [p for p in batch if current.get(point_id(p.uri)) != p.content_hash]
            if changed:
                self._client.upsert(
                    self._collection,
                    points=[self._struct(p) for p in changed],
                    wait=True,
                )
            written += len(changed)
        return UpsertSummary(written=written, skipped=len(points) - written)

    def delete_stale(self, keep_uris: Collection[str]) -> int:
        """Delete every point whose id is not that of a URI in `keep_uris`; return how many.

        An empty `keep_uris` empties the collection: pass the URIs of the snapshot.
        """
        keep = {point_id(uri) for uri in keep_uris}
        stale = [found for found in self._scan() if found not in keep]
        for batch in _batches(stale, _DELETE_BATCH):
            self._client.delete(
                self._collection, points_selector=models.PointIdsList(points=list(batch)), wait=True
            )
        return len(stale)

    # Reading what is stored

    def stored_hashes(self) -> dict[str, str]:
        """URI -> `content_hash` of every stored point (the ingest skips the unchanged ones)."""
        return {
            uri: found_hash
            for uri, found_hash in self._scan().values()
            if uri is not None and found_hash is not None
        }

    def compare(self, expected: Mapping[str, str]) -> CollectionReport:
        """Compare the stored points with `expected` (URI -> `content_hash`)."""
        stored = self._scan()
        expected_ids = {point_id(uri): uri for uri in expected}
        missing = tuple(sorted(uri for key, uri in expected_ids.items() if key not in stored))
        changed = tuple(
            sorted(
                uri
                for key, uri in expected_ids.items()
                if key in stored and stored[key][1] != expected[uri]
            )
        )
        stale = tuple(
            sorted(uri or key for key, (uri, _) in stored.items() if key not in expected_ids)
        )
        return CollectionReport(missing=missing, changed=changed, stale=stale)

    def vectors(self, uris: Collection[str]) -> dict[str, Vectors]:
        """The stored (normalised) vectors of the URIs that have a point; others are left out."""
        self._ready()
        found: dict[str, Vectors] = {}
        for batch in _batches(sorted(set(uris)), UPSERT_BATCH):
            ids = [point_id(uri) for uri in batch]
            by_id = {
                str(record.id): record
                for record in self._client.retrieve(
                    self._collection, ids=ids, with_payload=False, with_vectors=True
                )
            }
            for uri in batch:
                record = by_id.get(point_id(uri))
                if record is not None:
                    found[uri] = self._row(record.vector)
        return found

    # Searching

    def search(
        self,
        vector: Vectors,
        kind: Kind,
        filter_uris: Collection[str] | None,
        limit: int,
    ) -> list[tuple[str, float]]:
        """The `limit` nearest points of `kind` by exact search: `(uri, cosine)`, best first.

        With `filter_uris` only those concepts can come back; an empty collection of URIs means no
        candidates (an empty answer without asking Qdrant), not "no filter". The filter works on
        point ids, which need no payload index, however many URIs it holds. Cosines equal
        to 6 decimals (the rounding noise of the dot product) are ordered by URI; at the cut-off
        at `limit` a tie is settled by Qdrant.
        """
        self._ready()
        query = self._checked_vector(vector)
        if limit < 1 or (filter_uris is not None and not filter_uris):
            return []
        response = self._client.query_points(
            self._collection,
            query=query.tolist(),
            query_filter=_filter(kind, filter_uris),
            search_params=models.SearchParams(exact=True),
            limit=limit,
            with_payload=["uri"],
            with_vectors=False,
        )
        found = [(_uri_of(point.payload), float(point.score)) for point in response.points]
        return sorted(found, key=lambda item: (-round(item[1], _TIE_DIGITS), item[0]))

    # Internals

    def _ready(self) -> None:
        if not self._verified:
            self.check_config()

    def _scan(self) -> dict[str, tuple[str | None, str | None]]:
        """Point id -> (uri, content_hash) of every point; a missing payload field is `None`."""
        self._ready()
        found: dict[str, tuple[str | None, str | None]] = {}
        offset: models.ExtendedPointId | None = None
        while True:
            records, offset = self._client.scroll(
                self._collection,
                limit=_SCROLL_BATCH,
                offset=offset,
                with_payload=_HASH_FIELDS,
                with_vectors=False,
            )
            for record in records:
                payload = record.payload or {}
                found[str(record.id)] = (payload.get("uri"), payload.get("content_hash"))
            if offset is None:
                return found

    def _stored_hashes_of(self, ids: list[str]) -> dict[str, str | None]:
        records = self._client.retrieve(
            self._collection, ids=ids, with_payload=_HASH_FIELDS, with_vectors=False
        )
        return {str(record.id): (record.payload or {}).get("content_hash") for record in records}

    def _validate(self, points: Sequence[PointInput]) -> None:
        uris = [point.uri for point in points]
        if len(set(uris)) != len(uris):
            raise ValueError("Egy URI kétszer szerepel a beírandó pontok között.")
        for point in points:
            self._checked_vector(point.vector, point.uri)

    def _checked_vector(self, vector: Vectors, uri: str | None = None) -> npt.NDArray[np.float32]:
        row = np.asarray(vector, dtype=np.float32)
        where = "" if uri is None else f" ({uri})"
        if row.shape != (self._dim,):
            raise ValueError(f"A vektor alakja {row.shape}, de ({self._dim},) kell{where}")
        if not np.all(np.isfinite(row)) or not np.any(row):
            raise ValueError(f"A vektor nem véges vagy csupa nulla{where}")
        return row

    def _struct(self, point: PointInput) -> models.PointStruct:
        row = self._checked_vector(point.vector, point.uri)
        return models.PointStruct(
            id=point_id(point.uri), vector=row.tolist(), payload=point.payload()
        )

    def _row(self, stored: Any) -> Vectors:
        if not isinstance(stored, list):
            raise VectorStoreError(f"A tárolt vektor nem egyszerű lista: {self._collection}")
        return self._checked_vector(np.asarray(stored, dtype=np.float32))


def _filter(kind: Kind, filter_uris: Collection[str] | None) -> models.Filter:
    must: list[models.Condition] = [
        models.FieldCondition(key="kind", match=models.MatchValue(value=kind))
    ]
    if filter_uris is not None:
        ids: list[models.ExtendedPointId] = sorted({point_id(uri) for uri in filter_uris})
        must.append(models.HasIdCondition(has_id=ids))
    return models.Filter(must=must)


def _uri_of(payload: Mapping[str, Any] | None) -> str:
    uri = None if payload is None else payload.get("uri")
    if not isinstance(uri, str):
        raise VectorStoreError("A találat pontjának nincs uri mezője; a gyűjtemény sérült.")
    return uri


def _batches[T](items: Sequence[T], size: int) -> Iterator[Sequence[T]]:
    for start in range(0, len(items), size):
        yield items[start : start + size]
