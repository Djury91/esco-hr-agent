# T-05 – Fő állapot, nyomkövetés, útválasztók

| Mező | Érték |
|---|---|
| Fázis | F3 |
| Szelet | 1. szelet (végigfutó alapváltozat) |
| Méret | M |
| Típus | normál |
| Függ ettől | T-01, T-03, T-04 |
| Állapot | done |
| Ág | `feat/cs-02-jaro-vaz` |
| Design-hivatkozás | `docs/DESIGN.md` § 4.2, 4.3, 5.1, 13 (Hurok); ADR-001, ADR-011; `langgraph-patterns` skill |

## Cél

A fő gráf adatmodellje és az összes feltételes útvonal kész, tiszta függvényként, táblázatos tesztekkel.
A csomópontok nyomkövetése egységes. Ezzel a következő kártya (váz-csomópontok) már csak a csomópontok
törzsét írja.

## Hatókör

Módosítható fájlok:

- `src/esco_hr_agent/domain.py` (a közös adatmodellek; a `guards/`, `extraction/`, `tools/`, `graph/` és `api/` is ezt
  használja, ezért nem a `graph/`-ban van)
- `src/esco_hr_agent/graph/__init__.py`, `state.py` (`AgentState`, reducerek), `routers.py`, `checkpoint.py`
- `src/esco_hr_agent/rag/state.py`, `retrieval/base.py` (`QueryVariants`), `trace.py`, `llm/base.py`: csak a dataclass
  dekorátor cseréje (AC-11)
- `tests/graph/test_domain.py`, `test_state.py`, `test_routers.py`, `test_graph_trace.py`, `test_checkpoint.py`,
  `tests/support/graph_state.py`

Nem része a kártyának:

- A csomópontok törzse, a gráfépítés (T-06). A `Send`-es csomópont (T-19).

## Elfogadási kritériumok

- **AC-1:** `AgentState` (`TypedDict`) a DESIGN 5.1 minden mezőjével: `request`, `masked_message`,
  `masked_cvs`, `pii_report`, `input_status`, `plan`, `occupation_rag`, `selected_occupation`,
  `clarification`, `candidates`, `interview`, `approval`, `sent`, `answer`, `status`, `trace`,
  `rag_traces`, `errors`. A `status` értékei: `done`, `no_result`, `needs_input`, `unavailable`,
  `rejected`.
- **AC-2:** A modellek: `ChatRequest` (`message_ref`, `cv_ids`, `session_occupation_uri`, `confirmations`,
  `intent_hint`, `interview_options`, és két új, jelölt mező: `summary_requested: bool = False`,
  `reselect: bool = False`), `Plan` (`intent`, `job_title`, `target_candidate`, `constraints`,
  `subtasks`, `source`: `llm`/`hint`/`fallback`), `MaskedCv`, `PiiFinding` (típus,
  helyőrző, forrás; **érték nélkül**), `InputStatus`, `OccupationRef`, `Clarification`, `ErrorEvent`
  (`code`, `node`, `message`, `fatal`), `CandidateAssessment`, `SkillGapResult` (mezők a DESIGN 5.1
  szerint), `CandidateTask`, és az állapot többi értéktípusa. A pontos mezők az „Interfész” szakaszban.
- **AC-3:** `merge_candidates` reducer: `cv_id` szerint egyedi (azonos `cv_id`-nél a későbbi nyer),
  az eredmény az `alias` („A jelölt”, „B jelölt”, …) sorrendjében rendezett, vagyis feltöltési
  sorrendű; nincs rangsor. Az eredmény nem függ az érkezési sorrendtől.
- **AC-4:** A `trace`, `rag_traces`, `errors` mezők hozzáfűző reducerrel (`operator.add`).
- **AC-5:** A T-04 `traced` dekorátora (`esco_hr_agent.trace`) az `AgentState`-tel fordított gráfban is működik:
  két egymás utáni és két párhuzamos (`Send`) csomópont eseményei mind megvannak, csomópontonként pontosan egy, és
  minden esemény csak a saját ága LLM-hívásait tartalmazza.
- **AC-6:** A routerek tiszta függvények: `route_after_guard`, `route_after_plan`,
  `route_after_resolve`, `route_after_select`, `route_after_assess`, `route_after_prepare`,
  `route_after_approve`, és `candidate_sends(state, mode)` (egy `Send` CV-nként, a CV-k
  feltöltési sorrendjében). A DESIGN 4.3 táblázat **minden sora** egy tesztesetben szerepel.
- **AC-7 (negatív):** Végzetes hiba (`errors` bármelyik eleme `fatal`) után **minden** router `compose_answer`-t ad.
  `route_after_plan`: hiányzó `plan` vagy
  `out_of_scope` → `compose_answer`; hiányzó CV vagy munkakör a szándékhoz → `compose_answer`; a
  `plan.intent` engedélyezett halmazon kívüli értéke → `compose_answer` (biztonságos útvonal).
- **AC-8:** `cv_match` / `interview_prep` korábbi `session_occupation_uri`-val és új munkakörnév
  nélkül → `select_occupation`; új `job_title`-lel → `resolve_occupation`; `job_profile` mindig
  `resolve_occupation`. `request.reselect` (a „módosítom” gomb) mellett mindhárom szándék
  `resolve_occupation`: a választólistához új találatok kellenek, mert az új futás állapota üres. Az üres vagy csak
  szóközből álló `job_title` nem új munkakörnév. A hiányzó CV és a hiányzó munkakör (se `job_title`, se
  `session_occupation_uri`) `reselect` mellett is `compose_answer`.
- **AC-9:** `route_after_select`: „egyik sem” vagy `job_profile` → `compose_answer`;
  `cv_match`/`interview_prep` CV-vel → `assess_candidate` (fan-out); `interview_prep` CV nélkül →
  `prepare_interview`. `route_after_assess`: `interview_prep` → `prepare_interview`, egyébként
  `compose_answer`. `route_after_prepare`: nincs jelölt vagy nincs közös idő → `compose_answer`, van
  piszkozat → `approve_and_send`. `route_after_approve`: mindig `compose_answer`.
- **AC-10 (negatív):** A modell által javasolt `plan.intent` csak az engedélyezett halmazból jöhet
  (`job_profile`, `cv_match`, `cv_skills`, `interview_prep`, `out_of_scope`); a router nem fut le
  engedélyezetlen címkére.
- **AC-11 (checkpoint):** `checkpoint_serializer()` szigorú listával dolgozik: csak a `CHECKPOINT_TYPES` típusait tölti
  vissza. Egy minden mezőjében kitöltött `AgentState` és egy `CandidateTask` a mentés és a visszatöltés után **egyenlő** az
  eredetivel, a típusokkal együtt (a tuple tuple marad). Ezért az állapotba kerülő T-03/T-04 dataclassok
  (`LlmCallRecord`, `ServerError`, `TraceEvent`, `QueryVariants`, `RagHit`, `RagAttempt`, `RagTrace`, `RagResult`)
  `pydantic.dataclasses.dataclass`-ra váltanak, azonos mezőkkel.
- **AC-12 (negatív):** Egy teszt az `AgentState` és a `CandidateTask` mezőtípusait rekurzívan bejárja, és elbukik, ha egy
  ott használt saját típus kimaradt a `CHECKPOINT_TYPES`-ból (különben a LangGraph csak naplóz, és nyers szótárt ad
  vissza). Megszakítás és folytatás után az állapot ugyanaz, és a naplóban nincs „unregistered type” figyelmeztetés.
- **AC-13 (negatív, garancia):** `SkillGapResult` nem hozható létre lefedettséggel, amíg az `essential_pending` nem üres,
  és a lefedettség 0 és 1 közé esik. A `PiiFinding` csak `[FAJTA_n]` alakú helyőrzőt fogad el. A modellek hibaüzenete a
  kapott értéket nem tartalmazza (`hide_input_in_errors`), mert az személyes adat lehet.

## Tesztterv

| AC | Teszt fájl | Esetek | Mock / valódi modell |
|---|---|---|---|
| AC-1 | `tests/graph/test_state.py` | mezőlista; `status` literál | mock |
| AC-2 | `tests/graph/test_domain.py` | modellek alapértékei; `PiiFinding` nem fogad értéket | mock |
| AC-3 | `tests/graph/test_state.py` | fordított érkezési sorrend; duplikált `cv_id` | mock |
| AC-4 | `tests/graph/test_state.py` | két frissítés összefűzése | mock |
| AC-5 | `tests/graph/test_graph_trace.py` | egymás utáni és párhuzamos csomópontok a fordított gráfban; nincs keveredő hívásrekord | mock |
| AC-6 | `tests/graph/test_routers.py` | a 4.3 minden sora táblázatos teszttel; `Send`-ek sorrendje | mock |
| AC-7 | `tests/graph/test_routers.py` | fatal; out_of_scope; hiányzó CV; hiányzó munkakör; ismeretlen címke | mock |
| AC-8 | `tests/graph/test_routers.py` | session URI-val/nélkül; `reselect` mindhárom szándékkal | mock |
| AC-9 | `tests/graph/test_routers.py` | a select/assess/prepare/approve sorok | mock |
| AC-10 | `tests/graph/test_routers.py` | `intent="delete_all"` | mock |
| AC-11 | `tests/graph/test_checkpoint.py` | teljes állapot oda-vissza; `CandidateTask`; típusok | mock |
| AC-12 | `tests/graph/test_checkpoint.py` | bejárás; megszakítás és folytatás `InMemorySaver`-rel; napló | mock |
| AC-13 | `tests/graph/test_domain.py` | függő sor + lefedettség; −0,1 és 1,1; nyers érték helyőrzőként; hibaüzenet szövege | mock |

## Interfész (a tesztíró és az implementáló közös szerződése)

Minden modell befagyasztott Pydantic-modell (`frozen=True, extra="forbid", hide_input_in_errors=True`), a sorozatok tuple-ok.
A későbbi kártyák bővíthetik az itt megadott mezőket, de nem nevezhetik át.

```python
# esco_hr_agent/domain.py             (Verdict, RagHit, RagResult, RagTrace: rag.state; TraceEvent: trace)
Intent = Literal["job_profile", "cv_match", "cv_skills", "interview_prep", "out_of_scope"]
RunStatus = Literal["done", "no_result", "needs_input", "unavailable", "rejected"]
MAX_CANDIDATES = 5
def candidate_alias(position: int) -> str          # 0 → „A jelölt”, 4 → „E jelölt”; más: ValueError

class Confirmation: cv_id: str; occupation_uri: str; skill_uri: str; decision: Literal["has", "has_not"]; line: int | None = None
class InterviewOptions: interviewers: tuple[str, ...] = (); duration_min: int = 60; highlighted: tuple[str, ...] = ()
class ChatRequest:
    message_ref: str; cv_ids: tuple[str, ...] = (); session_occupation_uri: str | None = None
    confirmations: tuple[Confirmation, ...] = (); intent_hint: Intent | None = None
    interview_options: InterviewOptions | None = None; summary_requested: bool = False; reselect: bool = False

class InputStatus: status: Literal["ok", "rejected"]; reason: str | None = None       # magyar szöveg, tartalom nélkül
class PiiFinding: kind: PiiKind; placeholder: str; source: str     # source: "message" vagy "cv:<cv_id>"
    # PiiKind = Literal["NÉV", "EMAIL", "TEL", "CÍM", "SZÜLDÁT", "ÉLETKOR", "TAJ", "ADÓ", "SZIG", "URL"]
class MaskedCv:
    cv_id: str; lines: dict[int, str]; sha256: str; injection_lines: tuple[int, ...] = (); header_lines: tuple[int, ...] = ()
    pii_counts: dict[str, int] = {}; char_count: int = 0
    text (property): a sorok sorszám szerint, "\n"-nel összefűzve

class SchedulingConstraints:     # amit a modell kiolvasott; a kód a T-32-ben ellenőrzi
    weekday: Literal["monday", …, "sunday"] | None = None; part_of_day: Literal["morning", "afternoon"] | None = None
    week: Literal["this_week", "next_week"] | None = None
class Plan:
    intent: Intent; job_title: str | None = None; target_candidate: str | None = None
    constraints: SchedulingConstraints | None = None; subtasks: tuple[str, ...] = (); source: Literal["llm", "hint", "fallback"]

class OccupationRef: uri: str; label: str; lang: str; isco_code: str; essential_skills: tuple[str, ...] = (); optional_skills: tuple[str, ...] = ()
class OccupationOption: uri: str; label: str; lang: str; isco_code: str; summary: str
class Clarification: question: str; options: tuple[OccupationOption, ...]; choice: str | None = None    # URI vagy "none"

class Mention: line: int; text: str; hu_term: str; en_term: str; verdict: Verdict; candidates: tuple[RagHit, ...] = ()
class SkillRow:
    uri: str; label: str; lang: str; required: bool; state: Literal["confirmed", "pending", "not_found"]
    origin: Literal["exact", "user"] | None = None; evidence_lines: tuple[int, ...] = ()
class SkillGapResult:
    essential_matched, essential_pending, essential_not_found, optional_matched, optional_pending,
    optional_not_found: tuple[str, ...] = (); unknown_skills: tuple[str, ...] = (); essential_coverage: float | None = None
class CandidateAssessment:
    cv_id: str; alias: str; status: Literal["ok", "partial", "unreadable", "llm_error"]
    mentions: tuple[Mention, ...] = (); rows: tuple[SkillRow, ...] = (); unmatched: tuple[Mention, ...] = ()
    unread_lines: tuple[int, ...] = (); drops: dict[str, int] = {}; gap: SkillGapResult | None = None
class CandidateTask:
    cv_id: str; alias: str; cv: MaskedCv; mode: Literal["skills_only", "match"]
    occupation: OccupationRef | None = None; confirmations: tuple[Confirmation, ...] = ()

class Slot: start: datetime; end: datetime; participants: tuple[str, ...]
class InvitationDraft: draft_id: str; subject: str; body: str; recipient_placeholder: str; draft_hash: str
class InterviewQuestion: skill_uri: str; skill_label: str; question: str; source: Literal["llm", "template"]
class InterviewPack:
    candidate_alias: str; questions: tuple[InterviewQuestion, ...] = (); pending_count: int = 0; fallback_reason: str | None = None
    day_confirmation: str | None = None; slots: tuple[Slot, ...] = (); draft: InvitationDraft | None = None
class ApprovalDecision: decision: Literal["approve", "reject"]; draft_hash: str; edited_body: str | None = None
class SendReceipt: sent_at: datetime; outbox_id: str; draft_hash: str

class ComparisonRow: cv_id: str; alias: str; coverage: float; rank: int; tied: bool
class Comparison: rows: tuple[ComparisonRow, ...]
class AnswerSection: title: str; text: str
class Citation: number: int; text: str; uri: str | None = None
class Answer:
    text: str; sections: tuple[AnswerSection, ...] = (); citations: tuple[Citation, ...] = ()
    dropped: tuple[str, ...] = ()      # az elvetett mondatok oka; dropped_count (property) = len(dropped)
    comparison: Comparison | None = None
class ErrorEvent: code: str; node: str; message: str; fatal: bool

# esco_hr_agent/graph/state.py
def merge_candidates(left: list[CandidateAssessment], right: list[CandidateAssessment]) -> list[CandidateAssessment]
class AgentState(TypedDict, total=False): ...     # `request` Required; a többi mező hiányzik, amíg a csomópontja nem írta

# esco_hr_agent/graph/routers.py       minden router: (state: AgentState) -> str | list[Send]
def has_fatal_error(state: AgentState) -> bool
def candidate_sends(state: AgentState, mode: Literal["skills_only", "match"]) -> list[Send]

# esco_hr_agent/graph/checkpoint.py
CHECKPOINT_TYPES: tuple[type, ...]
def checkpoint_serializer() -> JsonPlusSerializer
```

- `candidate_sends`: `Send("assess_candidate", CandidateTask(...))` a `request.cv_ids` sorrendjében, ismételt azonosító
  egyszer. `match` módban a `selected_occupation`-nel, és csak az adott CV-re és foglalkozásra szóló megerősítésekkel;
  `skills_only` módban foglalkozás és megerősítés nélkül. Ha egy `cv_id`-hez nincs maszkolt CV, az `KeyError`: egy jelölt
  nem tűnhet el csendben (a `guard_input` ilyenkor már elutasította a kérést, T-15 AC-8). Az alias a különböző CV-ket
  számolja. `match` módban `selected_occupation` nélkül `ValueError`.
- Zárt hibázás: `input_status` nélkül a `route_after_guard`, `occupation_rag` nélkül a `route_after_resolve`, CV nélküli
  `cv_match`-nél a `route_after_select` is `compose_answer`-t ad.
- `PiiFinding`: a helyőrző fajtája egyezik a `kind`-dal; a `source` pontosan `message` vagy `cv:<cv_id>`, ahol az
  azonosító csak betűt (ékezet nélkül), számot, `-` és `_` jelet tartalmaz.
- `route_after_select`: ha nincs `selected_occupation` („egyik sem”), `compose_answer`.
- `route_after_prepare`: `approve_and_send` csak akkor, ha az `interview.draft` megvan.
- A router a tiltott `intent`-et `Plan.model_construct(...)`-tal kapja a tesztben: a modell maga már elutasítaná, a router
  ettől függetlenül is védett.
- `merge_candidates` nem módosítja a bemeneteit.

## Megjegyzések az implementálónak

- A router a DESIGN 4.3 tervezett célját adja vissza; hogy a 2. szelet csomópontjai a 1. szeletben még
  nem léteznek, a T-06 oldja meg, nem a router.
- Az `alias` képlete: az `n`-edik CV `„A jelölt”`, `„B jelölt”`, …; legfeljebb 5.
- A `Send` és a `Command` API-ját a telepített LangGraph 1.3.x forrásából ellenőrizd (a `langgraph-patterns`
  skill szerint), ne emlékezetből.
- A `ChatRequest` nem a nyers üzenetet viszi, hanem egy azonosítót (`message_ref`): a bemenet is bekerül a
  checkpointba, a nyers üzenet pedig nem kerülhet oda (DESIGN 5.1 utolsó bekezdés, 14.1). A nyers szöveget
  a `guard_input` olvassa ki a tárból, ugyanúgy, mint a CV-ket.
- `ChatRequest.confirmations` elemek listája, nem szótár: így JSON-ban is ugyanaz az alak (DESIGN 11.3, T-24).
- A `TraceEvent`, a `traced` és a `RagTrace` a T-04-ben készül el; itt csak használni kell őket.

## Napló

- 2026-12-13, tesztíró: megírtam a T-05 bukó tesztjeit (`tests/graph/` 5 fájl, 468 teszt, és a `tests/support/graph_state.py`; az AC-5 fájlja `test_graph_trace.py`, mert a `tests/unit/test_trace.py` mellé második `test_trace.py` nem fér). A régi tesztek zöldek (506), az újak a hiányzó `esco_hr_agent.domain` miatt buknak; egy kidobható megvalósításon (a repón kívül) mind zöld, mypy tiszta, és a 62 hibás változat mindegyikén elbuknak (első körben kettő túlélt, a tesztet kiegészítettem). Leggyengébb pont: a `compile` a LangGraph-ban magától felveszi a séma típusait a checkpointer listájára, ezért a megszakítás-folytatás teszt egymagában nem veszi észre egy hiányzó `CHECKPOINT_TYPES` elemet; azt a közvetlen szerializáló teszt és a típusbejárás (AC-12) fogja meg. A nyitott pontok (üres munkakörnév, `reselect` munkakör nélkül, hiányzó `input_status`, ismételt `cv_id` utáni alias, a helyőrző fajtája és `kind` egyezése) a tesztelő jelentésében vannak, döntésre várnak.
- 2026-12-13, vezénylő: a tesztíró 9 nyitott pontját a javaslata szerint eldöntöttem (mind a zártabb hibázás felé), a kártyába írtam, és a hozzájuk tartozó teszteket pontosítottam.
- 2026-12-13, implementáló: elkészült a `domain.py`, a `graph/` (állapot, routerek, szigorú checkpoint-lista) és a nyolc típus dekorátorcseréje; a 478 új teszt és a teljes `poe check` zöld, a teszteken csak az importsorrend változott. A `route_after_approve` nem ellenőrzi a végzetes hibát, mert úgyis `compose_answer`-t ad (halott ág lenne). Leggyengébb pont: a `frozen` csak sekély, a `MaskedCv.lines` és a `drops` szótára módosítható marad; javítás: `MappingProxyType`-os mező vagy egy csak olvasható szótártípus egy későbbi kártyában.
- 2026-12-13, vezénylő: a kódot átnéztem, a `poe check` zöld (985 teszt). A `rag/__init__.py` már nem tölti be a gráfépítőt, így a `domain` LangGraph nélkül importálható (teszt őrzi). Elfogadott korlát: a befagyasztott modellek szótármezői (`MaskedCv.lines`, `drops`) elvben módosíthatók; a csomópontok nem írják a bemenetüket (`langgraph-patterns`).
- 2026-12-13, vezénylő: a csomag átnézése rendben találta: az állapot minden útvonalon azonosan jön vissza a checkpointból, és végzetes hibánál minden útválasztó a válaszhoz megy.
- 2026-12-14, vezénylő: a `ChatRequest.summary_requested` mezőt a Q107 törölte (a modell nem ír a jelöltek összevetéséről).
