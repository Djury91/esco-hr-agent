"""Is the job title the model picked out really in the user's message? (T-06 AC-18, STATUS Q96)

An automatic match is only accepted if the title the model named can be found in what the user
wrote. The check is code, not a prompt: every word of the title must be in the text, in any
inflected form (the Hungarian Snowball stemmer). "szakácsot" is "szakács"; "pékségbe" is not
"pék", and the adjective "orvosi" is not "orvos".

Known limit: it looks at words, not at the meaning, so "nem szakácsot" counts as "szakács".
"""

import re
import unicodedata

import Stemmer

_WORD = re.compile(r"\w+")
_ACCUSATIVE = "t"
_ADJECTIVE = "i"


def _words(text: str) -> list[str]:
    return _WORD.findall(unicodedata.normalize("NFC", text).casefold())


def job_title_in_text(job_title: str, text: str) -> bool:
    """True if every word of `job_title` is in `text`, possibly inflected.

    A title without words leaves nothing to check and counts as found.
    """
    # A stemmer is cheap to build and this keeps the function free of shared state.
    stem = Stemmer.Stemmer("hungarian").stemWord
    in_text = set(_words(text))

    def is_form_of(word: str, title_word: str) -> bool:
        # The stemmer cuts some plain accusatives too short ("pincért" to "pinc").
        if word in (title_word, title_word + _ACCUSATIVE):
            return True
        if word.endswith(_ADJECTIVE) and not title_word.endswith(_ADJECTIVE):
            return False
        return bool(stem(word) == stem(title_word))

    return all(
        any(is_form_of(word, title_word) for word in in_text) for title_word in _words(job_title)
    )
