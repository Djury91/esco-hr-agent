"""T-26 (foreign text): nothing from outside is shown as Markdown.

`plain` is the one function every Markdown-rendering place goes through. The tests state the
property (every ASCII punctuation mark but the colon is escaped, every colon is cut by a
zero-width space, no line starts with spaces that would make a code block) and try the attacks
the card names. The end-to-end proof, in the real widgets, is in `test_foreign_text.py`.
"""

import re
import string

import pytest

from esco_hr_agent.ui.safe_text import ZERO_WIDTH_SPACE, esco_url, plain

ATTACKS = [
    "![x](http://evil.test/p.png)",
    '<img src="http://evil.test/p.png" onerror="x()">',
    "[klikk](javascript:alert(1))",
    "<http://evil.test/auto>",
    "http://evil.test/bare és www.evil.test és ember@evil.test",
    "$x^2$ és $$y$$ és \\$",
    ":material/home: :smile: :red[piros] :blue-background[kék]",
    "# cím\n- lista\n1. szám\n> idézet\n```kód```\n| a | b |\n|---|---|",
    "**félkövér** *dőlt* ~~áthúzott~~ `kód` _alá_",
    "&lt;b&gt; &#60; &amp;",
    "<script>alert(1)</script>",
    "    négy szóköz",
    "a\r\nb\rc\nd",
]


def unescaped(text: str) -> list[str]:
    """The punctuation of `text` that is not escaped, apart from the colon."""
    found: list[str] = []
    skip = False
    for char in text:
        if skip:
            skip = False
        elif char == "\\":
            skip = True
        elif char in string.punctuation and char != ":":
            found.append(char)
    return found


@pytest.mark.parametrize("attack", ATTACKS)
def test_every_punctuation_mark_is_escaped_and_every_colon_is_cut(attack: str) -> None:
    shown = plain(attack)

    assert unescaped(shown) == []
    for index, char in enumerate(shown):
        if char == ":" and shown[index - 1] != "\\":
            assert shown[index + 1] == ZERO_WIDTH_SPACE


@pytest.mark.parametrize(
    "token", ["![", "](", "<img", "<http", "<script", "$x", ":material/", ":smile:", ":red["]
)
def test_the_dangerous_tokens_do_not_survive(token: str) -> None:
    shown = "".join(plain(attack) for attack in ATTACKS)

    assert re.search(r"(?<!\\)" + re.escape(token), shown) is None


#: how the browser code of Streamlit (GFM autolinks) finds addresses in the text that is left
#: after the escapes are resolved; measured in a real browser on 2026-12-15
AUTOLINKS = [
    re.compile(r"(https?://|www(?=\.))([-.\w]+)", re.IGNORECASE),
    re.compile(r"([-.\w+]+)@([-\w]+(?:\.[-\w]+)+)"),
]


def resolved(shown: str) -> str:
    """The text the browser code sees: every backslash escape is gone."""
    return re.sub(r"\\([!-/:-@\[-`{-~])", r"\1", shown)


@pytest.mark.parametrize(
    "address",
    [
        "www.evil.test",
        "WWW.evil.test/x",
        "wwww.evil.test",
        "http://evil.test",
        "ember@evil.test",
        "a+b.c@mail.evil.test",
        "x www.a.test www.b.test a@b.test",
    ],
)
def test_no_address_is_turned_into_a_link_by_the_browser(address: str) -> None:
    assert any(pattern.search(address) for pattern in AUTOLINKS)

    shown = resolved(plain(address))

    assert not any(pattern.search(shown) for pattern in AUTOLINKS), shown
    assert shown.replace(ZERO_WIDTH_SPACE, "") == address


def test_the_words_are_still_there() -> None:
    assert plain("Szakács, 5120 (ISCO)") == "Szakács\\, 5120 \\(ISCO\\)"
    assert plain("bolti eladó") == "bolti eladó"


def test_lines_stay_lines_and_leading_spaces_do_not_make_a_code_block() -> None:
    assert plain("a\nb\n\nc") == "a  \nb\n\nc"
    assert plain("a\r\nb") == "a  \nb"
    assert not plain("    kód").startswith(" ")


def test_a_backslash_in_the_text_is_shown_as_a_backslash() -> None:
    assert plain("a\\b") == "a\\\\b"


PORTAL = "https://esco.ec.europa.eu/hu/classification/occupation?uri=http://data.europa.eu/esco/occupation/0b15"


def test_the_portal_address_is_a_link_target() -> None:
    assert esco_url(PORTAL) == PORTAL


@pytest.mark.parametrize(
    "value",
    [
        None,
        42,
        "",
        "javascript:alert(1)",
        "http://esco.ec.europa.eu/hu/classification/occupation",
        "https://esco.ec.europa.eu.evil.test/x",
        "https://esco.ec.europa.eu@evil.test/x",
        "https://evil.test/https://esco.ec.europa.eu/",
        "https://esco.ec.europa.eu/a b",
        "https://esco.ec.europa.eu/a)[x](http://evil.test",
        "https://esco.ec.europa.eu/a\nb",
        "https://esco.ec.europa.eu/" + "a" * 600,
        " https://esco.ec.europa.eu/hu",
    ],
)
def test_any_other_address_is_refused(value: object) -> None:
    assert esco_url(value) is None
