"""No former employer and no internal system is named in the repo (CLAUDE.md, PRINCIPLES 10).

The words to look for never enter the repo, not even as hashes: the repo is public, and the SHA-256
of one word is reversed with a list of company names. The list lives on the author's machine only:
SHA-256 hashes of single words (`sha256(word.strip().casefold())`), one per line, `#` comments, in
the file `FORBIDDEN_NAME_HASHES_FILE` names (default:
`~/.config/esco-hr-agent/forbidden-name-hashes.txt`). Without the file the check is skipped and
says so (the CI runs without secrets); the self-test of the scanner always runs. A hit names the
file and the line, never the word.
"""

import hashlib
import os
import re
import subprocess
import unicodedata
from collections.abc import Iterable
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
DEFAULT_LIST = Path.home() / ".config" / "esco-hr-agent" / "forbidden-name-hashes.txt"
HEX = re.compile(r"[0-9a-f]{64}")
WORD = re.compile(r"\w+")
MAX_BYTES = 20 * 1024 * 1024


def word_hash(word: str) -> str:
    """The hash the author's command prints for one word."""
    return hashlib.sha256(
        unicodedata.normalize("NFC", word.strip()).casefold().encode()
    ).hexdigest()


def read_hashes(path: Path) -> frozenset[str]:
    """The hashes of the list file; a line that is not a hash fails without being shown."""
    hashes = set()
    for number, raw in enumerate(path.read_text(encoding="utf-8-sig").splitlines(), start=1):
        line = raw.split("#", 1)[0].strip().lower()
        if not line:
            continue
        if not HEX.fullmatch(line):
            pytest.fail(f"{path}: the line {number} is not a SHA-256 hash (its text is not shown)")
        hashes.add(line)
    return frozenset(hashes)


def repo_files(root: Path) -> list[Path]:
    """Tracked files and new files git does not ignore: what a commit could contain."""
    listed = subprocess.run(
        ["git", "ls-files", "--cached", "--others", "--exclude-standard", "-z"],
        cwd=root,
        capture_output=True,
        check=True,
    ).stdout.decode("utf-8")
    return [root / name for name in listed.split("\0") if name]


def hits(files: Iterable[Path], hashes: frozenset[str], root: Path) -> list[str]:
    """`file:line` for every line that holds a word whose hash is on the list."""
    found: list[str] = []
    known: dict[str, bool] = {}
    for path in files:
        if not path.is_file() or path.stat().st_size > MAX_BYTES:
            continue
        try:
            text = path.read_text(encoding="utf-8")
        except UnicodeDecodeError:
            continue  # a binary file
        for number, line in enumerate(text.splitlines(), start=1):
            for word in WORD.findall(line):
                key = unicodedata.normalize("NFC", word).casefold()
                if key not in known:
                    known[key] = word_hash(key) in hashes
                if known[key]:
                    found.append(f"{path.relative_to(root).as_posix()}:{number}")
                    break
    return found


def test_no_forbidden_name_in_the_repo() -> None:
    path = Path(os.environ.get("FORBIDDEN_NAME_HASHES_FILE", DEFAULT_LIST))
    if not path.is_file():
        pytest.skip(f"no list of forbidden-name hashes on this machine ({path})")
    hashes = read_hashes(path)
    assert hashes, f"{path} holds no hash"
    assert hits(repo_files(ROOT), hashes, ROOT) == []


def test_the_scanner_finds_a_listed_word_and_never_prints_it(tmp_path: Path) -> None:
    secret = "Zümmögővállalat"  # a made-up word, in mixed case and with accents
    (tmp_path / "a.md").write_text(
        "első sor\nItt áll: zümmögővállalat, kisbetűvel.\n", encoding="utf-8"
    )
    (tmp_path / "b.md").write_text("ebben nincs semmi\n", encoding="utf-8")
    (tmp_path / "c.bin").write_bytes(b"\xff\xfe\x00zummogo")
    hashes = frozenset({word_hash(secret)})
    found = hits(sorted(tmp_path.iterdir()), hashes, tmp_path)
    assert found == ["a.md:2"]
    assert all(secret.casefold() not in item.casefold() for item in found)


def test_a_list_line_that_is_not_a_hash_fails_without_showing_it(tmp_path: Path) -> None:
    listed = tmp_path / "hashes.txt"
    listed.write_text(f"# comment\n{word_hash('x')}\nPlainName\n", encoding="utf-8")
    with pytest.raises(pytest.fail.Exception) as failure:
        read_hashes(listed)
    assert "line 3" in str(failure.value) and "PlainName" not in str(failure.value)
