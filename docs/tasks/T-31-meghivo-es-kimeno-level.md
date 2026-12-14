# T-31 – `draft_invitation`, `send_invitation` és a mock outbox

| Mező | Érték |
|---|---|
| Fázis | F3 |
| Szelet | 2. szelet (interjú és jóváhagyás) |
| Méret | M |
| Típus | normál |
| Függ ettől | T-22, T-30 |
| Állapot | new |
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
  12:00–13:00”, „Interjúztatók: …”, „Helyszín: …” (ha nincs megadva: „A helyszínről külön egyeztetünk.”), visszajelzés kérése,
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
- **Óra:** az időbélyeget az `Outbox` órája adja, időzónával; a teszt rögzített órát ad.

## Napló

- (üres)
