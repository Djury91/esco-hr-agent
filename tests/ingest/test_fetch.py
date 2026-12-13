"""The ESCO fetcher against a fake API (T-08, AC-1..AC-7): version pin, paging, resume, manifest."""

import asyncio
import getpass
import hashlib
import json
import re
from pathlib import Path
from typing import Any

import httpx
import pytest
from support.esco_api import (
    OCCUPATIONS,
    PAGE_SIZE,
    RELEASE,
    SKILLS,
    FakeEsco,
    concept_doc,
    download,
)

from esco_hr_agent.esco import fetch
from esco_hr_agent.esco.fetch import FetchError, FetchReport, fetch_release, write_atomic
from esco_hr_agent.ingest import cli


class Killed(BaseException):
    """Stands in for a process kill: not an `Exception`, so nothing in the fetcher catches it."""


def run_fetch(
    out_dir: Path, fake: FakeEsco, sleeps: list[float] | None = None, **kwargs: Any
) -> FetchReport:
    """Run `fetch_release` against the fake and return its report; back-off waits go to `sleeps`."""
    recorded = sleeps if sleeps is not None else []

    async def record_sleep(seconds: float) -> None:
        recorded.append(seconds)

    async def run() -> FetchReport:
        async with fake.client() as client:
            return await fetch_release(
                out_dir, page_size=PAGE_SIZE, client=client, sleep=record_sleep, **kwargs
            )

    return asyncio.run(run())


def files_under(out_dir: Path) -> set[str]:
    return {p.relative_to(out_dir).as_posix() for p in out_dir.rglob("*") if p.is_file()}


def uuid_of(uri: str) -> str:
    return uri.rsplit("/", 1)[-1]


def manifest_of(out_dir: Path) -> dict[str, Any]:
    manifest: dict[str, Any] = json.loads((out_dir / "manifest.json").read_text(encoding="utf-8"))
    return manifest


def reject(uri_suffix: str) -> Any:
    """A hook answering the resource request of the URIs ending in `uri_suffix` with HTTP 404."""

    def hook(request: httpx.Request) -> httpx.Response | None:
        if request.url.path.endswith(("/skill", "/occupation")) and request.url.params.get(
            "uri", ""
        ).endswith(uri_suffix):
            return httpx.Response(404, json={"message": "gone"})
        return None

    return hook


# AC-1, AC-2 ------------------------------------------------------------------------------------


def test_every_request_carries_the_version_pin(tmp_path: Path) -> None:
    fake = download(tmp_path)

    assert fake.requests_to("search") and fake.requests_to("resource")
    assert {r.url.params.get("selectedVersion") for r in fake.requests} == {RELEASE}


def test_the_requested_release_is_the_one_pinned(tmp_path: Path) -> None:
    fake = FakeEsco()

    with pytest.raises(FetchError, match="Invalid ESCO version"):
        run_fetch(tmp_path, fake, release="v9.9.9")

    assert {r.url.params.get("selectedVersion") for r in fake.requests} == {"v9.9.9"}


def test_requests_use_a_generic_client_name(tmp_path: Path) -> None:
    fake = download(tmp_path)

    agents = {r.headers["user-agent"] for r in fake.requests}
    assert len(agents) == 1
    (agent,) = agents
    assert "@" not in agent and "://" not in agent and getpass.getuser() not in agent


def test_the_api_links_are_never_followed(tmp_path: Path) -> None:
    fake = download(tmp_path)

    assert {r.url.host for r in fake.requests} == {"ec.europa.eu"}
    # `viewObsolete` appears only in the hrefs of the API's own `_links`, never in our requests.
    assert all("viewObsolete" not in r.url.params for r in fake.requests)
    skills = {u for u in SKILLS}
    listed = {u for u in (p.name for p in (tmp_path / "skill").glob("*.json"))}
    assert listed == {f"{uuid_of(u)}.json" for u in skills}
    # The follow-the-link route would have used the older corpus: one occupation fewer.
    assert len(list((tmp_path / "occupation").glob("*.json"))) == len(OCCUPATIONS)


# AC-3 ------------------------------------------------------------------------------------------


def test_the_search_offset_is_a_page_index(tmp_path: Path) -> None:
    fake = download(tmp_path)

    for kind in ("occupation", "skill"):
        searches = [r for r in fake.requests_to("search") if r.url.params["type"] == kind]
        assert sorted(int(r.url.params["offset"]) for r in searches) == [0, 1]
        assert {r.url.params["limit"] for r in searches} == {str(PAGE_SIZE)}
        assert (tmp_path / "search" / kind / "page-0000.json").is_file()
        assert (tmp_path / "search" / kind / "page-0001.json").is_file()
    assert len(list((tmp_path / "skill").glob("*.json"))) == len(SKILLS)


def test_the_default_page_size_is_500(tmp_path: Path) -> None:
    fake = FakeEsco()

    async def run() -> None:
        async with fake.client() as client:
            await fetch_release(tmp_path, client=client)

    asyncio.run(run())

    assert {r.url.params["limit"] for r in fake.requests_to("search")} == {"500"}
    assert files_under(tmp_path) >= {"search/skill/page-0000.json"}


# AC-4 ------------------------------------------------------------------------------------------


def test_a_shorter_listing_than_the_reported_total_stops_the_run(tmp_path: Path) -> None:
    fake = FakeEsco(listing={"skill": list(SKILLS[:3])})

    with pytest.raises(FetchError, match=r"3.*4"):
        run_fetch(tmp_path, fake)

    assert not fake.requests_to("resource")
    assert not list((tmp_path / "skill").glob("*.json"))


def test_a_repeated_uri_does_not_count_as_a_distinct_one(tmp_path: Path) -> None:
    # Four listed items, but one URI twice: a page shift. The list length equals the total.
    fake = FakeEsco(listing={"skill": [SKILLS[0], SKILLS[1], SKILLS[1], SKILLS[2]]})

    with pytest.raises(FetchError, match=r"3.*4"):
        run_fetch(tmp_path, fake)

    assert not fake.requests_to("resource")


# AC-5 ------------------------------------------------------------------------------------------


def test_an_invalid_version_is_not_retried(tmp_path: Path) -> None:
    fake = FakeEsco()
    sleeps: list[float] = []

    with pytest.raises(FetchError, match="Invalid ESCO version"):
        run_fetch(tmp_path, fake, sleeps, release="v1.2.2")

    assert len(fake.requests) == 1
    assert sleeps == []
    assert "Invalid ESCO version" in manifest_of(tmp_path)["runs"][-1]["fatal"]


def test_a_transient_gateway_error_is_retried_with_growing_waits(tmp_path: Path) -> None:
    attempts: list[int] = []

    def hook(request: httpx.Request) -> httpx.Response | None:
        if request.url.params.get("uri") == SKILLS[2]:
            attempts.append(1)
            if len(attempts) <= 2:
                return httpx.Response(502, text="Bad Gateway")
        return None

    sleeps: list[float] = []
    fake = FakeEsco(hook=hook)

    report = run_fetch(tmp_path, fake, sleeps)

    assert report.failed == []
    assert len(attempts) == 3
    assert len(sleeps) == 2 and sleeps[0] < sleeps[1] <= fetch.BACKOFF_CAP_S + 1
    assert (tmp_path / "skill" / f"{uuid_of(SKILLS[2])}.json").is_file()
    run = manifest_of(tmp_path)["runs"][-1]
    assert run["retries"] == 2 and run["errors"] == 2


def test_a_dropped_connection_is_retried(tmp_path: Path) -> None:
    calls: list[int] = []

    def hook(request: httpx.Request) -> httpx.Response | None:
        if request.url.params.get("uri") == OCCUPATIONS[1] and not calls:
            calls.append(1)
            raise httpx.ConnectError("connection reset", request=request)
        return None

    report = run_fetch(tmp_path, FakeEsco(hook=hook))

    assert report.failed == []
    assert (tmp_path / "occupation" / f"{uuid_of(OCCUPATIONS[1])}.json").is_file()


def test_a_server_that_keeps_failing_is_given_up_on_and_listed(tmp_path: Path) -> None:
    def hook(request: httpx.Request) -> httpx.Response | None:
        if request.url.params.get("uri") == SKILLS[3]:
            return httpx.Response(503, text="Service Unavailable")
        return None

    sleeps: list[float] = []

    report = run_fetch(tmp_path, FakeEsco(hook=hook), sleeps)

    assert [f.uri for f in report.failed] == [SKILLS[3]]
    assert len(sleeps) == fetch.MAX_ATTEMPTS - 1
    assert not (tmp_path / "skill" / f"{uuid_of(SKILLS[3])}.json").exists()
    assert len(list((tmp_path / "skill").glob("*.json"))) == len(SKILLS) - 1
    failed = manifest_of(tmp_path)["runs"][-1]["failed"]
    assert [f["uri"] for f in failed] == [SKILLS[3]]
    assert manifest_of(tmp_path)["complete"] is False


def test_a_server_that_is_down_for_everything_stops_the_run(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Without this the run would grind through 17 000 concepts, a minute of retries for each."""
    monkeypatch.setattr(fetch, "MAX_FAILURES_IN_A_ROW", 3)

    def hook(request: httpx.Request) -> httpx.Response | None:
        return httpx.Response(503, text="down") if "/resource" in request.url.path else None

    with pytest.raises(FetchError, match="egymás után"):
        run_fetch(tmp_path, FakeEsco(hook=hook), concurrency=1)

    run = manifest_of(tmp_path)["runs"][-1]
    assert len(run["failed"]) == 3
    assert "egymás után" in run["fatal"]


def test_scattered_failures_do_not_stop_the_run(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(fetch, "MAX_FAILURES_IN_A_ROW", 2)
    broken = {OCCUPATIONS[0], SKILLS[0], SKILLS[2]}

    def hook(request: httpx.Request) -> httpx.Response | None:
        uri = request.url.params.get("uri")
        return httpx.Response(404, text="no") if uri in broken else None

    report = run_fetch(tmp_path, FakeEsco(hook=hook), concurrency=1)

    assert {f.uri for f in report.failed} == broken


def test_a_cut_off_search_page_is_fetched_again_on_resume(tmp_path: Path) -> None:
    run_fetch(tmp_path, FakeEsco())
    page = tmp_path / "search" / "skill" / "page-0001.json"
    whole = page.read_bytes()
    doc = json.loads(whole)
    doc["_embedded"]["results"] = doc["_embedded"]["results"][:1]
    page.write_text(json.dumps(doc), encoding="utf-8")
    fake = FakeEsco()

    run_fetch(tmp_path, fake)

    assert page.read_bytes() == whole
    assert len(fake.requests) == 1


def test_a_run_that_dies_before_its_first_manifest_still_names_its_release(tmp_path: Path) -> None:
    def die(request: httpx.Request) -> httpx.Response | None:
        assert manifest_of(tmp_path)["release"] == RELEASE
        return None

    run_fetch(tmp_path, FakeEsco(hook=die))

    assert len(manifest_of(tmp_path)["runs"]) == 1


def test_raw_files_of_an_unknown_release_are_refused(tmp_path: Path) -> None:
    run_fetch(tmp_path, FakeEsco())
    (tmp_path / "manifest.json").unlink()
    fake = FakeEsco()

    with pytest.raises(FetchError, match="manifest"):
        run_fetch(tmp_path, fake)

    assert fake.requests == []


def test_a_client_error_is_not_retried(tmp_path: Path) -> None:
    fake = FakeEsco(hook=reject(uuid_of(SKILLS[0])))
    sleeps: list[float] = []

    report = run_fetch(tmp_path, fake, sleeps)

    assert [f.uri for f in report.failed] == [SKILLS[0]]
    assert sleeps == []
    asked = [r for r in fake.requests_to("resource") if r.url.params["uri"] == SKILLS[0]]
    assert len(asked) == 1


def test_a_retry_after_header_cannot_stall_the_run(tmp_path: Path) -> None:
    calls: list[int] = []

    def hook(request: httpx.Request) -> httpx.Response | None:
        if request.url.params.get("uri") == SKILLS[1] and not calls:
            calls.append(1)
            return httpx.Response(429, headers={"Retry-After": "86400"})
        return None

    sleeps: list[float] = []

    report = run_fetch(tmp_path, FakeEsco(hook=hook), sleeps)

    assert report.failed == []
    assert sleeps and max(sleeps) <= fetch.BACKOFF_CAP_S + 1


def test_a_response_for_another_concept_is_not_written(tmp_path: Path) -> None:
    def hook(request: httpx.Request) -> httpx.Response | None:
        if request.url.params.get("uri") == SKILLS[0]:
            return httpx.Response(200, json=concept_doc("skill", SKILLS[1]))
        return None

    report = run_fetch(tmp_path, FakeEsco(hook=hook))

    assert [f.uri for f in report.failed] == [SKILLS[0]]
    assert not (tmp_path / "skill" / f"{uuid_of(SKILLS[0])}.json").exists()


def test_the_run_ends_with_a_failed_concept_and_the_exit_report(tmp_path: Path) -> None:
    report = run_fetch(tmp_path, FakeEsco(hook=reject(uuid_of(SKILLS[0]))))

    assert not report.ok
    assert report.totals == {"occupation": 3, "skill": 4}
    assert report.fetched == 6


# AC-6 ------------------------------------------------------------------------------------------


def test_resume_refetches_exactly_what_is_missing_cut_off_or_wrong(tmp_path: Path) -> None:
    download(tmp_path)
    missing = tmp_path / "skill" / f"{uuid_of(SKILLS[0])}.json"
    cut = tmp_path / "skill" / f"{uuid_of(SKILLS[1])}.json"
    other = tmp_path / "occupation" / f"{uuid_of(OCCUPATIONS[0])}.json"
    intact = tmp_path / "occupation" / f"{uuid_of(OCCUPATIONS[1])}.json"
    before = {p: p.read_bytes() for p in (missing, cut, other, intact)}
    missing.unlink()
    cut.write_bytes(before[cut][: len(before[cut]) // 2])
    other.write_bytes(json.dumps(concept_doc("occupation", OCCUPATIONS[2])).encode())

    fake = download(tmp_path)

    asked = sorted(r.url.params["uri"] for r in fake.requests_to("resource"))
    assert asked == sorted([SKILLS[0], SKILLS[1], OCCUPATIONS[0]])
    assert not fake.requests_to("search")
    assert {p: p.read_bytes() for p in before} == before


def test_a_kill_midway_leaves_no_partial_file_and_resume_finishes(tmp_path: Path) -> None:
    seen: list[int] = []

    def hook(request: httpx.Request) -> httpx.Response | None:
        if request.url.path.startswith("/esco/api/resource"):
            seen.append(1)
            if len(seen) == 4:
                raise Killed
        return None

    with pytest.raises(BaseExceptionGroup) as raised:
        run_fetch(tmp_path, FakeEsco(hook=hook), concurrency=1)
    assert raised.value.subgroup(Killed) is not None

    names = files_under(tmp_path)
    assert not [n for n in names if n.endswith(".tmp")]
    for name in names - {"manifest.json"}:
        json.loads((tmp_path / name).read_text(encoding="utf-8"))
    concepts_on_disk = len([n for n in names if n.startswith(("occupation/", "skill/"))])
    fake = FakeEsco()
    assert run_fetch(tmp_path, fake).ok
    assert len(fake.requests_to("resource")) == 7 - concepts_on_disk


def test_a_kill_between_writing_and_renaming_keeps_the_final_name_clean(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    target = tmp_path / "skill" / "x.json"
    write_atomic(target, b'{"old": true}')

    def killed(*_args: Any, **_kwargs: Any) -> None:
        raise Killed

    monkeypatch.setattr("esco_hr_agent.esco.fetch.os.replace", killed)
    with pytest.raises(Killed):
        write_atomic(target, b'{"new": tr')

    assert target.read_bytes() == b'{"old": true}'
    fresh = tmp_path / "skill" / "y.json"
    with pytest.raises(Killed):
        write_atomic(fresh, b'{"half')
    assert not fresh.exists()


def test_leftover_temporary_files_are_removed_at_the_start(tmp_path: Path) -> None:
    (tmp_path / "skill").mkdir(parents=True)
    (tmp_path / "search" / "occupation").mkdir(parents=True)
    (tmp_path / "skill" / "half.json.tmp").write_bytes(b'{"half')
    (tmp_path / "search" / "occupation" / "page-0000.json.tmp").write_bytes(b"{")

    report = run_fetch(tmp_path, FakeEsco())

    assert report.stale_temp_files_removed == 2
    assert not [p for p in files_under(tmp_path) if p.endswith(".tmp")]


def test_temporary_files_of_others_are_never_removed(tmp_path: Path) -> None:
    """A mistyped `--out` must not clean up somebody else's folder."""
    foreign = [
        tmp_path / "letter.tmp",
        tmp_path / "project" / "cache.json.tmp",
        tmp_path / "skill" / "deeper" / "x.json.tmp",
        tmp_path / "skill" / "notes.tmp",
    ]
    for path in foreign:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(b"mine")
    (tmp_path / "manifest.json.tmp").write_bytes(b"{")

    report = run_fetch(tmp_path, FakeEsco())

    assert [path.read_bytes() for path in foreign] == [b"mine"] * 4
    assert report.stale_temp_files_removed == 1


@pytest.mark.parametrize("page", [0, 1])
def test_a_search_page_that_is_not_json_stops_the_run_cleanly(tmp_path: Path, page: int) -> None:
    """A login page of a hotel network answers 200 with HTML."""

    def portal(request: httpx.Request) -> httpx.Response | None:
        if "/search" in request.url.path and request.url.params["offset"] == str(page):
            return httpx.Response(200, text="<html>Jelentkezz be</html>")
        return None

    with pytest.raises(FetchError, match="keresési oldal"):
        run_fetch(tmp_path, FakeEsco(hook=portal))


@pytest.mark.parametrize("args", [["--release", "1.2.1"], ["--limit", "0"], ["--limit", "-3"]])
def test_a_mistyped_argument_is_a_usage_error_and_not_a_traceback(
    tmp_path: Path, args: list[str], capsys: pytest.CaptureFixture[str]
) -> None:
    fake = FakeEsco()

    with pytest.raises(SystemExit) as stopped:
        cli.main(["fetch", "--out", str(tmp_path), *args], client=fake.client())

    assert stopped.value.code == 2
    assert args[1] in capsys.readouterr().err
    assert fake.requests == []


def test_a_folder_of_another_release_is_refused(tmp_path: Path) -> None:
    (tmp_path / "manifest.json").write_text(json.dumps({"release": "v1.2.0"}), encoding="utf-8")
    fake = FakeEsco()

    with pytest.raises(FetchError, match=r"v1\.2\.0"):
        run_fetch(tmp_path, fake)

    assert fake.requests == []


def test_the_limit_takes_a_stable_sample_that_grows_as_a_prefix(tmp_path: Path) -> None:
    run_fetch(tmp_path, FakeEsco(), limit=1)
    first = files_under(tmp_path)
    fake = FakeEsco()
    run_fetch(tmp_path, fake, limit=2)

    assert len([f for f in first if f.startswith("skill/")]) == 1
    assert len([f for f in first if f.startswith("occupation/")]) == 1
    now = files_under(tmp_path)
    assert first <= now
    assert len([f for f in now if f.startswith("skill/")]) == 2
    assert len(fake.requests_to("resource")) == 2


# AC-7 ------------------------------------------------------------------------------------------


def test_the_raw_layout_is_pages_and_one_file_per_concept(tmp_path: Path) -> None:
    download(tmp_path)

    expected = {"manifest.json"}
    expected |= {f"search/{k}/page-{n:04d}.json" for k in ("occupation", "skill") for n in (0, 1)}
    expected |= {f"occupation/{uuid_of(u)}.json" for u in OCCUPATIONS}
    expected |= {f"skill/{uuid_of(u)}.json" for u in SKILLS}
    assert files_under(tmp_path) == expected


def test_the_manifest_records_release_requests_hashes_and_runs(tmp_path: Path) -> None:
    fake = download(tmp_path)
    download(tmp_path)

    manifest = manifest_of(tmp_path)
    assert manifest["release"] == RELEASE
    assert re.fullmatch(r"\d{4}-\d\d-\d\dT.*", manifest["started_at"])
    assert manifest["totals_reported"] == {"occupation": 3, "skill": 4}
    assert manifest["counts"] == {"occupation": 3, "skill": 4}
    assert manifest["complete"] is True
    assert manifest["requests_total"] == len(fake.requests) == 4 + 7
    assert [r["requests"] for r in manifest["runs"]] == [11, 0]
    assert all(r["failed"] == [] for r in manifest["runs"])
    assert manifest["runs"][1]["skipped_existing"] == {"occupation": 3, "skill": 4}
    names = sorted(files_under(tmp_path) - {"manifest.json"})
    assert sorted(manifest["files"]) == names
    for name, digest in manifest["files"].items():
        assert digest == hashlib.sha256((tmp_path / name).read_bytes()).hexdigest()
    lines = "".join(f"{manifest['files'][n]}  {n}\n" for n in names)
    assert manifest["rollup_sha256"] == hashlib.sha256(lines.encode()).hexdigest()


def test_the_manifest_holds_no_machine_specific_path_or_user_name(tmp_path: Path) -> None:
    download(tmp_path)

    text = (tmp_path / "manifest.json").read_text(encoding="utf-8")
    for needle in (str(tmp_path), tmp_path.as_posix(), getpass.getuser(), str(Path.home())):
        assert needle not in text
    assert not re.search(r"(?<![A-Za-z])[A-Za-z]:[\\/]", text)
    assert "\\" not in text


def test_raw_files_are_the_api_bytes_verbatim(tmp_path: Path) -> None:
    fake = download(tmp_path)

    path = tmp_path / "skill" / f"{uuid_of(SKILLS[0])}.json"
    assert json.loads(path.read_bytes()) == fake.docs[SKILLS[0]]


# Safety ----------------------------------------------------------------------------------------


@pytest.mark.parametrize(
    "uri",
    [
        "http://data.europa.eu/esco/skill/../../../outside",
        "http://data.europa.eu/esco/skill/..\\..\\outside",
        "http://data.europa.eu/esco/skill/..",
        "http://data.europa.eu/esco/skill/",
        "http://data.europa.eu/esco/occupation/00000000-0000-0000-0000-000000000201",
        "http://data.europa.eu/esco/skill/not-a-uuid",
        "http://evil.example/esco/skill/00000000-0000-0000-0000-000000000201",
    ],
)
def test_a_uri_from_the_api_cannot_name_a_path_outside_the_folder(uri: str, tmp_path: Path) -> None:
    with pytest.raises(FetchError):
        fetch.concept_path(tmp_path, "skill", uri)


def test_a_hostile_uri_in_the_listing_stops_the_run_before_any_concept_is_written(
    tmp_path: Path,
) -> None:
    out = tmp_path / "out"
    evil = "http://data.europa.eu/esco/skill/../../../outside"
    fake = FakeEsco(listing={"skill": [SKILLS[0], SKILLS[1], SKILLS[2], evil]})

    with pytest.raises(FetchError):
        run_fetch(out, fake)

    assert not fake.requests_to("resource")
    assert all(name.startswith("out/") for name in files_under(tmp_path))
    assert not (tmp_path / "outside.json").exists()


# Mechanics -------------------------------------------------------------------------------------


def test_requests_run_in_parallel_but_never_above_the_limit(tmp_path: Path) -> None:
    fake = FakeEsco()

    run_fetch(tmp_path, fake, concurrency=3)

    assert 1 < fake.max_in_flight <= 3


@pytest.mark.parametrize("kwargs", [{"concurrency": 0}, {"concurrency": 7}, {"limit": 0}])
def test_unusable_arguments_are_refused_before_any_request(
    kwargs: dict[str, Any], tmp_path: Path
) -> None:
    fake = FakeEsco()

    with pytest.raises(ValueError):
        run_fetch(tmp_path, fake, **kwargs)

    assert fake.requests == []


def test_the_library_part_prints_nothing_and_reports_progress(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    seen: list[fetch.Progress] = []

    report = run_fetch(tmp_path, FakeEsco(), on_progress=seen.append)

    assert capsys.readouterr().out == ""
    assert seen and seen[-1].fetched + seen[-1].failed == seen[-1].todo == 7
    assert report.ok


# Command line ----------------------------------------------------------------------------------


def run_cli(
    args: list[str], fake: FakeEsco, capsys: pytest.CaptureFixture[str]
) -> tuple[int, str, str]:
    code = cli.main(["fetch", *args], client=fake.client())
    captured = capsys.readouterr()
    return code, captured.out, captured.err


def test_the_fetch_command_prints_progress_and_exits_zero(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    code, out, _ = run_cli(["--out", str(tmp_path)], FakeEsco(), capsys)

    assert code == 0
    assert "7/7" in out
    assert len(list((tmp_path / "skill").glob("*.json"))) == len(SKILLS)


def test_the_fetch_command_exits_one_when_a_concept_failed(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    fake = FakeEsco(hook=reject(uuid_of(SKILLS[0])))

    code, out, _ = run_cli(["--out", str(tmp_path)], fake, capsys)

    assert code == 1
    assert SKILLS[0] in out


def test_the_fetch_command_exits_two_on_a_stopped_run(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    code, _, err = run_cli(["--out", str(tmp_path), "--release", "v9.9.9"], FakeEsco(), capsys)

    assert code == 2
    assert "Invalid ESCO version" in err


def test_the_fetch_command_refuses_a_concurrency_above_six(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    with pytest.raises(SystemExit) as raised:
        run_cli(["--out", str(tmp_path), "--concurrency", "7"], FakeEsco(), capsys)

    assert raised.value.code == 2


def test_an_absurd_reported_total_stops_the_run_instead_of_queueing_billions_of_pages(
    tmp_path: Path,
) -> None:
    def hook(request: httpx.Request) -> httpx.Response | None:
        if request.url.path.endswith("/search"):
            doc = {"total": 10**12, "offset": 0, "limit": 2, "_embedded": {"results": []}}
            return httpx.Response(200, json=doc)
        return None

    fake = FakeEsco(hook=hook)

    with pytest.raises(FetchError, match="jelentett összege"):
        run_fetch(tmp_path, fake)

    assert len(fake.requests) == 1


def test_a_folder_where_a_file_belongs_stops_the_run_with_a_clear_error(tmp_path: Path) -> None:
    download(tmp_path)
    blocked = tmp_path / "skill" / f"{uuid_of(SKILLS[0])}.json"
    blocked.unlink()
    blocked.mkdir()

    with pytest.raises(FetchError, match="Nem írható"):
        run_fetch(tmp_path, FakeEsco())
