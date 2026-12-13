"""The pinned embedder model files: where they live, how they are downloaded and checked.

DESIGN 10.2 step 7 and 13, ADR-008, STATUS Q47. The files are not in git and not in the image:
`ensure_model_files` (the `ingest` side) downloads a pinned Hugging Face revision once into
`<data_dir>/models/<org>__<name>/<revision[:12]>/`, and `verify_model_files` (the API start and
the `ingest`) checks them again.

A file counts as good only if its size and its full SHA-256 match the pin. Nothing else is
trusted: not the file name, not the date, not a marker file. The full hash of both files takes
about a third of a second when they are in the operating system's cache (0.33 to 0.36 s, three
runs) and about eleven seconds on one cold read of the 470 MB model (reference machine, SSD,
Windows). That is cheap enough to do at every start, so there is no weaker "quick" check that
could miss a flipped byte; the cold read is the disk, and the session load needs those bytes
anyway.

Download rules (each has a test):

- Hugging Face answers with a redirect to a CDN host, and `httpx` does not follow redirects by
  default. They are followed here by hand, at most `MAX_REDIRECTS` times, and only to `https`.
  The CDN host is not pinned (it changes); the SHA-256 of the result is what is trusted.
- The body is streamed into a temporary file in the target folder and hashed while it is written.
  Size, hash and `Content-Length` are checked, the data is flushed to disk, and only then is the
  file renamed. A failure at any point deletes the temporary file and leaves the target as it was.
- The request carries no token, cookie, user name or machine detail: a fixed `User-Agent`,
  `Accept-Encoding: identity` (so the bytes counted are the bytes hashed), nothing else.
- There is no retry and no resume: a failed run is started again, and a file that is already good
  is skipped, so a second run only repeats the file that failed.
"""

import hashlib
import os
import tempfile
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path
from typing import BinaryIO

import httpx

MAX_REDIRECTS = 5
CHUNK_BYTES = 1 << 20
USER_AGENT = "esco-hr-agent-model-fetch/0.1"
_REDIRECT_STATUSES = frozenset({301, 302, 303, 307, 308})
_REVISION_DIR_LENGTH = 12
_HEADERS = {"User-Agent": USER_AGENT, "Accept-Encoding": "identity"}


class ModelFileError(Exception):
    """A model file is missing, wrong or cannot be fetched; the message is for the operator."""


@dataclass(frozen=True, slots=True)
class ModelFile:
    """One file of a model repository: its path in the repository, size and SHA-256."""

    path: str
    size: int
    sha256: str


@dataclass(frozen=True, slots=True)
class ModelSpec:
    """A Hugging Face repository at one exact revision and the files the session needs."""

    repo: str
    revision: str
    files: tuple[ModelFile, ...]


MODEL_FILE = "onnx/model.onnx"
TOKENIZER_FILE = "onnx/tokenizer.json"

E5_SMALL_FP32 = ModelSpec(
    repo="intfloat/multilingual-e5-small",
    revision="614241f622f53c4eeff9890bdc4f31cfecc418b3",
    files=(
        ModelFile(
            MODEL_FILE,
            470_268_510,
            "ca456c06b3a9505ddfd9131408916dd79290368331e7d76bb621f1cba6bc8665",
        ),
        ModelFile(
            TOKENIZER_FILE,
            17_082_730,
            "0b44a9d7b51c3c62626640cda0e2c2f70fdacdc25bbbd68038369d14ebdf4c39",
        ),
    ),
)


def model_directory(data_dir: Path, spec: ModelSpec = E5_SMALL_FP32) -> Path:
    """`<data_dir>/models/<org>__<name>/<revision[:12]>`, the layout the spikes already used."""
    name = spec.repo.replace("/", "__")
    return data_dir / "models" / name / spec.revision[:_REVISION_DIR_LENGTH]


def download_url(spec: ModelSpec, file: ModelFile) -> str:
    """The Hugging Face URL of a file at the pinned revision (never a branch name)."""
    return f"https://huggingface.co/{spec.repo}/resolve/{spec.revision}/{file.path}"


def ensure_model_files(
    data_dir: Path, client: httpx.Client, spec: ModelSpec = E5_SMALL_FP32
) -> Path:
    """Make sure every file of `spec` is in place and good; return the model folder.

    A good file is left alone (no request). A missing or wrong one is downloaded and replaced
    only after the new bytes passed the check. `client` is the caller's: its timeouts, proxy and
    transport apply, and it is left open. Raises `ModelFileError`.
    """
    folder = model_directory(data_dir, spec)
    for file in spec.files:
        target = folder / file.path
        found = _inspect(target)
        if found is None or found != (file.size, file.sha256):
            _download(client, spec, file, target)
    return folder


def verify_model_files(data_dir: Path, spec: ModelSpec = E5_SMALL_FP32) -> Path:
    """Check size and full SHA-256 of every file of `spec`; return the model folder.

    Reads every byte once and writes nothing. Raises `ModelFileError` naming the first bad file.
    """
    folder = model_directory(data_dir, spec)
    for file in spec.files:
        found = _inspect(folder / file.path)
        if found is None:
            raise ModelFileError(
                f"Hiányzik a(z) {file.path} modellfájl ({folder}); a várt SHA-256: {file.sha256}"
            )
        if found != (file.size, file.sha256):
            raise ModelFileError(_mismatch(file, *found))
    return folder


def _mismatch(file: ModelFile, size: int, sha256: str) -> str:
    return (
        f"A(z) {file.path} modellfájl nem a rögzített: "
        f"várt SHA-256 {file.sha256} ({file.size} bájt), "
        f"kapott SHA-256 {sha256} ({size} bájt)"
    )


def _inspect(path: Path) -> tuple[int, str] | None:
    """The size and SHA-256 of a file, or `None` when it does not exist."""
    try:
        with path.open("rb") as stream:
            return os.fstat(stream.fileno()).st_size, hashlib.file_digest(
                stream, "sha256"
            ).hexdigest()
    except (FileNotFoundError, NotADirectoryError):
        return None
    except OSError as error:
        raise ModelFileError(f"Nem olvasható: {path}: {error.strerror or error}") from None


def _download(client: httpx.Client, spec: ModelSpec, file: ModelFile, target: Path) -> None:
    temporary = _create_temporary(target)
    try:
        with temporary.open("wb") as stream:
            size, sha256 = _stream_into(client, download_url(spec, file), file, stream)
            stream.flush()
            os.fsync(stream.fileno())
        if (size, sha256) != (file.size, file.sha256):
            raise ModelFileError(_mismatch(file, size, sha256))
        os.replace(temporary, target)
    except OSError as error:
        temporary.unlink(missing_ok=True)
        raise ModelFileError(f"Nem írható: {target}: {error.strerror or error}") from None
    except BaseException:
        temporary.unlink(missing_ok=True)
        raise


def _create_temporary(target: Path) -> Path:
    """An empty temporary file next to `target`, so that the final rename stays on one disk."""
    try:
        target.parent.mkdir(parents=True, exist_ok=True)
        handle, name = tempfile.mkstemp(
            dir=target.parent, prefix=f".{target.name}.", suffix=".part"
        )
    except OSError as error:
        raise ModelFileError(f"Nem írható: {target.parent}: {error.strerror or error}") from None
    os.close(handle)
    return Path(name)


def _stream_into(
    client: httpx.Client, url: str, file: ModelFile, stream: BinaryIO
) -> tuple[int, str]:
    """Write the body of `url` into `stream`; return the byte count and SHA-256 received."""
    digest = hashlib.sha256()
    size = 0
    try:
        with _open(client, url, file) as response:
            for chunk in response.iter_bytes(CHUNK_BYTES):
                size += len(chunk)
                if size > file.size:
                    raise ModelFileError(
                        f"A(z) {file.path} válasza hosszabb a rögzített {file.size} bájtnál; "
                        "a letöltést megszakítottam"
                    )
                digest.update(chunk)
                stream.write(chunk)
            _check_content_length(response, size, file)
    except (httpx.HTTPError, httpx.InvalidURL) as error:
        raise ModelFileError(
            f"A(z) {file.path} letöltése megszakadt ({type(error).__name__}): {error}"
        ) from None
    return size, digest.hexdigest()


def _check_content_length(response: httpx.Response, received: int, file: ModelFile) -> None:
    declared = response.headers.get("Content-Length", "")
    if declared.isdigit() and int(declared) != received:
        raise ModelFileError(
            f"A(z) {file.path} válaszának Content-Length értéke {declared}, "
            f"de {received} bájt érkezett"
        )


@contextmanager
def _open(client: httpx.Client, url: str, file: ModelFile) -> Iterator[httpx.Response]:
    """The final 200 response of `url`, after at most `MAX_REDIRECTS` redirects to https."""
    for _ in range(MAX_REDIRECTS + 1):
        with client.stream("GET", url, headers=_HEADERS, follow_redirects=False) as response:
            if response.status_code in _REDIRECT_STATUSES:
                url = _redirect_target(response, file)
                continue
            if response.status_code != httpx.codes.OK:
                raise ModelFileError(
                    f"A(z) {file.path} letöltése sikertelen: HTTP {response.status_code}"
                )
            _refuse_encoded(response, file)
            yield response
            return
    raise ModelFileError(f"A(z) {file.path} letöltése túl sok átirányítás után sem ért véget")


def _refuse_encoded(response: httpx.Response, file: ModelFile) -> None:
    """A compressed body would make `Content-Length` and the hashed bytes differ in meaning."""
    encoding = response.headers.get("Content-Encoding", "identity").lower()
    if encoding != "identity":
        raise ModelFileError(f"A(z) {file.path} válasza {encoding} kódolású, pedig nem kértük")


def _redirect_target(response: httpx.Response, file: ModelFile) -> str:
    location = response.headers.get("Location")
    if not location:
        raise ModelFileError(f"A(z) {file.path} átirányítása nem ad Location fejlécet")
    target = response.url.join(location)
    if target.scheme != "https":
        raise ModelFileError(
            f"A(z) {file.path} átirányítása nem https címre mutat: {target.scheme}://{target.host}"
        )
    return str(target)
