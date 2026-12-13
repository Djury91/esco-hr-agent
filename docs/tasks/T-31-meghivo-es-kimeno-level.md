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
- `src/esco_hr_agent/api/cv_store.py` (`resolve_contact` — T-22, bővítés csak ha hiányzik)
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

## Napló

- (üres)
