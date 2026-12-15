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


def plain(text: str) -> str:
    """`text` for a place that renders Markdown, so that it shows exactly as written."""
    unified = text.replace("\r\n", "\n").replace("\r", "\n")
    escaped = "".join(f"\\{char}" if char in _ESCAPED else char for char in unified)
    escaped = _CUT_AFTER.sub(lambda match: match.group() + ZERO_WIDTH_SPACE, escaped)
    spaced = _LEADING_SPACES.sub(lambda match: NO_BREAK_SPACE * len(match.group()), escaped)
    return _SINGLE_NEWLINE.sub("  \n", spaced)


def esco_url(value: object) -> str | None:
    """`value` if it is an address on the ESCO portal, else `None`."""
    if isinstance(value, str) and _ESCO_URL.fullmatch(value):
        return value
    return None
