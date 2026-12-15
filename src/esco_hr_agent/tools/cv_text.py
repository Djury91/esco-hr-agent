"""`extract_cv_text`: the raw text of an uploaded CV, from a text PDF or plain text (DESIGN 7).

A file is a PDF when its bytes start with `%PDF-`; the name and the declared type do not decide.
Anything that cannot be read honestly is `UnreadableDocument` with one reason, never a partial or a
guessed text: encrypted (even if an empty password would open it), image only (there is no text
layer and OCR is out, DESIGN 19.1), too large, too many pages, or corrupt. `pypdf` can fail in many
ways, so every exception of the library is `corrupt`, and its message is dropped: it may quote the
file. The reader is strict: the tolerant one skips an object it cannot find, so a page could be
missing without a word, and a half text is worse than a refusal. Only the text of the pages is
read; the metadata (author, title) never enter the text, so a name in them cannot get past the
masking of the text.

A small PDF can unpack to a huge text, so the work is bounded three ways: `pypdf` gets lower
decompression limits than its defaults, the text of all pages may not be longer than
`UNPACK_FACTOR` times the CV limit (the guard rejects a raw CV above that factor anyway, so a longer
text could never be used), and the reading has a time limit. The reading runs in a worker thread
(`read_cv_text`) and stops between two pages once the time is up.
"""

import asyncio
import re
import time
import unicodedata
from io import BytesIO
from typing import Final, Literal

from pydantic import BaseModel, ConfigDict
from pypdf import PdfReader, apply_configuration

from esco_hr_agent.guards.limits import RAW_FACTOR

MAX_PDF_BYTES: Final = 2 * 1024 * 1024
MAX_PDF_PAGES: Final = 5
#: how many times the CV limit the text of a PDF may be: the guard's own factor for a raw CV
UNPACK_FACTOR: Final = RAW_FACTOR
#: the time a reading may take on the reference machine (a 5-page PDF takes well under a second)
READ_TIMEOUT_S: Final = 10.0
#: what a stream of the PDF may unpack to; a CV page needs a few kilobytes
_STREAM_LIMIT: Final = 8 * 1024 * 1024
_PDF_START: Final = b"%PDF-"
#: the double acute accent as a spacing character, after the letter that carries it
_SPACING_ACUTE: Final = re.compile("([oOuU])˝")
_WITH_ACUTE: Final = {"o": "ő", "O": "Ő", "u": "ű", "U": "Ű"}

Reason = Literal["encrypted", "image_only", "too_large", "too_many_pages", "corrupt"]


class UnreadableDocument(Exception):  # noqa: N818 - the name is fixed by the card T-34
    """The file cannot be read honestly; `reason` says why and holds nothing of the file."""

    def __init__(self, reason: Reason) -> None:
        super().__init__(reason)
        self.reason: Reason = reason


class CvText(BaseModel):
    """The raw text of a CV and the number of pages it came from (1 for plain text)."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    text: str
    pages: int


def extract_cv_text(data: bytes, *, max_cv_chars: int, timeout_s: float = READ_TIMEOUT_S) -> CvText:
    """The text of a PDF or of a UTF-8 text; blocking, so call `read_cv_text` on the event loop."""
    if data.startswith(_PDF_START):
        return _pdf_text(data, max_cv_chars * UNPACK_FACTOR, time.monotonic() + timeout_s)
    try:
        return CvText(text=data.decode("utf-8-sig"), pages=1)
    except UnicodeDecodeError:
        raise UnreadableDocument("corrupt") from None


async def read_cv_text(
    data: bytes, *, max_cv_chars: int, timeout_s: float = READ_TIMEOUT_S
) -> CvText:
    """`extract_cv_text` in a worker thread, with a time limit (too slow is `too_large`)."""
    work = asyncio.to_thread(extract_cv_text, data, max_cv_chars=max_cv_chars, timeout_s=timeout_s)
    try:
        return await asyncio.wait_for(work, timeout_s)
    except TimeoutError:
        raise UnreadableDocument("too_large") from None


def _pdf_text(data: bytes, max_chars: int, deadline: float) -> CvText:
    if len(data) > MAX_PDF_BYTES:
        raise UnreadableDocument("too_large")
    try:
        return _read_pages(data, max_chars, deadline)
    except UnreadableDocument:
        raise
    except Exception:
        raise UnreadableDocument("corrupt") from None


def _read_pages(data: bytes, max_chars: int, deadline: float) -> CvText:
    with apply_configuration(
        zlib_maximum_output_length=_STREAM_LIMIT,
        lzw_maximum_output_length=_STREAM_LIMIT,
        run_length_maximum_output_length=_STREAM_LIMIT,
        jbig2_maximum_output_length=_STREAM_LIMIT,
        array_based_stream_maximum_output_length=_STREAM_LIMIT,
    ):
        reader = PdfReader(BytesIO(data), strict=True)
        if reader.is_encrypted:
            raise UnreadableDocument("encrypted")
        if not reader.pages:
            raise UnreadableDocument("corrupt")
        if len(reader.pages) > MAX_PDF_PAGES:
            raise UnreadableDocument("too_many_pages")
        texts: list[str] = []
        total = 0
        for page in reader.pages:
            if time.monotonic() > deadline:
                raise UnreadableDocument("too_large")
            texts.append(page.extract_text())
            total += len(texts[-1])
            if total > max_chars:
                raise UnreadableDocument("too_large")
        text = _composed("\n".join(texts))
    if not any(char.isalnum() for char in text):
        raise UnreadableDocument("image_only")
    return CvText(text=text, pages=len(texts))


def _composed(text: str) -> str:
    """Unicode composed (NFC), and the double acute written as a separate sign made one letter.

    A PDF often writes `ő` and `ű` as the letter and a floating accent; the lines of the CV and the
    skill search need the one letter, the same as a pasted CV has.
    """
    spaced = _SPACING_ACUTE.sub(lambda found: _WITH_ACUTE[found[1]], text)
    return unicodedata.normalize("NFC", spaced)
