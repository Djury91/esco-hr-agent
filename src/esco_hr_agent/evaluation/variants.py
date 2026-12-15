"""The retrieval variants of the LLM-free ablations, one variable at a time (T-42, DESIGN 15.3).

Every variant starts from the weights that are deployed (`Settings.rag`) and changes exactly one
thing about them, so a difference between two rows has one cause:

- `weighted`: the deployed fusion, unchanged (the reference of the ablations);
- `bm25_only`: the dense weight is 0 (the two BM25 lists keep their deployed weights);
- `dense_only`: both BM25 weights are 0 (the dense list keeps its deployed weight);
- `rrf_1_1`: the two BM25 weights are set to the dense weight (the 1:1:1 fusion);
- `stemming_off`: the Hungarian BM25 index is built and queried without the Snowball stemmer
  (the English index keeps its stemmer); the weights are the deployed ones.

Nothing here chooses a weight, a k or a threshold: a variant is a pure function of the deployed
constants, so it cannot drift away from them, and nothing is written back (STATUS Q25).
"""

from collections.abc import Callable, Collection, Iterable, Mapping, Sequence
from dataclasses import dataclass
from typing import Any, Final, Literal, get_args

from esco_hr_agent.config import FusionWeights, RagConstants
from esco_hr_agent.esco.models import Kind, Occupation, Skill
from esco_hr_agent.retrieval.bm25 import Bm25Index, Tokenizer, _score_matrix
from esco_hr_agent.retrieval.documents import bm25_hu_text
from esco_hr_agent.retrieval.embedder import Embedder
from esco_hr_agent.retrieval.hybrid import HybridRetriever, LexicalIndexes
from esco_hr_agent.retrieval.vector_store import VectorStore

Variant = Literal["bm25_only", "dense_only", "rrf_1_1", "weighted", "stemming_off"]
VARIANTS: Final[tuple[Variant, ...]] = get_args(Variant)

Record = Occupation | Skill
_KINDS: Final[tuple[Kind, ...]] = get_args(Kind)


@dataclass(frozen=True, slots=True)
class VariantSetup:
    """What a variant is made of: the constants of the fusion and the stemming of the hu index."""

    rag: RagConstants
    stem_hu: bool


def _weights_of(variant: Variant, deployed: FusionWeights) -> FusionWeights:
    """The fusion weights of one kind under the variant; only the named list weights change."""
    if variant == "bm25_only":
        return FusionWeights(bm25_hu=deployed.bm25_hu, bm25_en=deployed.bm25_en, dense=0.0)
    if variant == "dense_only":
        return FusionWeights(bm25_hu=0.0, bm25_en=0.0, dense=deployed.dense)
    if variant == "rrf_1_1":
        return FusionWeights(bm25_hu=deployed.dense, bm25_en=deployed.dense, dense=deployed.dense)
    return deployed


def setup_of(variant: Variant, deployed: RagConstants) -> VariantSetup:
    """The setup of a variant, derived from the deployed constants (which stay untouched)."""
    if variant not in VARIANTS:
        raise ValueError(f"Ismeretlen változat: {variant!r}; {' | '.join(VARIANTS)}")
    rag = deployed.model_copy(
        update={
            "occupation_fusion": _weights_of(variant, deployed.occupation_fusion),
            "skill_fusion": _weights_of(variant, deployed.skill_fusion),
        }
    )
    return VariantSetup(rag=rag, stem_hu=variant != "stemming_off")


class _IdentityStemmer:
    """Stands in for the Snowball stemmer: every word stays as it is."""

    def stemWords(self, words: Iterable[str]) -> list[str]:  # noqa: N802 - the stemmer's name
        return list(words)


class _PlainTokenizer(Tokenizer):
    """The product tokenizer (case, stop words, hyphens) without stemming."""

    def __init__(self, lang: Literal["hu", "en"]) -> None:
        super().__init__(lang)
        self._stemmer = _IdentityStemmer()


class UnstemmedBm25Index(Bm25Index):
    """The Hungarian BM25 index of one kind over unstemmed tokens, for the `stemming_off` variant.

    Built in memory from the records, never saved: it is a measurement tool, not a product index.
    """

    def __init__(self, *args: Any, **kwargs: Any) -> None:
        super().__init__(*args, **kwargs)
        self._tokenizer = _PlainTokenizer(self.lang)

    @classmethod
    def from_records(cls, records: Iterable[Record]) -> "UnstemmedBm25Index":
        """Index the records of one kind; the documents are the product's Hungarian texts."""
        ordered = sorted(records, key=lambda record: record.uri)
        uris = tuple(record.uri for record in ordered)
        if len(set(uris)) != len(uris):
            raise ValueError("Egy URI kétszer szerepel az indexelendő rekordok között.")
        tokenizer = _PlainTokenizer("hu")
        documents = [tokenizer(bm25_hu_text(record)) for record in ordered]
        return cls("hu", uris, _score_matrix(documents))


class VariantRetrievers:
    """The retriever of each variant over one store, one embedder and the product's BM25 indexes.

    `stemmed` are the product's index pairs; the unstemmed Hungarian index of a kind is built from
    `records_of(kind)` the first time `stemming_off` needs it. The English index is always the
    product's own.
    """

    def __init__(
        self,
        *,
        store: VectorStore,
        embedder: Embedder,
        stemmed: Mapping[Kind, LexicalIndexes],
        records_of: Callable[[Kind], Sequence[Record]],
        catalogue_uris: Mapping[Kind, Collection[str]],
        deployed: RagConstants,
    ) -> None:
        self._store = store
        self._embedder = embedder
        self._stemmed = dict(stemmed)
        self._records_of = records_of
        self._catalogue_uris = catalogue_uris
        self._deployed = deployed
        self._unstemmed: dict[Kind, UnstemmedBm25Index] = {}

    def __call__(self, variant: Variant) -> HybridRetriever:
        setup = setup_of(variant, self._deployed)
        return HybridRetriever(
            store=self._store,
            embedder=self._embedder,
            lexical={kind: self._lexical(kind, setup.stem_hu) for kind in _KINDS},
            catalogue_uris=self._catalogue_uris,
            rag=setup.rag,
        )

    def _lexical(self, kind: Kind, stem_hu: bool) -> LexicalIndexes:
        product = self._stemmed[kind]
        if stem_hu:
            return product
        if kind not in self._unstemmed:
            self._unstemmed[kind] = UnstemmedBm25Index.from_records(self._records_of(kind))
        return LexicalIndexes(hu=self._unstemmed[kind], en=product.en)
