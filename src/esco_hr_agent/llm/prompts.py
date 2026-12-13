"""Versioned prompt files, read as package data (`prompts/<name>.v<n>.md`, DESIGN 8).

The files are read through `importlib.resources`, so they work from a wheel and from the
Docker image. The text is normalised to LF before it is hashed and returned, so the hash is
the same for a Windows (CRLF) and a Unix (LF) checkout.

`tagged` puts untrusted text into a labelled block of a user message.
"""

import hashlib
import re
from dataclasses import dataclass
from importlib.resources import files

_NAME = re.compile(r"[a-z][a-z0-9_]*")
_BRACKETS = str.maketrans({"<": "\u2039", ">": "\u203a"})


class PromptNotFound(LookupError):  # noqa: N818 - the name is fixed by the card
    """No prompt file for the given name and version."""


@dataclass(frozen=True, slots=True)
class Prompt:
    """A loaded prompt: LF-normalised text, its version and the SHA-256 of that text."""

    name: str
    version: int
    text: str
    sha256: str


def parse_prompt(name: str, version: int, raw: bytes) -> Prompt:
    """Build a `Prompt` from the bytes of a file (UTF-8, CRLF or LF)."""
    text = raw.decode("utf-8").replace("\r\n", "\n")
    digest = hashlib.sha256(text.encode("utf-8")).hexdigest()
    return Prompt(name=name, version=version, text=text, sha256=digest)


def load_prompt(name: str, version: int) -> Prompt:
    """Load `prompts/<name>.v<version>.md`; raise `PromptNotFound` if it does not exist."""
    if _NAME.fullmatch(name) is None or version < 1:
        raise PromptNotFound(f"{name}.v{version}")
    resource = files("esco_hr_agent").joinpath("prompts", f"{name}.v{version}.md")
    try:
        raw = resource.read_bytes()
    except FileNotFoundError:
        raise PromptNotFound(f"{name}.v{version}") from None
    return parse_prompt(name, version, raw)


def tagged(tag: str, text: str) -> str:
    """`<tag>text</tag>`; `<` and `>` in the text become the angle quotes U+2039 and U+203A.

    The text is untrusted data: it cannot close its own block or open another one.
    """
    return f"<{tag}>{text.translate(_BRACKETS)}</{tag}>"
