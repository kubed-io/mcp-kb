"""Sign-in over HTTP: who gets into ``/mcp`` and ``/reindex``, and what stays open.

kubed-mcp does the checking (its AUTH-5 to AUTH-13); these hold kb's wiring of it to
the spec, over a real server on loopback, since a header only exists in a request.
"""

import logging

import httpx
import pytest
from fastmcp import Client
from kubed.mcp.auth import AuthSettings, OidcSettings
from pydantic import SecretStr

from kubed.mcp_kb.health import report
from tests.conftest import (
    http_client,
    kb_with_sign_in,
    make_config,
    serve_http,
    server_of,
)
from tests.jwks import issuer_fixture  # noqa: F401 - a fixture, used by name

pytestmark = pytest.mark.integration

TOKEN = "s3cret"
INITIALIZE = {
    "jsonrpc": "2.0",
    "id": 1,
    "method": "initialize",
    "params": {
        "protocolVersion": "2025-06-18",
        "capabilities": {},
        "clientInfo": {"name": "probe", "version": "0"},
    },
}
ACCEPT = {"Accept": "application/json, text/event-stream"}
OPEN = ("/health", "/started", "/ready", "/openapi.yaml")
UNAUTHORIZED = {"error": "unauthorized", "detail": None}


def bearer(value: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {value}"}


def settings(kind: str, issuer) -> tuple:
    token = (AuthSettings(token=SecretStr(TOKEN)),) if kind in ("token", "both") else ()
    oidc = (OidcSettings(**issuer.oidc()),) if kind in ("oidc", "both") else ()
    return (*token, *oidc)


@pytest.fixture
def kb_for(skills_dir, tmp_path_factory):
    """A knowledge base over the synthetic tree with ``given`` loaded, its cache apart."""

    def build(*given):
        config = make_config(skills_dir)
        return kb_with_sign_in(config, tmp_path_factory.mktemp("cache"), *given)

    return build


def post_mcp(url: str, headers: dict[str, str] | None = None) -> httpx.Response:
    return httpx.post(url, json=INITIALIZE, headers={**ACCEPT, **(headers or {})})


async def listed(url: str, headers: dict[str, str] | None = None) -> list[str]:
    async with http_client(url, headers) as client:
        return sorted(str(r.uri) for r in await client.list_resources())


@pytest.mark.parametrize("kind", ["nothing", "token", "oidc", "both"])
async def test_mcp_lets_in_only_a_good_bearer(kind, kb_for, issuer):
    # HTTP-54, HTTP-23
    with serve_http(kb_for(*settings(kind, issuer))) as url:
        if kind == "nothing":
            assert await listed(url)
            assert await listed(url, bearer("whatever"))
            return
        assert post_mcp(url).status_code == 401
        assert post_mcp(url, bearer("wrong")).status_code == 401
        if kind in ("token", "both"):
            assert await listed(url, bearer(TOKEN))
        if kind in ("oidc", "both"):
            assert await listed(url, bearer(issuer.mint()))


def test_a_stranger_is_refused_before_kb_reads_the_request(kb_for):
    # HTTP-54: a scope naming nothing is kb's own refusal (SCP-31); the 401 comes first.
    kb = kb_for(AuthSettings(token=SecretStr(TOKEN)))
    with serve_http(kb) as url:
        refused = post_mcp(url, {"Kb-Library": "nope"})
    assert refused.status_code == 401
    assert "nope" not in refused.text


async def test_whoever_gets_in_is_served_the_same(kb_for, issuer):
    # HTTP-55
    with (
        serve_http(kb_for()) as open_url,
        serve_http(kb_for(*settings("both", issuer))) as url,
    ):
        for scope in ({}, {"Kb-Library": "flatsource"}):
            expected = await listed(open_url, scope)
            assert expected
            assert await listed(url, {**scope, **bearer(TOKEN)}) == expected
            assert await listed(url, {**scope, **bearer(issuer.mint())}) == expected


def test_a_refused_reindex_rebuilds_nothing(kb_for, skills_dir):
    # HTTP-58
    kb = kb_for(AuthSettings(token=SecretStr(TOKEN)))
    with serve_http(kb) as url:
        base = url.removesuffix("/mcp")

        def catalogue() -> dict:
            return httpx.get(f"{base}/health").json()["components"]["catalogue"]

        before = catalogue()
        assert before["skills"] == 4
        new = skills_dir / "flatsource" / "epsilon"
        new.mkdir()
        (new / "SKILL.md").write_text(
            "---\nname: epsilon\ndescription: Fifth skill.\n---\n\nBody.\n"
        )
        for headers in ({}, bearer("wrong")):
            refused = httpx.post(f"{base}/reindex", headers=headers)
            assert refused.status_code == 401
            assert refused.headers["WWW-Authenticate"] == "Bearer"
            assert refused.json() == UNAUTHORIZED
            after = catalogue()
            assert (after["generation"], after["skills"]) == (before["generation"], 4)
        admitted = httpx.post(f"{base}/reindex", headers=bearer(TOKEN))
        assert admitted.status_code == 200
        assert admitted.json()["rebuilt"]
        assert catalogue()["skills"] == 5


def test_reindex_with_nothing_set_is_open(kb_for):
    # HTTP-24
    with serve_http(kb_for()) as url:
        base = url.removesuffix("/mcp")
        for headers in ({}, bearer("whatever")):
            assert httpx.post(f"{base}/reindex", headers=headers).status_code == 200


def test_the_open_routes_answer_any_caller(kb_for):
    # HTTP-56
    kb = kb_for(AuthSettings(token=SecretStr(TOKEN)))
    with serve_http(kb) as url:
        base = url.removesuffix("/mcp")
        for headers in ({}, bearer("wrong")):
            for path in OPEN:
                answer = httpx.get(f"{base}{path}", headers=headers)
                assert answer.status_code == 200, (path, headers)
                if path == "/health":
                    assert answer.json()["components"]["catalogue"] == report(kb)


async def test_in_memory_nothing_is_checked(kb_for):
    # HTTP-23: no HTTP request, so no bearer to check, whatever is set.
    kb = kb_for(AuthSettings(token=SecretStr(TOKEN)))
    async with Client(server_of(kb)) as client:
        assert await client.list_resources()


def test_a_down_issuer_stops_nothing_but_the_jwt(kb_for, issuer):
    # Review Focus 3: the key set cannot be fetched, so no JWT gets in; nothing 500s.
    issuer.close()
    with serve_http(kb_for(*settings("oidc", issuer))) as url:
        assert httpx.get(url.removesuffix("/mcp") + "/health").status_code == 200
        assert post_mcp(url, bearer(issuer.mint())).status_code == 401


async def test_the_token_is_never_logged_or_reported(kb_for, issuer, caplog):
    # CFG-22, AUTH-14
    caplog.set_level(logging.DEBUG)
    jwt = issuer.mint()
    kb = kb_for(*settings("both", issuer))
    bodies = []
    with serve_http(kb) as url:
        base = url.removesuffix("/mcp")
        post_mcp(url, bearer("wrong"))
        await listed(url, bearer(TOKEN))
        await listed(url, bearer(jwt))
        for credential in ("wrong", TOKEN, jwt):
            httpx.post(f"{base}/reindex", headers=bearer(credential))
            for path in OPEN:
                bodies.append(
                    httpx.get(f"{base}{path}", headers=bearer(credential)).text
                )
    for secret in (TOKEN, jwt):
        assert secret not in caplog.text
        assert not [body for body in bodies if secret in body]
