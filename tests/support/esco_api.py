"""A fake ESCO REST API for the fetcher tests (T-08), served through `httpx.MockTransport`.

The corpus has 3 occupations and 4 skills with invented UUID-shaped URIs, a search page size of
2, 28 language fields on every concept and `hasEssentialSkill` / `hasOptionalSkill` links. It
imitates the traps measured against the real API (spikes/esco-fetch/README.md):

- a request without `selectedVersion` is answered from an older corpus (one occupation and one
  skill fewer), an unknown version with HTTP 500 "Invalid ESCO version";
- the `offset` of `/search` is a page index, so an item offset lands on an empty page;
- the `_links.next` / `self` hrefs of a search page carry no `selectedVersion`.

Every request is logged in `FakeEsco.requests`. Tests change `docs` or pass a `hook` to inject
faults before running the fetcher.
"""

import asyncio
import uuid
from collections.abc import Callable
from pathlib import Path
from typing import Any

import httpx

from esco_hr_agent.esco.fetch import fetch_release
from esco_hr_agent.esco.models import Kind

RELEASE = "v1.2.1"
PAGE_SIZE = 2
API_ROOT = "https://ec.europa.eu/esco/api"
LANGUAGES = tuple(
    [
        "bg",
        "cs",
        "da",
        "de",
        "el",
        "en",
        "es",
        "et",
        "fi",
        "fr",
        "ga",
        "hr",
        "hu",
        "is",
        "it",
        "lt",
        "lv",
        "mt",
        "nl",
        "no",
        "pl",
        "pt",
        "ro",
        "sk",
        "sl",
        "sv",
        "uk",
        "ar",
    ]
)

Hook = Callable[[httpx.Request], httpx.Response | None]


def _uri(kind: Kind, number: int) -> str:
    return f"http://data.europa.eu/esco/{kind}/{uuid.UUID(int=number)}"


OCCUPATIONS = tuple(_uri("occupation", n) for n in (0x101, 0x102, 0x103))
SKILLS = tuple(_uri("skill", n) for n in (0x201, 0x202, 0x203, 0x204))

# occupation -> (essential skills, optional skills)
LINKS: dict[str, tuple[tuple[str, ...], tuple[str, ...]]] = {
    OCCUPATIONS[0]: ((SKILLS[0], SKILLS[1]), (SKILLS[2],)),
    OCCUPATIONS[1]: ((SKILLS[1],), (SKILLS[3],)),
    OCCUPATIONS[2]: ((SKILLS[0],), ()),
}


def _link(uri: str) -> dict[str, str]:
    kind = uri.split("/")[-2]
    return {"href": f"{API_ROOT}/resource/{kind}?uri={uri}&language=hu", "uri": uri}


def concept_doc(kind: Kind, uri: str) -> dict[str, Any]:
    """A resource document with 28 languages, shaped like the real API's."""
    title = f"{kind} {uri[-4:]}"
    doc: dict[str, Any] = {
        "className": "Occupation" if kind == "occupation" else "Skill",
        "uri": uri,
        "title": title,
        "preferredLabel": {lang: f"{title} [{lang}]" for lang in LANGUAGES},
        "alternativeLabel": {"hu": [f"{title} [hu-alt]"], "en": [f"{title} [en-alt]"]},
        "description": {
            lang: {"literal": f"{title} description [{lang}]", "mimeType": "text/plain"}
            for lang in LANGUAGES
        },
        "status": "released",
        "_links": {"self": {"href": f"{API_ROOT}/resource/{kind}?uri={uri}"}},
    }
    if kind == "occupation":
        essential, optional = LINKS[uri]
        doc["code"] = "2654.1.7"
        doc["_links"]["hasEssentialSkill"] = [_link(s) for s in essential]
        doc["_links"]["hasOptionalSkill"] = [_link(s) for s in optional]
    return doc


def _search_item(doc: dict[str, Any]) -> dict[str, Any]:
    keys = ("className", "uri", "title", "preferredLabel")
    return {key: doc[key] for key in keys}


class FakeEsco:
    """The fake API. `docs` maps URI to resource document; `requests` logs every request.

    `listing` overrides which URIs the search lists for a kind while the reported `total` stays
    the real population: a shorter list models a silently incomplete enumeration, a list with a
    repeated URI models a page shift. `hook` sees every request first and may answer it (or
    raise); returning `None` lets the normal handler answer.
    """

    def __init__(
        self,
        *,
        listing: dict[Kind, list[str]] | None = None,
        hook: Hook | None = None,
    ) -> None:
        self.docs: dict[str, dict[str, Any]] = {
            **{u: concept_doc("occupation", u) for u in OCCUPATIONS},
            **{u: concept_doc("skill", u) for u in SKILLS},
        }
        self.requests: list[httpx.Request] = []
        self.max_in_flight = 0
        self._in_flight = 0
        self._listing = listing or {}
        self._hook = hook

    def client(self) -> httpx.AsyncClient:
        return httpx.AsyncClient(transport=httpx.MockTransport(self.handle))

    def requests_to(self, prefix: str) -> list[httpx.Request]:
        return [r for r in self.requests if r.url.path.startswith(f"/esco/api/{prefix}")]

    async def handle(self, request: httpx.Request) -> httpx.Response:
        self.requests.append(request)
        self._in_flight += 1
        self.max_in_flight = max(self.max_in_flight, self._in_flight)
        try:
            await asyncio.sleep(0.001)
            return await self._answer(request)
        finally:
            self._in_flight -= 1

    async def _answer(self, request: httpx.Request) -> httpx.Response:
        if self._hook is not None:
            answer = self._hook(request)
            if answer is not None:
                return answer
        version = request.url.params.get("selectedVersion")
        if version not in (None, RELEASE):
            return httpx.Response(500, text="Invalid ESCO version")
        pinned = version is not None
        if request.url.path == "/esco/api/search":
            return self._search(request.url.params, pinned)
        if request.url.path in ("/esco/api/resource/occupation", "/esco/api/resource/skill"):
            return self._resource(request.url.params)
        return httpx.Response(404, json={"message": "not found"})

    def _population(self, kind: Kind) -> list[str]:
        return sorted(u for u in self.docs if f"/esco/{kind}/" in u)

    def _item(self, kind: Kind, uri: str) -> dict[str, Any]:
        return _search_item(self.docs.get(uri) or concept_doc(kind, uri))

    def _search(self, params: httpx.QueryParams, pinned: bool) -> httpx.Response:
        kind: Kind = "occupation" if params.get("type") == "occupation" else "skill"
        limit, page = int(params["limit"]), int(params["offset"])
        listed = self._listing.get(kind) or self._population(kind)
        if not pinned:
            listed = listed[:-1]
        total = len(self._population(kind)) if pinned else len(listed)
        items = [self._item(kind, u) for u in listed[page * limit : (page + 1) * limit]]
        href = f"{API_ROOT}/search?type={kind}&limit={limit}&full=false&viewObsolete=false"
        return httpx.Response(
            200,
            json={
                "total": total,
                "offset": page,
                "limit": limit,
                "_links": {
                    "self": {"href": f"{href}&offset={page}&language=hu"},
                    "next": {"href": f"{href}&offset={page + 1}&language=hu"},
                },
                "_embedded": {"results": items},
            },
        )

    def _resource(self, params: httpx.QueryParams) -> httpx.Response:
        doc = self.docs.get(params.get("uri", ""))
        if doc is None:
            return httpx.Response(404, json={"message": "unknown concept"})
        return httpx.Response(200, json=doc)


def download(out_dir: Path, fake: FakeEsco | None = None, **kwargs: Any) -> FakeEsco:
    """Run the fetcher against a fake API (no back-off sleeps) and return the fake."""
    api = fake or FakeEsco()

    async def no_sleep(_seconds: float) -> None:
        return None

    async def run() -> None:
        async with api.client() as client:
            await fetch_release(
                out_dir,
                release=RELEASE,
                page_size=PAGE_SIZE,
                client=client,
                sleep=no_sleep,
                **kwargs,
            )

    asyncio.run(run())
    return api
