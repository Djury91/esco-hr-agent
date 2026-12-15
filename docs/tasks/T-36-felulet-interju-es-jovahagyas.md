# T-36 – Felület III: jóváhagyás, interjú-lap, `cv_skills` lista

| Mező | Érték |
|---|---|
| Fázis | F3 |
| Szelet | 2. szelet (interjú és jóváhagyás) |
| Méret | M |
| Típus | solo |
| Függ ettől | T-27, T-33, T-34 |
| Állapot | new |
| Ág | `feat/t-36-felulet-interju` |
| Design-hivatkozás | `docs/DESIGN.md` § 4.3 (jóváhagyás), 8.4, 11.2, 11.3 (utolsó bekezdés), 13; STATUS Q56, Q69, Q86 |

## Cél

A felhasználó látja és jóváhagyhatja a meghívó piszkozatát (a felismert nap visszaigazolásával), az interjú-lapon
kiválaszthatja az öt kiemelt készséget és a naptárakat, a `cv_skills` eredményét listában látja.

## Hatókör

Módosítható fájlok:

- `src/esco_hr_agent/ui/approval.py`, `ui/interview.py`, `ui/cv_skills.py`, `ui/sidebar.py`
  (naptárválasztó, interjú-beállítások), `ui/app.py`, `ui/client.py` (`outbox`), `ui/texts.py`
- `tests/ui/test_approval.py`, `tests/ui/test_interview_tab.py`, `tests/ui/test_cv_skills_view.py`,
  `tests/ui/test_unavailable.py`

Nem része a kártyának:

- A foglalkozás- és készség-megerősítés (T-26, T-27).

## Elfogadási kritériumok

- **AC-1:** Jóváhagyási lap (`interrupt`, `type="approval"`): a piszkozat szerkeszthető szövege, a
  visszaigazolt nap („Így értettem: jövő hét kedd, 2026. december 22.”), a javasolt időpontok (legfeljebb 3),
  „Jóváhagyom és elküldöm” és „Elutasítom” gomb.
- **AC-2:** A „Jóváhagyom és elküldöm” a `resume` végpontot hívja `{"approval": {"decision": "approve",
  "draft_hash": <a lapon mutatotthoz tartozó>, "edited_body": <szerkesztett szöveg vagy null>}}` értékkel; az
  „Elutasítom” `reject`-tel.
- **AC-3 (negatív):** Érvénytelen jóváhagyás (422) hibaüzenetet ad, a lap nyitva marad; **a „Jóváhagyom” gomb
  nem küld semmit** a piszkozat betöltése előtt, és kétszeri kattintás sem küld két folytatást.
- **AC-4:** Az interjú-lap (oldalsáv és fül): interjúztatói naptárak választása (a T-30 három szintetikus naptára),
  időtartam, legfeljebb 5 kiemelt készség választása (alap: az első öt kötelező készség, név szerint). A válasz
  kiírja, hány `pending` készségre nem készült kérdés.
- **AC-5 (negatív):** Hatnál több kiemelt készség nem választható ki (a felület 5-nél megáll).
- **AC-6:** Az interjúkérdések forrása (`llm` / `template`) látszik; a nem talált készség mellett a felirat
  „nem találtam rá bizonyítékot a CV-ben”.
- **AC-7:** `cv_skills` eredménye: jelöltenként lista a CV készségeivel, a bizonyító sorral és a javasolt ESCO-
  készséggel, „javaslat” felirattal, megerősítés és lefedettség nélkül.
- **AC-8 (negatív):** `unavailable` állapotnál (a modell vagy a keresés nem elérhető) a felület a válasz szövegét
  hibajelzésként mutatja, „Újra” gombbal; találat vagy táblázat nem látszik.
- **AC-9:** A kiküldött meghívók listája (`/v1/outbox`) megjelenik egy „Kimenő levelek (mock)” fülön.
- **AC-10:** A négy gyorsgomb mind elérhető (T-26 AC-4 letiltása megszűnik, ha a `/ready` `features` mind a négyet
  tartalmazza).
  A foglalkozáshoz kötött tiltás (T-26 AC-14) marad.
- **AC-11 (negatív):** A felület nem mutat nyers e-mailt a jóváhagyási lapon: csak a címzett-helyőrzőt.

## Tesztterv

| AC | Teszt fájl | Esetek | Mock / valódi modell |
|---|---|---|---|
| AC-1 | `tests/ui/test_approval.py` | lap tartalma | mock |
| AC-2 | `tests/ui/test_approval.py` | jóváhagyás/elutasítás törzse; szerkesztett szöveg | mock |
| AC-3 | `tests/ui/test_approval.py` | 422; dupla kattintás | mock |
| AC-4 | `tests/ui/test_interview_tab.py` | naptárak, időtartam, kiemelt készségek | mock |
| AC-5 | `tests/ui/test_interview_tab.py` | 6. készség | mock |
| AC-6 | `tests/ui/test_interview_tab.py` | forrás-jelölés; szöveg | mock |
| AC-7 | `tests/ui/test_cv_skills_view.py` | lista | mock |
| AC-8 | `tests/ui/test_unavailable.py` | modell nem elérhető; keresés nem elérhető | mock |
| AC-9 | `tests/ui/test_interview_tab.py` | kimenő levelek | mock |
| AC-10 | `tests/ui/test_interview_tab.py` | gombok engedélyezve | mock |
| AC-11 | `tests/ui/test_approval.py` | a lap szövege | mock |

## Megjegyzések az implementálónak

- A `draft_hash` a lapra betöltött payloadból jön, nem a felület számolja.
- Az „5-nél megáll” szabályt a felület és az API egyaránt érvényesíti (a T-33 `interview_options` ellenőrzése);
  ha az API nem ellenőrzi, jelezd a naplóban.

## Pontosítás a T-33-ból

- A lap adatai kész adatok: futás közben az `interrupt` payloadja (`draft`, `has_recipient`, `questions`, `pending_count`, `day_confirmation`, `slots`), utána a `final.interview`.
- Egy interjú egy jelöltről szól (Q118): több CV-nél a lapon jelöltet kell választani, és a kérés `cv_ids` mezőjében csak ez az egy megy.
- A naptárak neve a `GET /v1/interviewers`-ből jön. `has_recipient: false` esetén a lap előre jelzi, hogy nincs e-mail-cím, és a „Jóváhagyom és elküldöm” gomb tiltott; a szöveg másolható.
- A szerkesztett levélben az időpont sora nem változhat (Q119); a 422 (`time_line_changed`) szövege: „Az időpont sorát nem lehet átírni. Másik időponthoz kérj új időpontot.”

## Pontosítás a 13. csomag átnézéséből (STATUS Q133)

- A jóváhagyásra váró levél mellett mindig látszik a kód által ellenőrzött időpont (a `draft.slot`), a levél
  szövegétől külön. A kód csak az „Időpont:” sort ellenőrzi; ha a szerkesztett szöveg máshol más időpontot ír
  („Találkozunk szerdán 12-kor”), azt nem veszi észre, ezért a döntést hozó embernek a mező mellett kell látnia,
  mi az érvényes időpont.

## Napló

- (üres)
