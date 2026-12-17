"""Text from outside the UI (the model, a CV, an ESCO record, the API) never reaches the screen
as Markdown (DESIGN 14.2).

A Markdown image to an outside address is fetched by the browser and leaks that the page was
opened; a link invites a click; `:name:` and `:color[...]` are Streamlit directives; `$..$` is math.
Streamlit renders Markdown not only in `st.markdown` but in the labels of buttons, radio options,
captions, expander titles, alerts and help texts, so every such place takes `plain(text)`.

`plain` escapes every ASCII punctuation mark with a backslash (CommonMark turns `\\x` into a
literal `x`) and puts a zero-width space after each colon, each `@` and each `www`: the emoji,
directive and autolink plugins work on the text left after the escapes are resolved, so a backslash
alone does not stop them (seen in a real browser, 2026-12-15).
"""

import re
import string

ZERO_WIDTH_SPACE = "\u200b"
NO_BREAK_SPACE = "\u00a0"
_ESCAPED = frozenset(string.punctuation) - {":"}
_CUT_AFTER = re.compile(r":|\\@|www(?=\\\.)", re.IGNORECASE)
_SINGLE_NEWLINE = re.compile(r"(?<!\n)\n(?!\n)")
_LEADING_SPACES = re.compile(r"^ +", re.MULTILINE)
#: the only address the UI turns into a link: the ESCO portal, in characters that cannot end a
#: Markdown link target or start another construct
_ESCO_URL = re.compile(r"https://esco\.ec\.europa\.eu/[A-Za-z0-9/._~:?=&%+-]{1,500}")
#: an ESCO concept URI of an occupation or a skill, whole; the id has no character that could end a
#: link or start another construct (as `esco.links` reads it on the server)
_CONCEPT_URI = re.compile(
    r"(http://data\.europa\.eu/esco/(?:occupation|skill)/[A-Za-z0-9-]{1,64})(?![A-Za-z0-9-])"
)
_PORTAL_PAGE = "https://esco.ec.europa.eu/hu/classification/{kind}?uri={uri}"


def plain(text: str) -> str:
    """`text` for a place that renders Markdown, so that it shows exactly as written."""
    unified = text.replace("\r\n", "\n").replace("\r", "\n")
    escaped = "".join(f"\\{char}" if char in _ESCAPED else char for char in unified)
    escaped = _CUT_AFTER.sub(lambda match: match.group() + ZERO_WIDTH_SPACE, escaped)
    spaced = _LEADING_SPACES.sub(lambda match: NO_BREAK_SPACE * len(match.group()), escaped)
    return _SINGLE_NEWLINE.sub("  \n", spaced)


def plain_with_esco_links(text: str) -> str:
    """`plain(text)`, except that every ESCO concept URI in it is a link to its Hungarian page on
    the portal (T-56). The URI is the text of the link as it is, without the zero-width space, so
    that a copied address opens; the target is built here and checked, never taken from the text."""
    parts = _CONCEPT_URI.split(text)
    shown = []
    for number, part in enumerate(parts):
        target = (
            esco_url(_PORTAL_PAGE.format(kind=part.split("/")[4], uri=part)) if number % 2 else None
        )
        shown.append(f"[{part}]({target})" if target is not None else plain(part))
    return "".join(shown)


def esco_url(value: object) -> str | None:
    """`value` if it is an address on the ESCO portal, else `None`."""
    if isinstance(value, str) and _ESCO_URL.fullmatch(value):
        return value
    return None
