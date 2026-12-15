"""Invented Hungarian job texts for the load test (DESIGN 16.1; T-45 AC-2).

A text is a template filled with the Hungarian title and description of an occupation. The
descriptions are either the built-in invented ones (`BUILT_IN_SEEDS`, enough for any test) or the
Hungarian ESCO descriptions of the catalogue (`occupation_seeds`). The templates and the built-in
descriptions are written for this module: nothing comes from the eval set, which the leakage test
of T-45 checks line by line and the one of T-38 checks word run by word run.

The templates need no Hungarian inflection of the title, so any ESCO label can go into them.
"""

import random
import re
from dataclasses import dataclass

from esco_hr_agent.esco.catalogue import Catalogue

_MAX_DESCRIPTION_CHARS = 280
_SENTENCE_END = re.compile(r"(?<=[.!?])\s+")
_STRIDE_OVERSAMPLE = 3


@dataclass(frozen=True)
class OccupationSeed:
    """The Hungarian title and the description a job text is made of."""

    label: str
    description: str


BUILT_IN_SEEDS: tuple[OccupationSeed, ...] = (
    OccupationSeed(
        "bolti eladó",
        "Kiszolgálja a vevőket, rendezi az árut a polcokon, és a pénztárat is kezeli.",
    ),
    OccupationSeed(
        "szakács", "Az étlap szerint elkészíti az ételeket, és gondoskodik a konyha tisztaságáról."
    ),
    OccupationSeed(
        "pincér", "Fogadja a vendégeket, felveszi a rendeléseket, és felszolgálja az italokat."
    ),
    OccupationSeed(
        "villanyszerelő", "Vezetékeket húz, szerel és javít, és ellenőrzi a hálózatok biztonságát."
    ),
    OccupationSeed(
        "könyvelő", "Vezeti a számlákat, elkészíti a havi bevallásokat, és egyezteti a bankot."
    ),
    OccupationSeed(
        "szoftverfejlesztő",
        "Programokat tervez és ír, teszteli a működésüket, és javítja a hibákat.",
    ),
    OccupationSeed(
        "fodrász", "Hajat vág, fest és mos, és tanácsot ad az ápolásához a vendégeknek."
    ),
    OccupationSeed(
        "targoncavezető",
        "Raktári árut mozgat targoncával, és pontosan vezeti a készletnyilvántartást.",
    ),
    OccupationSeed(
        "ápoló",
        "Ellátja a betegeket, gyógyszert oszt, és rögzíti az állapotukban történt változást.",
    ),
    OccupationSeed(
        "recepciós",
        "Fogadja az érkezőket, kezeli a foglalásokat, és felel a telefonos ügyintézésért.",
    ),
    OccupationSeed(
        "kőműves", "Falat épít és vakol, és a terv alapján pontosan kialakítja a nyílásokat."
    ),
    OccupationSeed(
        "gyógypedagógiai asszisztens",
        "Segíti a tanulókat az órákon, és együttműködik a pedagógusokkal a fejlesztésben.",
    ),
)

_TEMPLATES: tuple[str, ...] = (
    "Kis cégünk {title} munkakörre keresünk munkatársat. A feladat: {description} "
    "Jelentkezni e-mailben lehet.",
    "Állást hirdetünk: {title}. {description} Hosszú távú együttműködésre számítunk, "
    "rugalmas munkabeosztással.",
    "A családi vállalkozásunk bővül, ezért {title} munkakörre szeretnénk új kollégát találni. "
    "Röviden a munkáról: {description} Az első hónapban betanítást adunk.",
    "Munkakör: {title}. Mit kell csinálni? {description} Várjuk a jelentkezésedet, ha "
    "szeretnél egy összetartó csapat tagja lenni.",
    "Szeretnénk felvenni egy {title} pozícióra. {description} Teljes munkaidős, bejelentett "
    "állás, kiszámítható műszakokkal.",
    "Keresünk valakit, aki a(z) {title} munkakört ellátná nálunk. {description} A fizetésről "
    "személyes beszélgetésen egyeznénk meg.",
)


def job_text(seed: OccupationSeed, rng: random.Random) -> str:
    """One job text: a template of `rng` filled with the occupation of `seed`."""
    template = rng.choice(_TEMPLATES)
    return template.format(title=seed.label, description=seed.description)


def occupation_seeds(catalogue: Catalogue, limit: int = 40) -> tuple[OccupationSeed, ...]:
    """Up to `limit` occupations spread evenly over the catalogue, with a Hungarian description.

    The choice is a fixed stride over the sorted URIs, so the same catalogue gives the same seeds.
    The description is cut to whole sentences within `_MAX_DESCRIPTION_CHARS`.
    """
    uris = sorted(catalogue.uris_of("occupation"))
    stride = max(1, len(uris) // max(1, limit * _STRIDE_OVERSAMPLE))
    seeds: list[OccupationSeed] = []
    for uri in uris[::stride]:
        occupation = catalogue.get_occupation(uri)
        description = _short(occupation.description.hu or "")
        if description:
            seeds.append(OccupationSeed(occupation.preferred_label.hu, description))
        if len(seeds) == limit:
            break
    return tuple(seeds)


def _short(text: str) -> str:
    """The first sentences of `text` that fit; empty if even the first one is too long."""
    kept = ""
    for sentence in _SENTENCE_END.split(" ".join(text.split())):
        candidate = f"{kept} {sentence}".strip()
        if len(candidate) > _MAX_DESCRIPTION_CHARS:
            break
        kept = candidate
    return kept
