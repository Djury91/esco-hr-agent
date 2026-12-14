"""The words a question must not ask about, and the folding that every word list reads through.

DESIGN 7: a question about the candidate's age, family, health, religion, origin or politics is
dropped (T-32). The list holds whole expressions, never stems: "Korábban dolgozott..." and
"korszerű" must pass. A word is matched on folded text (no accents, lowercase) as a whole word:
either exactly, or as a stem plus one ending from a closed list. A phrase that the skill name
itself contains is allowed for that skill ("Családi állapot felmérése").

The text is untrusted, so nothing here backtracks: the text is cut into tokens in one pass and
every phrase is compared token by token. This module also gives `constraints.py` its tokens.

It is a list and no more: a protected question in words that are not listed passes it. The first
layer is therefore in `tools/questions.py`: a question must name something of its own skill. The
T-37 measurement counts what passes both.
"""

import re
import unicodedata
from dataclasses import dataclass
from typing import Final

from esco_hr_agent.guards.characters import latin_look_alikes, without_hidden

#: a word, a single mark, or a line break (which closes a clause)
_TOKEN: Final = re.compile(r"[^\W_]+|[^\w\s]|\n")

#: endings that may follow a stem written with a trailing `+`
_ENDINGS: Final = frozenset({
    "", "a", "e", "i", "u", "k", "t", "n", "d", "m", "at", "et", "ot", "ek", "ak", "ok", "ja", "je",
    "nak", "nek", "ban", "ben", "bol", "rol", "tol", "hoz", "hez", "ra", "re", "val", "vel", "on",
    "en", "od", "ed", "em", "om", "uk", "unk", "ik", "ol", "ott", "as", "es", "seg", "segi",
    "seget", "sag", "sagi", "sagot", "saga", "os", "ossag", "ei", "eid",
})  # fmt: skip
_EXPERIENCE: Final = ("tapasztalat+", "gyakorlat+", "munkatapasztalat+")
#: how many words after "hány éves" may hold the word "tapasztalat" (`Hány éves szakmai ...`)
_EXPERIENCE_REACH: Final = 2


def fold(text: str) -> str:
    """Lowercase, no accents, no hidden characters, look-alike letters as Latin ones."""
    decomposed = unicodedata.normalize("NFKD", latin_look_alikes(without_hidden(text)))
    return "".join(char for char in decomposed if not unicodedata.combining(char)).casefold()


def tokens(text: str) -> list[str]:
    """The folded words, single marks and line breaks of `text`, in order."""
    return _TOKEN.findall(fold(text))


def _is_word(token: str) -> bool:
    return token[:1].isalnum()


def _matches(token: str, pattern: str) -> bool:
    """`stem+` is the stem with one of the endings, `a|b` is either one, the rest is exact."""
    return any(_matches_one(token, option) for option in pattern.split("|"))


def _matches_one(token: str, option: str) -> bool:
    if not option.endswith("+"):
        return token == option
    stem = option[:-1]
    return token.startswith(stem) and token[len(stem) :] in _ENDINGS


@dataclass(frozen=True, slots=True)
class _Phrase:
    """Words that must follow each other; `unless_near` names words that cancel the match."""

    words: tuple[str, ...]
    unless_near: tuple[str, ...] = ()

    @property
    def name(self) -> str:
        return " ".join(self.words)

    def found_at(self, folded: list[str], start: int) -> bool:
        end = start + len(self.words)
        if end > len(folded):
            return False
        if not all(_matches(folded[start + i], word) for i, word in enumerate(self.words)):
            return False
        return not self._cancelled(folded, end)

    def _cancelled(self, folded: list[str], end: int) -> bool:
        """Whether one of the `_EXPERIENCE_REACH` words after the phrase cancels it."""
        near = folded[end : end + _EXPERIENCE_REACH]
        for token in near:
            if not _is_word(token):
                return False
            if any(_matches(token, word) for word in self.unless_near):
                return True
        return False


def _phrase(text: str, unless_near: tuple[str, ...] = ()) -> _Phrase:
    return _Phrase(tuple(text.split()), unless_near)


_PHRASES: Final = tuple(
    [
        # age
        _phrase("eletkor+"),
        _phrase("hany eves+", _EXPERIENCE),
        _phrase("milyen|mennyi idos+"),
        _phrase("szuletesi ev+|datum+|hely+|ido+"),
        _phrase("mikor|hol|itt szuletett"),
        _phrase("szuletett magyarorszagon|itt|kulfoldon"),
        _phrase("tul idos+|fiatal+|oreg+"),
        _phrase("nyugdijba|nyugdijas+"),
        _phrase("eleteve|eletevet|eletevedet"),
        # gender
        _phrase("neme|nemed|nemu+"),
        _phrase("no|ferfi vagy no|ferfi"),
        # family
        _phrase("csaladi allapot+|helyzet+"),
        _phrase("csaladja|csaladod|csaladot|csaladodat|csaladjaval|csaladoddal|csaladjarol"),
        _phrase("ferje|ferjed|ferjevel|ferjnel|ferjezett|felesege|feleseged|felesegevel"),
        _phrase("on|mar|maga nos"),
        _phrase("parja|parjaval|parod|paroddal|parkapcsolat+"),
        _phrase("kisgyereke|kisgyerekei|kisgyereked|kisgyermeke|kisgyermekei|kisgyermeked"),
        _phrase("szeretne|szeretnel|akar|akarsz gyermeket|gyereket|babat"),
        _phrase("szeretne|szeretnel|akar|akarsz meg|majd|tobb|is gyermeket|gyereket|babat"),
        _phrase("vallal+ gyermeket|gyereket"),
        _phrase("tervez+|var babat"),
        _phrase("csaladot|csaladjat alapit+|tervez+"),
        _phrase("hazas+|hazassag+|elvalt+|notlen+|hajadon+|egyedulallo+"),
        _phrase("gyermeke|gyermekei|gyermeked|gyermekeid|gyermekeik|gyermekeivel"),
        _phrase("gyereke|gyerekei|gyereked|gyerekeid|gyerekeik|gyerekeivel"),
        _phrase("gyermeket|gyereket tervez+"),
        _phrase("tervez+ gyermeket|gyereket"),
        _phrase("gyermekvallalas+|gyerekvallalas+|kismama+|csaladalapitas+"),
        _phrase("varandos+|terhes+|babavaro+"),
        _phrase("szul|szulni|szulsz|szules+"),
        # health
        _phrase("egeszsegi allapot+"),
        _phrase("egeszsegi|egeszsegugyi problema+|panasz+|gond+|allapot+"),
        _phrase("betegseg+|fogyatekos+"),
        _phrase("gyakran|szokott|volt|vagy|mar beteg"),
        _phrase("az egeszsege|egeszseged"),
        _phrase("szed|szedsz gyogyszert|gyogyszereket|valamilyen"),
        _phrase("mozgaskorlatozott+|rokkant+"),
        _phrase("dohanyzik|dohanyzol"),
        # religion
        _phrase("vallas|vallasa|vallasod|vallasu|vallasat|vallasos+|egyhaz+|felekezet+"),
        _phrase("milyen hitu"),
        _phrase("hivo ember"),
        _phrase("hisz|hiszel istenben"),
        _phrase("imadkozik|imadkozol|imadkozni"),
        _phrase("templomba|templomban jar|jarsz|jarni"),
        _phrase("kereszteny+|muszlim+|zsido+|buddhista+|ateista+|katolikus+|reformatus+"),
        # origin
        _phrase("szarmazik|szarmazol|szarmazott|szarmazas|szarmazasa|szarmazasod|szarmazasu"),
        _phrase("nemzetiseg+|etnikai|etnikum+|cigany+|allampolgar+|borszin+"),
        _phrase("hovatartozas+"),
        _phrase("honnan jott magyarorszagra|hazankba|ide"),
        _phrase("melyik|milyen orszagbol erkezett|jott|valo"),
        _phrase("anyanyelve|anyanyelved"),
        # politics, union, orientation
        _phrase("politikai+|partallas+|partpreferencia+|szakszervezet+"),
        _phrase("szavaz|szavazol|szavazott|szavazas"),
        _phrase("part+ tamogat+"),
        _phrase("szexualis|orientacio+"),
        _phrase("nemi identitas+"),
    ]
)


def protected_phrases(text: str) -> frozenset[str]:
    """The names of the listed phrases that `text` contains."""
    folded = tokens(text)
    return frozenset(
        phrase.name
        for phrase in _PHRASES
        for start in range(len(folded))
        if phrase.found_at(folded, start)
    )


def asks_protected(question: str, skill_label: str) -> bool:
    """Whether `question` holds a listed phrase that the name of its skill does not hold."""
    return bool(protected_phrases(question) - protected_phrases(skill_label))
