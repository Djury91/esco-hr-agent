"""T-11 AC-4, AC-5, AC-6: the pinned model files, their download and their check.

No test downloads or reads the real 470 MB file: a small spec with known bytes stands in, and
`httpx.MockTransport` plays Hugging Face and its CDN.
"""

import errno
import hashlib
from collections.abc import Callable, Iterator
from pathlib import Path

import httpx
import pytest

from esco_hr_agent.retrieval.model_files import (
    E5_SMALL_FP32,
    ModelFile,
    ModelFileError,
    ModelSpec,
    download_url,
    ensure_model_files,
    model_directory,
    verify_model_files,
)

MODEL_BYTES = b"model-bytes-" * 100
TOKENIZER_BYTES = b'{"tokenizer": true}'
Handler = Callable[[httpx.Request], httpx.Response]


def _file(path: str, content: bytes) -> ModelFile:
    return ModelFile(path, len(content), hashlib.sha256(content).hexdigest())


SPEC = ModelSpec(
    repo="example/tiny-model",
    revision="0123456789abcdef0123456789abcdef01234567",
    files=(_file("onnx/model.onnx", MODEL_BYTES), _file("onnx/tokenizer.json", TOKENIZER_BYTES)),
)
CONTENT = {"onnx/model.onnx": MODEL_BYTES, "onnx/tokenizer.json": TOKENIZER_BYTES}
CDN = "https://cdn.example.net/blob/"


class Server:
    """A fake model host: serves `content` per repository path and records every request."""

    def __init__(self, content: dict[str, bytes] | None = None) -> None:
        self.content = CONTENT if content is None else content
        self.requests: list[httpx.Request] = []

    def handle(self, request: httpx.Request) -> httpx.Response:
        self.requests.append(request)
        prefix = f"/{SPEC.repo}/resolve/{SPEC.revision}/"
        path = request.url.path.removeprefix(prefix)
        if request.url.path.startswith(prefix) and path in self.content:
            return httpx.Response(200, content=self.content[path])
        return httpx.Response(404, text="not found")

    def client(self) -> httpx.Client:
        return httpx.Client(transport=httpx.MockTransport(self.handle))


def _client(handler: Handler) -> httpx.Client:
    return httpx.Client(transport=httpx.MockTransport(handler))


def _write_good(data_dir: Path) -> Path:
    folder = model_directory(data_dir, SPEC)
    for name, content in CONTENT.items():
        (folder / name).parent.mkdir(parents=True, exist_ok=True)
        (folder / name).write_bytes(content)
    return folder


def _leftovers(folder: Path) -> list[str]:
    return sorted(p.name for p in folder.rglob("*") if p.is_file() and p.name.endswith(".part"))


class CutStream(httpx.SyncByteStream):
    """A body that breaks off after `first`, as a dropped connection does."""

    def __init__(self, first: bytes) -> None:
        self._first = first

    def __iter__(self) -> Iterator[bytes]:
        yield self._first
        raise httpx.ReadError("connection reset")


# AC-4: the pins ----------------------------------------------------------------------------------


def test_the_e5_small_pins_are_those_of_the_design() -> None:
    by_path = {file.path: file for file in E5_SMALL_FP32.files}
    assert E5_SMALL_FP32.repo == "intfloat/multilingual-e5-small"
    assert E5_SMALL_FP32.revision == "614241f622f53c4eeff9890bdc4f31cfecc418b3"
    assert by_path["onnx/model.onnx"] == ModelFile(
        "onnx/model.onnx",
        470_268_510,
        "ca456c06b3a9505ddfd9131408916dd79290368331e7d76bb621f1cba6bc8665",
    )
    assert by_path["onnx/tokenizer.json"] == ModelFile(
        "onnx/tokenizer.json",
        17_082_730,
        "0b44a9d7b51c3c62626640cda0e2c2f70fdacdc25bbbd68038369d14ebdf4c39",
    )
    assert len(by_path) == 2


def test_the_folder_is_the_layout_of_the_spike(tmp_path: Path) -> None:
    folder = model_directory(tmp_path, E5_SMALL_FP32)
    assert folder == tmp_path / "models" / "intfloat__multilingual-e5-small" / "614241f622f5"


def test_the_url_names_the_pinned_revision() -> None:
    url = download_url(E5_SMALL_FP32, E5_SMALL_FP32.files[0])
    assert url == (
        "https://huggingface.co/intfloat/multilingual-e5-small/resolve/"
        "614241f622f53c4eeff9890bdc4f31cfecc418b3/onnx/model.onnx"
    )


# AC-4: the download -------------------------------------------------------------------------------


def test_missing_files_are_downloaded_checked_and_left_without_temporary_files(
    tmp_path: Path,
) -> None:
    server = Server()
    with server.client() as client:
        folder = ensure_model_files(tmp_path, client, SPEC)
    assert folder == model_directory(tmp_path, SPEC)
    assert (folder / "onnx/model.onnx").read_bytes() == MODEL_BYTES
    assert (folder / "onnx/tokenizer.json").read_bytes() == TOKENIZER_BYTES
    assert len(server.requests) == 2
    assert _leftovers(folder) == []
    assert verify_model_files(tmp_path, SPEC) == folder


def test_a_good_file_is_not_downloaded_again(tmp_path: Path) -> None:
    folder = _write_good(tmp_path)
    server = Server()
    with server.client() as client:
        assert ensure_model_files(tmp_path, client, SPEC) == folder
    assert server.requests == []


def test_only_the_missing_file_is_downloaded(tmp_path: Path) -> None:
    folder = _write_good(tmp_path)
    (folder / "onnx/tokenizer.json").unlink()
    server = Server()
    with server.client() as client:
        ensure_model_files(tmp_path, client, SPEC)
    assert [r.url.path.rsplit("/", 1)[-1] for r in server.requests] == ["tokenizer.json"]


def test_a_damaged_file_is_replaced_by_a_checked_download(tmp_path: Path) -> None:
    folder = _write_good(tmp_path)
    (folder / "onnx/model.onnx").write_bytes(b"x" * len(MODEL_BYTES))
    with Server().client() as client:
        ensure_model_files(tmp_path, client, SPEC)
    assert (folder / "onnx/model.onnx").read_bytes() == MODEL_BYTES


def test_no_credentials_or_machine_details_are_sent(tmp_path: Path) -> None:
    server = Server()
    with server.client() as client:
        ensure_model_files(tmp_path, client, SPEC)
    for request in server.requests:
        assert set(request.headers) <= {
            "host",
            "accept",
            "accept-encoding",
            "connection",
            "user-agent",
        }
        assert request.headers["accept-encoding"] == "identity"
        assert not request.url.query
        assert str(tmp_path) not in str(request.headers) + str(request.url)
        assert "python" not in request.headers["user-agent"].lower()


# AC-4: redirects ----------------------------------------------------------------------------------


def _redirect_to_cdn(location_of: Callable[[str], str]) -> tuple[Handler, list[str]]:
    """Hugging Face answers 302; the CDN host serves the bytes. `seen` lists the requested URLs."""
    seen: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(str(request.url))
        name = request.url.path.rsplit("/", 1)[-1]
        if request.url.host == "huggingface.co":
            return httpx.Response(302, headers={"Location": location_of(name)})
        return httpx.Response(200, content=CONTENT[f"onnx/{name}"])

    return handler, seen


def test_a_redirect_to_an_https_cdn_is_followed(tmp_path: Path) -> None:
    handler, seen = _redirect_to_cdn(lambda name: CDN + name)
    with _client(handler) as client:
        ensure_model_files(tmp_path, client, SPEC)
    assert [url for url in seen if url.startswith(CDN)] == [
        CDN + "model.onnx",
        CDN + "tokenizer.json",
    ]
    assert verify_model_files(tmp_path, SPEC)


def test_a_relative_redirect_stays_on_the_host(tmp_path: Path) -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        name = request.url.path.rsplit("/", 1)[-1]
        if request.url.path.startswith("/blob/"):
            return httpx.Response(200, content=CONTENT[f"onnx/{name}"])
        return httpx.Response(302, headers={"Location": f"/blob/{name}"})

    with _client(handler) as client:
        ensure_model_files(tmp_path, client, SPEC)
    assert verify_model_files(tmp_path, SPEC)


def test_a_redirect_to_plain_http_is_refused(tmp_path: Path) -> None:
    handler, _ = _redirect_to_cdn(lambda name: "http://cdn.example.net/" + name)
    with _client(handler) as client, pytest.raises(ModelFileError, match="https"):
        ensure_model_files(tmp_path, client, SPEC)
    assert _leftovers(tmp_path) == []
    assert not (model_directory(tmp_path, SPEC) / "onnx/model.onnx").exists()


def test_a_redirect_loop_ends_with_an_error(tmp_path: Path) -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(302, headers={"Location": str(request.url)})

    with _client(handler) as client, pytest.raises(ModelFileError, match="átirányítás"):
        ensure_model_files(tmp_path, client, SPEC)


def test_a_redirect_to_a_malformed_address_is_an_error(tmp_path: Path) -> None:
    handler, _ = _redirect_to_cdn(lambda name: "https://cdn.example.net:port/" + name)
    with _client(handler) as client, pytest.raises(ModelFileError, match=r"model\.onnx"):
        ensure_model_files(tmp_path, client, SPEC)
    assert _leftovers(tmp_path) == []


def test_a_redirect_without_a_location_is_an_error(tmp_path: Path) -> None:
    with (
        _client(lambda request: httpx.Response(302)) as client,
        pytest.raises(ModelFileError, match="Location"),
    ):
        ensure_model_files(tmp_path, client, SPEC)


# AC-5: failures -----------------------------------------------------------------------------------


def test_a_wrong_hash_names_the_file_and_both_hashes_and_leaves_nothing(tmp_path: Path) -> None:
    wrong = b"X" * len(MODEL_BYTES)
    server = Server({**CONTENT, "onnx/model.onnx": wrong})
    with server.client() as client, pytest.raises(ModelFileError) as error:
        ensure_model_files(tmp_path, client, SPEC)
    text = str(error.value)
    assert "onnx/model.onnx" in text
    assert hashlib.sha256(wrong).hexdigest() in text
    assert SPEC.files[0].sha256 in text
    folder = model_directory(tmp_path, SPEC)
    assert not (folder / "onnx/model.onnx").exists()
    assert _leftovers(folder) == []


def test_a_wrong_hash_leaves_an_existing_good_file_alone(tmp_path: Path) -> None:
    folder = _write_good(tmp_path)
    (folder / "onnx/model.onnx").write_bytes(b"old" * 10)
    server = Server({**CONTENT, "onnx/model.onnx": b"X" * len(MODEL_BYTES)})
    with server.client() as client, pytest.raises(ModelFileError):
        ensure_model_files(tmp_path, client, SPEC)
    assert (folder / "onnx/model.onnx").read_bytes() == b"old" * 10
    assert _leftovers(folder) == []


def test_a_short_body_is_an_error_naming_both_sizes(tmp_path: Path) -> None:
    server = Server({**CONTENT, "onnx/model.onnx": MODEL_BYTES[:-5]})
    with server.client() as client, pytest.raises(ModelFileError) as error:
        ensure_model_files(tmp_path, client, SPEC)
    assert str(len(MODEL_BYTES)) in str(error.value)
    assert str(len(MODEL_BYTES) - 5) in str(error.value)
    assert _leftovers(model_directory(tmp_path, SPEC)) == []


def test_a_body_longer_than_expected_is_cut_off_early(tmp_path: Path) -> None:
    server = Server({**CONTENT, "onnx/model.onnx": MODEL_BYTES * 50})
    with server.client() as client, pytest.raises(ModelFileError, match="hosszabb"):
        ensure_model_files(tmp_path, client, SPEC)
    assert _leftovers(model_directory(tmp_path, SPEC)) == []


def test_a_content_length_that_does_not_match_the_body_is_an_error(tmp_path: Path) -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            200, content=MODEL_BYTES, headers={"Content-Length": str(len(MODEL_BYTES) + 7)}
        )

    with _client(handler) as client, pytest.raises(ModelFileError, match="Content-Length"):
        ensure_model_files(tmp_path, client, SPEC)
    assert _leftovers(model_directory(tmp_path, SPEC)) == []


def test_an_encoded_body_is_refused(tmp_path: Path) -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, content=MODEL_BYTES, headers={"Content-Encoding": "br"})

    with _client(handler) as client, pytest.raises(ModelFileError, match="kódolású"):
        ensure_model_files(tmp_path, client, SPEC)
    assert _leftovers(model_directory(tmp_path, SPEC)) == []


def test_a_cut_connection_is_an_error_and_leaves_no_partial_file(tmp_path: Path) -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, stream=CutStream(MODEL_BYTES[:50]))

    with _client(handler) as client, pytest.raises(ModelFileError, match="megszakadt"):
        ensure_model_files(tmp_path, client, SPEC)
    folder = model_directory(tmp_path, SPEC)
    assert _leftovers(folder) == []
    assert not (folder / "onnx/model.onnx").exists()


@pytest.mark.parametrize("status", [403, 404, 500, 503])
def test_an_http_error_is_an_error_naming_file_and_status(tmp_path: Path, status: int) -> None:
    with (
        _client(lambda request: httpx.Response(status)) as client,
        pytest.raises(ModelFileError, match=f"HTTP {status}") as error,
    ):
        ensure_model_files(tmp_path, client, SPEC)
    assert "onnx/model.onnx" in str(error.value)


def test_a_timeout_is_an_error(tmp_path: Path) -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectTimeout("too slow")

    with _client(handler) as client, pytest.raises(ModelFileError, match=r"onnx/model\.onnx"):
        ensure_model_files(tmp_path, client, SPEC)


def test_a_full_disk_is_an_error_and_leaves_no_temporary_file(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    def disk_full(fd: int) -> None:
        raise OSError(errno.ENOSPC, "No space left on device")

    monkeypatch.setattr("os.fsync", disk_full)
    with Server().client() as client, pytest.raises(ModelFileError, match="írható"):
        ensure_model_files(tmp_path, client, SPEC)
    folder = model_directory(tmp_path, SPEC)
    assert _leftovers(folder) == []
    assert not (folder / "onnx/model.onnx").exists()


def test_an_unwritable_folder_is_an_error(tmp_path: Path) -> None:
    blocker = tmp_path / "models"
    blocker.write_bytes(b"a file where the folder should be")
    with Server().client() as client, pytest.raises(ModelFileError, match="írható"):
        ensure_model_files(tmp_path, client, SPEC)


# AC-5, AC-6: the check ----------------------------------------------------------------------------


def test_a_good_folder_passes_the_check(tmp_path: Path) -> None:
    folder = _write_good(tmp_path)
    assert verify_model_files(tmp_path, SPEC) == folder


def test_a_missing_file_is_named(tmp_path: Path) -> None:
    folder = _write_good(tmp_path)
    (folder / "onnx/tokenizer.json").unlink()
    with pytest.raises(ModelFileError) as error:
        verify_model_files(tmp_path, SPEC)
    assert "onnx/tokenizer.json" in str(error.value)
    assert SPEC.files[1].sha256 in str(error.value)


def test_a_missing_folder_is_an_error(tmp_path: Path) -> None:
    with pytest.raises(ModelFileError, match=r"onnx/model\.onnx"):
        verify_model_files(tmp_path, SPEC)


def test_a_changed_byte_is_found_although_the_size_is_the_same(tmp_path: Path) -> None:
    folder = _write_good(tmp_path)
    damaged = bytearray(MODEL_BYTES)
    damaged[len(damaged) // 2] ^= 1
    (folder / "onnx/model.onnx").write_bytes(bytes(damaged))
    with pytest.raises(ModelFileError) as error:
        verify_model_files(tmp_path, SPEC)
    text = str(error.value)
    assert "onnx/model.onnx" in text
    assert SPEC.files[0].sha256 in text
    assert hashlib.sha256(bytes(damaged)).hexdigest() in text


def test_a_file_of_another_size_is_an_error(tmp_path: Path) -> None:
    folder = _write_good(tmp_path)
    (folder / "onnx/model.onnx").write_bytes(MODEL_BYTES + b"!")
    with pytest.raises(ModelFileError, match=r"onnx/model\.onnx"):
        verify_model_files(tmp_path, SPEC)


def test_the_check_does_not_change_anything(tmp_path: Path) -> None:
    folder = _write_good(tmp_path)
    before = {p.name: (p.stat().st_mtime_ns, p.read_bytes()) for p in folder.rglob("*.*")}
    verify_model_files(tmp_path, SPEC)
    after = {p.name: (p.stat().st_mtime_ns, p.read_bytes()) for p in folder.rglob("*.*")}
    assert before == after
