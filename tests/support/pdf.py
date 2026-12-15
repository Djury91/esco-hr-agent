"""Synthetic PDFs for the tests of T-34, written as plain bytes (no new dependency, no file).

`text_pdf` writes a text PDF with the standard Helvetica font. The Hungarian double acute letters
and the two accent signs are not in the Latin-1 set, so the font gets an `/Encoding` with
`/Differences`: the codes below stand for them, and `pypdf` reads the glyph names back as text.
The other helpers make the broken files the reader must refuse: encrypted, image only, corrupt.
"""

import zlib
from collections.abc import Sequence
from io import BytesIO

from pypdf import PdfReader, PdfWriter

#: the characters outside cp1252 that the font writes, with their code and glyph name
_SPECIAL = {
    "ő": (0x80, "odblacute"),
    "ű": (0x81, "udblacute"),
    "Ő": (0x82, "Odblacute"),
    "Ű": (0x83, "Udblacute"),
    "̋": (0x84, "uni030B"),  # the combining double acute
    "˝": (0x85, "hungarumlaut"),  # the spacing double acute
}
_DIFFERENCES = " ".join(f"{code} /{name}" for code, name in _SPECIAL.values())


def _string(line: str) -> bytes:
    """One line as a PDF string: the special letters by code, the rest in cp1252."""
    raw = b"".join(
        bytes([_SPECIAL[char][0]]) if char in _SPECIAL else char.encode("cp1252") for char in line
    )
    escaped = raw.replace(b"\\", b"\\\\").replace(b"(", b"\\(").replace(b")", b"\\)")
    return b"(" + escaped + b")"


def _content(lines: Sequence[str]) -> bytes:
    shown = b"\n".join(_string(line) + b" Tj T*" for line in lines)
    return b"BT /F1 12 Tf 14 TL 50 750 Td\n" + shown + b"\nET"


def _stream(body: bytes, *, compress: bool) -> bytes:
    if compress:
        packed = zlib.compress(body)
        return b"<< /Length %d /Filter /FlateDecode >>\nstream\n%b\nendstream" % (
            len(packed),
            packed,
        )
    return b"<< /Length %d >>\nstream\n%b\nendstream" % (len(body), body)


def _document(
    contents: Sequence[bytes], info: dict[str, str], *, compress: bool, padding: int = 0
) -> bytes:
    """A PDF whose pages have the given content streams (raw bytes of a content stream)."""
    count = len(contents)
    kids = " ".join(f"{5 + 2 * number} 0 R" for number in range(count))
    font = (
        b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica /Encoding << /Type /Encoding "
        b"/BaseEncoding /WinAnsiEncoding /Differences [ %b ] >> >>" % _DIFFERENCES.encode()
    )
    objects: list[bytes] = [
        b"<< /Type /Catalog /Pages 2 0 R >>",
        b"<< /Type /Pages /Kids [ %b ] /Count %d >>" % (kids.encode(), count),
        font,
        b"<< "
        + b" ".join(f"/{key} ({value})".encode("latin-1") for key, value in info.items())
        + b" >>",
    ]
    for number, content in enumerate(contents):
        page = (
            b"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] "
            b"/Resources << /Font << /F1 3 0 R >> >> /Contents %d 0 R >>" % (6 + 2 * number)
        )
        objects += [page, _stream(content, compress=compress)]
    out = bytearray(b"%PDF-1.4\n%" + b"x" * padding + b"\n")
    offsets: list[int] = []
    for number, body in enumerate(objects, 1):
        offsets.append(len(out))
        out += b"%d 0 obj\n%b\nendobj\n" % (number, body)
    start = len(out)
    out += b"xref\n0 %d\n0000000000 65535 f \n" % (len(objects) + 1)
    out += b"".join(b"%010d 00000 n \n" % offset for offset in offsets)
    out += b"trailer\n<< /Size %d /Root 1 0 R /Info 4 0 R >>\nstartxref\n%d\n%%%%EOF\n" % (
        len(objects) + 1,
        start,
    )
    return bytes(out)


def text_pdf(
    pages: Sequence[Sequence[str]], *, info: dict[str, str] | None = None, compress: bool = False
) -> bytes:
    """A PDF with one page for each list of lines; `info` is the metadata (author, title)."""
    return _document([_content(lines) for lines in pages], info or {}, compress=compress)


def padded_pdf(size: int, lines: Sequence[str] = ("Szakács",)) -> bytes:
    """A valid one-page text PDF of exactly `size` bytes (a comment in the header pads it)."""
    padding = 0
    while True:  # the offsets in the file grow with the padding, so it takes a second round
        padded = _document([_content(lines)], {}, compress=False, padding=padding)
        if len(padded) == size:
            return padded
        padding += size - len(padded)


def stream_pdf(content: bytes, *, compress: bool = True) -> bytes:
    """A one-page PDF whose content stream is `content` as it is (to build a PDF bomb)."""
    return _document([content], {}, compress=compress)


def image_only_pdf(pages: int = 1) -> bytes:
    """A PDF whose pages draw a filled square and have no text: what a scan looks like."""
    return _document([b"0 0 200 200 re f"] * pages, {}, compress=False)


def empty_pdf() -> bytes:
    """A well-formed PDF with a page tree and no page at all."""
    return _document([], {}, compress=False)


def encrypted_pdf(user_password: str, source: bytes) -> bytes:
    """`source` with a password (RC4, so the test needs no extra library); an empty user password
    gives a file that opens without one but is still encrypted."""
    writer = PdfWriter(clone_from=PdfReader(BytesIO(source)))
    writer.encrypt(user_password, owner_password="owner-secret", algorithm="RC4-128")
    out = BytesIO()
    writer.write(out)
    return out.getvalue()
