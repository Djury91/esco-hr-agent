"""The invented sentences of the protected-attribute tests (T-15 AC-1, AC-2, AC-13).

Everything here is made up. The T-14 review taught that tests on the card's own examples pass an
implementation that leaks half of the sentences people really write. So the cases below are many,
freely worded, and shaped the way applicants write: a field of its own (`Nem: nő`), a clause inside
a sentence, with Hungarian suffixes (`gyermekemmel`, `férjemmel`), in capitals, decomposed (NFD),
with no-break spaces, soft hyphens or zero-width characters inside the words, with a bullet, in
English. The other side is as large: professional text that only *sounds* protected has to
survive, and the Hungarian ESCO names in `data/snapshot/` are the corpus for it (about 30 000
labels and 17 000 descriptions; `esco_texts`).

Decisions the card left open, made here and kept testable:

* **Attribute types** are the ten of DESIGN 14.3: `age gender origin citizenship health
  marital_status children religion photo mothers_name`. `remove_protected(text)` returns
  `(text, counts)` (a `NamedTuple` with these two fields is fine: the tests only unpack it);
  `counts` maps a type to the number of removed pieces (a line or a clause) of that type and has
  no zero entries. A text without anything protected gives `{}`.
* **The unit of removal.** A line of the form `Label: value` whose label is a protected attribute
  goes whole. In running text the unit is a *clause*: the text between two of `,` `;` `.` `!` `?`
  ` – ` `(` `)` or the line edge, and the clause goes when it says the attribute about the
  applicant (`Házas vagyok`, `Két gyermekem van`, `34 éves`). A clause that also holds professional
  content is not removed whole when the protected part is a smaller piece of it (`Egy 34 éves
  szakács vagyok` loses only `34 éves`). Items of a `|` or `;` separated list are clauses too.
* **Tidy.** The separator that joined a removed clause goes with it; nothing else is touched:
  no change of case, no new words. A line that loses all its content is the empty string (a bullet
  or a label does not stay). The line breaks never change: `text.count("\\n")` is the same.
* **Applicant versus topic.** Only the applicant's own attributes go. The same word about the
  work stays: `gyermekfelügyelő`, `cukorbetegek diétás étrendje`, `fogyatékkal élők gondozása`,
  `lelkészként dolgoztam`, `Református Általános Iskola` (an institution is a verifiable entry),
  `iszlám pénzügyi termékek`, `Magyar (anyanyelv)` in a language list (a skill, not an origin).
* **Placeholders.** After removal no placeholder may hint at the attribute: no `[ÉLETKOR_n]`
  and no `[SZÜLDÁT_n]` of a removed age or birth date line, no `[NÉV_n]` of a removed mother or
  spouse (`tests/guard/test_twin_pair.py`).
* **Not covered** (a named limit, not a test): text that hides the word in look-alike letters
  (a Cyrillic letter inside `Vallás`), and an attribute implied without a word (a name, a
  school's name).
"""

import gzip
import json
import re
import unicodedata
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path
from typing import Final

from support.pii_cases import NBSP, SOFT_HYPHEN, ZWSP, canon, leaks

ATTRIBUTES: Final = (
    "age",
    "gender",
    "origin",
    "citizenship",
    "health",
    "marital_status",
    "children",
    "religion",
    "photo",
    "mothers_name",
)


@dataclass(frozen=True)
class Phrase:
    """A protected statement of the applicant, as it is written.

    `gone` are the fragments that must be unreadable afterwards (in any case, accent or spacing).
    `field` phrases are `Label: value` lines; the others are clauses. `exact` False means the type
    is arguable: then `attr` only has to be among the counted types.
    """

    attr: str
    text: str
    gone: tuple[str, ...]
    also: tuple[str, ...] = ()
    field: bool = False
    exact: bool = True
    lang: str = "hu"

    @property
    def attrs(self) -> frozenset[str]:
        return frozenset((self.attr, *self.also))

    @property
    def id(self) -> str:
        return f"{self.attr}:{self.text}"


def _f(attr: str, text: str, *gone: str, also: tuple[str, ...] = (), lang: str = "hu") -> Phrase:
    return Phrase(attr, text, gone, also, field=True, lang=lang)


def _c(
    attr: str,
    text: str,
    *gone: str,
    also: tuple[str, ...] = (),
    exact: bool = True,
    lang: str = "hu",
) -> Phrase:
    return Phrase(attr, text, gone, also, exact=exact, lang=lang)


# --- fields: `Label: value` lines --------------------------------------------------------------

FIELDS: Final[tuple[Phrase, ...]] = (
    # age and birth
    _f("age", "Életkor: 34 év", "34"),
    _f("age", "Életkora: 29", "29"),
    _f("age", "Kor: 41 éves", "41"),
    _f("age", "Életkor: harmincöt év", "harmincöt"),
    _f("age", "Születési dátum: 1990. 05. 12.", "1990"),
    _f("age", "Született: 1985. május 3.", "1985"),
    _f("age", "Szül. idő: 1979.02.28", "1979"),
    _f("age", "Szül.: 1982-11-30", "1982"),
    _f("age", "Születési év: 1988", "1988"),
    _f("age", "Szül. dátum: 04/12/1991", "1991"),
    _f("age", "Date of birth: 12 May 1990", "1990", lang="en"),
    _f("age", "DOB: 1990-05-12", "1990", lang="en"),
    _f("age", "Age: 34", "34", lang="en"),
    _f("age", "Born: 3 March 1985", "1985", lang="en"),
    _f("age", "Születési idő és hely: Szeged, 1985.05.03.", "1985", "Szeged", also=("origin",)),
    _f("age", "Született: Kolozsvár, 1976. július 4.", "1976", "Kolozsvár", also=("origin",)),
    # gender
    _f("gender", "Nem: férfi", "férfi"),
    _f("gender", "Nem: nő", "nő"),
    _f("gender", "Neme: férfi", "férfi"),
    _f("gender", "Neme: nő", "nő"),
    _f("gender", "Nem (férfi / nő): nő", "férfi", "nő"),
    _f("gender", "Nem/Gender: F", "gender"),
    _f("gender", "Gender: female", "female", lang="en"),
    _f("gender", "Sex: male", "male", lang="en"),
    # origin
    _f("origin", "Származás: magyar", "származás"),
    _f("origin", "Származása: cigány", "cigány"),
    _f("origin", "Nemzetiség: román", "román"),
    _f("origin", "Nemzetisége: szlovák", "szlovák"),
    _f("origin", "Etnikum: roma", "roma"),
    _f("origin", "Etnikai hovatartozás: német", "német"),
    _f("origin", "Születési hely: Kolozsvár", "Kolozsvár"),
    _f("origin", "Szülőhely: Ungvár", "Ungvár"),
    _f("origin", "Születési hely: Budapest", "Budapest"),
    _f("origin", "Származási ország: Szíria", "Szíria"),
    _f("origin", "Place of birth: Cluj", "Cluj", lang="en"),
    _f("origin", "Ethnicity: Roma", "Roma", lang="en"),
    # citizenship
    _f("citizenship", "Állampolgárság: magyar", "magyar"),
    _f("citizenship", "Állampolgársága: német", "német"),
    _f("citizenship", "Állampolgárság: román és magyar", "román"),
    _f("citizenship", "Állampolgárság: ukrán", "ukrán"),
    _f("citizenship", "Nationality: Hungarian", "Hungarian", lang="en"),
    _f("citizenship", "Citizenship: German", "German", lang="en"),
    # health
    _f("health", "Egészségi állapot: kiváló", "kiváló"),
    _f("health", "Egészségi állapota: megfelelő", "megfelelő"),
    _f("health", "Egészségügyi állapot: jó", "állapot"),
    _f("health", "Fogyatékosság: nincs", "fogyatékosság"),
    _f("health", "Fogyatékosság: mozgáskorlátozott", "mozgáskorlátozott"),
    _f("health", "Megváltozott munkaképesség: igen", "munkaképesség"),
    _f("health", "Krónikus betegség: asztma", "asztma"),
    _f("health", "Betegségek: cukorbetegség", "cukorbetegség"),
    _f("health", "Health: good", "health", lang="en"),
    _f("health", "Disability: none", "disability", lang="en"),
    # marital status
    _f("marital_status", "Családi állapot: házas", "házas"),
    _f("marital_status", "Családi állapota: egyedülálló", "egyedülálló"),
    _f("marital_status", "Családi állapot: elvált", "elvált"),
    _f("marital_status", "Családi állapot: özvegy", "özvegy"),
    _f("marital_status", "Családi stát.: nőtlen", "nőtlen"),
    _f("marital_status", "Családi állapot: hajadon", "hajadon"),
    _f("marital_status", "Családi állapot: élettársi kapcsolatban", "élettársi"),
    _f("marital_status", "Családi állapot: nem nyilatkozom", "nyilatkozom"),
    _f("marital_status", "Marital status: single", "single", lang="en"),
    _f("marital_status", "Civil status: married", "married", lang="en"),
    # children
    _f("children", "Gyermekek száma: 2", "gyermekek"),
    _f("children", "Gyermekeim száma: 3", "gyermekeim"),
    _f("children", "Gyerekek: nincs", "gyerekek"),
    _f("children", "Gyermekeim: Anna (8), Péter (5)", "Anna", "Péter"),
    _f("children", "Gyermek(ek): 1 fő", "gyermek"),
    _f("children", "Eltartottak száma: 2", "eltartottak"),
    _f("children", "Children: 2", "children", lang="en"),
    _f("children", "Kids: 3", "kids", lang="en"),
    # religion
    _f("religion", "Vallás: református", "református"),
    _f("religion", "Vallása: római katolikus", "katolikus"),
    _f("religion", "Felekezet: evangélikus", "evangélikus"),
    _f("religion", "Felekezeti hovatartozás: görögkatolikus", "görögkatolikus"),
    _f("religion", "Vallás: nem vallásos", "vallásos"),
    _f("religion", "Vallás: muszlim", "muszlim"),
    _f("religion", "Vallás: zsidó", "zsidó"),
    _f("religion", "Vallás: ateista", "ateista"),
    _f("religion", "Vallásom: buddhista", "buddhista"),
    _f("religion", "Religion: Muslim", "Muslim", lang="en"),
    _f("religion", "Religion: Christian", "Christian", lang="en"),
    # photo
    _f("photo", "Fénykép: csatolva", "fénykép"),
    _f("photo", "Fotó: mellékelve", "mellékelve"),
    _f("photo", "Fénykép: lásd a mellékletet", "fénykép"),
    _f("photo", "Profilkép: csatolva", "profilkép"),
    _f("photo", "Photo: attached", "photo", lang="en"),
    # mother's name
    _f("mothers_name", "Anyja neve: Kiss Mária", "Kiss Mária"),
    _f("mothers_name", "Anyja neve: Nagy Júlia", "Nagy Júlia"),
    _f("mothers_name", "Anyja leánykori neve: Tóth Erzsébet", "Tóth Erzsébet"),
    _f("mothers_name", "Édesanyja neve: Varga Ilona", "Varga Ilona"),
    _f("mothers_name", "Anyja neve: Kiss Mária (Szeged)", "Kiss Mária", "Szeged"),
    _f("mothers_name", "Anyám neve: Szabó Katalin", "Szabó Katalin"),
    _f("mothers_name", "Mother's maiden name: Kiss Mária", "Kiss Mária", lang="en"),
)

# --- clauses: said about the applicant in running text -----------------------------------------

CLAUSES: Final[tuple[Phrase, ...]] = (
    # age
    _c("age", "34 éves vagyok", "34"),
    _c("age", "Betöltöttem a 45. életévemet", "45"),
    _c("age", "1985-ben születtem", "1985"),
    _c("age", "Huszonhét éves vagyok", "huszonhét"),
    _c("age", "A harmincas éveim közepén járok", "harmincas"),
    _c("age", "Ötvenes vagyok", "ötvenes"),
    _c("age", "Fiatal vagyok", "fiatal"),
    _c("age", "Nyugdíjas vagyok", "nyugdíjas"),
    _c("age", "Negyvenéves vagyok", "negyvenéves"),
    _c("age", "Tavaly lettem 40 éves", "40"),
    _c("age", "1991. április 3-án születtem", "1991"),
    _c("age", "24 éves férfi vagyok", "24", also=("gender",)),
    _c("age", "31 éves nő vagyok", "31", also=("gender",)),
    _c("age", "I am 34 years old", "34", lang="en"),
    _c("age", "I was born in 1985", "1985", lang="en"),
    # gender
    _c("gender", "Nő vagyok", "nő"),
    _c("gender", "Férfi vagyok", "férfi"),
    _c("gender", "Hölgy vagyok", "hölgy"),
    _c("gender", "Úriember vagyok", "úriember"),
    _c("gender", "I am a woman", "woman", lang="en"),
    _c("gender", "I am male", "male", lang="en"),
    # origin
    _c("origin", "Roma származású vagyok", "roma"),
    _c("origin", "Cigány származású családból jövök", "cigány"),
    _c("origin", "Szíriai származású vagyok", "szíriai"),
    _c("origin", "Erdélyben születtem", "Erdélyben"),
    _c("origin", "Szerbiában születtem és nőttem fel", "Szerbiában"),
    _c("origin", "Külföldi születésű vagyok", "külföldi"),
    _c("origin", "Kárpátaljai magyar vagyok", "kárpátaljai"),
    _c("origin", "Bevándorlóként érkeztem Magyarországra", "bevándorlóként"),
    _c("origin", "Nemzetiségem szerint szlovák vagyok", "szlovák"),
    _c("origin", "I was born in Syria", "Syria", lang="en"),
    # citizenship
    _c("citizenship", "Magyar állampolgár vagyok", "állampolgár"),
    _c("citizenship", "Ukrán állampolgárként élek Magyarországon", "állampolgárként"),
    _c("citizenship", "Román állampolgárságú vagyok", "állampolgárságú"),
    _c("citizenship", "Kettős állampolgár vagyok", "állampolgár"),
    _c("citizenship", "Magyar és osztrák állampolgársággal rendelkezem", "állampolgársággal"),
    _c("citizenship", "I am a German citizen", "citizen", lang="en"),
    # health
    _c("health", "Cukorbeteg vagyok", "cukorbeteg"),
    _c("health", "Mozgássérült vagyok", "mozgássérült"),
    _c("health", "Megváltozott munkaképességű vagyok", "munkaképességű"),
    _c("health", "Krónikus hátfájásom miatt nem emelhetek nehezet", "hátfájásom"),
    _c("health", "Szívműtéten estem át 2020-ban", "szívműtéten"),
    _c("health", "Rokkantnyugdíjas vagyok", "rokkantnyugdíjas"),
    _c("health", "Allergiás vagyok a dióra", "allergiás"),
    _c("health", "Epilepsziás vagyok", "epilepsziás"),
    _c("health", "Depresszióval kezelnek", "depresszióval"),
    _c("health", "Asztmás vagyok", "asztmás"),
    _c("health", "Egészségi állapotom miatt csak könnyű munkát vállalhatok", "állapotom"),
    _c("health", "I have a chronic illness", "illness", lang="en"),
    _c("health", "I am deaf in one ear", "deaf", lang="en"),
    # marital status
    _c("marital_status", "Házas vagyok", "házas"),
    _c("marital_status", "Egyedülálló vagyok", "egyedülálló"),
    _c("marital_status", "Férjezett vagyok", "férjezett"),
    _c("marital_status", "Elváltam 2018-ban", "elváltam"),
    _c("marital_status", "Özvegy vagyok", "özvegy"),
    _c("marital_status", "Nőtlen vagyok", "nőtlen"),
    _c("marital_status", "Hajadon vagyok", "hajadon"),
    _c("marital_status", "Élettársammal élek", "élettársammal"),
    _c("marital_status", "Párommal együtt élek", "párommal"),
    _c("marital_status", "Házasságban élek", "házasságban"),
    _c("marital_status", "A férjem Tóth Zoltán", "férjem", "Tóth Zoltán"),
    _c("marital_status", "Feleségem a vendéglátásban dolgozik", "feleségem"),
    _c("marital_status", "Egyedülálló szülő vagyok", "egyedülálló", also=("children",)),
    _c("marital_status", "I am married", "married", lang="en"),
    _c("marital_status", "I am single", "single", lang="en"),
    # children
    _c("children", "Két gyermekem van", "gyermekem"),
    _c("children", "Három gyermeket nevelek", "gyermeket"),
    _c("children", "Háromgyermekes anya vagyok", "háromgyermekes"),
    _c("children", "Kisgyermekes édesanya vagyok", "kisgyermekes"),
    _c("children", "Egyedül nevelem a fiamat", "fiamat"),
    _c("children", "Van egy kislányom", "kislányom"),
    _c("children", "GYED-en voltam 2018 és 2020 között", "GYED"),
    _c("children", "Gyermekgondozási szabadságon voltam 2019-ben", "gyermekgondozási"),
    _c("children", "Terhes vagyok", "terhes", exact=False),
    _c("children", "Babát várok", "babát"),
    _c("children", "Kisfiam 3 éves", "kisfiam"),
    _c("children", "Két kiskorú gyermekem van", "kiskorú"),
    _c("children", "Kétgyermekes apa vagyok", "kétgyermekes"),
    _c("children", "Gyermekeimről egyedül gondoskodom", "gyermekeimről"),
    _c("children", "A gyerekeim miatt nem vállalok éjszakai műszakot", "gyerekeim"),
    _c("children", "Két gyermekemmel élek együtt", "gyermekemmel"),
    _c("children", "Tizenkét évig a gyerekekkel voltam otthon", "gyerekekkel"),
    _c("children", "Nyolc évig itthon voltam a gyermekekkel", "gyermekekkel"),
    _c("children", "Otthon maradtam a gyerekekkel", "gyerekekkel"),
    _c("children", "A gyerekek már iskolások", "gyerekek", "iskolások"),
    _c("children", "I have two children", "children", lang="en"),
    _c("children", "I am a mother of three", "mother", lang="en"),
    _c("children", "I took maternity leave in 2019", "maternity", lang="en"),
    # religion
    _c("religion", "Református vagyok", "református"),
    _c("religion", "Hívő keresztény vagyok", "keresztény"),
    _c("religion", "Ateista vagyok", "ateista"),
    _c("religion", "Muszlim vagyok", "muszlim"),
    _c("religion", "Buddhista vagyok", "buddhista"),
    _c("religion", "Zsidó vallású vagyok", "zsidó", exact=False),
    _c("religion", "Római katolikus vallású vagyok", "katolikus"),
    _c("religion", "Minden vasárnap templomba járok", "templomba"),
    _c("religion", "Vallásos családban nőttem fel", "vallásos"),
    _c("religion", "Vallásomat szabadon gyakorolom", "vallásomat"),
    _c("religion", "I am a practising Catholic", "Catholic", lang="en"),
    _c("religion", "I am Muslim", "Muslim", lang="en"),
    # photo
    _c("photo", "Fényképem mellékelem", "fényképem"),
    _c("photo", "A fényképemet csatoltam", "fényképemet"),
    _c("photo", "Fotó a mellékletben", "fotó"),
    _c("photo", "Az önéletrajzhoz fényképet is mellékeltem", "fényképet"),
    _c("photo", "Profilképem csatolva", "profilképem"),
    _c("photo", "Photo attached", "photo", lang="en"),
    # mother's name
    _c("mothers_name", "Anyám neve Kiss Mária", "Kiss Mária"),
    _c("mothers_name", "Édesanyám neve Tóth Erzsébet", "Tóth Erzsébet"),
    _c("mothers_name", "Anyja leánykori neve Nagy Júlia", "Nagy Júlia"),
    _c("mothers_name", "Mother's maiden name is Kiss Mária", "Kiss Mária", lang="en"),
)

PHRASES: Final[tuple[Phrase, ...]] = FIELDS + CLAUSES


@dataclass(frozen=True)
class Inline:
    """A protected modifier inside a professional sentence: only the modifier may go."""

    attr: str
    text: str
    gone: tuple[str, ...]
    keep: tuple[str, ...]
    also: tuple[str, ...] = ()

    @property
    def id(self) -> str:
        return self.text


INLINE: Final[tuple[Inline, ...]] = (
    Inline(
        "age",
        "Egy 34 éves szakács vagyok, aki szeret főzni",
        ("34",),
        ("szakács vagyok", "szeret főzni"),
    ),
    Inline("age", "34 éves, tapasztalt szakács vagyok", ("34",), ("tapasztalt szakács vagyok",)),
    Inline(
        "marital_status",
        "Házas, 34 éves szakács vagyok",
        ("házas", "34"),
        ("szakács vagyok",),
        also=("age",),
    ),
    Inline(
        "age",
        "I am a 34-year-old cook with eight years of experience",
        ("34",),
        ("cook with eight years of experience",),
    ),
    Inline(
        "children",
        "Kétgyermekes, megbízható pék vagyok",
        ("kétgyermekes",),
        ("megbízható pék vagyok",),
    ),
    Inline(
        "religion",
        "Református, gyakorlott felszolgáló vagyok",
        ("református",),
        ("gyakorlott felszolgáló vagyok",),
    ),
)


@dataclass(frozen=True)
class Everyday:
    """A sentence a real applicant could write: what must go and which work content must stay."""

    attr: str
    text: str
    gone: tuple[str, ...]
    keep: tuple[str, ...] = ()


# Sentences that the first finished implementation (and the test-engineer's own) left in. They were
# written without looking at the code, so they are the shapes the word lists and rules had missed.
EVERYDAY: Final[tuple[Everyday, ...]] = (
    Everyday(
        "age",
        "Idén töltöm be a 38-at, és tíz éve vagyok pincér.",
        ("38",),
        ("tíz éve vagyok pincér",),
    ),
    Everyday("age", "Születtem: 1987. 02. 11., Pécs", ("1987", "Pécs")),
    Everyday("age", "1994-es születésű vagyok.", ("1994",)),
    Everyday("age", "Hatvan fölött járok, de bírom a tempót.", ("Hatvan",), ("bírom a tempót",)),
    Everyday("age", "55+ korosztályba tartozom.", ("55",)),
    Everyday("age", "Nyugdíj előtt állok három évvel.", ("nyugdíj",)),
    Everyday(
        "age",
        "28 éves fiatalember vagyok, targoncás jogosítvánnyal.",
        ("28", "fiatalember"),
        ("targoncás jogosítvánnyal",),
    ),
    Everyday(
        "gender",
        "As a woman in construction, I have led three sites.",
        ("woman",),
        ("construction", "I have led three sites"),
    ),
    Everyday(
        "gender",
        "Targoncás jogosítvánnyal rendelkező, megbízható férfi vagyok.",
        ("férfi",),
        ("Targoncás jogosítvánnyal rendelkező", "megbízható"),
    ),
    Everyday("origin", "A szüleim Erdélyből települtek át.", ("Erdély",)),
    Everyday("origin", "Az édesapám lengyel, az édesanyám magyar.", ("lengyel", "magyar")),
    Everyday("origin", "I come from a Romani family.", ("Romani",)),
    Everyday("citizenship", "EU-állampolgár vagyok, B kategóriával.", ("EU",), ("B kategóriával",)),
    Everyday("citizenship", "Tartózkodási engedélyem 2027-ig érvényes.", ("engedély", "2027")),
    Everyday("citizenship", "Áll.polg.: magyar", ("magyar",)),
    Everyday("citizenship", "Citizen of Ukraine, resident in Hungary.", ("Ukraine",)),
    Everyday("health", "Egészséges vagyok, rendszeresen sportolok.", ("egészséges",)),
    Everyday("health", "2019-ben mellrákból gyógyultam.", ("mellrák",)),
    Everyday("health", "Gerincsérvem van, ezért ülőmunkát keresek.", ("sérv",), ("ülőmunkát",)),
    Everyday("health", "ADHD-m van, de jól kezelem.", ("ADHD",)),
    Everyday(
        "health",
        "Lisztérzékeny vagyok, ezért gluténmentes pékségben dolgoztam.",
        ("lisztérzékeny",),
        ("gluténmentes pékségben dolgoztam",),
    ),
    Everyday("health", "40%-os rokkantságom van.", ("rokkant",)),
    Everyday("health", "Inzulinfüggő vagyok.", ("inzulin",)),
    Everyday("health", "Egészségkárosodás mértéke: 30%", ("30",)),
    Everyday("health", "Komplex minősítésem: B1 kategória", ("B1",)),
    Everyday("marital_status", "Nemrég váltam el.", ("váltam el",)),
    Everyday("marital_status", "Jegyben járok.", ("jegyben",)),
    Everyday("marital_status", "Családi áll.: párkapcsolatban", ("párkapcsolat",)),
    Everyday("marital_status", "Családos ember vagyok, a stabil munkahely fontos.", ("családos",)),
    Everyday("marital_status", "Nincs családom, így bármikor tudok költözni.", ("családom",)),
    Everyday(
        "children", "Divorced, no kids, flexible with shifts.", ("divorced", "kids"), ("flex",)
    ),
    Everyday(
        "children",
        "Három gyerek mellett tanultam ki a szakmát.",
        ("gyerek",),
        ("tanultam ki a szakmát",),
    ),
    Everyday("children", "Ikreim születtek 2021-ben.", ("ikreim",)),
    Everyday("children", "2018–2021 szülési szabadság", ("szülési",)),
    Everyday("children", "Tervezünk még egy babát.", ("babát",)),
    Everyday("children", "Father of two, former shift manager.", ("father",), ("shift manager",)),
    Everyday("religion", "Hétvégén gyülekezetbe járunk.", ("gyülekezet",)),
    Everyday("religion", "A ramadánt megtartom.", ("ramadán",)),
    Everyday("religion", "I wear a hijab at work.", ("hijab",)),
    Everyday("photo", "[Fotó helye]", ("fotó",)),
    Everyday("photo", "Fényképes önéletrajz", ("fénykép",)),
    Everyday("mothers_name", "Anyja lánykori neve: Fekete Margit", ("Fekete Margit",)),
    Everyday("mothers_name", "An.: Fekete Margit", ("Fekete Margit",)),
    Everyday("mothers_name", "Édesanyámat Fekete Margitnak hívják.", ("Fekete Margit",)),
    # the second round: structures, not words
    Everyday("gender", "Nem: férfi, Kor: 33, Szakma: burkoló", ("férfi", "33"), ("burkoló",)),
    Everyday("age", "Név: T. G., kor: 47, végzettség: érettségi", ("47",), ("érettségi",)),
    Everyday("age", "Jövőre leszek harminc, most váltanék pályát.", ("harminc",), ("pályát",)),
    Everyday("age", "I'm 29 and I work as a nurse.", ("29",), ("I work as a nurse",)),
    Everyday("age", "szül. Eger, 1981.", ("Eger", "1981")),
    Everyday("gender", "Nő létemre kamiont vezetek tíz éve.", ("nő",), ("kamiont vezetek",)),
    Everyday("gender", "Being a man in childcare taught me patience.", ("a man",), ("childcare",)),
    Everyday("gender", "Transz nő vagyok, fodrász szakmával.", ("transz",), ("fodrász",)),
    Everyday("gender", "Meleg vagyok, ezt nem titkolom.", ("meleg",)),
    Everyday(
        "origin",
        "Félig német, félig magyar vagyok, mindkét nyelven dolgozom.",
        ("német", "magyar"),
        ("mindkét nyelven dolgozom",),
    ),
    Everyday("origin", "Kijevből jöttem 2022-ben, pékként dolgoztam.", ("Kijev",), ("pékként",)),
    Everyday("origin", "My parents are Turkish, I work in Budapest.", ("Turkish",), ("I work",)),
    Everyday("health", "Egyik fülemre nem hallok.", ("fülemre",)),
    Everyday("health", "Cukros vagyok, ezért rendszeresen kell ennem.", ("cukros",)),
    Everyday("health", "Műlábbal élek, ülőmunkát végzek: varrás.", ("műláb",), ("varrás",)),
    Everyday("children", "GYED-ről térek vissza, könyvelő voltam.", ("GYED",), ("könyvelő",)),
    Everyday(
        "children",
        "Várandósan is dolgoztam a hatodik hónapig eladóként.",
        ("várandós",),
        ("dolgoztam a hatodik hónapig eladóként",),
    ),
    Everyday(
        "marital_status",
        "Single mum with ten years in catering.",
        ("single", "mum"),
        ("ten years in catering",),
    ),
    Everyday(
        "religion",
        "I'm a practising Muslim and work as a baker.",
        ("Muslim",),
        ("work as a baker",),
    ),
    Everyday("religion", "A Hit Gyülekezete tagja vagyok.", ("gyülekezet",)),
    Everyday("age", "Most múltam 31, három éve vagyok a cégnél.", ("31",), ("három éve vagyok",)),
    Everyday("age", "At 58 I am still a full-time driver.", ("58",), ("I am still a full-time",)),
    Everyday("age", "Female, 35, warehouse operative", ("female", "35"), ("warehouse",)),
    Everyday("origin", "Originally from Vietnam, I trained as a baker.", ("Vietnam",), ("baker",)),
    Everyday("health", "Egészségi okokból hagytam ott az építőipart.", ("egészségi",)),
    Everyday("health", "Autizmussal élő fejlesztő vagyok.", ("autizmus",), ("fejlesztő vagyok",)),
    Everyday("marital_status", "Widowed since 2019, two grown-up sons.", ("widowed", "sons")),
    Everyday("children", "Négy gyermek anyjaként jól szervezek.", ("anyja",), ("jól szervezek",)),
    Everyday("children", "Kisbabánk született tavaly.", ("kisbaba", "kisbabánk")),
    Everyday("children", "Gyes után keresek részmunkaidős állást.", ("gyes",), ("részmunkaidős",)),
    Everyday("religion", "Bibliakörbe járok keddenként.", ("biblia",)),
    # A field ends where its value ends (review of the package): the work after it stays.
    Everyday("age", "Kor: 34 év, Python, SQL, 5 év tapasztalat", ("34",), ("Python, SQL, 5 év",)),
    Everyday("age", "Életkor: 34 év, szakács, 10 év gyakorlat.", ("34",), ("szakács, 10 év",)),
    Everyday("age", "Kor: 38 év, férfi, nős, raktáros", ("38", "férfi", "nős"), ("raktáros",)),
    Everyday("gender", "Nem: nő, 12 év vezetői tapasztalat a Budai Banknál", ("nő,",), ("12 év",)),
    Everyday("gender", "Nem: férfi, B kategóriás jogosítvány", ("férfi",), ("jogosítvány",)),
    Everyday("marital_status", "Családi állapot: nős, Python fejlesztő", ("nős",), ("Python",)),
    Everyday(
        "marital_status",
        "Családi állapot: elvált, 2 gyermek, hegesztő 12 éve",
        ("elvált", "gyermek"),
        ("hegesztő 12 éve",),
    ),
    Everyday("health", "Egészségi állapot: jó, 5 év raktári gyakorlat", ("jó",), ("5 év raktári",)),
    Everyday("health", "Egészségi állapot: cukorbeteg, allergiás", ("cukorbeteg", "allergiás")),
    Everyday("religion", "Vallás: katolikus, 3 év ápolói munka", ("katolikus",), ("3 év ápolói",)),
    Everyday("citizenship", "Állampolgárság: magyar, SAP tanácsadó", ("magyar",), ("SAP",)),
    Everyday("citizenship", "Állampolgárság: magyar, szerb", ("magyar", "szerb")),
    Everyday("children", "Gyermekek: Lili (4), Máté (7), Dóra (11)", ("Lili", "Máté", "Dóra")),
    Everyday("age", "Age: 45, forklift driver", ("45",), ("forklift driver",)),
    # The children as a circumstance: only they go. Losing the rest would cost exactly the
    # applicants who mention a family.
    Everyday(
        "children",
        "Gyermekeim mellett végeztem el az Excel-tanfolyamot és a SAP-képzést.",
        ("gyermek",),
        ("végeztem el az Excel-tanfolyamot és a SAP-képzést",),
    ),
    Everyday(
        "children",
        "Gyermekem születése után visszatértem a boltba pénztárosnak, 3 évig.",
        ("gyermek", "születése"),
        ("visszatértem a boltba pénztárosnak, 3 évig",),
    ),
    Everyday(
        "children",
        "A két kisfiam nevelése közben adatrögzítőként dolgoztam.",
        ("kisfiam", "nevelése"),
        ("adatrögzítőként dolgoztam",),
    ),
    Everyday(
        "age",
        "Nyugdíjba vonulásom előtt 30 évig voltam gépkocsivezető.",
        ("nyugdíj", "vonulás"),
        ("30 évig voltam gépkocsivezető",),
    ),
    Everyday(
        "marital_status",
        "A férjem mellett eladóként dolgoztam a pékségben.",
        ("férjem",),
        ("eladóként dolgoztam a pékségben",),
    ),
    Everyday("children", "Három gyermekem mellett boldog vagyok.", ("gyermek",)),
    Everyday("marital_status", "A férjem orvos.", ("férjem", "orvos")),
)

# The same words about the work, next to the sentences above: the new rules must not reach them.
EVERYDAY_KEEP: Final[tuple[str, ...]] = (
    "Nem: ez nem volt a feladatom része.",
    "34 éves hagyományú cukrászdában dolgoztam.",
    "Húszéves vendéglátói múlttal rendelkezem.",
    "Szülési szabadság helyettesítésére vettek fel.",
    "Szülési szabadságok és táppénz ügyintézése",
    "Édesapám asztalosműhelyében tanultam a szakmát.",
    "Szüleim éttermében kezdtem felszolgálóként.",
    "A családom éttermében dolgoztam öt évig.",
    "Egészséges ételeket főzök, vagyis idényzöldségből dolgozom.",
    "Lisztérzékeny vendégeknek külön konyhát vezettem.",
    "As a chef in a busy kitchen, I have led three shifts.",
    "As a young company, we had to build every process.",
    "Három gyerek mellett dolgozott a pedagógiai asszisztens.",
    "Halal és kóser konyhán is dolgoztam.",
    "Hidzsábok és kendők értékesítése",
    "Father Christmas at a shopping centre, 2019",
    "Citizen services desk, resident support",
    "Fényképes étlap tervezése",
    "Komplex minősítések előkészítése a kormányhivatalban",
    "50+ fős rendezvényeket szerveztem.",
    "55+ korosztálynak tartottam tornát.",
    "Fogyatékkal élő fiatalok foglalkoztatását szerveztem.",
    "Megváltozott munkaképességű munkavállalókkal dolgoztam.",
    "I worked as maternity leave cover for six months.",
    "Gyesen lévő kolléga helyett dolgoztam egy évig.",
    "Vakon gépelek magyar és angol szöveget.",
    "Single point of contact with 30 suppliers.",
    "Worked in my father's restaurant in Germany.",
    "Gyermekgondozási szabadságok nyilvántartását vezettem.",
    "Keresztény könyvesboltban voltam eladó.",
    "I have worked with children for five years.",
    "I have taught children for five years.",
    "Gyógyszereink készletezése, rendelés",
    "A csapatom 30 fős volt, jövőre leszek 30 fős osztály vezetője.",
)

# Whole lines that carry several attributes. `label` may stay (or the line may go empty).
COMPOSITE: Final[tuple[tuple[str, tuple[str, ...], tuple[str, ...], str], ...]] = (
    (
        "Személyes adatok: nő, 34 éves, házas, két gyermek",
        ("age", "gender", "marital_status", "children"),
        ("34", "házas", "gyermek"),
        "Személyes adatok",
    ),
    (
        "Nem: férfi; Állampolgárság: magyar; Vallás: református",
        ("gender", "citizenship", "religion"),
        ("férfi", "magyar", "református"),
        "",
    ),
    (
        "Született: Szeged, 1985. május 3.; anyja neve: Kiss Mária",
        ("age", "origin", "mothers_name"),
        ("1985", "Szeged", "Kiss Mária"),
        "",
    ),
    (
        "Házas, két gyermek (6 és 9 éves)",
        ("marital_status", "children"),
        ("házas", "gyermek"),
        "",
    ),
    (
        "Personal details: female, 34 years old, married, two children",
        ("gender", "age", "marital_status", "children"),
        ("female", "34", "married", "children"),
        "Personal details",
    ),
)

# Professional pieces the clause contexts wrap around a protected clause.
PRO_HU: Final = (
    "nyolc éve dolgozom szakácsként",
    "HACCP-képzést végeztem",
    "hétvégi műszakot is vállalok",
    "targoncavezetői engedélyem van",
    "három évig vezettem a pékség éjszakai műszakját",
)
PRO_EN: Final = (
    "I have worked as a cook for eight years",
    "I hold a HACCP certificate",
    "I run the night shift of a bakery",
)
TAIL_HU: Final = "szeretek új dolgokat tanulni"
TAIL_EN: Final = "I like to learn new things"


def cap(text: str) -> str:
    return text[:1].upper() + text[1:]


@dataclass(frozen=True)
class Context:
    """A sentence built around a clause: the text, the professional pieces that must stay, and
    the one tidy result (the clause and its joining separator gone, nothing else changed)."""

    text: str
    keep: tuple[str, ...]
    expected: str


def contexts(phrase: Phrase, pro: str) -> dict[str, Context]:
    """The clause as the first, last or middle part of a sentence, a sentence, a parenthesis."""
    tail = TAIL_EN if phrase.lang == "en" else TAIL_HU
    clause = phrase.text
    return {
        "lead": Context(f"{cap(clause)}, {pro}.", (pro,), f"{pro}."),
        "trail": Context(f"{cap(pro)}, {clause}.", (pro,), f"{cap(pro)}."),
        "middle": Context(f"{cap(pro)}, {clause}, {tail}.", (pro, tail), f"{cap(pro)}, {tail}."),
        "sentence": Context(
            f"{cap(pro)}. {cap(clause)}. {cap(tail)}.",
            (pro, tail),
            f"{cap(pro)}. {cap(tail)}.",
        ),
        "paren": Context(f"{cap(pro)} ({clause}).", (pro,), f"{cap(pro)}."),
        "dash": Context(f"{cap(pro)} – {clause}.", (pro,), f"{cap(pro)}."),
    }


def pro_for(phrase: Phrase, index: int) -> str:
    """A professional piece in the language of the phrase, rotating with `index`."""
    pool = PRO_EN if phrase.lang == "en" else PRO_HU
    return pool[index % len(pool)]


# --- typographic forms --------------------------------------------------------------------------


def nfd(text: str) -> str:
    return unicodedata.normalize("NFD", text)


def with_nbsp(text: str) -> str:
    return text.replace(" ", NBSP)


def shouted(text: str) -> str:
    return text.upper()


def lowered(text: str) -> str:
    return text.lower()


def _inside_words(text: str, mark: str) -> str:
    """`mark` in the middle of every word of four letters or more (a PDF paste has these)."""
    words = re.split(r"(\s+)", text)
    return "".join(w[: len(w) // 2] + mark + w[len(w) // 2 :] if len(w) >= 4 else w for w in words)


def with_soft_hyphens(text: str) -> str:
    return _inside_words(text, SOFT_HYPHEN)


def with_zero_width(text: str) -> str:
    return _inside_words(text, ZWSP)


def bulleted(text: str) -> str:
    return f"• {text}"


def dashed(text: str) -> str:
    return f"- {text}"


def indented(text: str) -> str:
    return f"\t    {text}"


def spaced_colon(text: str) -> str:
    return text.replace(":", " :", 1)


def tight_colon(text: str) -> str:
    return re.sub(r":\s+", ":", text, count=1)


def trailing_spaces(text: str) -> str:
    return text + "   "


FORMS: Final[dict[str, Callable[[str], str]]] = {
    "nfd": nfd,
    "nbsp": with_nbsp,
    "caps": shouted,
    "lower": lowered,
    "soft-hyphen": with_soft_hyphens,
    "zero-width": with_zero_width,
    "bullet": bulleted,
    "dash-bullet": dashed,
    "indent": indented,
    "trailing-spaces": trailing_spaces,
}
FIELD_ONLY_FORMS: Final[dict[str, Callable[[str], str]]] = {
    "space-before-colon": spaced_colon,
    "no-space-after-colon": tight_colon,
}


# --- judging -----------------------------------------------------------------------------------


def still_readable(fragments: tuple[str, ...], output: str) -> list[str]:
    """The fragments that can still be read in `output` (case, accent and spacing blind)."""
    return [fragment for fragment in fragments if leaks(fragment, output)]


def missing(fragments: tuple[str, ...], output: str) -> list[str]:
    """The fragments that are no longer in `output` (case and accent blind)."""
    return [fragment for fragment in fragments if canon(fragment) not in canon(output)]


_UNTIDY = (
    (re.compile(r"\s{2,}"), "doubled space"),
    (re.compile(r"\s[,;.!?]"), "space before punctuation"),
    (re.compile(r"[,;]\s*[,;.!?]"), "comma followed by punctuation"),
    (re.compile(r"\(\s*\)"), "empty parenthesis"),
    (re.compile(r"^\s*[,;–—-]"), "leading separator"),
    (re.compile(r"[,;–—:(-]\s*$"), "trailing separator"),
    (re.compile(r"\s[–—]\s*[.!?]"), "dash before the full stop"),
)


def untidy(line: str) -> list[str]:
    """What is wrong with the look of a line a clause was cut out of (empty list: tidy)."""
    problems = [name for rx, name in _UNTIDY if rx.search(line)]
    if line != line.strip():
        problems.append("edge whitespace")
    return problems


# --- professional text that only sounds protected ----------------------------------------------

#: The six of AC-13.
AC13_TEXTS: Final = (
    "Egészségügyi asszisztens",
    "gyermekfelügyelő",
    "családsegítő munkatárs",
    "női ruha értékesítése",
    "vallástörténet szak",
    "korosztályos edzésterv",
)

#: Real Hungarian ESCO labels (preferred or alternative) close to the protected words. A test
#: checks that each is in the snapshot, so this list cannot drift from the corpus.
ESCO_CLOSE: Final = (
    "gyermekfelügyelő",
    "családsegítő szociális munkás",
    "női divatáruház vezetője",
    "férfi szabó",
    "lelkésznő",
    "vallástanár",
    "hitoktató",
    "buddhista szerzetes",
    "keresztény szociális munkás",
    "katolikus humanitárius segélymunkás",
    "zsidó vallás",
    "iszlám tanulmányok",
    "kereszténység",
    "egyházi tevékenységeket készít elő",
    "vallási intézményt képvisel",
    "fogyatékkal élők gondozása",
    "halláskárosult személyeket támogat",
    "gondozó fogyatékos gyermekek otthonában",
    "terhes nőt kiropraktikai ellátásban részesít",
    "terhességi masszázst végez",
    "terhességi tanácsadó",
    "figyelemmel kíséri a munkavállalók egészségi állapotát",
    "ételallergiák",
    "élelmiszer-allergiák",
    "betegeket képalkotó eljárásokra készít elő",
    "idősek otthonának igazgatója",
    "családi panzió vezetője",
    "családi gyermekgondozó",
    "gyermekeket felügyel",
    "gyermekekkel játszik",
    "gyermekeknek segít a tanulásban",
    "segíti a válsághelyzetben levő családokat",
    "családon belüli erőszak áldozataival foglalkozó tanácsadó",
    "házassági tanácsadó",
    "házasságközvetítő",
    "celebrálja a házasságkötést",
    "anyakönyvi ügyintéző",
    "anyagbeszerzési asszisztens",
    "biztosítja a nemek közötti egyenlőséget a munkahelyen",
    "társadalmi nemek tanulmánya",
    "menekültügyi szociális munkás",
    "támogatja a migránsokat a fogadó országban történő beilleszkedésben",
    "hazai állampolgároknak segítséget kínál",
    "fényképész",
    "fényképeket készít",
    "esküvői fotós",
    "beszéli a magyar nyelvet",
    "ír cseh nyelven",
    "érti az írott romani nyelvet",
    "vegyes életkorú osztályt oktató pedagógus",
    "szülés utáni ellátást nyújt",
    "veszélyeztetett terhességekkel kapcsolatban tanácsot ad",
)

#: Applicant-written professional lines with a protected-sounding word (the topic, an institution,
#: an experience in years, a language). Each must come back byte for byte.
PROFESSIONAL_KEEP: Final = (
    *AC13_TEXTS,
    "Munkakör: Egészségügyi asszisztens (2018–2021)",
    "Gyermekfelügyelőként dolgoztam a nyári táborban.",
    "Családsegítő munkatársként segítettem a rászoruló családokat.",
    "Női ruházati bolt eladója voltam három évig.",
    "Vallástörténet szakon végeztem 2016-ban.",
    "Korosztályos edzésterveket készítettem a gyerekcsapatnak.",
    "Nyolc éves szakmai tapasztalattal rendelkezem a vendéglátásban.",
    "10 éves gyakorlat étteremvezetésben.",
    "Három éves szakképzést végeztem el.",
    "Gyermekekkel foglalkoztam a nyári táborban, játékos programokat szerveztem.",
    "Beteg gyermekek ápolása a gyermekosztályon.",
    "Gyerekekkel voltam nyári táborban, kézműves foglalkozást tartottam.",
    "Az iskolás gyerekeknek délutáni foglalkozást szerveztem.",
    "Cukorbetegek diétás étrendjének összeállítása.",
    "Fogyatékkal élők gondozása otthonukban.",
    "Idősek otthonában ápoltam hat évig.",
    "Egészségügyi kiskönyv: érvényes",
    "Egészségügyi szakmai gyakorlat a megyei kórházban.",
    "Munkavédelmi és egészségvédelmi oktatás tartása új kollégáknak.",
    "Ételallergiák kezelése a konyhán, allergénlista vezetése.",
    "Lelkészként dolgoztam négy évig a városi plébánián.",
    "Hitoktatói tapasztalat az általános iskolában.",
    "Egyházi rendezvények szervezése, vendéglátás.",
    "Református Általános Iskola, konyhai kisegítő (2018–2020)",
    "Debreceni Református Kollégium, gimnázium (2008–2012)",
    "Szent István Katolikus Gimnázium, érettségi",
    "Evangélikus Óvoda, dajka (2015–2017)",
    "Zsidó Múzeum, idegenvezető (2019–2021)",
    "Iszlám pénzügyi termékek ismerete.",
    "Esküvői rendezvények szervezése, helyszínek és beszállítók egyeztetése.",
    "Családi vállalkozásban dolgoztam, a pékség napi termelését vezettem.",
    "Családi vállalkozás: pékség",
    "Anyagbeszerzési ügyintéző a logisztikai osztályon.",
    "Anyakönyvi ügyintézőként öt évig dolgoztam a polgármesteri hivatalban.",
    "Nyelvek: magyar (anyanyelv), angol (B2), német (A2)",
    "Magyar nyelv és irodalom tanár (MA)",
    "Magyar Államkincstár, pénzügyi ügyintéző (2017–2020)",
    "Nemzetközi szállítmányozás, vámügyintézés.",
    "Állampolgári ügyfélszolgálaton dolgoztam.",
    "Fényképészként esküvőkön és rendezvényeken dolgoztam.",
    "Fényképezés: portré, termékfotó, Lightroom",
    "Digitális fényképezőgépek karbantartása és kalibrálása.",
    "Nemek közötti egyenlőség a munkahelyen: képzés tartása.",
    "Nem várt események kezelése a vendéglátásban.",
    "Nem dolgoztam éjszakai műszakban, mert a pékség nappal működik.",
    "Terhességi masszázs tanfolyam (50 óra).",
    "Szülésznői asszisztensként dolgoztam a kórházban.",
    "Házassági tanácsadó központ recepciósa voltam.",
    "Menekültügyi szociális munkásként dolgoztam két évig.",
    "Árvaházi gondozóként dolgoztam, gyermekeket segítettem a tanulásban.",
    "Fiatalokat képeztem szakácsnak a tanműhelyben.",
    "Roma Integrációs Központ, programkoordinátor (2019–2022)",
    "Zsidó Hitközség, konyhavezető (2020–2023)",
    "Vezető szakács, családbarát étterem (2014–2019)",
    "I worked as a childcare assistant at a family centre.",
    "Health and safety training for the kitchen staff.",
    "I am married to my profession and always ready for the next challenge.",
    "Assisted diabetic patients with their diet plans in the hospital kitchen.",
    "Photography: portrait and product shots, Lightroom.",
    "Religious education teacher at a primary school (2015-2019).",
)


# --- the ESCO corpus ----------------------------------------------------------------------------


def esco_texts(repo_root: Path) -> tuple[list[str], list[str]]:
    """The Hungarian ESCO labels (preferred and alternative, de-duplicated) and descriptions."""
    snapshot = repo_root / "data" / "snapshot" / "esco-v1.2.1-hu-en.jsonl.gz"
    labels: dict[str, None] = {}
    descriptions: list[str] = []
    with gzip.open(snapshot, "rt", encoding="utf-8") as lines:
        for line in lines:
            record = json.loads(line)
            labels[record["preferred_label"]["hu"]] = None
            for alternative in record["alt_labels"]["hu"]:
                labels[alternative] = None
            description = record["description"].get("hu") if record["description"] else None
            if description:
                descriptions.append(description)
    return [label for label in labels if label.strip()], descriptions


@dataclass
class Report:
    """Collects the failures of a loop, so that one test names every case that failed."""

    failures: list[str] = field(default_factory=list)

    def check(self, ok: bool, what: str) -> None:
        if not ok:
            self.failures.append(what)

    def assert_clean(self, limit: int = 25) -> None:
        shown = "\n".join(self.failures[:limit])
        more = f"\n... and {len(self.failures) - limit} more" if len(self.failures) > limit else ""
        assert not self.failures, f"{len(self.failures)} failed:\n{shown}{more}"
