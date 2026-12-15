# T-33 – `prepare_interview`, `approve_and_send`, az `interview_prep` útvonal

| Mező | Érték |
|---|---|
| Fázis | F3 |
| Szelet | 2. szelet (interjú és jóváhagyás) |
| Méret | M |
| Típus | normál |
| Függ ettől | T-19, T-21, T-23, T-30, T-31, T-32 |
| Állapot | implemented (A és B lépés) |
| Ág | `feat/t-33-interju-es-jovahagyas` |
| Design-hivatkozás | `docs/DESIGN.md` § 4.2 (6., 7.), 4.3, 5.1 (`interview`, `approval`, `sent`), 8.4, 9.1, 13 (Jóváhagyás nélküli küldés), 11.1 (`/v1/outbox`); ADR-010; `langgraph-patterns` skill |

## Cél

Az `interview_prep` útvonal végigfut: kérdések, közös időpont, meghívó-piszkozat, emberi jóváhagyás
(`interrupt`), és csak jóváhagyás után küldés. Teszt bizonyítja, hogy jóváhagyás nélkül egyetlen útvonalon sem
megy ki levél.

## Hatókör

Módosítható fájlok:

- `src/esco_hr_agent/graph/nodes/prepare.py`, `graph/nodes/approve.py`, `graph/nodes/plan.py` (megkötés-összevetés
  bekötése), `graph/nodes/compose.py` (interjú-szakasz), `graph/build.py` (`features` + `interview_prep`)
- `src/esco_hr_agent/llm/demo_mock.py`, `tools/registry.py` (bővítés)
- `src/esco_hr_agent/api/routes_runs.py` (`approval` folytatás érvényesítése), `api/routes_outbox.py`
  (`GET /v1/outbox`)
- `tests/graph/test_prepare_node.py`, `tests/graph/test_approve_node.py`, `tests/graph/test_interview_e2e.py`,
  `tests/graph/test_never_send_without_approval.py`, `tests/api/test_approval_resume.py`, `tests/api/test_outbox_endpoint.py`

Nem része a kártyának:

- A jóváhagyási lap felülete (T-36). A `cv_skills` bekötése (T-34).

## Elfogadási kritériumok

- **AC-1:** `prepare_interview` (1 LLM-hívás: `interview_questions.v1`): kérdések a T-32 szabályaival, a
  kért nap ellenőrzése (T-32 `resolve_constraints`), közös időpont (T-30 `find_interview_slots`) a kiválasztott
  naptárakból, piszkozat (T-31 `draft_invitation`) a legelső időpontra; az `InterviewPack` kitöltve: célzott
  jelölt (alias), kérdések és forrásuk, a visszaigazolt nap szövege, időpontok, piszkozat és `draft_hash`.
- **AC-2:** Az `interview_prep` útvonal 1 CV-vel: `plan` → `resolve_occupation` → `select_occupation` →
  `assess_candidate` → `prepare_interview` → `approve_and_send` → `compose_answer` (a hívásszám a DESIGN 9.1
  szerint: alap 4, azaz `plan`, kinyerés + folytatás, kérdések; részletes CV-nél +1 folytatás, Q104).
- **AC-3:** CV nélkül (`interview_prep`): `select_occupation` után közvetlen `prepare_interview`: a kérdések a
  foglalkozás kötelező készségeire (2 hívás: `plan`, kérdések); nincs jelölt, ezért az alias „jelölt” helyőrző.
- **AC-4:** `approve_and_send`: az `interrupt()` előtti rész olcsó, determinisztikus, mellékhatásmentes; az
  interrupt payload: a piszkozat szerkeszthető szövege, `draft_hash`, a visszaigazolt nap szövege, az időpontok.
- **AC-5:** Folytatás `{"decision": "approve", "draft_hash": <aktuális>, "edited_body": null}` értékkel:
  a küldés az `interrupt()` **visszatérése után** történik, a piszkozat hash-ével idempotensen (T-31); az
  `approval` és a `sent` kitöltve; a válasz a nyugtát mondja.
- **AC-6:** Szerkesztett törzs: az `edited_body` esetén a csomópont újraszámolja a hash-t, és az új hash-sel
  küld (T-31 AC-7).
- **AC-7 (negatív, kapu):** `reject` → nincs küldés, az outbox üres, a válasz „A meghívót nem küldtem el.”.
  Érvénytelen alak vagy eltérő `draft_hash` → az API 422-t ad, a futás szünetel tovább, az outbox üres.
- **AC-8 (negatív, a legfontosabb):** `test_never_send_without_approval.py`: minden útvonalon, amely elér az
  `approve_and_send`-ig (1 CV, CV nélkül, több CV, hibás jelölt), a `send_invitation` hívásszáma jóváhagyás
  nélkül **0**; folytatás nélküli futás befejezetlen marad, az outbox üres; a `send_invitation` mock-ja
  `ApprovalRequired`-et dob, ha a csomópont megkerülné a kaput.
- **AC-9 (negatív):** Nincs értékelhető jelölt (`llm_error`, `unreadable`) → `prepare_interview` →
  `compose_answer` (nincs `approve_and_send`), a válasz megmondja, miért.
- **AC-10 (negatív):** Nincs közös időpont (`find_interview_slots` üres) → `compose_answer`, a válasz megmondja,
  hogy nincs közös idő, és nem készül piszkozat.
- **AC-11:** Folytatáskor a megszakított csomópont az elejéről fut újra (S2): az `interrupt()` előtti részben
  nincs LLM-hívás és nincs mellékhatás; a teszt a folytatás után a hívásnaplóban ellenőrzi, hogy a kérdések
  generálása **nem** ismétlődött.
- **AC-12:** A megkötés-visszaigazolás („Így értettem: jövő hét kedd, 2026. december 22.”) a válaszban és a
  jóváhagyási payloadban is szerepel; az `interview_prep` megkötést csak ennél a szándéknál őrzi meg a `plan`.
- **AC-13:** `GET /v1/outbox` a „kiküldött” meghívókat adja (a címzett valódi adata nélkül a válaszban: csak a
  helyőrző, tárgy, időpont, nyugta); üres, amíg nincs jóváhagyás.
- **AC-14:** A `plan.subtasks` (T-06) megfelel az `interview_prep` nyomkövetésének, hiányzó munkakörnél is (csak
  `válasz`, mint a T-19 AC-13-ban). A `features` kiegészül
  `interview_prep`-pel; a „nem érhető el” ág már csak a `cv_skills`-re
  érvényes (T-34 előtt).
- **AC-15:** A `DemoMockBackend` (T-25) kap egy szabályt az `interview_questions.v1`-re, és az `interview_prep` útvonal
  mock módban szkript nélkül végigfut a jóváhagyásig. A `langchain_tools` (T-24) kiegészül: `find_interview_slots`,
  `draft_invitation`, `send_invitation` (az utóbbi itt is jóváhagyást kér).

## Tesztterv

| AC | Teszt fájl | Esetek | Mock / valódi modell |
|---|---|---|---|
| AC-1 | `tests/graph/test_prepare_node.py` | `InterviewPack` mezői | mock |
| AC-2 | `tests/graph/test_interview_e2e.py` | teljes útvonal; hívásszám | mock |
| AC-3 | `tests/graph/test_interview_e2e.py` | CV nélkül | mock |
| AC-4 | `tests/graph/test_approve_node.py` | payload; az interrupt előtti kód tiszta | mock |
| AC-5 | `tests/graph/test_approve_node.py` | `approve` → küldés | mock |
| AC-6 | `tests/graph/test_approve_node.py` | szerkesztett törzs | mock |
| AC-7 | `tests/graph/test_approve_node.py`, `tests/api/test_approval_resume.py` | reject; hibás alak 422; eltérő hash 422 | mock |
| AC-8 | `tests/graph/test_never_send_without_approval.py` | minden útvonal; megkerülési kísérlet | mock |
| AC-9 | `tests/graph/test_interview_e2e.py` | hibás jelölt | mock |
| AC-10 | `tests/graph/test_interview_e2e.py` | nincs közös idő | mock |
| AC-11 | `tests/graph/test_approve_node.py` | újrafutás: nincs ismételt LLM-hívás | mock |
| AC-12 | `tests/graph/test_interview_e2e.py` | visszaigazolás a válaszban és a payloadban | mock |
| AC-13 | `tests/api/test_outbox_endpoint.py` | üres; jóváhagyás után egy bejegyzés | mock |
| AC-14 | `tests/graph/test_interview_e2e.py` | `cv_skills` még `unavailable` | mock |
| AC-15 | `tests/graph/test_interview_e2e.py`, `tests/tools/test_registry.py` | végigfutás demo mockkal; `send_invitation` jóváhagyás nélkül → `ApprovalRequired` | mock |

Fixture: T-30 naptárak, T-25 demo CV-k vagy a T-15 kis CV-k, rögzített `today = 2026-12-14`.

## Megjegyzések az implementálónak

- A folytatási értéket (döntés, hash) az `interrupt(…, response_schema=…)` ellenőrzi, a `graph/nodes/select.py` mintájára:
  az `interrupt()` után dobott hiba minden későbbi folytatást elrontana (DESIGN 4.3).
- A jóváhagyás `interrupt` payloadjának és a folytatási értéknek az alakja a DESIGN 4.3 szerinti:
  `{"decision": "approve" | "reject", "draft_hash": …, "edited_body": …}`.
- A küldés a nyers címzettet a CV-tárból oldja fel (`resolve_contact`, T-22); a csomópont az állapotba soha
  nem írja be.
- Az S2 mérés (`spikes/langgraph-semantics/`) mintája az interrupt-újrafutásra; a pontos API a telepített
  LangGraph 1.3.x-ben ellenőrizendő.
- A `compose_answer` interjú-szakasza sablonból készül (nincs összefoglaló az `interview_prep`-nél, DESIGN 9.1).
- A T-23-ból: a `resume` törzse elfogadja az `approval` értéket, de a végpont egyelőre 422 `not_supported`-tal válaszol (`api/routes_runs.py` `_resume_value`). Ez a kártya köti be: a `draft_hash` és a döntés ellenőrzése a folytatás **előtt** fut, hogy elutasított érték ne kerüljön a checkpointba (minta: a `clarify` ága és a `test_resume.py` AC-6 tesztje).
- A T-30-ból: `find_interview_slots(calendars, window, duration_min, buffer_min, constraint, holidays)`; az ablak
  `default_window(now)` (holnap 00:00-tól 14 nap), a naptárakat a `load_calendar(path)` adja (`data/synthetic/calendars/`). A
  `CalendarError` végzetes hiba, nem „nincs közös idő”. Az üres naptárlista `ValueError`: ha a felhasználó nem választott
  interjúztatót, mindhárom naptár számít. A `duration_min` határát (15–240 perc) az API-n kell ellenőrizni, mert a nem pozitív érték a
  keresőben kivétel. Az áthelyezett munka- és pihenőnapok ismert korlát.
- A T-32-ből: a megkötés a nyers javaslatból és az üzenetből készül (`resolve_constraints(…, intent=…)`), gombnál javaslat nélkül; a
  `plan` ma eldobja a `constraints` mezőt, ezt itt kell bekötni. A `not_used` része a visszaigazolásnak.
- A T-31 átnézéséből: (1) `OutboxBusyError` (a fájl 10 másodpercig zárt volt): semmi nem íródott be, a válasz „A meghívót most nem tudtam elküldeni, próbálja újra.”, és
  ugyanaz a jóváhagyás újra beküldhető. (2) A `with_body` `ValueError`-t ad üres törzsre és nem kódolható karakterre is (magányos surrogate): ebből 422 legyen,
  a hibaszövegben a levél nélkül. (3) Az interjúztatók számát az API korlátozza (legfeljebb 5). (4) Egy teszt két külön **folyamatból** küldi ugyanazt a jóváhagyott
  piszkozatot: egy bejegyzés, két azonos nyugta (a T-31 csak szálakkal próbálta).
- A T-31-ből: a `draft_id` a futás szálából és a `cv_id`-ből áll, hogy két munkamenet piszkozata soha ne kapjon azonos hash-t. Szerkesztett
  törzsnél a csomópont előbb a **látott** piszkozat hash-ét veti össze a döntéssel, aztán `with_body`, és az új hash-sel küld.
  `NoRecipient` esetén a válasz: „A meghívót nem küldtem el: a CV-ben nincs e-mail-cím.”, a jóváhagyott szöveg megjelenik, hogy
  másolható legyen. CV nélküli útvonalon nincs kinek küldeni: kérdések és időpontok készülnek, piszkozat és jóváhagyás nem (ez
  felülírja az AC-8 „CV nélkül” esetét: ott az a bizonyítandó, hogy az outbox üres és nincs megszakítás).
- A munkamenet törlése és lejárata hívja az `Outbox.forget_candidates`-t (`api/sessions.py`); a hatókör ezzel bővül.
- A T-31-ből: a munkamenet törlésének sorrendje: a futás leállítása és megvárása, utána `Outbox.forget_candidates`, különben egy éppen futó küldés a törlés
  után írná be a címet. A szerkesztett törzs hosszát az API korlátozza. Teszt kell arra, hogy a nyers cím a checkpoint fájljában sincs benne.
- A T-32-ből: a `confirmation_text` a fel nem használt részeket is felsorolja, ezt akkor is ki kell írni, ha nincs nap, napszak és hét („kedden este” kérésnél
  is nappali időpontok jönnek). A `mismatch` és a `replaced` a nyomkövetésbe kerül, a `fallback_reason` a válasz megjegyzésébe.

## Pontosítások (a kész kódhoz igazítva, 2026-12-14)

Az alábbiak felülírják a fenti AC-k érintett részeit. A kártya két lépésben készül, ugyanazzal a tesztkészlettel: **A) gráf** (`tests/graph`), **B) API** (`tests/api`,
`tests/tools/test_registry.py`).

**Kihez szól az interjú (Q118)**

- Egy interjú egy jelöltről szól. Egy CV-nél ő az. Több CV-nél az, akit az üzenet megnevez; ezt **kód olvassa ki** egy zárt szólistával (`graph/candidate_ref.py`): „B jelölt”,
  „a második jelölt / önéletrajz”, „2. jelölt”, „cv-2”, ragozva is. A modell `target_candidate` értéke csak összevetés: ha az üzenetben nincs ilyen szó, kiesik.
- A függvény: `candidate_positions(message: str) -> tuple[int, ...]`, a megnevezett jelöltek sorszáma 1-től, ismétlés nélkül, az üzenet sorrendjében; a CV-k számát nem ismeri. A `plan`
  akkor fogadja el, ha pontosan egy sorszám van, és van ilyen CV; egyetlen feltöltött CV-nél a sorszám nem számít. Teszt: `tests/graph/test_candidate_ref.py`.
- Több CV és nincs megnevezett jelölt (vagy kettő is van): `needs_input`, keresés és kinyerés nélkül: „Melyik jelölttel készüljön az interjú? Írd meg például így: a B jelölttel.”
  Így nem fut percekig tartó kinyerés olyan CV-n, amelyre nincs szükség.
- A `plan` a feloldott azonosítót írja a `Plan.target_candidate` mezőbe (egy CV-nél is). A `candidate_sends` `interview_prep`-nél csak ezt az egy ágat indítja; az alias a feltöltési
  sorrend szerinti marad („B jelölt”). A `build_subtasks` is ezt az egy jelöltet sorolja; CV nélkül nincs „jóváhagyás” lépés, hiányzó munkakörnél csak „válasz”.
- A felület (T-36) és a terheléses kliens a `cv_ids` mezőben egyetlen azonosítót küld, ekkor nincs mit kérdezni.

**`Deps` és a beállítások**

- A `Deps` új mezői: `outbox: Outbox`, `calendars: tuple[Calendar, ...]`, `contact_of: Callable[[str], str | None]` (a `CvStore.resolve_contact`), `now: Callable[[], datetime]`
  (`Europe/Budapest`). Módosul: `graph/deps.py`, `api/ready.py` (`_build_deps`, `FEATURES`), `api/app.py` (az outbox megnyitása és zárása: `state_dir/outbox.sqlite`), `api/deps.py`,
  `tests/support`. Az óra a `DepsOverride.clock`-ból jön, hogy a teszt rögzíthesse a napot.
- A naptárak a `data_dir/synthetic/calendars/*.yaml` fájlok, induláskor egyszer beolvasva. `CalendarError` vagy üres mappa: a `/ready` okot ír, a gráf nem indul (zárt hibázás).

**`prepare_interview`**

- `draft_id` = a kérés `message_ref` azonosítója és a `cv_id` (`msg_…:cv_…`): futásonként és jelöltenként egyedi, véletlen, és nem kell hozzá a szál azonosítója.
- A megkötést a `masked_message` szövegéből a `resolve_constraints(…, plan.constraints, today, intent=…)` adja. A `plan` a nyers javaslatot csak `interview_prep`-nél teszi a tervbe.
- `interview_options.interviewers` a naptárak `owner` nevei; üresen mindhárom számít. A levélbe a választott időpont `participants` nevei kerülnek (ezek a kiválasztottak). A `duration_min` korlátja az API-n kötelező: óriási értéknél a kereső `OverflowError`-t dobna. `highlighted` a kérdésekhez megy (`questions_for`).
- A kérdések a `not_found` kötelező készségekre szólnak (`skills_to_ask`), CV nélkül a foglalkozás kötelező készségeire (`skills_of_occupation`). A `pending_count` a válaszban is megjelenik.
- Piszkozat csak akkor készül, ha van jelölt és van időpont. Az értékelhetetlen jelölt (`llm_error`, `unreadable`) nem kap kérdést sem.

**`approve_and_send`**

- Az `interrupt` payloadja: `type: "approval"`, `alias`, `draft` (`subject`, `body`, `draft_hash`, `recipient_placeholder`), `has_recipient`, `questions` (készség neve, kérdés, forrás),
  `pending_count`, `day_confirmation`, `slots`. A felhasználó így a kérdéseket is látja, mielőtt dönt (DESIGN 9.1). A `has_recipient` a maszkolt CV `pii_counts` mezőjéből jön
  (van-e `EMAIL`), tehát a nyers cím nélkül tudható, hogy lesz-e kinek küldeni.
- **A szerkesztett levélben az „Időpont: …” sornak változatlanul benne kell maradnia (Q119).** Különben olyan időpontra menne meghívó, amelyet a kód nem ellenőrzött, és a kimenő
  levelek listája mást mutatna. Másik időponthoz új kérés kell („szerdán délelőtt”). Hiba: 422, `edited_body`, `time_line_changed`.
- Az `interrupt()` visszatérése után **semmi nem dobhat kivételt**, mert a LangGraph a folytatási értéket eltárolja, és minden későbbi folytatásnál újra azt adná vissza. A küldés várható hibái
  a válaszba kerülnek, a `sent` üres marad:
  - `NoRecipient`: „A meghívót nem küldtem el: a CV-ben nincs e-mail-cím.”, és a jóváhagyott szöveg megjelenik, hogy másolható legyen;
  - `OutboxBusyError`: „A meghívót most nem tudtam elküldeni. Kérd újra az interjú előkészítését.” (a fenti, T-31-ből jövő „ugyanaz a jóváhagyás újra beküldhető” megjegyzés ezzel érvényét veszti);
  - az időpont a jóváhagyásig elmúlt (a munkamenet 24 óráig él): „A meghívót nem küldtem el: az időpont már elmúlt.”;
  - `ApprovalRequired`: `fatal` hibajegyzet, ilyen csak programhibánál fordulhat elő.
- A küldés munkaszálon fut (`asyncio.to_thread`), mert a zárt fájlra 10 másodpercig várhat. Ha a kapcsolat küldés közben szakad meg, és a felhasználó újra folytat, a `find` az első nyugtát adja.

**A tesztek átnézése után eldöntve (2026-12-15)**

- **A szerkesztett levél hibája az `interrupt()`-on belül derül ki** (`response_schema`), tehát `InvalidResumeValue("edited_body", …)`, és a futás szünetel tovább: a felhasználó kijavíthatja
  a szöveget. Okok: `empty`, `not_encodable` (magányos surrogate), `time_line_changed`. Elutasításnál a szöveg nem számít. A szabály egy helyen él, a `tools/invitation.py`-ban
  (`edited_body_problem(draft, body) -> str | None`), mert az API (B lépés) is ezt hívja a folytatás előtt.
- **Az időpont sora:** pontosan egy olyan sor lehet, amely (kis- és nagybetűtől, sor eleji szóköztől függetlenül) „Időpont:”-tal kezdődik, és az a piszkozaté. Egy második, más időpontot mondó sor
  ugyanaz a hiba, mint az átírt.
- **„A jelölt” és a névelő:** az „A” csak akkor a jelölt betűje, ha „az” áll előtte, vagy ha nagybetűs a mondat közepén, és az üzenet nem csupa nagybetű. Mondat elején névelő: ilyenkor több CV-nél
  visszakérdezünk, ez olcsóbb, mint rossz emberrel készített interjú. A `b`, `c`, `d` kisbetűvel is betű; az „a” és az „e” kisbetűvel soha („az a jelölt, aki…”, „e jelölttel”).
- **A payload kulcsai:** `questions` elemei `skill_uri`, `skill_label`, `question`, `source`; `slots` elemei `start`, `end` (ISO szöveg) és `participants`. Az API és a T-36 ezt kapja.
- **Megjegyzések a nyomkövetéshez:** eltérő modelljavaslatnál `constraint_mismatch`, kicserélt kérdésnél `questions_replaced` kódú, nem végzetes `ErrorEvent` (`note_error`), rögzített szöveggel, a
  kérdés nélkül. A `fallback_reason` a válasz megjegyzése.
- Zárt hibázás: ha egy interjúnál több CV mellett nincs `target_candidate`, a `route_after_select` is a válaszra megy.

**API (B lépés)**

- `ResumeBody.approval`: `decision`, `draft_hash`, `edited_body` (legfeljebb 5 000 karakter), más mező tiltott. A folytatás **előtt** ellenőrizve: a kérdés típusa `approval`, a hash a
  felajánlotté, a szerkesztett törzs nem üres, kódolható, és benne van az időpont sora. Elutasításnál az `edited_body` nem számít.
- `interview_options` ellenőrzése a `POST …/messages`-nél: `interviewers` ismert nevek, legfeljebb 5, ismétlés nélkül; `duration_min` 15–240; `highlighted` legfeljebb 5 URI. Hiba: 422.
- `GET /v1/interviewers`: a naptárak neveinek listája (a T-36 választójához). `GET /v1/outbox`: tárgy, időpont, nyugta, helyőrző; cím, törzs és `cv_id` nélkül.
- A `final` esemény kap egy `interview` mezőt (vagy `null`): `alias`, kérdések forrással, `pending_count`, `day_confirmation`, időpontok, `sent_at`. A felület ebből rajzolja az interjú-lapot (T-36).
- A munkamenet törlése (`erase_session`): a futás leállítása után, a tárból törlés **előtt** `outbox.forget_candidates(<a munkamenet CV-i>)`, munkaszálon.

**Sorrend**

- A `DemoMockBackend` szabálya (AC-15 első fele) a 10. csomag összevonása után készül, mert a `demo_mock.py` abban van. A szabály a blokk számozott készségeiből egy-egy egyszerű kérdést ír.

## Napló

- 2026-12-15, test-engineer: az A lépés (gráf) tesztjei elkészültek: `test_candidate_ref`, `test_prepare_node`, `test_approve_node`, `test_interview_e2e`, `test_never_send_without_approval`, a `test_nodes_plan` és a `test_routers` bővítése, `tests/support/interview.py`. Egy eldobható megvalósítással (a tárolón kívül) 632 teszt zöld; a tárolóban hiányzó modulok miatt buknak. Leggyengébb pont: a szerkesztett levél hibáját (`time_line_changed`) a tesztek `InvalidResumeValue(edited_body, time_line_changed)` vagy üres `sent` mellett is elfogadják, mert a kártya a csomópont-szintű viselkedést nem rögzíti.
- 2026-12-15, vezénylő, a tesztek átnézése: a nyitva hagyott pontok eldöntve (fent), a tesztek ehhez szigorítva: a hibás szerkesztés kizárólag `InvalidResumeValue`, a futás szünetel tovább, és
  utána a jó jóváhagyás elküldi a levelet; új esetek a második időpont-sorra, a `\r\n` sorvégre, a névelőre, a payload kulcsaira és a két megjegyzésre.
- 2026-12-15, implementáló (A lépés, gráf): kész a `graph/candidate_ref.py`, a `nodes/prepare.py`, a `nodes/approve.py`; módosult a `plan` (célzott jelölt kódból, nyers javaslat csak interjúnál), a `compose` (interjú-szakasz sablonból, modellhívás nélkül), a `build` (nyolc csomópont), a `routers` (`interview_cv_id`, az interjú csak a megnevezett CV-t olvassa), a `subtasks`, a `messages`, a `Deps` (outbox, calendars, contact_of, now) és a `tools/invitation.py` (`edited_body_problem`). A `select.py`-ból közös lett a `refused_resume` (a `ValidationError` → `InvalidResumeValue`). Döntések: a hibás szerkesztés és a hash eltérése az `interrupt()` `response_schema`-jában derül ki; a küldés hibái (`no_recipient`, `outbox_busy`, `send_time_passed`) nem végzetes `ErrorEvent`ek, a `compose` ezekből mondja meg, miért nem ment ki a levél, `ApprovalRequired` `send_refused` végzetes hiba; a szerkesztett levél sorvége `\n`-re alakul, és az új hash-sel megy ki; az időpont-sor ellenőrzése NFKC + rejtett karakterek nélkül, `splitlines`-szal (egy második sor is hiba). Bekötés (csak ami a `Deps` új mezőihez kellett): `api/ready.py` `Readiness` kap `outbox`, `contact_of`, `now` paramétert, a `_build_deps` a `data_dir/synthetic/calendars/*.yaml` fájlokat olvassa be (hiba vagy hiányzó mappa: üres lista és egy figyelmeztetés, a `/ready` nem változik); `api/app.py` megnyitja és bezárja a `state_dir/outbox.sqlite` fájlt, az óra a `DepsOverride.clock` Europe/Budapest időben; `api/deps.py` `Runtime.outbox`. A `FEATURES` változatlan (nincs `interview_prep`). A B lépésnek még tesztelnie kell: a hiányzó vagy hibás naptármappa mint `/ready` ok (ha a funkció be van kapcsolva), az outbox fájl megnyitása/zárása a lifespanban, `GET /v1/outbox`, `GET /v1/interviewers`, a `resume` `approval` ága a futás előtt (`edited_body_problem` hívása), az `interview_options` ellenőrzése, a `final` esemény `interview` mezője, az `erase_session` és a `forget_candidates`. Parancsok: `uv run pytest tests/graph tests/api tests/tools/test_invitation*.py -q` → `1620 passed in 164.04s`; `uv run ruff check .` → `All checks passed!`; `uv run ruff format --check .` → `419 files already formatted`; `uv run mypy` → `Success: no issues found in 240 source files`. Mutáció: 24 szándékos változtatás a küldést, a megnevezett jelöltet és az időpont-sort őrző kódon; 19-et a meglévő tesztek, 5-öt (az időpont pontos kezdete, a `strict` alak, a `\r\n` sorvég, a rejtett karakteres és a teljes szélességű második időpont-sor) csak az új `tests/graph/test_interview_gaps.py` fogott meg. Leggyengébb pont: az időpont-sor védelme szövegalapú („Időpont:” kezdetű sorok egyezése), így egy olyan átfogalmazás, amely nem ezzel a szóval kezdődik, de másik időpontot mond („Találkozunk szerdán 12-kor.”), átmegy; javítás: a szerkesztett törzsből a kód a kiadott időpontot egy másik, egyértelműen kijelölt mezőből állítaná össze (nem szerkeszthető sor), vagy a szerkesztés csak a megszólításra és az aláírásra korlátozódna.
- 2026-12-15, vezénylő, az A lépés átnézése: négy hiba javítva, tesztekkel előbb (26 bukott). (1) A névolvasó „a B és C jelölttel” szövegből csak a C-t látta, és visszakérdezés nélkül vele indult
  volna az interjú; „ne a B jelölttel” esetén B-vel. Most a felsorolás minden neve számít (két név: visszakérdezés), a kizárt név nem, és a különálló ékezettel írt szöveg is olvasható. (2) Ha a
  levél kiment, de a folyamat a checkpoint előtt leállt, és a folytatás az időpont után jött, a válasz „nem küldtem el” lett volna; most az első nyugtát adja. (3) Betelt lemeznél kivétel keletkezett a
  jóváhagyás után; most `outbox_busy` megjegyzés. (4) Az időpontkeresés a kérdések modellhívása elé került, hogy a hibája ne egy percnyi várakozás után derüljön ki.
  Ismert korlát, a T-36-nak: az átírt levél más szavakkal mondhat más időpontot („Találkozzunk szerdán 12-kor”); ezt a jóváhagyó ember látja, a felület tegye a levél mellé az érvényes időpontot.
- 2026-12-15, vezénylő: `uv run poe check` az A lépés után: ruff és formázás tiszta, mypy „no issues found in 240 source files”, „8381 passed, 24 deselected in 355.61s”.
- 2026-12-15, test-engineer (B lépés, API): a tesztek elkészültek, még nincs hozzájuk megvalósítás. Új fájlok: `tests/api/test_approval_resume.py` (AC-7 API-fele), `test_interview_options.py` (`interview_options`, `GET /v1/interviewers`), `test_outbox_endpoint.py` (AC-13), `test_interview_final_event.py` (a `final.interview` mező és az `approval` kérdés), `test_interview_erase.py` (`erase_session` és `forget_candidates` sorrendje), `test_interview_ready.py` (AC-14, naptár mint `/ready` ok, az outbox fájl a lifespanban), `test_interview_privacy.py` (a nyers cím a checkpointban, a folyamban, a naplóban nincs), `test_body_limits.py` (`read_body(limit=)`), `test_cv_skills_view.py` (a `suggested` a katalógusra szűrve), `tests/llm/test_demo_mock_interview.py` (AC-15 demo szabály és futás), a `tests/tools/test_registry.py` bővítése (AC-15 eszközök), segédek: `tests/api/interview_rig.py`, `tests/support/demo.py` (`make_demo_interview_rig`). Módosult: `tests/api/api_rig.py` (`build_world` bemásolja a szintetikus naptárakat, különben a naptár-ok miatt minden API-teszt nem-kész lenne), `test_ready.py` és `test_app_startup.py` (a `FEATURES` kiegészül `interview_prep`-pel, az outbox fájl létezik), `test_pdf_upload.py` (a `_limited_chunks` közvetlen tesztjei a `test_body_limits.py`-ba kerültek a `read_body(limit=)` ellen). Bukás: 74 új vagy módosított teszt bukik a megfelelő okból (az `interview_prep` még nem jelenség a `FEATURES`-ben, így a futás `final`-lal ér véget; hiányzik a `/v1/outbox` és a `/v1/interviewers`; nincs naptár-ok; a `forget_candidates` nem hívódik; nincs demo szabály; nincs `limit` paraméter; nincsenek a regisztrációs eszközök). Egy eldobható megvalósítással (a tárolón kívül) az új tesztekből csak az maradt piros, amit az nem valósított meg. Döntések (a tesztek docstringjében is): a folytatás hibája `{loc: [approval, <mező>], type: <ok>}` (`hash_mismatch`, `empty`, `time_line_changed`, a pydantic nevei: `missing`, `literal_error`, `string_type`, `extra_forbidden`, `string_too_long`), más típusú kérdésnél `not_asked`; az `interview_options` hibája `loc[:2] == [interview_options, <mező>]`, a `duration_min` szigorú egész; `GET /v1/interviewers` = `{"interviewers": [...]}` a naptárfájlok sorrendjében; `GET /v1/outbox` = `{"entries": [...]}`, egy elem pontosan `outbox_id`, `sent_at`, `subject`, `slot_start`, `slot_end`, `recipient_placeholder` (a `draft_hash` nem látszik); a `final.interview` kulcsai: `alias`, `questions`, `pending_count`, `day_confirmation`, `slots`, `sent_at`, a kulcs mindig jelen van, más szándéknál `null`; az erase után a cím és a törzs tűnik el, a `cv_id` oszlop marad (T-31). Leggyengébb pont: majdnem minden teszt az `interview_prep` bekapcsolásán át fut, ezért amíg a `FEATURES` nem bővül, ugyanazon az első állításon buknak; javítás: a megvalósítás első lépése a `FEATURES`, és utána a tesztek külön-külön mutatják a hiányzó viselkedést.
- 2026-12-15, implementáló (B lépés, API): kész. Új: `api/routes_outbox.py` (`GET /v1/outbox`, `GET /v1/interviewers`; a zárt fájl 503 rögzített szöveggel). Módosult: `schemas.py` (`ApprovalValue` a `ResumeBody`-ban, `InterviewOptionsBody`, `InterviewView`, `OutboxView`, `FinalEvent.interview`, `CandidateView.of(candidate, catalogue)`), `routes_runs.py` (az `approval` ellenőrzése a folytatás előtt: kérdéstípus, hash, `edit_problem`; az `interview_options` ellenőrzése a szál tárolása előtt), `runs.py` (`final.interview`), `sse.py` és `confirmations.py` (a jelölt nézete a katalógussal), `sessions.py` (`forget_candidates` munkaszálon, a leállítás után, a tárból törlés előtt), `ready.py` (`interview_prep` a `FEATURES`-ben; a naptárak külön ellenőrzés, hibájuk `/ready` ok útvonal és sor nélkül; a `Deps` akkor épül, ha az index és a naptárak is megvannak), `deps.py` és `routes_cv.py` (`read_body(limit, too_big)`, a `_limited_chunks` megszűnt, a multipart is ezen át), `demo_mock.py` (`interview_questions.v1` szabály), `registry.py` (három eszköz), `tools/invitation.py` (`RECIPIENT_PLACEHOLDER` publikus, `edit_problem(original, body)`: az API-nak nincs `InvitationDraft`-ja, csak a payload szövege; az `edited_body_problem` ezt hívja). A T-34 két átvett pontja (a `suggested` katalógus-szűrése, a `read_body` korlátja) kész. Döntések: a hibás folytatás `{loc: [approval, mező], type}`; ismeretlen interjúztató `["interview_options", "interviewers", <sorszám>]`, `unknown_interviewer`; a `/v1/outbox` helyőrzője a `RECIPIENT_PLACEHOLDER` (az outbox nem tárolja); a `DIGEST` marad `demo-mock-v1` (új prompt szabálya a meglévők válaszát nem változtatja). Parancsok: `uv run pytest tests/api tests/graph tests/tools tests/llm -q` → `3 failed, 2555 passed, 1 deselected in 256.69s`; `uv run ruff check --no-cache .` → `All checks passed!`; `uv run ruff format --check .` → `482 files already formatted`; `uv run mypy` → `Success: no issues found in 296 source files`. A 3 bukás a kártya miatt elavult, korábbi tesztek (nem nyúltam hozzájuk, a vezénylő dönt): `test_messages_sse.py` AC-1 (`Anna`, `Bence` nem naptár-tulajdonos: a javítás `Interjúztató A`, `Interjúztató B`), `test_messages_sse.py` AC-2 (a `final` kulcsai közé most `interview` is tartozik), `test_demo_mock.py` AC-10 (az `interview_questions.v1` már nem ismeretlen prompt). Mutáció: 37 szándékos változtatás (az approval-ellenőrzés a folytatás előtt, a hash-összevetés, az időpont-sor szabálya, a korlátok: időtartam, 5 interjúztató, 5 kiemelés, szigorúság, ismétlés, ismeretlen név, a törlés sorrendje és szála, a cím szűrése az outbox-nézetben, a katalógus-szűrő, a `read_body` korlátjai, a naptár-okok, a `final.interview`, a küldő eszköz megkerülése, a 5 000 karakteres korlát); 33-at a kártya tesztjei fogtak meg, 4 túlélte: a zárt outbox-fájl 503-a, az interjúztatók listája nem-kész szolgáltatásnál, az ismeretlen név helye a válaszban és a `ConfirmationsView.of` katalógusa (a végponton át nem látszik, mert ott nincs foglalkozás nélküli jelölt); mind a négyhez új teszt készült a `tests/api/test_interview_api_gaps.py`-ban, és újrafuttatva elbukik. Leggyengébb pont: a `final.interview.sent_at` és a `/v1/outbox` a szerver órájának időzónájában mutat, a `helyőrző` pedig egy állandó (`[EMAIL_1]`), nem a bejegyzésből jön; ha a piszkozat helyőrzője valaha változik, a lista nem követi. Javítás: az outbox tárolja a helyőrzőt is (egy oszlop), vagy a `draft_hash`-ből ne kelljen kitalálni.
- 2026-12-15, vezénylő, a B lépés átnézése: a jóváhagyás a folytatás előtt ellenőrzött (kérdés típusa, hash, időpontsor), az elutasított érték nem éri el a checkpointot; az interjúztatók a naptárak tulajdonosai közül, a szál megtartása előtt; a törlés sorrendje leállítás → felejtés (munkaszálon) → törlés. Rendben. Három régi teszt a kártya miatt avult el, ezeket én igazítottam, nem lazítva: a `test_messages_sse.py` kitalált interjúztató-nevei helyett a naptárak tulajdonosai („Interjúztató A”, „Interjúztató B”), a `final` esemény kulcsai közé bekerült az `interview`, és a `test_demo_mock.py` ismeretlen promptjai közül az `interview_questions.v1` helyére az ismeretlen `interview_questions.v2` került (annak most van szabálya). Elfogadott eltérések: az `invitation.py` két kis nyilvános eleme (`RECIPIENT_PLACEHOLDER`, `edit_problem`), a `GET /v1/interviewers` a `routes_outbox.py`-ban, a demo-mock verziója marad. Nyitott, a csomag átnézésére: a `/v1/outbox` helyőrzője állandó, nem a bejegyzésből jön.
- 2026-12-15, vezénylő: `uv run poe check`: ruff és formázás tiszta (482 fájl), mypy „no issues found in 296 source files”, „1 failed, 9171 passed, 24 deselected in 467.82s”. A bukott teszt (`test_the_expiry_job_forgets_the_candidates_like_the_delete`) egyedül hatszor futtatva hatszor átment: versenyhelyzet volt a tesztben. A törlés sorrendje felejtés (outbox) → checkpointok → a munkamenet a tárból; a teszt csak az első lépést várta meg, és terhelés alatt a fájlokat a többi lépés előtt olvasta, a cím még a checkpoint-fájlban volt. Javítás: a teszt megvárja az utolsó lépést is (a munkamenet eltűnik a tárból, ami a fájlbeli törlés után történik), az állítás nem változott. `uv run pytest -q tests/api/test_interview_erase.py` háromszor egymás után → „6 passed”.
- 2026-12-15, vezénylő: `uv run poe check` a friss `main`-re tett ágon: ruff és formázás tiszta (496 fájl), mypy „no issues found in 309 source files”, „9488 passed, 33 deselected in 488.75s”.
- 2026-12-15, vezénylő, a 13. csomag átnézése után (code-reviewer: „javítások után mehet”; a jóváhagyás kapuja rendben), tesztek előbb. (F1, közepes) A küldés `asyncio.to_thread`-ben futott; a futás megszakítása a várakozó feladatot leállította, a szálat nem, így a törlés (vagy a lejárat) a küldés közben az outboxban előbb felejtett, és a küldés utána beírta a címet és a levelet. Most `_finish_in_thread` a küldés végéig vár akkor is, ha a futást megszakítják (`asyncio.wait`, ami a munkát nem szakítja meg), utána továbbadja a megszakítást; a törlés így a küldés után felejt. Teszt: `test_an_erase_waits_for_a_send_that_is_already_writing` (a küldést a teszt az outbox írásában tartja, közben jön a törlés); a régi kódon elbukott („the erase returned while the send was still writing”). Mutáció: a `wait` helyett közvetlen `await` → elbukik; a megszakítás elnyelése túléli: a futás ilyenkor a küldés után végigmenne, de a törlés megvárja és utána mindent töröl, adat nem marad; a végpontokon át nem látszik. (F8, apróság) A kiemelt készség elemhossza legfeljebb 200 karakter (`MAX_HIGHLIGHT_CHARS`; egy ESCO-URI ennél jóval rövidebb), a hosszabb 422; a `REFUSED` listában új eset, a régi kódon 200-at adott. A többi pont (Q133): (F2) a szerkesztett levélben a kód csak az „Időpont:” sort ellenőrzi, a szövegbe írt más időpontot nem; a T-36 pontosítása szerint a felület a levél mellett mutatja az ellenőrzött időpontot. (F4) a `/v1/outbox` helyőrzője állandó, de a `test_outbox_endpoint.py` már összeveti a piszkozatéval; nincs teendő. (F5, F6) a T-48 korlátai közé került. (F7) két címes CV-nél a „nincs e-mail-cím” csak a jóváhagyás után derül ki; becsületes, de késői hiba, marad. `uv run pytest -q tests/api/test_interview_options.py tests/api/test_interview_erase.py tests/api/test_approval_resume.py tests/graph/test_approve_node.py tests/graph/test_interview_e2e.py tests/api/test_outbox_endpoint.py` → „142 passed”; mypy tiszta.
- 2026-12-15, vezénylő (14. csomag, STATUS Q136): a jóváhagyási payload `draft` része `slot`-ot is visz (`start`, `end`, `participants`), hogy a felület ne a levél szövegéből olvassa ki az ellenőrzött időpontot. A hash és az ellenőrzés nem változott.
