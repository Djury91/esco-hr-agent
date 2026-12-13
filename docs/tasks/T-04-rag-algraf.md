# T-04 – RAG-algráf: `formulate_query`, `hybrid_retrieve`, `grade`, `search_esco`

| Mező | Érték |
|---|---|
| Fázis | F3 |
| Szelet | 1. szelet (végigfutó alapváltozat) |
| Méret | M |
| Típus | normál |
| Függ ettől | T-01, T-02, T-03 |
| Állapot | new |
| Ág | `feat/t-04-rag-algraf` |
| Design-hivatkozás | `docs/DESIGN.md` § 5.2, 6.1, 7 (`search_esco`), 8.1 (`rewrite_query.v1`), 13; ADR-006 |

## Cél

Van egy külön lefordított, javító (Corrective RAG) algráf, amely egy `Retriever` mögött keres, és
determinisztikus kóddal minősít (`exact` / `ambiguous` / `insufficient`). A fő gráf a
`search_esco(...)` függvényen át hívja. Itt még hamis keresővel dolgozunk; a valódi a T-10–T-12-ben jön.

## Hatókör

Módosítható fájlok:

- `src/esco_hr_agent/retrieval/__init__.py`, `base.py` (`Retriever` protokoll, `Hit`,
  `RetrievalOutput`, `QueryVariants`, `ToolUnavailable`)
- `src/esco_hr_agent/rag/__init__.py`, `state.py`, `nodes.py`, `graph.py`, `search.py`
- `src/esco_hr_agent/prompts/rewrite_query.v1.md`
- `src/esco_hr_agent/trace.py` (`TraceEvent`, `traced`; eddig T-05 volt), `tests/unit/test_trace.py`
- `src/esco_hr_agent/llm/base.py` és `tests/llm/test_client.py` (csak a `recording_calls` egymásba ágyazása)
- `src/esco_hr_agent/esco/catalogue.py`, `tests/unit/test_catalogue.py` (csak a `preferred_only`)
- `tests/rag/test_grade.py`, `tests/rag/test_graph.py`, `tests/rag/test_search.py`,
  `tests/support/fakes.py` (`FakeRetriever`)

Nem része a kártyának:

- A valódi BM25, beágyazó, Qdrant (T-10–T-12). A Qdrant nélküli `degraded` viselkedés (T-35).
- Az LLM-es minősítő (DESIGN 19.2: nem kap kártyát).

## Elfogadási kritériumok

- **AC-1:** `RagState` a DESIGN 5.2 mezőivel (`query`, `kind`, `filter_uris`, `max_attempts`,
  `current_query`, `queries_tried`, `attempts`, `candidates`, `degraded`, `verdict`, `result`,
  `trace`); a hozzáfűző mezők reducerrel.
- **AC-2:** `formulate_query` az első kísérletnél determinisztikus (kisbetűsítés, írásjelek
  elhagyása), nem hív LLM-et. Foglalkozásnál `raw = hu = en` ugyanaz a szöveg. Készségnél `hu` =
  `hu_term`, `en` = `en_term`.
- **AC-3:** `grade` sorrendje: (1) `exact`; (2) `insufficient`, ha a fúzionált első találat
  `dense_cos < tau_low`; (3) különben `ambiguous` az első 5 jelölttel. A `tau_low`: foglalkozás
  0,856, készség 0,851, készség `filter_uris` mellett 0,835 (DESIGN 6.1; `Settings.rag`).
- **AC-4:** `exact` csak akkor, ha a `raw`/`hu`/`en` és a megadott `exact_terms` normalizált alakjai
  (katalógus `exact_matches`) **pontosan egy** fogalomra mutatnak: foglalkozásnál csak az elsődleges címkéket
  nézve (STATUS Q95), készségnél minden címkét (és `filter_uris` esetén az a szűrt
  halmazban van). Az egyező fogalom a találati lista első helyére kerül.
- **AC-5 (negatív):** Ha egy címke két fogalomé, vagy a változatok más-más fogalomra mutatnak, az
  ítélet `ambiguous`, nem `exact`. Foglalkozásnál a csak mellékcímkével egyező szó is `ambiguous`. Ilyenkor az
  egyező fogalmak állnak a jelöltek elején (előbb az elsődleges címkével egyezők, azon belül a fúzionált sorrend,
  a listában nem szereplők utánuk URI szerint), a `tau_low`-tól függetlenül, és nincs újrafogalmazás.
- **AC-6 (negatív):** `insufficient` esetén a `RagResult.hits` üres („a gyenge találatok nélkül”),
  de a `rag_traces`-be a kipróbált találatok bekerülnek.
- **AC-7:** `insufficient` és `attempts < max_attempts` esetén új `formulate_query` jön: egy
  `rewrite_query.v1` LLM-hívás (`num_predict=80`, kimenet `{"terms_hu": [...], "terms_en": [...]}`,
  a sikertelen találatok címkéi a promptban). Foglalkozásnál `max_attempts=2`, készségnél 1
  (készségnél soha nincs LLM-hívás).
- **AC-8 (negatív, hurok):** A gráf `max_attempts` kísérlet után mindig leáll: foglalkozásnál pontosan
  2 keresés és legfeljebb 1 LLM-hívás, készségnél 1 keresés és 0 LLM-hívás, akkor is, ha a kereső
  minden kísérletre `insufficient` találatot ad.
- **AC-9:** `search_esco(query, kind, filter_uris=None, *, exact_terms=(), en_query=None) ->
  RagResult` az algráfot hívja; `RagResult`: `verdict`, `hits` (legfeljebb 5: `uri`, `label`,
  `cos`, `lang`), `degraded`, `exact_label` (csak `exact`-nál), `attempts`, `trace` (a kipróbált lekérdezések és
  találatok, AC-6).
- **AC-10:** `Hit.dense_cos` minden, a kereső által adott találatnál megvan, kivéve a katalógusból
  az előre emelt, címkével egyező fogalmat, ha az nincs a fúzionált listában.
- **AC-11 (negatív):** Ha a kereső `ToolUnavailable`-t dob, a hiba felszínre jön (a hívó node fatal
  hibát ír); nincs néma üres eredmény.
- **AC-12:** Az algráf minden csomópontja egy `TraceEvent`-et fűz a `trace`-hez; az `LlmCallRecord`-ok
  a `call_log`-ból kerülnek bele (T-03).
- **AC-13:** A katalógus `exact_matches` metódusa (T-02) `preferred_only: bool = False` kulcsszavas paramétert
  kap, a címketábla új oszlopából; `True` esetén csak az elsődleges magyar és angol címkék számítanak. Az
  alapértelmezett viselkedés nem változik.
- **AC-14 (negatív):** A modell átfogalmazott szavai csak a keresésbe mennek. Címkeegyezést (`exact`, és a lista
  elejére emelt fogalmakat) csak az eredeti bemenet adhat (`query`, `en_query`, `exact_terms`): ha az átfogalmazás
  véletlenül egy elsődleges címke, az ítélet legfeljebb `ambiguous`.
- **AC-15:** `traced("csomópont")` dekorátor (`trace.py`): egy aszinkron csomópontfüggvény részleges
  állapotfrissítéséhez pontosan egy `TraceEvent`-et ad a `trace` listában (`node`, `started_at`, `ended_at`,
  `elapsed_ms`, `llm_calls`). Kivételnél nem nyel el hibát, és a függvény által visszaadott szótárt nem módosítja.
- **AC-16:** A `recording_calls` egymásba ágyazható: a belső napló rekordjai kilépéskor (hibánál is) a külsőbe is
  bekerülnek. Így a fő gráf csomópontjának eseménye az algráf LLM-hívását is tartalmazza, párhuzamos ágak között
  viszont nincs keveredés.
- **AC-17 (negatív):** Az átfogalmazás hibája: `LlmUnavailable` továbbmegy a hívóhoz; `LlmInvalidOutput` és
  `LlmContextOverflow` esetén az ítélet `insufficient`, új keresés nélkül. Üres (csak írásjelből álló) lekérdezés
  `insufficient`, keresés és LLM-hívás nélkül.

## Tesztterv

| AC | Teszt fájl | Esetek | Mock / valódi modell |
|---|---|---|---|
| AC-1 | `tests/rag/test_graph.py` | mezők; reducer | mock |
| AC-2 | `tests/rag/test_graph.py` | foglalkozás és készség első kísérlet; 0 LLM-hívás | mock |
| AC-3 | `tests/rag/test_grade.py` | cos 0,857/0,855 foglalkozás; 0,852/0,850 készség; 0,836/0,834 szűrt | mock |
| AC-4 | `tests/rag/test_grade.py` | pontos címke; szűrt halmazon kívüli egyezés → nem `exact` | mock |
| AC-5 | `tests/rag/test_grade.py` | kétféle fogalom ugyanarra a címkére; változatok eltérő fogalmakra; „pénztáros” (egynek elsődleges, másiknak mellékcímke) → `exact`; csak mellékcímke („felszolgáló”) → `ambiguous`, az első helyen; küszöb alatti koszinusszal is | mock |
| AC-6 | `tests/rag/test_search.py` | `insufficient` eredmény `hits == []`; trace tartalmazza | mock |
| AC-7 | `tests/rag/test_graph.py` | újrafogalmazás után sikeres; a prompt tartalmazza a sikertelen címkéket | mock |
| AC-8 | `tests/rag/test_graph.py` | mindig `insufficient` kereső: hívásszámok foglalkozásra és készségre | mock |
| AC-9 | `tests/rag/test_search.py` | a visszaadott alak; legfeljebb 5 találat | mock |
| AC-10 | `tests/rag/test_search.py` | `exact` fogalom nincs a kereső listájában | mock |
| AC-11 | `tests/rag/test_search.py` | `FakeRetriever` `ToolUnavailable`-t dob | mock |
| AC-12 | `tests/rag/test_graph.py` | trace-események száma és hívásrekordok | mock |
| AC-13 | `tests/unit/test_catalogue.py` | „pénztáros” két URI, illetve csak elsődlegessel egy | mock |
| AC-14 | `tests/rag/test_graph.py` | az átfogalmazás egy elsődleges címke | mock |
| AC-15 | `tests/unit/test_trace.py` | egy esemény; meglévő `trace` mellett; kivétel; hívásrekordok | mock |
| AC-16 | `tests/llm/test_client.py` | beágyazás; hibánál; két párhuzamos ág | mock |
| AC-17 | `tests/rag/test_graph.py` | három hiba; üres lekérdezés | mock |

Fixture: T-02 mini-katalógus; `FakeRetriever(scripted={szöveg: RetrievalOutput})` a
`tests/support/fakes.py`-ban; `MockBackend` a `rewrite_query.v1`-hez.

## Interfész (a tesztíró és az implementáló közös szerződése)

```python
# esco_hr_agent/trace.py
@dataclass(frozen=True, slots=True)
class TraceEvent:
    node: str; started_at: datetime; ended_at: datetime   # UTC, időzónával
    elapsed_ms: int; llm_calls: tuple[LlmCallRecord, ...] = ()
def traced(node: str)   # dekorátor: async (state) -> dict  →  async (state) -> dict, plusz egy esemény

# esco_hr_agent/retrieval/base.py          (Kind: esco_hr_agent.esco.models)
@dataclass(frozen=True, slots=True) class QueryVariants: raw: str; hu: str; en: str
@dataclass(frozen=True, slots=True) class Hit:
    uri: str; rrf_score: float; dense_cos: float | None
    rank_bm25_hu: int | None = None; rank_bm25_en: int | None = None; rank_dense: int | None = None   # 1-től
@dataclass(frozen=True, slots=True) class RetrievalOutput: hits: tuple[Hit, ...]; degraded: bool = False
class ToolUnavailable(Exception): __init__(self, tool: str, reason: str)   # .tool, .reason
class Retriever(Protocol):
    async def retrieve(self, variants: QueryVariants, kind: Kind,
                       filter_uris: Collection[str] | None, limit: int) -> RetrievalOutput: ...

# esco_hr_agent/rag/state.py
Verdict = Literal["exact", "ambiguous", "insufficient"]
@dataclass(frozen=True, slots=True) class RagHit: uri: str; label: str; lang: str; cos: float | None
@dataclass(frozen=True, slots=True) class RagAttempt: query: QueryVariants; hits: tuple[RagHit, ...]
@dataclass(frozen=True, slots=True) class RagTrace:
    query: str; kind: Kind; verdict: Verdict; attempts: tuple[RagAttempt, ...]; events: tuple[TraceEvent, ...]
@dataclass(frozen=True, slots=True) class RagResult:
    verdict: Verdict; hits: tuple[RagHit, ...]; degraded: bool; exact_label: str | None; attempts: int
    trace: RagTrace
class RagState(TypedDict): ...                              # DESIGN 5.2, plusz `exact_terms`, `en_query`

# esco_hr_agent/rag/nodes.py
@dataclass(frozen=True, slots=True) class Grade: verdict: Verdict; hits: tuple[Hit, ...]; exact_uri: str | None
def grade(*, kind: Kind, hits: Sequence[Hit], preferred: frozenset[str], labelled: frozenset[str],
          tau_low: float, offered: int) -> Grade
    # preferred: az elsődleges címkével egyező fogalmak; labelled: a bármelyik címkével egyezők (a szűrés után)
def tau_low_for(kind: Kind, filtered: bool, rag: RagConstants) -> float

# esco_hr_agent/rag/search.py
class SearchEsco(Protocol):
    async def __call__(self, query: str, kind: Kind, filter_uris: Collection[str] | None = None, *,
                       exact_terms: Sequence[str] = (), en_query: str | None = None) -> RagResult: ...
def make_search_esco(*, retriever: Retriever, catalogue: Catalogue, llm: LLMClient, rag: RagConstants) -> SearchEsco

# tests/support/fakes.py
class UnscriptedQuery(Exception)
class FakeRetriever:
    def __init__(self, scripted: Mapping[str, RetrievalOutput | Exception], *,
                 default: RetrievalOutput | Exception | None = None)   # kulcs: `variants.hu`
    calls: list[tuple[QueryVariants, Kind, frozenset[str] | None, int]]
```

- A `grade` a címkeegyezés nélkül előre nem emelt találatok sorrendjét megtartja; a listában nem szereplő, címkével
  egyező fogalom `Hit(uri, 0.0, None)` alakban kerül be. `dense_cos is None` az első találatnál, címkeegyezés
  nélkül: `insufficient` (zárt hibázás; a T-35 módosítja).
- `exact` ítéletnél is fut a keresés, mert a felület az alternatívákat is mutatja.
- Az átfogalmazó hívás: `system` a `rewrite_query.v1` szövege, `user`: `<query>…</query>` és
  `<failed_hits>…</failed_hits>` (soronként egy címke).
- Az algráf `checkpointer=False`-szal fordul: különben a fő gráfból hívva örökölné annak checkpointerét, és egy
  csomóponton belüli több hívás ütközne.

## Megjegyzések az implementálónak

- Kiindulás (másolni): `spikes/reverse-matching/m1_common.py` (`SkillSearch`, `grade`, `Hit`,
  `SearchResult`, `nlabel`); `spikes/llm-hu-quality/fixtures/prompts/rewrite_query.v1.md` a prompthoz.
- `Retriever.retrieve(variants: QueryVariants, kind, filter_uris, limit) -> RetrievalOutput`
  (`hits`, `degraded`). A `Hit`: `uri`, `rrf_score`, `dense_cos | None`, a három lista rangja.
- Pontosítás: a DESIGN `search_esco(query, kind, filter_uris)` aláírása nem elég: a pontos egyezést a
  `job_title`-re (foglalkozás) és a `(hu_term, en_term)`-re (készség) kell nézni, az angol lista az
  `en_term`-et kapja. Ezért a két extra paraméter (`exact_terms`, `en_query`; P2).
- Pontosítás: újrapróbálásnál `hu = " ".join(terms_hu)`, `en = " ".join(terms_en)`, `raw` változatlan; a
  sűrű és a BM25-hu lista a `hu`-t, a BM25-en az `en`-t kapja.
- A `tau_low` kiválasztása: `kind == "skill"` és `filter_uris` megadva → 0,835.
- A `grade` tiszta függvény, külön tesztelhető. A `degraded` mező itt mindig `False` (T-35).

## Napló

- (üres)
