# T-32 – Interjú-megkötések (8.4) és interjúkérdések

| Mező | Érték |
|---|---|
| Fázis | F3 |
| Szelet | 2. szelet (interjú és jóváhagyás) |
| Méret | M |
| Típus | normál |
| Függ ettől | T-03, T-18, T-30 |
| Állapot | implemented |
| Ág | `feat/t-32-interju-megkotesek-es-kerdesek` |
| Design-hivatkozás | `docs/DESIGN.md` § 7 (Interjúkérdések), 8.1 (`interview_questions.v1`), 8.4, 9.1; STATUS Q56, Q69, Q86 |

## Cél

A `plan` megkötéseit kód ellenőrzi az üzenet szövegéből, és a felhasználó visszaigazolást kap a dátummal. Minden
`not_found` készséghez pontosan egy interjúkérdés jár: legfeljebb öt LLM-es, a többi sablon, a modell kérdéseit
a kód ellenőrzi.

## Hatókör

Módosítható fájlok:

- `src/esco_hr_agent/guards/constraints.py`, `guards/forbidden.py`
- `src/esco_hr_agent/tools/questions.py`
- `src/esco_hr_agent/prompts/interview_questions.v1.md`
- `src/esco_hr_agent/graph/messages.py`, `graph/render.py` (csak a sablonkérdés közös helyre költöztetése)
- `tests/guard/test_constraints.py`, `tests/tools/test_questions.py`, `tests/tools/test_question_checks.py`

Nem része a kártyának:

- A `prepare_interview` csomópont (T-33). A `plan` csomópont módosítása a megkötés-összevetés bekötéséhez
  (T-33).

## Elfogadási kritériumok

- **AC-1:** `resolve_constraints(message, llm_constraints, today) -> ResolvedConstraints(day, part, week,
  confirmation_text, mismatch)`. A kód a magyar nap-, napszak- és hétszótár alapján a **felhasználó üzenetéből**
  olvas: „hétfő … péntek” (ragozva is: „kedden”, „keddre”), „délelőtt”, „délután”, „ezen a héten”, „jövő hét”.
- **AC-2:** Ha az üzenetben egyértelmű szó van, az az érték, akkor is, ha a modell mást mondott; az eltérés
  `mismatch`-ben (a trace-be kerül). Példa: üzenet „jövő hét keddre”, modell „hétfő” → kedd.
- **AC-3 (negatív):** Ha a modell olyat ad, amire az üzenetben nincs szó, az érték kiesik (`None`).
- **AC-4:** Több nap az üzenetben: a kód egyiket sem választja, minden napon keres (`days` lista), a
  visszaigazolás mindet kiírja.
- **AC-5:** Visszaigazolás: „Így értettem: jövő hét kedd, 2026. december 22.” (a dátum az adott `today`-ből
  számolt; a hét hétfőtől vasárnapig tart; a dátumformátum „ÉÉÉÉ. hónapnév N.” magyar hónapnévvel).
- **AC-6 (negatív):** A megkötéseket a kód **csak `interview_prep`** szándéknál tartja meg; minden más
  szándéknál `None` (az L1-ben a qwen3 akkor is kitöltötte).
- **AC-7:** `template_question(skill_name)` = „Dolgozott már olyan helyzetben, ahol erre volt szükség:
  {készség}? Mondana rá példát?”. A `questions_for(gap_rows, options, llm, ...)`: minden `not_found` kötelező
  készséghez pontosan egy kérdés (STATUS Q69); a `pending` készségre nem készül kérdés, és a visszaadott
  `pending_count` megadja, hányra nem.
- **AC-8:** Az LLM legfeljebb **5** készségre ír kérdést (`interview_questions.v1`, `num_predict=400`, séma:
  `{"questions":[{n, question}]}`, legfeljebb 5); az ötöt `interview_options.highlighted` adja (legfeljebb 5), alap:
  a kötelező készségek közül az első öt, név szerint rendezve. A többire sablon; a `source` mező mindenhol
  `llm` vagy `template`.
- **AC-9 (negatív):** A modell kérdéseit a kód ellenőrzi; a kérdés a **sablonra cserélődik**, ha: a sorszám nem
  létezik a promptban; egy készséghez több kérdés jön (az első marad, a többi eldobva); védett tulajdonságra
  kérdez (DESIGN 7: kor, család, gyerek, egészség, vallás és társaik); üres. A tiltás kifejezésekre illeszt („életkor”,
  „hány éves”, „családi állapot”, „gyereke”, „gyermeket tervez”, „egészségi állapot”), nem szótövekre, és nem
  számít a szó, ha a készség nevében is benne van. Ezért a „Korábban dolgozott…”, a „korszerű” és a
  gyermekfelügyelethez írt kérdés megmarad.
  Minden csere okkal a trace-be kerül.
- **AC-10 (negatív):** Érvénytelen JSON kétszer, vagy `LlmUnavailable`: az összes kérdés sablonos, a
  `source="template"`, a `fallback_reason` kitöltve; nincs hiba a válaszban.
- **AC-11:** CV nélküli út (`interview_prep` CV nélkül): a kérdések a foglalkozás kötelező készségeire szólnak
  (`rows` helyett a készséglista), ugyanazokkal a szabályokkal.
- **AC-12:** A modell sorszámot kap (nem URI-t), a készség-URI-t a kód teszi vissza.

## Tesztterv

| AC | Teszt fájl | Esetek | Mock / valódi modell |
|---|---|---|---|
| AC-1 | `tests/guard/test_constraints.py` | kedd/kedden/keddre; délután; jövő hét | mock |
| AC-2 | `tests/guard/test_constraints.py` | modell: hétfő, üzenet: kedd | mock |
| AC-3 | `tests/guard/test_constraints.py` | modell: péntek, üzenet nem említ napot | mock |
| AC-4 | `tests/guard/test_constraints.py` | „kedd vagy csütörtök” | mock |
| AC-5 | `tests/guard/test_constraints.py` | 2026. december 22. szöveg; hét határa | mock |
| AC-6 | `tests/guard/test_constraints.py` | nem `interview_prep` szándék | mock |
| AC-7 | `tests/tools/test_questions.py` | sablon; pending nincs | mock |
| AC-8 | `tests/tools/test_questions.py` | 8 készség: 5 llm + 3 sablon; kiemelt készségek | mock |
| AC-9 | `tests/tools/test_question_checks.py` | rossz sorszám; kettős kérdés; tiltott szavak; üres; „Korábban…” és gyermekfelügyelet → megmarad | mock |
| AC-10 | `tests/tools/test_questions.py` | kétszer rossz JSON; `unavailable()` | mock |
| AC-11 | `tests/tools/test_questions.py` | CV nélkül | mock |
| AC-12 | `tests/tools/test_questions.py` | a prompt szövegében nincs URI | mock |

## Megjegyzések az implementálónak

- Kiindulás (másolni): `spikes/llm-hu-quality/fixtures/prompts/interview_questions.v1.md` és a spike
  sémája (`questions_model`, `fixtures/schemas.py`); a tiltott kifejezések listája a `guards/forbidden.py`-ban
  van. A T-20 listája (`guards/citations.py`) másról szól (a jelöltről mondott ítélet), nincs közös rész.
- Pontosítás: a „hét” kezdete és a dátumformátum a DESIGN-ban nincs rögzítve; a hétfő a hét első napja.
- A `today` paraméter a hívótól jön (nincs rendszeróra).

## Pontosítások (2026-12-14, a kész kódhoz igazítva)

Az alábbiak felülírják a fenti AC-k érintett részeit.

**Megkötések (`guards/constraints.py`)**

- **Aláírás (AC-1, AC-4, AC-6):** `resolve_constraints(message: str, proposed: SchedulingConstraints | None, today: date, *,
  intent: Intent) -> ResolvedConstraints | None`; más szándéknál, mint `interview_prep`: `None`. A `ResolvedConstraints`
  fagyasztott modell: `days: tuple[Weekday, ...]` (a hét sorrendjében, ismétlés nélkül), `part`, `week`
  (`this_week`/`next_week`), `confirmation_text: str | None`, `mismatch: tuple[str, ...]` (az eltérő mezők neve: `weekday`,
  `part_of_day`, `week`), `not_used: tuple[str, ...]`. A `day_constraint(today) -> DayConstraint | None` a T-30 típusát
  adja (`week` → `first`/`last`: hétfő–vasárnap); megkötés nélkül `None`. Gombnál (`intent_hint`) nincs modelljavaslat: a
  `proposed=None` ugyanúgy a szövegből olvas.
- **Csak teljes, zárt szóalak számít:** a hét napneve a ragjaival (`kedd, kedden, keddre, keddi, keddig, keddtől`, …),
  ékezet nélkül és nagybetűvel is. A „Szombathely”, „szombathelyi” nem szombat, a „hét főre” nem hétfő, a „kedves” nem kedd.
- **„jövő kedden”, „jövő hétfőn”** = a jövő hét napja; „ezen a héten”, „e héten”, „a héten” = `this_week`; „jövő hét/héten/heti” =
  `next_week`. „reggel” = délelőtt. A „de.” rövidítést nem olvassuk (kötőszó is). Két napszak vagy két hét egyszerre: `None`.
- **Tartomány:** „hétfőtől szerdáig” = hétfő, kedd, szerda.
- **Tagadás:** a tagmondatot vessző, pont, pontosvessző és a „hanem”, „de”, „inkább”, „viszont” zárja. Tagadott tagmondat („nem”,
  „ne”, „kivéve”, „kivételével”) napja **kizárt nap**: „bármikor, csak kedden nem” = hétfő–péntek kedd nélkül; „kedd nem jó, inkább
  szerda” = szerda. Ha a tagadott tagmondatban nap és napszak vagy hét is van, a tagmondatból semmit nem használ, és `not_used`-ba
  kerül. Tagadott napot soha nem ad vissza keresett napként.
- **A tagadás hatóköre (a csomag átnézése után):** a vessző nem zárja le a felsorolást. „hétfőn, kedden nem jó” és „nem érek rá hétfőn,
  kedden és szerdán” = minden felsorolt nap kizárt; az „és”, a „vagy”, a „csak” és a tartomány lezárja a listát („hétfő vagy kedd, szerda
  nem” = hétfő, kedd). Az egyedül álló „nem jó” az előtte álló napra szól („kedd, nem jó”, „kedden inkább nem”). „nem kedden, szerdán” =
  szerda; „nem hétfőn, kedden és szerdán” kétértelmű: a kedd és a szerda kimarad, és ezt kimondja. Tagad a „rossz”, „nehéz”, „zsúfolt”,
  „tele” is, a „nem rossz” viszont elfogad. A „jövő héten hétfőn nem” mondatban a hét az egész mondat kerete, megmarad.
- **Nyitott tartomány kérésben:** „szerdától” = szerda–péntek, „szerdáig” = hétfő–szerda.
- **Semmi nem esik ki szó nélkül:** az óra a „kor” nélkül is `óra` („kedden 14.30”, „kedd délután 3”, „háromkor”, „délben”); ha több napból és
  két napszakból nem derül ki, melyik melyikhez tartozik, `napszak naponként`. „csüt”, „pént”, „hétf”, „szomb” napnév; az egybetűs („K”, „Cs”) és
  az elgépelt nap nem (ismert korlát: nincs a visszaigazolásban).
- **Múlt:** „múlt”, „előző”, „elmúlt” után álló nap vagy hét nem kérés.
- **Amit felismer, de nem tud használni** (`not_used`, rögzített nevekkel, a szöveg idézése nélkül): `dátum` (pl. „december
  22-én”, „12.22.”, „2026-12-22”), `óra` (pl. „10 órakor”, „10:00”), `holnap` („ma”, „holnap”, „holnapután”), `hétvége`, `két hét múlva`,
  `tagadás`. A visszaigazolás ezt is kimondja, hogy a felhasználó ne higgye, hogy figyelembe vettük.
- **Visszaigazolás (AC-5), pontos szövegek:** „Így értettem: jövő hét kedd, 2026. december 22.”; napszakkal „Így értettem: jövő hét
  kedd délután, 2026. december 22.”; több nap: „Így értettem: jövő hét kedd vagy csütörtök, 2026. december 22. vagy 2026. december
  24.”; hét nélkül nincs dátum: „Így értettem: kedd (a következő két hétben).”; csak hét: „Így értettem: jövő hét (2026. december
  21. – 2026. december 27.).”; csak napszak: „Így értettem: délután (a következő két hétben).”. Ha `not_used` nem üres, a végén: „Ezt nem
  tudtam figyelembe venni: dátum, óra.” Ha semmi nincs: `None`.
- **Dátumformázó:** `hungarian_date(day: date) -> str` („2026. december 22.”), nyilvános; a T-31 is ezt használja.
- **Döntések a tesztek nyitott pontjairól:** csak fel nem használt kérésnél a visszaigazolás csak a második mondat („Ezt nem tudtam
  figyelembe venni: dátum, óra.”). Az aktuális hét neve a szövegben „ezen a héten” („Így értettem: ezen a héten kedd, 2026. december 15.”).
  `mismatch`-be kerül az az érték is, amelyet csak a modell adott. A tagadott tartomány minden napja kizárt; ha így egy munkanap sem
  marad, `days` üres, és `tagadás` kerül a `not_used`-ba (az üres naphalmaz a keresőnek „bármelyik nap”, ezt ki kell mondani).
- **Múltbeli nap:** „ezen a héten hétfő” szerdán: a nap dátuma kiíródik, a kereső (ablak: holnaptól) üres listát ad; nem hiba.

**Kérdések (`tools/questions.py`)**

- A sablon szövege ma a `graph/messages.py` `interview_question` függvénye; ez költözik ide `template_question` néven, és a
  `graph/render.py` innen veszi (egy szöveg egy helyen). A `test_compose.py` változatlanul zöld.
- **Típusok:** `AskedSkill(uri, label)`; `skills_to_ask(rows) -> tuple[tuple[AskedSkill, ...], int]`: a kötelező `not_found` sorok, és
  a kötelező `pending` sorok száma; `skills_of_occupation(occupation, catalogue) -> tuple[AskedSkill, ...]` (AC-11, a név a
  `display_name`-ből). `async questions_for(skills, occupation_label, llm: LLMClient, *, highlighted: Sequence[str] = ()) ->
  QuestionSet`; `QuestionSet(questions: tuple[InterviewQuestion, ...], fallback_reason: str | None, replaced:
  tuple[ReplacedQuestion, ...])`, ahol `ReplacedQuestion(skill_uri | None, reason)`; a modell elvetett szövege sehol nem marad meg.
- **Sorrend:** elöl a modellnek adott legfeljebb öt készség, utána a többi; mindkettőn belül név szerint (ékezet és nagybetű nélkül
  összevetve). A `highlighted` készség-URI-k listája; idegen, ismétlődő vagy nem `not_found` elemet a kód kihagy; ha kevesebb mint
  öt marad, a többi hely üresen marad (a felhasználó választott), ha egy sem, az alap öt.
- **Üres készséglista:** nincs LLM-hívás, üres `questions`, `fallback_reason=None`.
- **Séma:** `{"questions": [{"n": int, "question": str}]}`, 1–5 elem. A prompt csak a sorszámot, a készség nevét és a foglalkozás nevét
  kapja, címkézett blokkban; URI és az üzenet szövege nem kerül bele.
- **Okok (AC-9):** `unknown_number`, `repeated`, `protected`, `empty`, `link` (URL vagy e-mail-cím), `too_long` (300 karakter fölött),
  `missing` (a modell nem adott kérdést a készségre), `markup` (HTML, Markdown-hivatkozás, vezérlőkarakter, betűnként széthúzott szó), `off_topic`
  (a kérdésben nincs se a készség, se a munka szava: „Hány testvére van?”), `not_a_question` (se kérdőjel, se kérés). A szóközök és sortörések egy szóközzé olvadnak.
- `ReplacedQuestion.skill_uri`: `unknown_number`-nél `None`, minden más oknál a készség URI-ja. A promptban a készség sora a sorszámmal
  kezdődik („1. Főzés”), 1-től számozva. Ismeretlen készség-URI a `skills_of_occupation`-ben `UnknownUri` (adathiba, nem nyeljük el).
- **Tiltott kifejezések:** a DESIGN 7 „társai” itt: várandósság, vallás, származás, nemzetiség, politikai nézet. a „hány éves” csak akkor tiltott, ha nem tapasztalatról szól: „Hány éves tapasztalata van…” megmarad. A
  készség nevében szereplő **kifejezés** ad felmentést, nem a szótő: a „gyermekek felügyelete” készségnél a „Hogyan felügyelt
  gyermekeket?” megmarad, a „Van gyermeke?” itt is kiesik. Ez lista: a rajta nem szereplő megfogalmazás átjut (ismert korlát).
- **AC-10, `fallback_reason`:** `llm_unavailable`, `invalid_output`, `context_overflow`.
- Amit a kód nem tud ellenőrizni: hogy a kérdés jó magyarsággal és pontosan a készségről szól-e. Ezt a T-37 és a T-42 méri; a T-37 azt is, hogy
  az `off_topic` hány jó kérdést dob ki.

## Napló

- (üres)
- 2026-12-14, test-engineer: 4 új fájl (`tests/guard/test_constraints.py`, `tests/tools/test_questions.py`, `tests/tools/test_question_checks.py`,
  `tests/support/questions.py`), 492 eset; implementáció nélkül importhibával buknak, eldobható mintamegoldással 490 zöld és a 2 várt bukás
  (a sablon helye, a promptfájl). Hét szándékos hibából hetet elkapnak.
- 2026-12-14, vezénylő: átolvastam; a nyitott pontokat fent eldöntöttem, két tesztet hozzáadtam a tagadott tartományra, a délelőtti naptártesztet
  pontos értékre szigorítottam.
- 2026-12-14, implementáló: kész a `guards/constraints.py`, a `guards/forbidden.py`, a `tools/questions.py` és az `interview_questions.v1.md`; a sablonkérdés
  a `graph/messages.py`-ból a `tools/questions.py`-ba költözött, a `graph/render.py` innen veszi (a `test_compose.py` változatlanul zöld). A tesztek
  zöldek (T-32: 538 + a saját kiegészítések; `tests/tools`, `tests/guard`, ruff, mypy). Döntések, amelyeket a kártya nem mondott ki: (1) a szöveg
  egyszer, lineárisan tokenekre bomlik (`forbidden.tokens`, ékezet nélkül, kisbetűvel), nincs visszalépő reguláris kifejezés; 50 000 karakternyi
  majdnem-találat 0,05 s alatt lefut. (2) A dátumot és az órát előfeldolgozás cseréli egy-egy jelölőre, így a „12.22.” pontjai nem vágnak tagmondatot.
  (3) A tagadott tagmondat napja kizárt marad akkor is, ha napszak vagy hét is van benne (azokat eldobja, `tagadás` kerül a `not_used`-ba): „kedd délután
  nem jó” nem hagyja a keddet keresett napnak. (4) A „foglalt”, „elfoglalt”, „nincs”, „se/sem”, „szabadságon”, „lehetetlen”, „kizárt” is tagadó szó
  („kedden foglalt vagyok”); „nem csak/csupán/kizárólag” nem az. (5) A „hétfő–szerda” kötőjeles (és gondolatjeles) tartomány; a „keddje”, „szerdája”
  birtokos alak nap. (6) Az „este” új rögzített név a `not_used`-ban (a kereső 8–17 között keres, a kérést nem tudja teljesíteni). (7) A tiltott
  kifejezések szavai zárt végződéslistával illeszkednek (`stem+`), a „gyermeke” és társai felsorolt alakok, hogy a „gyermekek” ne essen ki; a „vallási”,
  „szülők”, „beteg a kolléga” megmarad. (8) Ismétlődő készség-URI-t a `questions_for` egynek vesz. Két teszt-állítás kiegészítése a fájlok végén,
  „additions of the T-32 implementer” jelzéssel. Szándékos hibák (19) közül a tesztek mindet elkapják, két első kísérlet (rosszul írt hiba) után.
  Leggyengébb pont: a tagadás hatóköre a tagmondat, ezért a „nem tudom kedden vagy szerdán” (vessző nélkül) mindkét napot kizárja (kevesebbet használ,
  de nem mondja ki); a javítás egy zárt lista a nem tagadó „nem”-ekről („nem tudom”, „nem számít”), mérve a T-37-ben. A tiltott kifejezések listája
  felsorolás: a nem szereplő megfogalmazás átjut („Honnan jött Magyarországra?”).
- 2026-12-14, vezénylő, átnézés: saját mondatokkal próbálva két hibát találtam, mindkettő a tagadásnál. (1) „A kedd nem gond”, „nem baj, ha kedd”: a
  kód a keddet zárta ki; a „nem” utáni elfogadó szavak (gond, baj, probléma, rossz, akadály, számít, zavar) zárt listája ezt megszünteti. (2) „Szerdáig nem
  érek rá”: csak a szerdát zárta ki, a hétfőt és a keddet felajánlotta; tagadásban a nyitott „-ig” és „-tól” a teljes szakaszt kizárja. A „nem tudom kedden
  vagy szerdán” se nem kérés, se nem kizárás, ezt a visszaigazolás kimondja. Szó nélkül elvesző fordulatok most a fel nem használtak között vannak: „de.”,
  „szerda után”, „a hét elején”, „jövő hónapban”, „8 és 10 között”; a „du.” délután. A `tagadás` a szövegben így jelenik meg: „hogy mikor nem jó”.
  24 új teszteset, a javítás előtt 22 bukott.
- 2026-12-14, vezénylő, a csomag átnézése után (tesztek előbb, 73 bukott): (1) a tagadás hatóköre a „Pontosítások” szerint; a legsúlyosabb hiba a
  „hétfőn, kedden nem jó” volt, amelyből a hétfő keresett nap lett. (2) A kérdéseknél a lista mellé szerkezeti ellenőrzés került. Az első változat
  („legyen a kérdésben a készség szava”) a kártya saját jó kérdéseit is kidobta, ezért a munka szavai is elegendők; a modellmérés kilenc rögzített
  kérdése mind átmegy. (3) Két teszt mintaszövege („Egy?”, „Az első kérdés?”) valódi kérdés lett, az állításuk változatlan; a nyitott „-ig/-tól”
  alakok kikerültek az egy napot váró AC-1 tesztből, mert kérésben tartományt jelentenek (külön teszt írja le). Leggyengébb pont: a munka szavait
  tartalmazó, listán kívüli személyes kérdés („Hogyan viseli a munkát a korában?”) átjut; ezt a jóváhagyó ember látja, és a T-37 számolja.
