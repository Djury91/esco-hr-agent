# T-31 – `draft_invitation`, `send_invitation` és a mock outbox

| Mező | Érték |
|---|---|
| Fázis | F3 |
| Szelet | 2. szelet (interjú és jóváhagyás) |
| Méret | M |
| Típus | normál |
| Függ ettől | T-22, T-30 |
| Állapot | implemented |
| Ág | `feat/t-31-meghivo-es-kimeno-level` |
| Design-hivatkozás | `docs/DESIGN.md` § 4.3 (jóváhagyás), 7 (`draft_invitation`, `send_invitation`), 13 (Jóváhagyás nélküli küldési kísérlet), 14.1 |

## Cél

A meghívó piszkozata sablonból készül (nincs LLM), a küldés pedig csak érvényes jóváhagyás után történik,
idempotensen, és csak egy mock outboxba ír. A címzett valódi adata csak a küldéskor oldódik fel.

## Hatókör

Módosítható fájlok:

- `src/esco_hr_agent/tools/invitation.py`, `tools/outbox.py`
- `src/esco_hr_agent/domain.py` (`InvitationDraft`: két új mező), `tests/support/graph_state.py` (a mintaállapot kitöltése)
- `tests/tools/test_invitation_draft.py`, `tests/tools/test_send_invitation.py`, `tests/tools/test_outbox.py`

Nem része a kártyának:

- Az `approve_and_send` csomópont és a `/v1/outbox` végpont (T-33).

## Elfogadási kritériumok

- **AC-1:** `draft_invitation(candidate_alias, occupation_name, slot, interviewers, location) ->
  InvitationDraft` mezői: `draft_id`, `subject`, `body`, `recipient_placeholder` (pl. `[EMAIL_1]`), `draft_hash`
  (SHA-256 a tárgy, törzs, időpont és címzett-helyőrző kanonikus alakján). **0 LLM-hívás**, a törzs sablonból.
- **AC-2:** A `draft_hash` determinisztikus (azonos bemenet azonos hash), és minden mező változására változik.
- **AC-3:** A piszkozat szövege magyar, formális, és nem tartalmaz védett tulajdonságra utaló szót; a
  jelölt neve helyett az alias és a helyőrző szerepel.
- **AC-4:** `send_invitation(draft, decision, outbox, contact_resolver) -> SendReceipt` csak akkor ír az outboxba,
  ha a `decision.decision == "approve"` **és** a `decision.draft_hash` megegyezik a piszkozat jelenlegi hash-ével.
- **AC-5 (negatív):** `ApprovalRequired`-et dob, ha: nincs döntés; a döntés `reject`; a hash eltér (a piszkozat
  megváltozott); a `draft_id` ismeretlen. Mindegyik esetben az outbox üres marad.
- **AC-6 (negatív, idempotencia):** Ugyanazzal a hash-sel ismételt hívás az **első nyugtát** adja vissza, és az
  outboxban egyetlen bejegyzés van.
- **AC-7:** A szerkesztett törzs (`edited_body`) esetén a küldés a szerkesztett szöveg új hash-ével történik: a
  jóváhagyás hash-e a szerkesztett piszkozaté kell legyen (a csomópont újraszámolja, T-33); az eszköz nem fogad
  el szerkesztett szöveget a régi hash-sel.
- **AC-8:** `SendReceipt`: időbélyeg, outbox-azonosító, `draft_hash`. Az outbox bejegyzése: címzett (a valódi
  adat, csak itt oldódik fel a CV-tárból), tárgy, törzs, időpont, időbélyeg.
- **AC-9 (negatív, adatvédelem):** A nyers cím a piszkozatban, az állapotban, a nyomkövetésben és a naplóban
  soha nem szerepel; csak az outbox (mock) bejegyzésében. A teszt a piszkozat és a nyugta teljes JSON-ját
  végigkeresi a nyers címre.
- **AC-10:** Az outbox listázható (`list_entries()`), de nem módosítható; a munkamenet törlése nem törli a
  már „elküldött” bejegyzést (a mock kimenő levelek naplója a `app-state`-ben él).

## Tesztterv

| AC | Teszt fájl | Esetek | Mock / valódi modell |
|---|---|---|---|
| AC-1 | `tests/tools/test_invitation_draft.py` | mezők; nincs LLM-hívás (a mock hívásnaplója üres) | mock |
| AC-2 | `tests/tools/test_invitation_draft.py` | hash-stabilitás; minden mező külön | mock |
| AC-3 | `tests/tools/test_invitation_draft.py` | szöveg; tiltott szavak | mock |
| AC-4 | `tests/tools/test_send_invitation.py` | érvényes jóváhagyás | mock |
| AC-5 | `tests/tools/test_send_invitation.py` | négy elutasítási ok; outbox üres | mock |
| AC-6 | `tests/tools/test_send_invitation.py` | kétszeri hívás | mock |
| AC-7 | `tests/tools/test_send_invitation.py` | szerkesztett törzs régi és új hash-sel | mock |
| AC-8 | `tests/tools/test_outbox.py` | nyugta; bejegyzés mezői | mock |
| AC-9 | `tests/tools/test_send_invitation.py` | nyers cím keresése | mock |
| AC-10 | `tests/tools/test_outbox.py` | lista; törlés | mock |

## Megjegyzések az implementálónak

- A kanonikus hash-bemenet: JSON, rendezett kulcsokkal, UTF-8, `ensure_ascii=False`; ezt a T-33 ugyanígy
  számolja.
- Az `ApprovalDecision`: `decision` (`approve`/`reject`), `draft_hash`, `edited_body` (opcionális).
- Az outbox tárolása SQLite az `app-state` alatt; az idempotencia kulcsa a `draft_hash`.
- Pontosítás: a DESIGN nem mondja meg, mi történik, ha a felhasználó szerkesztett törzset hagy jóvá: ez a kártya
  úgy dönt, hogy a hash a szerkesztett piszkozaté, a küldés pedig az új hash-sel történik.

## Pontosítások (2026-12-14, a kész kódhoz igazítva)

Az alábbiak felülírják a fenti AC-k érintett részeit.

- **A piszkozat azonosítója a hash része (AC-1, AC-2, AC-6).** Az eredeti leírás szerint két munkamenet „A jelölt”-je azonos
  foglalkozásnál és időpontnál azonos hash-t kapott volna: a második meghívó nem megy ki, és a másik munkamenet nyugtáját adja vissza.
  Ezért `draft_invitation(*, draft_id, cv_id, occupation_label, slot, interviewers, location=None) -> InvitationDraft`; a `draft_id`-t a hívó
  adja (a futás szála és a CV alapján, T-33). Az `InvitationDraft` új mezői: `cv_id: str | None` és `slot: Slot`. A hash bemenete: `draft_id`,
  `cv_id`, `subject`, `body`, `recipient_placeholder`, az időpont kezdete és vége (ISO, eltolással). Így egy jelöltre adott jóváhagyással
  nem küldhető másik jelöltnek.
- **Nyilvános segédek:** `draft_hash_of(draft) -> str`; `with_body(draft, body) -> InvitationDraft` (új hash; üres vagy csak szóközből álló
  törzsre `ValueError`).
- **A levél szövege (AC-3).** A levélben nincs alias: a címzett nem tudja, mi az az „A jelölt”. Nevet sem tippelünk. Tárgy:
  „Meghívó interjúra: {foglalkozás}”. Törzs: „Tisztelt Jelentkező!”, egy mondat a munkakörrel, „Időpont: 2026. december 22. (kedd)
  12:00–13:00”, „Interjúztatók: …” (egy névnél „Interjúztató: …”), „Helyszín: …” (ha nincs megadva: „A helyszínről külön egyeztetünk.”), visszajelzés kérése,
  „Üdvözlettel: a HR-csapat”. Az időpont `Europe/Budapest` szerint. A dátum formázója a T-32 `hungarian_date` függvénye.
- **Küldés (AC-4, AC-5):** `send_invitation(draft, decision, outbox, contact_resolver) -> SendReceipt`, ahol
  `contact_resolver: Callable[[str], str | None]` (a `CvStore.resolve_contact`). `ApprovalRequired(reason)` okai: `no_decision`,
  `rejected`, `hash_mismatch`, `draft_changed` (a piszkozat tartalma nem adja ki a saját hash-ét; ez váltja az „ismeretlen
  `draft_id`” esetet, vagy a döntésben olyan `edited_body` van, amely nem a piszkozat törzse). A kivétel szövegében nincs levélszöveg és cím.
- **Sorrend:** piszkozat épsége → jóváhagyás → meglévő nyugta keresése a hash-re (AC-6: a munkamenet törlése után is az első nyugta
  jön, címfeloldás nélkül) → cím feloldása → beírás. A beírás a hash-re egyedi: két egyidejű küldésből egy bejegyzés lesz, és
  mindkettő ugyanazt a nyugtát kapja (a teszt szálakkal próbálja).
- **Nincs cím:** ha a `cv_id` hiányzik (CV nélküli út), a feloldó `None`-t ad, vagy a CV már nincs meg (`KeyError`), `NoRecipient` jön, az outbox
  üres marad. Ez nem `ApprovalRequired`: a jóváhagyás érvényes volt. A csomópont szövege a T-33-ban.
- **Outbox (AC-8, AC-10):** `Outbox(path, clock)`, SQLite, `secure_delete`-tel, a `CvStore` mintájára; `list_entries()`, `find(draft_hash)`,
  `forget_candidates(cv_ids)`. A DESIGN 14.1 szerint a munkamenet törlése minden hozzá tartozó adatot töröl, ezért a bejegyzés
  megmarad, de a **címe és a törzse törlődik** (a tárgy, az időpont, a nyugta és az időbélyeg marad). A munkamenet törlésébe és lejáratába a
  T-33 köti be. A teszt a fájl bájtjaiban is keresi a címet a törlés után.
- **Döntések a tesztek nyitott pontjairól:**
  - Hibás bemenetre `ValueError`: nincs interjúztató vagy üres a neve, üres munkakör, időzóna nélküli időpont, a vége nem későbbi a kezdeténél.
  - Idegen szöveg (munkakör, név, helyszín): egy sorra tisztítva, rejtett és vezérlőkarakterek nélkül; 200 karakter fölött levágva, „…” jellel.
  - Éjfélen átnyúló időpontnál a sor a vég dátumát is kiírja.
  - A hash az időpontot UTC-ben kapja: ugyanaz a pillanat más időzónában ugyanaz a hash (a piszkozat a checkpointon is átmegy).
  - A jóváhagyás ellenőrzésének sorrendje: `no_decision`, `rejected`, `hash_mismatch`, végül az `edited_body` (`draft_changed`).
  - Üres cím a feloldótól: `NoRecipient`.
  - Az egyszeri küldést a fájlban lévő egyedi kulcs adja (`draft_hash`), nem egy objektum zárja: két `Outbox` ugyanazon a fájlon is egyszer ír.
- **Óra:** az időbélyeget az `Outbox` órája adja, időzónával; a teszt rögzített órát ad.

## Napló

- (üres)
- 2026-12-14, test-engineer: `tests/tools/test_invitation_draft.py`, `test_send_invitation.py`, `test_outbox.py`, `tests/support/invitation.py`, 193 eset;
  implementáció nélkül importhibával buknak, eldobható mintamegoldással mind zöld, 31 szándékos hibából 31-et elkapnak. A `graph_state.py` két
  mintapiszkozatát (`cv_id`, `slot`) az implementáló tölti ki, mert ma a séma visszautasítaná.
- 2026-12-14, vezénylő: átolvastam, a nyitott pontokat fent eldöntöttem, és 13 esetet hozzáadtam (hibás bemenet, tisztítás, azonos pillanat más
  időzónában, két `Outbox` egy fájlon, üres cím, elutasítás rossz hash-sel).
- 2026-12-14, implementáló: kész a `tools/invitation.py` (`draft_invitation`, `draft_hash_of`, `with_body`, `send_invitation`, `ApprovalRequired`,
  `NoRecipient`) és a `tools/outbox.py` (`Outbox`, `OutboxEntry`, `Letter`, `OutboxBusyError`); a `domain.InvitationDraft` két új mezőt kapott
  (`cv_id`, `slot`), a `graph_state.py` két mintapiszkozata kitöltve. Tools- és graph-tesztek zöldek, egy kivétellel: a `tests/graph/test_domain.py`
  MINIMAL listája az `InvitationDraft`-hoz még nem adja a két kötelező mezőt (`"cv_id": None, "slot": <Slot>`), ezt a vezénylőnek kell pótolnia.
  Döntések, amelyeket a kártya nem mondott ki: (1) a fájl egyedi kulcsa a `draft_hash`, a beírás `INSERT … ON CONFLICT DO NOTHING` és utána
  olvasás egy `BEGIN IMMEDIATE` tranzakcióban, így az ütközés nem kivétel, hanem az első nyugta; a zárt fájl időtúllépése `OutboxBusyError`
  (semmi nem íródott, újrapróbálható). (2) Az `Outbox` egyetlen beíró metódusa a `write_after_approval(Letter)`, a docstringje szerint csak a
  `send_invitation` hívhatja; egy teszt végigkeresi a `src`-t, hogy más hívója nincs. (3) A `find` nyugtát ad, nem bejegyzést, így a cím nem szivárog;
  az `OutboxEntry` és a `Letter` repr-je nem mutatja a címet és a törzset. (4) A `forget_candidates` az `UPDATE … SET recipient = '', body = ''`
  parancsot futtatja egy tranzakcióban; a `cv_id` marad a bejegyzésen. (5) A hash tömör JSON (`separators=(",", ":")`), az időpont UTC-ben. (6) A
  tisztítás: rejtett karakter ki, vezérlő és sortörő karakter szóköz, szóközök összevonva, 200 karakternél „…”; a surrogate is szóköz, hogy a hash
  kódolása ne hasaljon el. (7) A zárt fájl és a repr tesztjét, valamint a „csak egy hívója van” tesztet a két tesztfájl végére adtam.
  A hét napjainak nevei harmadszor szerepelnek a kódban (`constraints.py`, `calendars.py`, itt). Leggyengébb pont: a levél törzse fix sablon,
  ezért a „Interjúztatók:” egy névnél is többes számban áll (a teszt ezt kéri); a `secure_delete` csak a fájl bájtjait törli, a fájlrendszer
  korábbi blokkjait (SSD, mentés) nem.
- 2026-12-14, vezénylő átnézés: a kód és a két levél rendben. Javítva, teszt előbb: egy interjúztatónál egyes szám („Interjúztató: …”); a hét napjainak nevei egy
  helyen vannak (`tools/calendars.py`, `DAY_NAMES`); a `test_domain.py` mintája megkapta a két új mezőt. Ugyanitt a T-32 sablonkérdése: a ponttal végződő
  ESCO-név („Terméket rendel vevőknek.”) után nem marad pont a kérdőjel előtt. A folyamatok közötti egyszeri küldés tesztje és az interjúztatók számának korlátja a T-33-ban.
- 2026-12-14, vezénylő, a csomag átnézése után: az átnéző nem talált utat jóváhagyás nélküli vagy kétszeri küldésre, sem a cím kiszivárgására. Szigorítás: a címzett
  pontosan egy cím lehet; a sortörést, két címet vagy nevet tartalmazó érték `NoRecipient`. Ismert korlát: az `OutboxEntry.model_dump()` a címet és a levelet is
  kiírja (a bejegyzés tárolási típus), ezért a T-33 végpontja saját, cím és levél nélküli típust ad vissza. A törlés után a mentési napló (rollback journal)
  felszabadított blokkjai a lemezen maradhatnak.
