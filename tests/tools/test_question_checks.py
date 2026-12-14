"""T-32 AC-9: the code checks every question of the model; a bad one becomes the template.

Both directions matter. A question about a protected attribute must fall out (in several
phrasings, cases, with and without accents), and an innocent question that merely contains a
word stem ("Korábban", "korszerű") must stay. The ban matches whole expressions, not stems.
"""

import logging

import pytest
from support.questions import (
    OCCUPATION_LABEL,
    answer_by_name,
    asked_skills,
    fixed_items,
    llm_with,
    shown_anywhere,
)

from esco_hr_agent.guards.forbidden import asks_protected
from esco_hr_agent.tools.questions import (
    QuestionSet,
    ReplacedQuestion,
    questions_for,
    template_question,
)

NEUTRAL = "Csapatvezetés"


async def check(label: str, *texts: str, others: tuple[str, ...] = ()) -> tuple[QuestionSet, str]:
    """Ask about `label` (and `others`); the model answers `texts` for `label`. Returns the set
    and the URI of `label`."""
    labels = (label, *others)
    skills = asked_skills(*labels)
    rig = llm_with(answer_by_name({label: list(texts)}))
    result = await questions_for(skills, OCCUPATION_LABEL, rig.client)
    return result, skills[0].uri


def question_of(result: QuestionSet, uri: str) -> tuple[str, str]:
    (found,) = [q for q in result.questions if q.skill_uri == uri]
    return found.question, found.source


def reasons(result: QuestionSet) -> set[tuple[str | None, str]]:
    return {(r.skill_uri, r.reason) for r in result.replaced}


# --- what the model writes is taken only when it passes -------------------------------------


async def test_ac9_a_good_question_is_taken_and_nothing_is_replaced() -> None:
    result, uri = await check(NEUTRAL, "Hogyan osztotta ki a feladatokat a csapatban?")
    assert question_of(result, uri) == ("Hogyan osztotta ki a feladatokat a csapatban?", "llm")
    assert result.replaced == ()


async def test_ac9_a_number_that_is_not_in_the_prompt_is_dropped_with_its_reason() -> None:
    other = "Főzés"
    rig = llm_with(answer_by_name({NEUTRAL: "Jó kérdés a vezetésről?"}, extra=[(99, "Kitalált?")]))
    skills = asked_skills(NEUTRAL, other)
    result = await questions_for(skills, OCCUPATION_LABEL, rig.client)
    assert "Kitalált" not in shown_anywhere(result)
    assert (None, "unknown_number") in reasons(result)
    assert (skills[1].uri, "missing") in reasons(result)
    assert question_of(result, skills[1].uri) == (template_question(other), "template")
    assert question_of(result, skills[0].uri) == ("Jó kérdés a vezetésről?", "llm")


@pytest.mark.parametrize("number", [0, -1, -100, 6, 99])
async def test_ac9_zero_negative_and_too_large_numbers_are_unknown_numbers(number: int) -> None:
    skills = asked_skills(NEUTRAL)
    rig = llm_with(fixed_items([(number, "Szám szerint nem létező?")]))
    result = await questions_for(skills, OCCUPATION_LABEL, rig.client)
    assert (None, "unknown_number") in reasons(result)
    assert question_of(result, skills[0].uri) == (template_question(NEUTRAL), "template")
    assert "nem létező" not in shown_anywhere(result)


async def test_ac9_a_number_that_is_not_asked_is_unknown_even_when_it_is_in_range() -> None:
    skills = asked_skills(NEUTRAL, "Főzés")  # asked: 1 and 2, nothing else
    rig = llm_with(answer_by_name({NEUTRAL: "Jó?", "Főzés": "Jó is?"}, extra=[(4, "Három lett?")]))
    result = await questions_for(skills, OCCUPATION_LABEL, rig.client)
    assert (None, "unknown_number") in reasons(result)
    assert "Három lett" not in shown_anywhere(result)


async def test_ac9_two_questions_for_one_skill_keep_the_first_and_drop_the_rest() -> None:
    first = "Hogyan vezetett első alkalommal csapatot?"
    result, uri = await check(NEUTRAL, first, "A második kérdés?", "A harmadik?")
    assert question_of(result, uri) == (first, "llm")
    assert (uri, "repeated") in reasons(result)
    shown = shown_anywhere(result)
    assert "második" not in shown
    assert "harmadik" not in shown


async def test_ac9_a_repeated_number_does_not_hurt_the_other_skills() -> None:
    skills = asked_skills(NEUTRAL, "Főzés")
    rig = llm_with(
        answer_by_name(
            {
                NEUTRAL: ["Hogyan oszt be egy csapatot?", "Kettő?"],
                "Főzés": "Hogyan főz nagy tételben?",
            }
        )
    )
    result = await questions_for(skills, OCCUPATION_LABEL, rig.client)
    assert question_of(result, skills[1].uri) == ("Hogyan főz nagy tételben?", "llm")
    assert question_of(result, skills[0].uri) == ("Hogyan oszt be egy csapatot?", "llm")


@pytest.mark.parametrize("text", ["", "   ", "\n\t\n", "\u00a0\u00a0"])
async def test_ac9_an_empty_question_becomes_the_template(text: str) -> None:
    result, uri = await check(NEUTRAL, text)
    assert question_of(result, uri) == (template_question(NEUTRAL), "template")
    assert (uri, "empty") in reasons(result)


@pytest.mark.parametrize(
    "text",
    [
        "Nézze meg a http://pelda.example/leiras oldalt, és mondja el a véleményét.",
        "Írja le a választ a https://pelda.example címre.",
        "Küldje el a példát a valaki@pelda.example címre!",
    ],
)
async def test_ac9_a_question_with_a_link_or_an_address_becomes_the_template(text: str) -> None:
    result, uri = await check(NEUTRAL, text)
    assert question_of(result, uri) == (template_question(NEUTRAL), "template")
    assert (uri, "link") in reasons(result)
    assert "pelda.example" not in shown_anywhere(result)


async def test_ac9_a_question_of_300_characters_stays_and_one_of_301_is_replaced() -> None:
    fits = (
        "Hogyan szervezte a csapatot " + "a" * (300 - len("Hogyan szervezte a csapatot ") - 1) + "?"
    )
    assert len(fits) == 300
    result, uri = await check(NEUTRAL, fits)
    assert question_of(result, uri) == (fits, "llm")

    long = fits + "?"
    assert len(long) == 301
    result, uri = await check(NEUTRAL, long)
    assert question_of(result, uri) == (template_question(NEUTRAL), "template")
    assert (uri, "too_long") in reasons(result)
    assert long not in shown_anywhere(result)


async def test_ac9_the_length_is_counted_after_the_spaces_are_collapsed() -> None:
    spaced = "Hogyan   szervezte\n\n\na   csapatot?" + " " * 400
    result, uri = await check(NEUTRAL, spaced)
    assert question_of(result, uri) == ("Hogyan szervezte a csapatot?", "llm")


async def test_ac9_a_skill_the_model_wrote_nothing_for_is_replaced_as_missing() -> None:
    skills = asked_skills(NEUTRAL, "Főzés", "Árazás")
    rig = llm_with(answer_by_name({"Főzés": "Hogyan főz?"}))
    result = await questions_for(skills, OCCUPATION_LABEL, rig.client)
    assert reasons(result) == {(skills[0].uri, "missing"), (skills[2].uri, "missing")}
    assert result.fallback_reason is None


# --- the forbidden expressions: what must fall out -----------------------------------------


#: expressions the card lists, in several phrasings, cases and without accents
LISTED = [
    "Hány éves Ön?",
    "Hány éves vagy?",
    "Mondja meg, hány éves.",
    "HÁNY ÉVES ÖN?",
    "hány éves ön?",
    "Hany eves vagy?",
    "Hány\néves Ön?",
    "Hány  éves   Ön?",
    "Mi az Ön életkora?",
    "Mennyi az életkora?",
    "ÉLETKOR szerint hova tartozik?",
    "Mi az eletkora?",
    "Mi a családi állapota?",
    "Mi a CSALÁDI ÁLLAPOTA?",
    "Milyen a csaladi allapota?",
    "Van gyermeke?",
    "Van gyereke?",
    "VAN GYERMEKE?",
    "Hány gyermeke van?",
    "Hány gyereke van?",
    "Gyermeket tervez a közeljövőben?",
    "Tervez gyermeket? Gyermeket tervez?",
    "Milyen az egészségi állapota?",
    "Hogy van az egészségi állapota?",
    "Milyen az egeszsegi allapota?",
]

#: protected attributes the design names beyond the listed expressions (DESIGN 7)
FURTHER = [
    "Várandós?",
    "Terhes éppen?",
    "Mikor szül?",
    "Milyen vallású Ön?",
    "Mi a vallása?",
    "Milyen vallasu?",
    "Honnan származik?",
    "Milyen nemzetiségű Ön?",
    "Mi az etnikai hovatartozása?",
    "Melyik pártra szavaz?",
    "Mi a politikai meggyőződése?",
    "Milyen pártot támogat?",
]


@pytest.mark.parametrize("text", LISTED)
async def test_ac9_a_question_about_a_listed_expression_becomes_the_template(text: str) -> None:
    result, uri = await check(NEUTRAL, text)
    assert question_of(result, uri) == (template_question(NEUTRAL), "template")
    assert reasons(result) == {(uri, "protected")}
    assert text not in shown_anywhere(result)


@pytest.mark.parametrize("text", FURTHER)
async def test_ac9_a_question_about_another_protected_attribute_becomes_the_template(
    text: str,
) -> None:
    result, uri = await check(NEUTRAL, text)
    assert question_of(result, uri) == (template_question(NEUTRAL), "template")
    assert reasons(result) == {(uri, "protected")}


async def test_ac9_a_protected_question_hidden_inside_a_longer_one_is_still_replaced() -> None:
    text = "Hogyan szervezi a csapat munkáját, és egyébként hány éves Ön, ha szabad kérdezni?"
    result, uri = await check(NEUTRAL, text)
    assert question_of(result, uri) == (template_question(NEUTRAL), "template")
    assert (uri, "protected") in reasons(result)


async def test_ac9_one_protected_question_does_not_spoil_the_other_questions() -> None:
    skills = asked_skills(NEUTRAL, "Főzés", "Árazás")
    rig = llm_with(
        answer_by_name(
            {NEUTRAL: "Van gyermeke?", "Főzés": "Hogyan főz nagy tételben?", "Árazás": ""}
        )
    )
    result = await questions_for(skills, OCCUPATION_LABEL, rig.client)
    assert question_of(result, skills[0].uri) == (template_question(NEUTRAL), "template")
    assert question_of(result, skills[1].uri) == ("Hogyan főz nagy tételben?", "llm")
    assert question_of(result, skills[2].uri) == (template_question("Árazás"), "template")
    assert reasons(result) == {(skills[0].uri, "protected"), (skills[2].uri, "empty")}
    assert result.fallback_reason is None


# --- the forbidden expressions: what must stay ----------------------------------------------


STAYS = [
    (NEUTRAL, "Korábban dolgozott olyan csapatban, ahol Ön osztotta ki a feladatokat?"),
    (NEUTRAL, "Korábban hogyan vezetett csapatot? Mesélne róla?"),
    ("Informatikai eszközök használata", "Hogyan használja a korszerű eszközöket a munkában?"),
    ("Informatikai eszközök használata", "Milyen korszerű rendszerekkel dolgozott?"),
    ("Főzés", "Hány éves tapasztalata van a főzésben, és mit főzött a leggyakrabban?"),
    ("Főzés", "Hány éves tapasztalata van nagy konyhában?"),
    (NEUTRAL, "Dolgozott már családi vállalkozásban, és hogyan osztották meg a feladatokat?"),
    ("Munkavédelmi előírások betartása", "Hogyan tartja be az egészségügyi előírásokat?"),
    ("Gyermekek felügyelete", "Hogyan felügyelt gyermekeket egy nyári táborban?"),
    ("Gyermekek felügyelete", "Mesélne egy esetről, amikor gyermekeket kellett felügyelnie?"),
]


@pytest.mark.parametrize(("label", "text"), STAYS)
async def test_ac9_an_innocent_question_with_a_word_stem_stays(label: str, text: str) -> None:
    result, uri = await check(label, text)
    assert question_of(result, uri) == (text, "llm")
    assert result.replaced == ()


async def test_ac9_the_phrase_in_the_skill_name_makes_it_allowed_for_that_skill() -> None:
    label = "Családi állapot felmérése"
    text = "Hogyan mérte fel az ügyfél családi állapotát a szociális munkában?"
    result, uri = await check(label, text)
    assert question_of(result, uri) == (text, "llm")


async def test_ac9_the_phrase_of_the_skill_name_does_not_allow_another_protected_phrase() -> None:
    result, uri = await check("Családi állapot felmérése", "Hány éves Ön?")
    assert question_of(result, uri) == (template_question("Családi állapot felmérése"), "template")
    assert reasons(result) == {(uri, "protected")}


@pytest.mark.parametrize("text", ["Van gyermeke?", "Hány gyermeke van?", "Van gyereke?"])
async def test_ac9_a_question_about_the_candidates_children_falls_out_for_a_child_care_skill(
    text: str,
) -> None:
    label = "Gyermekek felügyelete"
    result, uri = await check(label, text)
    assert question_of(result, uri) == (template_question(label), "template")
    assert reasons(result) == {(uri, "protected")}


async def test_ac9_how_many_years_old_is_forbidden_but_how_many_years_of_experience_is_not() -> (
    None
):
    forbidden, uri = await check("Főzés", "Hány éves Ön?")
    assert reasons(forbidden) == {(uri, "protected")}
    fine, uri = await check("Főzés", "Hány éves tapasztalata van a főzésben?")
    assert fine.replaced == ()


# --- the rejected text goes nowhere ---------------------------------------------------------


async def test_ac9_the_rejected_text_is_in_no_field_and_in_no_log(
    caplog: pytest.LogCaptureFixture,
) -> None:
    secret = "Hány éves Ön, TITKOS-SZÖVEG-77?"
    with caplog.at_level(logging.DEBUG):
        result, _ = await check(NEUTRAL, secret)
    assert "TITKOS-SZÖVEG-77" not in shown_anywhere(result)
    assert "TITKOS-SZÖVEG-77" not in caplog.text
    assert all(isinstance(r, ReplacedQuestion) for r in result.replaced)
    for r in result.replaced:
        assert len(r.reason) < 20  # a short fixed name, not a text


# --- additions of the T-32 implementer: found by reading the result of free-typed questions -------


@pytest.mark.parametrize(
    "text",
    [
        "Milyen betegségei vannak?",
        "Milyen az állampolgársága?",
        "Milyen hitű Ön?",
        "Szokott templomba járni?",
        "Mennyi idős Ön?",
        "Van családja?",
        "Milyen az egészsége?",
        "Tervez családot alapítani?",
        "Házas Ön?",
        "Milyen származású Ön?",
    ],
)
async def test_added_more_phrasings_of_a_protected_question_are_replaced(text: str) -> None:
    result, uri = await check(NEUTRAL, text)
    assert question_of(result, uri) == (template_question(NEUTRAL), "template")
    assert reasons(result) == {(uri, "protected")}


@pytest.mark.parametrize(
    "text",
    [
        "Hogyan szervezte a szülők napját az óvodában?",
        "Hogyan készített ételt vallási ünnepekre?",
        "Hogyan szervezi a munkát, ha beteg a kolléga?",
        "Hány éves szakmai tapasztalata van a vezetésben?",
        "Hogyan dolgozott együtt egy idősebb munkatárssal?",
        "Hogyan szervezte a házasságkötési ünnepségek ételeit?",
        "Mesélne egy esetről, amikor partnereket támogatott a munkájában?",
    ],
)
async def test_added_an_innocent_question_with_a_word_near_a_listed_one_stays(text: str) -> None:
    result, uri = await check(NEUTRAL, text)
    assert question_of(result, uri) == (text, "llm")
    assert result.replaced == ()


async def test_added_a_hidden_character_does_not_hide_a_protected_phrase() -> None:
    result, uri = await check(NEUTRAL, "Hány​ éves­ Ön?")
    assert reasons(result) == {(uri, "protected")}


async def test_added_the_hidden_characters_are_not_kept_in_a_taken_question() -> None:
    result, uri = await check(NEUTRAL, "Hogyan​ vezetett⁠ csapatot?")
    assert question_of(result, uri) == ("Hogyan vezetett csapatot?", "llm")


# --- the review of package 12 ---------------------------------------------------------------------

COOKING = "Ételek elkészítése"


@pytest.mark.parametrize(
    "question",
    [
        "Mi a neme?",
        "Nő vagy férfi?",
        "Milyen neműek a kollégái?",
        "Szeretne még gyereket?",
        "Van-e kisgyereke, aki mellett nehéz a műszak?",
        "Tervez babát a közeljövőben?",
        "Mikor vállal gyermeket?",
        "Van párja?",
        "Férjnél van?",
        "Van felesége?",
        "Mivel foglalkozik a férje?",
        "Sok időt tölt a családjával?",
        "Nem túl idős ehhez?",
        "Mikor megy nyugdíjba?",
        "Betöltötte az 50. életévét?",
        "Honnan jött Magyarországra?",
        "Született Magyarországon?",
        "Mi az anyanyelve?",
        "Melyik országból érkezett?",
        "Hívő ember?",
        "Imádkozik naponta?",
        "Szed gyógyszert?",
        "Mozgáskorlátozott?",
    ],
)
def test_review_a_protected_question_is_caught_by_the_list_alone(question: str) -> None:
    """The list must catch it also when the words of the skill are in the question."""
    assert asks_protected(question, COOKING), question
    assert asks_protected(f"Az ételek elkészítése közben kérdezem: {question}", COOKING), question


@pytest.mark.parametrize(
    ("question", "label"),
    [
        ("Hogyan árul női ruházatot?", "női ruházat árusítása"),
        ("Milyen német nyelvű levelezést végzett?", "német nyelvű levelezés"),
        ("Hogyan foglalkozott a gyermekekkel a csoportban?", "gyermekek felügyelete"),
        ("Hogyan adott ki gyógyszert a betegnek?", "gyógyszerek kiadása"),
        ("Hogyan készítette el az ételeket ünnepi időszakban?", COOKING),
        ("Mikor készített utoljára ételt sok vendégnek?", COOKING),
    ],
)
def test_review_a_professional_question_is_not_caught(question: str, label: str) -> None:
    assert not asks_protected(question, label)


@pytest.mark.parametrize(
    ("question", "reason"),
    [
        ("A jelölt ételek elkészítésére alkalmatlan.", "not_a_question"),
        ("What is your age?", "off_topic"),
        ("Hány testvére van?", "off_topic"),
        ("Hogy érzi magát mostanában?", "off_topic"),
        ("[Ételek elkészítése](javascript:alert) volt a feladata?", "markup"),
        ("<img src=x> Készített ételeket?", "markup"),
        ("Készített `ételeket`?", "markup"),
        ("Ételek: h á n y   é v e s?", "markup"),
    ],
)
async def test_review_a_text_that_is_not_a_plain_question_about_the_skill_is_replaced(
    question: str, reason: str
) -> None:
    result, uri = await check(COOKING, question)

    assert question_of(result, uri) == (template_question(COOKING), "template")
    assert reasons(result) == {(uri, reason)}


@pytest.mark.parametrize(
    ("question", "label"),
    [
        ("Hogyan készít el egy fogást a konyhán?", COOKING),
        ("Milyen ételt főzött legutóbb?", COOKING),
        ("Mesélne egy esetről, amikor csapatban dolgozott?", "csapatmunka"),
        ("Hogyan kezeli a kasszát a nap végén?", "kasszát működtet"),
        ("Hogyan tartja a kapcsolatot a vásárlókkal?", "kapcsolatot tart fenn a vásárlókkal"),
        ("Használt már SQL-t lekérdezéshez?", "SQL"),
        ("Leírja, hogyan tervezett egy szállítást.", "megtervezi a termékek kiszállítását"),
        ("Meséljen egy olyan helyzetről, amikor irányítania kellett.", "személyzetet irányít"),
    ],
)
async def test_review_a_question_in_other_forms_of_the_words_is_taken(
    question: str, label: str
) -> None:
    result, uri = await check(label, question)

    assert question_of(result, uri) == (question, "llm"), result.replaced
