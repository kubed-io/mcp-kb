"""The generated OpenAPI document.

Built from nothing but literal response schemas -- there is no tool schema to
derive a request body from, unlike the sibling `selenium-flow` -- so what
these tests hold the document against is `routes.py` itself: the paths it
actually registers, and the shape of what a real request to each of them
returns.
"""

import httpx
import jsonschema
import pytest
import yaml
from kubed.mcp import load_config
from kubed.mcp.auth import AuthSettings
from pydantic import SecretStr
from starlette.testclient import TestClient

from kubed.mcp_kb import KnowledgeBase
from kubed.mcp_kb.app import create_app
from kubed.mcp_kb.config import SECTIONS, Config, Server
from kubed.mcp_kb.sources import SourceError, SourceLoader
from kubed.mcp_kb.spec import build_spec
from tests.conftest import kb_with_sign_in, key_of, make_config, server_of

pytestmark = pytest.mark.unit


@pytest.fixture
def cache(tmp_path_factory):
    return tmp_path_factory.mktemp("cache")


@pytest.fixture
def knowledge_base(skills_dir, cache):
    return KnowledgeBase(make_config(skills_dir), cache)


@pytest.fixture
def every_status(skills_dir, cache, monkeypatch, tmp_path_factory):
    """A catalogue holding one fetch of each status at once, and every plugin
    and library shape.

    `deepsource` harvests and stays `ok`. `flatsource` harvests, then its
    backend is broken and it is refreshed, so it keeps serving the tree it
    already had as `stale` -- which is the only status carrying both the full
    field set and `error`; `deepsource` also ships a file named like an index,
    so its plugin entry carries `skipped`. `gone` names a directory that is
    not there, so it never had a tree and is `failed`, which carries `status`
    and `error` and nothing else, and its plugin fails with it. `clash` serves
    `flatsource`'s tree again in the same library, as files at the addresses of
    `flatsource`'s skills, so that library carries a `conflicts` entry; `loose`
    is in no library, so it is `listed`; `ghost` names a marketplace plugin that does not exist,
    so its library carries an `error`; `shop`'s catalogue is named `upstream`
    and skips its one entry, so its marketplace carries `name` and `skipped`.
    `needy`'s manifest depends on `deepsource`, which resolves, and on `nope`,
    which no declared plugin answers to, so its library carries both
    `dependencies` and `unresolved`.
    A document checked against nothing but
    a healthy body says nothing about the shapes an operator actually goes to
    `/health` for.
    """
    config = make_config(skills_dir)
    raw = config.model_dump(mode="json", by_alias=True, exclude_none=True)
    raw["plugins"].append({"name": "gone", "source": f"file://{skills_dir / 'nope'}"})
    raw["plugins"].append(
        {
            "name": "clash",
            "source": f"file://{skills_dir / 'flatsource'}",
            "skills": [],
            "files": ["**/*"],
            "version": "1",
        }
    )
    # In no library, so never harvested: `listed`, with no root (HTTP-52).
    raw["plugins"].append({"name": "loose", "source": f"file://{skills_dir / 'nope'}"})
    raw["libraries"].append({"name": "gone", "plugins": ["gone"]})
    flatsource = next(lib for lib in raw["libraries"] if lib["name"] == "flatsource")
    flatsource["plugins"].append("clash")
    # Declared, as LIB-3 asks, at `gone`'s missing directory: no new fetch.
    raw["marketplaces"].append(
        {"name": "ghost", "source": f"file://{skills_dir / 'nope'}"}
    )
    raw["libraries"].append({"name": "ghost", "plugins": ["nope@ghost"]})
    needy = tmp_path_factory.mktemp("needy")
    (needy / "skills" / "needy-skill").mkdir(parents=True)
    (needy / "skills" / "needy-skill" / "SKILL.md").write_text(
        "---\nname: needy-skill\ndescription: Needs others.\n---\n\nBody.\n"
    )
    (needy / ".claude-plugin").mkdir()
    (needy / ".claude-plugin" / "plugin.json").write_text(
        '{"name": "needy", "dependencies": ["deepsource", "nope"]}'
    )
    raw["plugins"].append({"name": "needy", "source": f"file://{needy}"})
    raw["libraries"].append({"name": "needy", "plugins": ["needy"]})
    # A catalogue named apart from its marketplace, skipping its one entry.
    market = tmp_path_factory.mktemp("market")
    (market / ".claude-plugin").mkdir()
    (market / ".claude-plugin" / "marketplace.json").write_text(
        '{"name": "upstream", "plugins": [{"name": "cli", "source": {"source": "npm"}}]}'
    )
    raw["marketplaces"].append({"name": "shop", "source": f"file://{market}"})
    # A file named like an index: `deepsource` serves on, and lists it skipped.
    (skills_dir / "deepsource" / "shared" / "_index.md").write_text("not an index\n")
    knowledge_base = KnowledgeBase(Config.model_validate(raw), cache)

    real = SourceLoader.materialise
    key = key_of(config, "flatsource")

    def broken(loader, address):
        if address == key:
            raise SourceError(f"{key}: the remote is unreachable")
        return real(loader, address)

    monkeypatch.setattr(SourceLoader, "materialise", broken)
    knowledge_base.refresh(force=True, only=[key])
    return knowledge_base


def validate(name: str, body: dict) -> None:
    """Hold a real response body to the schema the document publishes for it.

    The schema is handed to the validator with the whole `components` block
    attached, so the `$ref`s inside it -- `Health.fetches` points at
    `FetchStatus`, `Reindex` is an `allOf` over `Health` -- resolve against
    the same document `GET /openapi.yaml` serves.
    """
    spec = build_spec()
    schema = {**spec["components"]["schemas"][name], "components": spec["components"]}
    jsonschema.validate(body, schema)


def test_it_is_openapi_31():
    assert build_spec()["openapi"] == "3.1.0"


@pytest.mark.parametrize("sign_in", [False, True])
def test_the_validator_takes_both_variants(sign_in):
    """Validated with a real validator, not just eyeballed."""
    validator = pytest.importorskip("openapi_spec_validator")
    validator.validate(build_spec(sign_in=sign_in))


def test_nothing_set_declares_no_scheme():  # HTTP-21
    spec = build_spec()
    assert spec["security"] == []
    assert "securitySchemes" not in spec["components"]
    assert "Unauthorized" not in spec["components"]["schemas"]
    reindex = spec["paths"]["/reindex"]["post"]
    assert "security" not in reindex
    assert "401" not in reindex["responses"]


def test_signed_in_declares_one_bearer_scheme():  # HTTP-59
    spec = build_spec(sign_in=True)
    assert spec["security"] == []
    schemes = spec["components"]["securitySchemes"]
    assert list(schemes) == ["bearer"]
    assert set(schemes["bearer"]) == {"type", "scheme", "description"}
    assert (schemes["bearer"]["type"], schemes["bearer"]["scheme"]) == (
        "http",
        "bearer",
    )
    reindex = spec["paths"]["/reindex"]["post"]
    assert reindex["security"] == [{"bearer": []}]
    refused = reindex["responses"]["401"]
    assert refused["content"]["application/json"]["schema"] == {
        "$ref": "#/components/schemas/Unauthorized"
    }
    assert "WWW-Authenticate" in refused["headers"]


@pytest.mark.parametrize("token", [None, "s3cret"])
def test_the_served_document_is_the_checked_variant(skills_dir, cache, token):  # D3
    given = () if token is None else (AuthSettings(token=SecretStr(token)),)
    kb = kb_with_sign_in(make_config(skills_dir), cache, *given)
    with TestClient(server_of(kb).http_app()) as http:
        served = yaml.safe_load(http.get("/openapi.yaml").text)
    assert served == build_spec(sign_in=token is not None)
    assert ("securitySchemes" in served["components"]) is (token is not None)


def test_a_real_refusal_matches_the_documented_401(skills_dir, cache):
    kb = kb_with_sign_in(
        make_config(skills_dir), cache, AuthSettings(token=SecretStr("s3cret"))
    )
    spec = build_spec(sign_in=True)
    documented = spec["paths"]["/reindex"]["post"]["responses"]["401"]
    with TestClient(server_of(kb).http_app()) as http:
        refused = http.post("/reindex")
    assert refused.status_code == 401
    schema = {
        **spec["components"]["schemas"]["Unauthorized"],
        "components": spec["components"],
    }
    jsonschema.validate(refused.json(), schema)
    assert {name.lower() for name in documented["headers"]} <= set(refused.headers)
    assert refused.headers["WWW-Authenticate"] == "Bearer"


# kubed-mcp's probes: its own routes, described only in its own document.
PROBES = {"/health", "/started", "/ready"}


def test_every_registered_route_kb_owns_is_documented(knowledge_base):
    """The path list comes from the LIVE app, not a second hand-kept list.

    `mcp._additional_http_routes` is exactly what `@mcp.custom_route`
    populates in `routes.py`, so a third endpoint added there with no
    matching entry in `build_spec()` fails this test -- proved by adding one
    temporarily (`@mcp.custom_route("/throwaway", methods=["GET"])`) and
    watching it fail before removing it again.
    """
    registered = {
        route.path for route in server_of(knowledge_base)._additional_http_routes
    }
    assert registered - PROBES - {"/openapi.yaml"} == set(build_spec()["paths"])


async def test_the_served_document_equals_the_built_one(knowledge_base):
    transport = httpx.ASGITransport(app=server_of(knowledge_base).http_app())
    async with httpx.AsyncClient(transport=transport, base_url="http://kb") as http:
        response = await http.get("/openapi.yaml")
    assert response.status_code == 200
    assert "yaml" in response.headers["content-type"]
    assert yaml.safe_load(response.text) == build_spec()


def test_with_openapi_on_kubed_mcps_document_answers(skills_dir, cache):  # HTTP-18
    loaded = load_config(
        sections=SECTIONS, config=[make_config(skills_dir), Server(openapi=True)]
    )
    app = create_app(KnowledgeBase(loaded.config, cache), loaded=loaded)
    kbs = [
        route
        for route in app.server._additional_http_routes
        if route.path == "/openapi.yaml"
        and getattr(route.endpoint, "__module__", "") == "kubed.mcp_kb.routes"
    ]
    assert kbs == []
    with TestClient(app.server.http_app()) as http:  # the lifespan: start hooks run
        served = http.get("/openapi.yaml")
        assert http.get("/openapi.json").status_code == 200
        assert http.get("/config.schema.json").status_code == 200
        assert http.post("/reindex").status_code == 200
    assert served.status_code == 200
    document = yaml.safe_load(served.text)
    assert "/health" in document["paths"]
    assert "/reindex" not in document["paths"]


def test_with_openapi_on_and_a_token_kubed_mcps_document_stays_open_and_leaves_out_reindex(
    skills_dir, cache
):  # HTTP-18, HTTP-56, HTTP-58
    kb = kb_with_sign_in(
        make_config(skills_dir),
        cache,
        Server(openapi=True),
        AuthSettings(token=SecretStr("s3cret")),
    )
    with TestClient(server_of(kb).http_app()) as http:
        served = http.get("/openapi.yaml")
        assert http.get("/openapi.json").status_code == 200
        assert http.get("/config.schema.json").status_code == 200
        assert http.post("/reindex").status_code == 401
    assert served.status_code == 200
    assert "/reindex" not in yaml.safe_load(served.text)["paths"]


def test_with_openapi_off_kbs_document_answers_after_start(knowledge_base):
    with TestClient(server_of(knowledge_base).http_app()) as http:
        served = http.get("/openapi.yaml")
        assert http.get("/openapi.json").status_code == 404
    assert yaml.safe_load(served.text) == build_spec()


def test_each_status_documents_every_field_report_can_produce():
    """Every key `snapshot.status[...]` or `snapshot.stats(key)` can add."""
    schemas = build_spec()["components"]["schemas"]
    assert set(schemas["FetchStatus"]["properties"]) == {
        "status",
        "built",
        "fingerprint",
        "live",
        "error",
        "revalidated",
        "fetched",
        "cooling",
    }
    assert set(schemas["PluginStatus"]["properties"]) == {
        "status",
        "fetch",
        "root",
        "category",
        "tags",
        "keywords",
        "version",
        "libraries",
        "skills",
        "prompts",
        "files",
        "agents",
        "rules",
        "built",
        "error",
        "skipped",
        "notes",
        "corrected",
    }
    assert set(schemas["LibraryStatus"]["properties"]) == {
        "description",
        "categories",
        "plugins",
        "skills",
        "prompts",
        "files",
        "agents",
        "rules",
        "error",
        "conflicts",
        "renamed",
        "unserved",
        "dependencies",
        "unresolved",
    }


def test_health_documents_every_top_level_field():
    health = build_spec()["components"]["schemas"]["Health"]
    fields = {
        "status",
        "generation",
        "built",
        "skills",
        "prompts",
        "agents",
        "rules",
        "marketplaces",
        "libraries",
        "plugins",
        "fetches",
    }
    assert set(health["properties"]) == fields
    assert set(health["required"]) == fields


def test_reindex_extends_health_with_rebuilt():
    """`/reindex` answers with `/health`'s own body plus one field."""
    reindex = build_spec()["components"]["schemas"]["Reindex"]
    ref, extra = reindex["allOf"]
    assert ref == {"$ref": "#/components/schemas/Health"}
    assert set(extra["properties"]) == {"rebuilt"}


def test_reindex_500_uses_the_error_schema():
    op = build_spec()["paths"]["/reindex"]["post"]
    schema = op["responses"]["500"]["content"]["application/json"]["schema"]
    assert schema == {"$ref": "#/components/schemas/ReindexError"}


def test_info_is_drawn_from_pyproject():
    from importlib.metadata import metadata

    spec = build_spec()
    dist = metadata("kubed-mcp-kb")
    assert spec["info"]["description"] == dist["Summary"]
    assert spec["info"]["version"] == dist["Version"]
    assert spec["info"]["title"] == "mcp-kb"


def test_the_only_server_is_localhost():
    """HTTP-50: the document names no deployment's address."""
    assert [s["url"] for s in build_spec()["servers"]] == ["http://localhost:8000"]


def test_operations_are_tagged_and_carry_a_summary():
    for path, ops in build_spec()["paths"].items():
        for method, op in ops.items():
            assert op["tags"] == ["ops"], f"{method} {path}"
            assert op["summary"], f"{method} {path} has no summary"
            assert op["operationId"], f"{method} {path} has no operationId"


async def test_a_real_health_response_matches_the_documented_fields(every_status):
    """The anti-drift guarantee: what `report()` actually returns is exactly
    what `Health` and the three status schemas say it may -- names *and* types.

    The names are compared as sets because neither schema closes itself with
    `additionalProperties: false`, and closing them would break every consumer
    the first time a field is added; the set comparison is what catches a field
    `report()` grew and the document never heard about. The types need the
    validator: `fingerprint` was declared a string and served an object for as
    long as this test compared key sets alone. Re-introduce `"string"` in
    `spec/builder.py` and this fails.
    """
    transport = httpx.ASGITransport(app=server_of(every_status).http_app())
    async with httpx.AsyncClient(transport=transport, base_url="http://kb") as http:
        body = (await http.get("/health")).json()["components"]["catalogue"]

    assert {info["status"] for info in body["fetches"].values()} == {
        "ok",
        "stale",
        "failed",
    }
    assert {info["status"] for info in body["plugins"].values()} == {
        "ok",
        "failed",
        "listed",
    }
    assert body["status"] == "degraded"
    assert body["plugins"]["deepsource"]["skipped"]
    assert body["plugins"]["clash"]["version"] == "1"
    # I4: `clash` is declared `skills: []`, so the plugin layer never adds it.
    assert body["plugins"]["clash"]["prompts"] == 0
    assert body["libraries"]["flatsource"]["conflicts"]
    assert body["libraries"]["ghost"]["error"]
    assert body["libraries"]["needy"]["dependencies"] == {"deepsource": ["needy"]}
    assert body["libraries"]["needy"]["unresolved"] == [
        {
            "plugin": "needy",
            "dependency": "nope",
            "reason": "no plugin named nope is declared",
        }
    ]
    assert body["marketplaces"]["shop"]["name"] == "upstream"
    assert body["marketplaces"]["shop"]["skipped"]
    validate("Health", body)
    # HTTP-52: only a `listed` row may go without a `root`.
    for status in ("ok", "failed"):
        row = next(r for r in body["plugins"].values() if r["status"] == status)
        with pytest.raises(jsonschema.ValidationError, match="'root'"):
            validate("PluginStatus", {k: v for k, v in row.items() if k != "root"})

    schemas = build_spec()["components"]["schemas"]
    assert set(body) == set(schemas["Health"]["properties"])
    for part, schema in (
        ("fetches", "FetchStatus"),
        ("plugins", "PluginStatus"),
        ("libraries", "LibraryStatus"),
        ("marketplaces", "MarketplaceStatus"),
    ):
        for info in body[part].values():
            assert set(info) <= set(schemas[schema]["properties"]), (part, info)


async def test_a_health_response_with_plugin_notes_validates(tmp_path):
    """A plugin's `notes` (PLG-26) is present only when there is one to make,
    so the healthy body above never carries it: a manifest path without its
    `./` is the smallest tree that does."""
    root = tmp_path / "kit"
    (root / ".claude-plugin").mkdir(parents=True)
    (root / ".claude-plugin" / "plugin.json").write_text('{"skills": ["extra"]}')
    config = Config.model_validate(
        {
            "plugins": [{"name": "kit", "source": f"file://{root}"}],
            "libraries": [{"name": "kit", "plugins": ["kit"]}],
        }
    )
    knowledge_base = KnowledgeBase(config, tmp_path / "cache")
    transport = httpx.ASGITransport(app=server_of(knowledge_base).http_app())
    async with httpx.AsyncClient(transport=transport, base_url="http://kb") as http:
        body = (await http.get("/health")).json()["components"]["catalogue"]

    assert body["plugins"]["kit"]["notes"] == [
        "skills path 'extra' does not start with ./"
    ]
    validate("Health", body)
    documented = build_spec()["components"]["schemas"]["PluginStatus"]["properties"]
    assert set(body["plugins"]["kit"]) <= set(documented)


async def test_a_health_response_with_layer_rows_validates(tmp_path):
    """I3: a skill folder the plugin layer does not load is a `skipped` row,
    which the healthy body above never carries: a skill of 513 files is the
    smallest tree that has one."""
    from tests.test_skipped import BIG_REASON, _big

    root = tmp_path / "kit"
    _big(root)
    config = Config.model_validate(
        {
            "plugins": [{"name": "kit", "source": f"file://{root}"}],
            "libraries": [{"name": "kit", "plugins": ["kit"]}],
        }
    )
    knowledge_base = KnowledgeBase(config, tmp_path / "cache")
    transport = httpx.ASGITransport(app=server_of(knowledge_base).http_app())
    async with httpx.AsyncClient(transport=transport, base_url="http://kb") as http:
        body = (await http.get("/health")).json()["components"]["catalogue"]

    assert body["plugins"]["kit"]["skipped"] == [
        {"path": "skills/big", "reason": BIG_REASON}
    ]
    validate("Health", body)


async def test_a_failed_fetch_carries_only_its_status_and_error(every_status):
    """`built` and `fingerprint` describe the tree being served, which a fetch
    that never materialised one has not got -- and the document says they are
    absent only when `status` is `failed`, so the published contract is what
    is checked here rather than the field list, which a superset satisfies."""
    transport = httpx.ASGITransport(app=server_of(every_status).http_app())
    async with httpx.AsyncClient(transport=transport, base_url="http://kb") as http:
        fetches = (await http.get("/health")).json()["components"]["catalogue"][
            "fetches"
        ]

    assert [set(info) for info in fetches.values() if info["status"] == "failed"] == [
        {"status", "error"}
    ]
    for info in fetches.values():
        if info["status"] != "failed":
            assert info["built"] and info["fingerprint"] is not None


async def test_a_real_reindex_response_matches_the_documented_fields(knowledge_base):
    transport = httpx.ASGITransport(app=server_of(knowledge_base).http_app())
    async with httpx.AsyncClient(transport=transport, base_url="http://kb") as http:
        body = (await http.post("/reindex")).json()

    validate("Reindex", body)
    schemas = build_spec()["components"]["schemas"]
    documented = set(schemas["Health"]["properties"]) | set(
        schemas["Reindex"]["allOf"][1]["properties"]
    )
    assert set(body) == documented


async def test_health_counts_the_agents_and_validates(tmp_path):
    """Over the Part B tree: 4 + 1 + 0 agents served, `renamed` and
    `unserved` present, and the body is held to the published schema."""
    from tests.test_agents import agents_tree

    knowledge_base = agents_tree(tmp_path).knowledge_base(tmp_path / "cache")
    transport = httpx.ASGITransport(app=server_of(knowledge_base).http_app())
    async with httpx.AsyncClient(transport=transport, base_url="http://kb") as http:
        health = (await http.get("/health")).json()["components"]["catalogue"]
        reindex = (await http.post("/reindex")).json()

    assert health["agents"] == 5
    assert reindex["agents"] == 5
    assert health["rules"] == 0
    assert reindex["rules"] == 0
    assert health["libraries"]["drawio"]["renamed"]
    validate("Health", health)
    validate("Reindex", reindex)


def test_an_unserved_agent_validates_against_the_library_schema():
    row = {
        "plugin": "extra@drawio",
        "kind": "agent",
        "path": "agents/a.md",
        "reason": "taken",
    }
    library = {
        "description": "d",
        "categories": [],
        "plugins": [],
        "skills": 0,
        "prompts": 0,
        "agents": 0,
        "rules": 0,
        "files": 0,
        "unserved": [row],
        "renamed": {"diagrammer@extra": "drawio has diagrammer"},
    }
    validate("LibraryStatus", library)
    with pytest.raises(jsonschema.ValidationError):
        validate("LibraryStatus", {**library, "unserved": [{"plugin": "x"}]})
    without_rules = {k: v for k, v in library.items() if k != "rules"}
    with pytest.raises(jsonschema.ValidationError):
        validate("LibraryStatus", without_rules)


def test_without_the_distribution_the_version_is_the_placeholder(monkeypatch):
    from importlib.metadata import PackageNotFoundError

    from kubed.mcp_kb.spec import builder

    def missing(name):
        raise PackageNotFoundError(name)

    monkeypatch.setattr(builder, "metadata", missing)
    assert builder.package_version() == "0.0.0"
    assert builder.build_spec()["info"]["version"] == "0.0.0"
