"""Is the job title the model picked out really in the user's message? (T-06 AC-18, STATUS Q96)

An automatic match is only accepted if the title the model named can be found in what the user
wrote. The check is code, not a prompt: every word of the title must have its Hungarian stem
(Snowball) among the stems of the text. "szakácsot" is "szakács"; "pékségbe" is not "pék".
"""

import re

import Stemmer

_WORD = re.compile(r"\w+")


def _stems(text: str) -> list[str]:
    # A stemmer is cheap to build and this keeps the function free of shared state.
    words: list[str] = _WORD.findall(text.casefold())
    stems: list[str] = Stemmer.Stemmer("hungarian").stemWords(words)
    return stems


def job_title_in_text(job_title: str, text: str) -> bool:
    """True if every word of `job_title` has its stem among the stems of `text`.

    A title without words leaves nothing to check and counts as found.
    """
    available = set(_stems(text))
    return all(stem in available for stem in _stems(job_title))
