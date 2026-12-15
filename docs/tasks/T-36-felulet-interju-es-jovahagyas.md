# T-36 – Felület III: jóváhagyás, interjú-lap, `cv_skills` lista

| Mező | Érték |
|---|---|
| Fázis | F3 |
| Szelet | 2. szelet (interjú és jóváhagyás) |
| Méret | M |
| Típus | solo |
| Függ ettől | T-27, T-33, T-34 |
| Állapot | implemented |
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

- 2026-12-15, implementáló ügynök (solo, a tesztek előbb): **implemented**.
  - **Mi készült.** Új modulok: `ui/approval.py` (a jóváhagyási lap: piszkozat szerkeszthető szövege, címzett-helyőrző, tárgy, az ellenőrzött időpont külön, „Jóváhagyom és elküldöm” / „Elutasítom”), `ui/interview.py` (oldalsávi interjú-beállítások: naptárak a `GET /v1/interviewers`-ből, időtartam, legfeljebb 5 kiemelt készség, jelölt-választó; az interjú-lap; „Interjú” és „Kimenő levelek (mock)” fül), `ui/cv_skills.py` (a `cv_skills` lista). Módosult: `ui/chat.py`, `ui/state.py`, `ui/sidebar.py`, `ui/app.py`, `ui/client.py` (`interviewers()`, `outbox()`), `ui/errors.py`, `ui/texts.py`, `ui/selection.py`.
  - **Döntések.**
    - A kód-ellenőrzött időpontot (Q133) a **piszkozat eredeti szövegének „Időpont:” soraiból** olvassa a lap, és a szerkesztőmezőtől külön, mindig kiírja, mellette a figyelmeztetéssel („a levél többi részében szereplő időpontot nem ellenőrzöm”). Az `interrupt` payloadjában a `draft` nem tartalmaz `slot` mezőt (csak `subject`, `body`, `draft_hash`, `recipient_placeholder`), ezért nem a `draft.slot`-ot olvassuk. Az „Időpont:” sor pontosan az, amit a szerver `edit_problem`-je is összevet. Ha a piszkozatban nincs ilyen sor, a „Jóváhagyom” tiltott (fail closed).
    - A `draft_hash` a lapra töltött payloadból jön és a gomb argumentumaként a kirajzoláskor rögzül; `chat.request_approval` csak akkor sorba állít, ha ez egyezik a nyitott jóváhagyás hash-ével. A szerkesztett szöveg a kattintáskor, a `session_state`-ből olvasódik, és csak akkor megy `edited_body`-ként, ha eltér az eredetitől; az „Elutasítom” soha nem visz szöveget.
    - A jóváhagyás `interrupt` payloadja `draft` objektum nélkül törött esemény (Váratlan hiba, lap nem nyílik): a `test_chat_logic.py` egy régi tesztje (`type="approval"`, üres payload) az „ismeretlen interrupt” példája, és így változatlanul zöld marad. Üres vagy hash nélküli `draft` objektumnál a lap megnyílik, figyelmeztetéssel és tiltott gombokkal.
    - Dupla kattintás: a gombok futás közben tiltottak (a `busy` jelző), és a `request_approval` is eldobja a másodikat (`pending` már van).
    - 422: `errors._known` az `approval` helyű problémáknál először az `APPROVAL_DETAILS` mondatait nézi (`time_line_changed` a kártya szövegével, `hash_mismatch`, `empty`, `not_encodable`, `not_asked`); a lap nyitva marad, a szerkesztés megmarad.
    - Az interjú-beállítások csak a „Interjú előkészítése” gombbal mennek (hinttel, a gépelt szöveg hint nélkül megy, T-26 szabály). Az `interview_options` kimarad, ha minden az alap (nincs naptár, 60 perc, nincs kiemelés), így a régi tesztek törzsei változatlanok. Több CV-nél a jelölt választása kötelező, és csak az az egy megy a `cv_ids`-ban (Q118); egy CV-nél nincs `cv_ids`.
    - A kiemelhető készségek az `GET /v1/esco/occupation` `essential_skills` listájából jönnek (`Occupation.essential`, a `selection._named` tölti, külön kérés nélkül); az alap az első öt név szerint (ékezet és kisbetű nélkül rendezve, mint a szerver `fold`-ja).
    - Az 5-nél megállást a felület (`max_selections=5`, `InterviewSettings.extras()` levágja), a Streamlit (6. kijelölésnél kivételt dob, ezt egy teszt rögzíti) és az API is érvényesíti (`InterviewOptionsBody.highlighted` `max_length=5`, 422); a jelzendő eset („ha az API nem ellenőrzi”) nem áll fenn.
    - AC-8: `unavailable` státusznál a válasz szövege `st.error`, alatta a régi státusz-felirat (a `test_app.py` régi tesztje ezt várja), forrás, szakasz és táblázat nincs, a legújabb válasz alatt „Újra” gomb (`request_retry`: az utolsó üzenet törzse újra megy, új sor nélkül). A RAG panel (nyomkövetés) marad.
    - AC-9: a kimenő levelek listája nem töltődik minden futásnál: a „Lista frissítése” gombra, és kiküldött levél után (`final.interview.sent_at` → `outbox_stale`) olvasódik.
    - AC-10: a négy gyorsgomb engedélyezése már a T-26 `features` logikájából következett; a T-36 csak a jelölt-választás feltételt adta az interjú-gombhoz. A teszt a viselkedést rögzíti.
    - A fül (`st.tabs`) csak akkor jelenik meg, ha a `/ready` `features` tartalmazza az `interview_prep`-et, vagy van lap: a T-27 tesztjei (`not app.tabs`) így érintetlenek.
    - A nap-visszaigazolás szövege („Így értettem: …”) a szervertől jön, a lap nem alakítja át. Az időpontok magyar formázása az ISO szöveg saját eltolásával készül (a szerver Budapest-időben küldi), időzóna-adatbázis nélkül.
  - **A kártya listáján kívüli fájlok.** `ui/chat.py`, `ui/state.py`, `ui/errors.py`, `ui/selection.py` (a közös állapot, az `interrupt` kezelése, a 422-szövegek és a foglalkozás készségei nélkül nem megy), `tests/ui/ui_rig.py` (a `FakeApi` új útvonalai: `/v1/interviewers`, `/v1/outbox`, `essential_skills`; segédek; `markdown_surfaces(app, plain_types)` új paramétere). A meglévő tesztek nem változtak.
  - **Parancsok és kimenet.**
    - Piros fázis (a `src` félre téve): `pytest tests/ui/test_approval.py tests/ui/test_interview_tab.py tests/ui/test_cv_skills_view.py tests/ui/test_unavailable.py --continue-on-collection-errors` → `45 failed, 4 passed, 1 error` (a négy zöld a negatív esetek, az 1 hiba a `test_interview_tab.py` importja: `InterviewSettings` még nem volt).
    - Zöld: `uv run pytest -p no:cacheprovider -q tests/ui tests/docker/test_dockerfile_static.py` → `547 passed in 129.39s`.
    - `ruff check .` → `All checks passed!`; `ruff format --check .` → `503 files already formatted`; `mypy` → `Success: no issues found in 316 source files`.
    - A teljes `uv run poe check`-et nem futtattam (Q116: a másik ág futtatja; az orchestrator futtatja).
  - **Mutációk** (25 mutáns, mind elbukott, egyenként a megnevezett teszten): a hash-ellenőrzés kivétele, üres hash küldése, az elutasítás szöveget visz, a változatlan szöveg szerkesztésnek számít, az ellenőrzött időpont nincs kiírva, nincs ellenőrzött időpont mégis küldhető, címzett nélkül küldhető, a 422-szövegek (`approval`) kiesnek, tárgy Markdownként, a jelölt aliasa és a naptárak nevei és a kimenő levelek hibája escape nélkül, naptárak beégetve, a kiemelés nincs 5-re vágva, a mező `max_selections`-e kiesik, az alap rendezés ékezettel, a 3-nál több időpont, az `unavailable` sima válaszként, nincs „Újra” gomb, kiküldés után nincs frissítés, nincs „javaslat” felirat, a lista más futásnál is megjelenik, nem kell jelölt több CV-nél, a gomb más hash-t küld, a jóváhagyás futás után nyitva marad. Túlélő nincs. A mutáló szkript a munkamenet scratchpad-jében van, a repóban nincs.
  - **Nem futott:** valódi modell, Ollama, böngésző, a teljes `poe check`, a valódi API-val való összekötés (a lap a `FakeApi`-val fut, amely a szerver útvonalait és 422-formáit másolja; az API tesztjei külön futnak).
  - **Leggyengébb pont.** Az ellenőrzött időpont az eredeti szöveg „Időpont:” soraiból jön, mert a payload nem hordozza a `draft.slot`-ot: ha a szerver sablonja egyszer másképp írná a sort, a lap nem mutatna időpontot, és a gomb tiltva maradna (biztonságos, de zavaró). Javítás: a T-33 `_payload` kapjon `draft.slot` (`start`, `end`) mezőt, és a lap azt formázza (a sorból csak tartalék legyen); ehhez új kártya vagy a T-33 utómunkája kell. Kisebb gyengeség: az interjú-beállításokat a lap a legutóbbi kirajzoláskor tárolja, nem a kattintáskor olvassa, így egy gyors „módosít, majd kattint” a régi értéket küldheti (a Streamlit sorba állítja a két eseményt, ezért a gyakorlatban nem jelentkezik).
- 2026-12-15, vezénylő, csomag-átnézés (code-reviewer, ítélet: mehet) és javítások (STATUS Q136), a tesztek előbb (8 bukott a régi kódon):
  - **A leggyengébb pont javítva.** A T-33 `_payload` `draft.slot`-ot is küld (`start`, `end`, `participants`; a `test_approve_node` és az API `DRAFT_KEYS` tesztje bővült). A lap ezt formázza ellenőrzött időpontként (`ui/when.py`, ide költözött a `format_moment` és a `format_slot`, mert a jóváhagyó lap és az interjú-lap is használja), alatta a levél „Időpont:” sorát mutatja „nem írható át” felirattal. Küldeni a kettő közül legalább eggyel lehet; törött `slot` nem számít.
  - **Kis javítások:** a levélmező `max_chars`-a a szerver `MAX_EDITED_BODY` értéke (5000, teszt veti össze), de sosem rövidebb a piszkozatnál, mert a Streamlit levágná, és a levágott szöveg szerkesztésként menne ki; a naptárválasztó `max_selections=5` (a szerver `MAX_INTERVIEWERS`-e); a `hash_mismatch` mondata új levelet kér az „Interjú előkészítése” gombbal; jóváhagyás után megszakadt folyamnál a kimenő levelek újra lekérődnek (elutasításnál nem); a `cv_skills` lista terv nélkül a jelöltek `suggested`/`unmatched` mezőjéből dönt; a `_claims_time` megjegyzést kapott, miért elég az egyszerűbb vizsgálat.
  - **Teszt-módosítás (nem lazítás):** a „legfeljebb 3 felajánlott időpont” teszt szűrője kizárja az új ellenőrzött-időpont sort; a „nincs ellenőrzött időpont” teszt a `slot`-ot is elveszi a payloadból; a `hash_mismatch` elvárt mondata az új szöveg.
  - **Ellenőrzés:** `tests/ui` + a két payload-teszt + Docker-statikus: 613 passed; ruff, formázás, mypy (317 fájl) tiszta. Mutációs próba a javításokon: 13 mutánsból 13 elkapva (az egy túlélőt, a terv nélküli `True or …`-t, a negatív teszt erősítése után).
  - **Böngészős próba vár** (próbaablak, Q121): a levélmező szerkesztése rögzül-e a gombnyomás előtt (F1), és a választók feliratai rendben vannak-e (F6). A többi megállapítás (F7, F8) beépült.
