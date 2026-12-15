"""T-34 AC-1, AC-2, AC-9 (the tool) and AC-10: `extract_cv_text`.

The PDFs are written by the test (`support/pdf.py`): hand-made bytes, the encryption by the writer
of `pypdf`. Every refusal is one `UnreadableDocument` with a reason and nothing of the file.
"""

import base64
import threading
import time
import traceback
import unicodedata
from typing import Any

import pytest
from support.esco import COOK
from support.graph import make_graph_rig
from support.pdf import (
    empty_pdf,
    encrypted_pdf,
    image_only_pdf,
    padded_pdf,
    stream_pdf,
    text_pdf,
)
from support.rag import found

from esco_hr_agent.esco.catalogue import Catalogue
from esco_hr_agent.tools import cv_text
from esco_hr_agent.tools.cv_text import (
    MAX_PDF_BYTES,
    MAX_PDF_PAGES,
    UNPACK_FACTOR,
    CvText,
    UnreadableDocument,
    extract_cv_text,
    read_cv_text,
)
from esco_hr_agent.tools.registry import langchain_tools

LIMIT = 6000
SECRET = "TITOK-Zs9x"
LINES = ["Szakács, 3 év tapasztalat", "Ételek elkészítése az étlap szerint"]


def _refused(data: bytes, **options: Any) -> str:
    """The reason of the refusal of `data`."""
    with pytest.raises(UnreadableDocument) as caught:
        extract_cv_text(data, max_cv_chars=options.pop("max_cv_chars", LIMIT), **options)
    return caught.value.reason


# --- AC-1: a text PDF, or text -------------------------------------------------------------------


def test_ac1_a_text_pdf_gives_its_lines_and_its_pages() -> None:
    pdf = text_pdf([LINES, ["Második oldal"]])

    document = extract_cv_text(pdf, max_cv_chars=LIMIT)

    assert document == CvText(text="\n".join([*LINES, "Második oldal"]), pages=2)


def test_ac1_a_compressed_pdf_reads_the_same() -> None:
    assert extract_cv_text(text_pdf([LINES], compress=True), max_cv_chars=LIMIT) == CvText(
        text="\n".join(LINES), pages=1
    )


def test_ac1_a_text_is_the_text_on_one_page() -> None:
    data = "Szakács\nÉtelek elkészítése".encode()

    assert extract_cv_text(data, max_cv_chars=LIMIT) == CvText(
        text="Szakács\nÉtelek elkészítése", pages=1
    )


def test_ac1_the_byte_order_mark_of_a_text_file_is_not_part_of_the_text() -> None:
    assert extract_cv_text("﻿Szakács".encode(), max_cv_chars=LIMIT).text == "Szakács"


def test_ac1_the_type_is_the_content_not_a_name() -> None:
    """A text that only mentions a PDF is a text; there is no file name to look at."""
    document = extract_cv_text(b"x%PDF-1.4 szakacs", max_cv_chars=LIMIT)

    assert document == CvText(text="x%PDF-1.4 szakacs", pages=1)


def test_ac1_five_pages_and_two_megabytes_are_the_largest_that_is_read() -> None:
    five = text_pdf([[f"oldal {number}"] for number in range(MAX_PDF_PAGES)])
    big = padded_pdf(MAX_PDF_BYTES)

    assert extract_cv_text(five, max_cv_chars=LIMIT).pages == MAX_PDF_PAGES
    assert extract_cv_text(big, max_cv_chars=LIMIT).text == "Szakács"


# --- the lines of the text: one normal form with a pasted CV -------------------------------------


def test_the_double_acute_letters_come_out_as_single_letters() -> None:
    """A PDF may write ő and ű as a letter and a floating accent; the lines must have one letter."""
    spelled = ["őrölt űr ŐŰ", "őr űt", "go˝z Mu˝"]

    text = extract_cv_text(text_pdf([spelled]), max_cv_chars=LIMIT).text

    assert text.splitlines() == ["őrölt űr ŐŰ", "őr űt", "gőz Mű"]
    assert unicodedata.is_normalized("NFC", text)


def test_the_text_of_a_pdf_is_in_the_same_form_as_a_pasted_one() -> None:
    pasted = unicodedata.normalize("NFC", "Gyümölcs őrlése\nÁruátvétel")
    pdf = text_pdf([["Gyümölcs őrlése", "Áruátvétel"]])

    assert extract_cv_text(pdf, max_cv_chars=LIMIT).text == pasted


def test_the_pages_are_joined_by_a_line_break_so_a_line_never_runs_over_a_page() -> None:
    text = extract_cv_text(
        text_pdf([["első oldal vége"], ["második oldal eleje"]]), max_cv_chars=LIMIT
    )

    assert text.text.splitlines() == ["első oldal vége", "második oldal eleje"]


# --- AC-2: what cannot be read -------------------------------------------------------------------


def test_ac2_an_encrypted_pdf_is_refused() -> None:
    assert _refused(encrypted_pdf("jelszo", text_pdf([LINES]))) == "encrypted"


def test_ac2_a_pdf_that_opens_without_a_password_but_is_encrypted_is_refused_too() -> None:
    assert _refused(encrypted_pdf("", text_pdf([LINES]))) == "encrypted"


def test_ac2_a_pdf_without_a_text_layer_is_image_only() -> None:
    assert _refused(image_only_pdf()) == "image_only"
    assert _refused(text_pdf([["   "], [""]])) == "image_only"


def test_ac2_a_pdf_with_only_signs_has_no_text_either() -> None:
    assert _refused(text_pdf([["- - -", "* ."]])) == "image_only"


def test_ac2_a_file_over_two_megabytes_is_too_large() -> None:
    assert _refused(padded_pdf(MAX_PDF_BYTES + 1)) == "too_large"


def test_ac2_a_file_over_two_megabytes_is_refused_before_it_is_read(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    def never(*_args: object, **_kwargs: object) -> None:
        raise AssertionError("the reader must not open a file that is too large")

    monkeypatch.setattr(cv_text, "PdfReader", never)

    assert _refused(b"%PDF-" + b"0" * MAX_PDF_BYTES) == "too_large"


def test_ac2_six_pages_are_too_many() -> None:
    pdf = text_pdf([[f"oldal {number}"] for number in range(MAX_PDF_PAGES + 1)])

    assert _refused(pdf) == "too_many_pages"


@pytest.mark.parametrize(
    "data",
    [
        b"%PDF-1.4\nez nem egy PDF, csak a feje",
        b"%PDF-",
        text_pdf([LINES])[:150],
        b"\xff\xfe\x00 nem szoveg",
        "Szakács".encode("latin-1") + b"\xe1",
    ],
    ids=["garbage", "header only", "cut", "binary", "not utf-8"],
)
def test_ac2_a_broken_file_is_corrupt(data: bytes) -> None:
    assert _refused(data) == "corrupt"


def test_ac2_a_page_that_cannot_be_found_makes_the_file_corrupt_not_a_partial_text() -> None:
    """The tolerant reader of `pypdf` would give the text of the other page and say nothing."""
    pdf = text_pdf([["egy"], ["kettő"]])

    assert _refused(pdf.replace(b"7 0 R", b"99 0 R")) == "corrupt"


def test_ac2_a_pdf_without_any_page_is_corrupt_not_image_only() -> None:
    assert _refused(empty_pdf()) == "corrupt"


def test_ac2_a_file_whose_page_tree_is_gone_is_corrupt_not_image_only() -> None:
    pdf = bytearray(text_pdf([LINES]))
    pdf[pdf.index(b"/Kids") : pdf.index(b"/Kids") + 12] = b"/Kids [ 99 0 "

    assert _refused(bytes(pdf)) == "corrupt"


# --- no text of the file leaves with a refusal ---------------------------------------------------


def test_every_exception_of_the_library_is_corrupt_and_carries_nothing_of_the_file(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    def failing(*_args: object, **_kwargs: object) -> None:
        raise ValueError(f"bad object near {SECRET}")

    monkeypatch.setattr(cv_text, "PdfReader", failing)

    with pytest.raises(UnreadableDocument) as caught:
        extract_cv_text(text_pdf([LINES]), max_cv_chars=LIMIT)

    error = caught.value
    shown = "".join(traceback.format_exception(error)) + repr(error) + str(error)
    assert error.reason == "corrupt"
    assert SECRET not in shown
    assert error.__cause__ is None and error.__suppress_context__


@pytest.mark.parametrize("raised", [RecursionError, MemoryError, KeyError, OSError])
def test_the_library_may_fail_in_any_way_and_it_is_still_corrupt(
    monkeypatch: pytest.MonkeyPatch, raised: type[Exception]
) -> None:
    def failing(*_args: object, **_kwargs: object) -> None:
        raise raised(SECRET)

    monkeypatch.setattr(cv_text, "PdfReader", failing)

    assert _refused(text_pdf([LINES])) == "corrupt"


def test_the_reason_is_the_whole_message_of_the_refusal() -> None:
    with pytest.raises(UnreadableDocument) as caught:
        extract_cv_text(image_only_pdf(), max_cv_chars=LIMIT)

    assert str(caught.value) == "image_only"


# --- the PDF bomb: the size of the unpacked text and the time ------------------------------------


def test_a_small_pdf_that_unpacks_to_a_huge_stream_is_refused_without_unpacking_it() -> None:
    bomb = stream_pdf(b" " * (40 * 1024 * 1024))

    assert len(bomb) < 100 * 1024
    assert _refused(bomb) == "corrupt"


def test_a_page_with_more_text_than_the_limit_is_too_large() -> None:
    limit = 100
    cap = limit * UNPACK_FACTOR
    page = text_pdf([["a" * (cap + 1)]])

    assert _refused(page, max_cv_chars=limit) == "too_large"
    assert len(extract_cv_text(text_pdf([["a" * cap]]), max_cv_chars=limit).text) == cap


def test_the_text_of_all_the_pages_together_counts() -> None:
    limit = 100
    pages = [["b" * 400]] * 3  # 400 each is within 1 000, the 1 200 together are not

    assert _refused(text_pdf(pages), max_cv_chars=limit) == "too_large"


def test_the_limit_of_the_text_follows_the_limit_of_a_cv() -> None:
    page = text_pdf([["c" * 1500]])

    assert _refused(page, max_cv_chars=100) == "too_large"
    assert len(extract_cv_text(page, max_cv_chars=200).text) == 1500


def test_the_text_limit_is_the_factor_the_guard_would_refuse_a_raw_cv_at() -> None:
    from esco_hr_agent.guards.limits import RAW_FACTOR

    assert UNPACK_FACTOR == RAW_FACTOR


def test_a_reading_that_takes_too_long_is_stopped_between_two_pages() -> None:
    pdf = text_pdf([["egy"], ["kettő"], ["három"]])

    assert _refused(pdf, timeout_s=-1.0) == "too_large"
    assert extract_cv_text(pdf, max_cv_chars=LIMIT, timeout_s=60.0).pages == 3


async def test_the_reading_on_the_event_loop_has_a_time_limit_too() -> None:
    pdf = text_pdf([LINES])

    with pytest.raises(UnreadableDocument) as caught:
        await read_cv_text(pdf, max_cv_chars=LIMIT, timeout_s=0.0)

    assert caught.value.reason == "too_large"


async def test_the_event_loop_stops_waiting_for_a_slow_reading(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    def slow(data: bytes, *, max_cv_chars: int, timeout_s: float) -> CvText:
        time.sleep(0.6)
        return CvText(text="x", pages=1)

    monkeypatch.setattr(cv_text, "extract_cv_text", slow)
    started = time.monotonic()

    with pytest.raises(UnreadableDocument) as caught:
        await read_cv_text(b"x", max_cv_chars=LIMIT, timeout_s=0.05)

    assert caught.value.reason == "too_large"
    assert time.monotonic() - started < 0.4


async def test_the_reading_runs_in_a_worker_thread_and_not_on_the_event_loop(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    seen: list[int | None] = []

    def spy(data: bytes, *, max_cv_chars: int, timeout_s: float) -> CvText:
        seen.append(threading.get_ident())
        return CvText(text="x", pages=1)

    monkeypatch.setattr(cv_text, "extract_cv_text", spy)

    await read_cv_text(b"x", max_cv_chars=LIMIT)

    assert seen and seen[0] != threading.get_ident()


async def test_the_reading_gets_the_limits_it_was_called_with(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    given: dict[str, Any] = {}

    def spy(data: bytes, *, max_cv_chars: int, timeout_s: float) -> CvText:
        given.update(max_cv_chars=max_cv_chars, timeout_s=timeout_s)
        return CvText(text="x", pages=1)

    monkeypatch.setattr(cv_text, "extract_cv_text", spy)

    await read_cv_text(b"x", max_cv_chars=123, timeout_s=7.5)

    assert given == {"max_cv_chars": 123, "timeout_s": 7.5}


def test_the_lower_limits_of_the_library_do_not_leak_out_of_the_reading() -> None:
    from pypdf import get_configuration

    before = get_configuration()

    extract_cv_text(text_pdf([LINES]), max_cv_chars=LIMIT)

    assert get_configuration() == before


# --- AC-10: the metadata never enter the text ----------------------------------------------------


def test_ac10_the_author_and_the_title_of_the_file_are_not_in_the_text() -> None:
    info = {"Author": "Kovács Béla", "Title": f"Önéletrajz {SECRET}", "Subject": "Teszt Elek"}
    pdf = text_pdf([LINES], info=info)

    text = extract_cv_text(pdf, max_cv_chars=LIMIT).text

    assert text == "\n".join(LINES)
    assert not any(word in text for word in ("Kovács", "Béla", SECRET, "Teszt", "Elek"))


# --- AC-9: the tool ------------------------------------------------------------------------------


def _tool(catalogue: Catalogue) -> Any:
    deps = make_graph_rig(catalogue, scripted={"szakács": found(COOK)}).deps
    return {tool.name: tool for tool in langchain_tools(deps)}["extract_cv_text"]


def _encoded(data: bytes) -> str:
    return base64.b64encode(data).decode("ascii")


async def test_ac9_the_registry_has_the_tool_with_its_schema(esco_catalogue: Catalogue) -> None:
    tool = _tool(esco_catalogue)

    assert tool.description.strip()
    assert set(tool.args_schema.model_fields) == {"content_base64"}


async def test_ac9_the_tool_gives_what_the_function_gives(esco_catalogue: Catalogue) -> None:
    pdf = text_pdf([LINES, ["Második"]])

    result = await _tool(esco_catalogue).ainvoke({"content_base64": _encoded(pdf)})

    assert result == extract_cv_text(pdf, max_cv_chars=LIMIT)


async def test_ac9_the_tool_refuses_in_the_same_way(esco_catalogue: Catalogue) -> None:
    tool = _tool(esco_catalogue)

    with pytest.raises(UnreadableDocument) as image:
        await tool.ainvoke({"content_base64": _encoded(image_only_pdf())})
    with pytest.raises(UnreadableDocument) as not_base64:
        await tool.ainvoke({"content_base64": "ez nem base64 !"})

    assert (image.value.reason, not_base64.value.reason) == ("image_only", "corrupt")


async def test_ac9_the_tool_takes_the_limit_of_a_cv_from_the_settings(
    esco_catalogue: Catalogue,
) -> None:
    deps = make_graph_rig(esco_catalogue).deps
    cap = deps.settings.max_cv_chars * UNPACK_FACTOR
    tool = {tool.name: tool for tool in langchain_tools(deps)}["extract_cv_text"]

    with pytest.raises(UnreadableDocument) as caught:
        await tool.ainvoke({"content_base64": _encoded(text_pdf([["d" * (cap + 1)]]))})

    assert caught.value.reason == "too_large"
