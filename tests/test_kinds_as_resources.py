"""``prompt://`` and ``agent://`` through kb: its scope, the prefix, a collision.

The resources are kubed-mcp's (PRM-63, AGT-19); these pin them to kb's view.
"""

import json

import pytest
from kubed.mcp.gateway import prefixed

from kubed.mcp_kb import KnowledgeBase
from kubed.mcp_kb.config import Config
from tests.conftest import ext_request, http_client, serve_http, server_of
from tests.test_agents import agents_tree
from tests.test_instructions import CMD, _skill, _three
from tests.test_plugin_serving import market

URIS = [
    "prompt://lib/_index.md",
    "prompt://lib/top.md",
    "prompt://lib/a/_index.md",
    "prompt://lib/a/hello.md",
    "agent://lib/b/_index.md",
    "agent://lib/b/helper.md",
    "prompt://else/_index.md",
    "prompt://else/other.md",
]
PREFIX = {"Kb-Resource-Prefix": "kb+"}
# Reads a scope narrows rather than hides: the leading folder holds what it admits.
NARROWED = {
    ("?tag=t", "prompt://lib/_index.md"): "prompt://lib/a: A folder of prompts in lib/a\n"
}


def _two_libraries(tmp_path) -> KnowledgeBase:
    """``lib`` (``_three``) beside ``else``, one skill and one command."""
    config = _three(tmp_path)
    other = market(
        tmp_path,
        [{"name": "else", "source": "./p"}],
        {"p/skills/e/SKILL.md": _skill("e"), "p/commands/other.md": CMD},
        name="else",
    )
    both = Config.model_validate(
        {
            "libraries": [
                *(
                    lib.model_dump(mode="json", exclude_defaults=True)
                    for lib in config.libraries
                ),
                *(
                    lib.model_dump(mode="json", exclude_defaults=True)
                    for lib in other.libraries
                ),
            ]
        }
    )
    return KnowledgeBase(both, tmp_path / "cache")


def _absent_twin(uri: str) -> str:
    if uri.endswith("/_index.md"):
        return "prompt://nope/_index.md"
    return uri.rsplit("/", 1)[0] + "/nope.md"


async def _outcome(client, uri, prefix=""):
    """The text ``uri`` reads, or ``(type, message with the address as <uri>)``."""
    sent = prefix + uri
    try:
        return (await client.read_resource(sent))[0].text
    except Exception as error:  # noqa: BLE001 - the failure is the datum
        return (type(error).__name__, str(error).replace(sent, "<uri>"))


@pytest.mark.integration
async def test_every_scope_reads_an_addition_or_an_absence(tmp_path):
    kb = _two_libraries(tmp_path)
    with serve_http(kb) as url:
        reads = {
            "?library=lib": URIS[:6],
            "?library=else": URIS[6:],
            "?tag=t": URIS[2:4],
        }
        for headers in ({}, PREFIX):
            prefix = headers.get("Kb-Resource-Prefix", "")
            async with http_client(url, headers) as client:
                baseline = {uri: await _outcome(client, uri, prefix) for uri in URIS}
            assert all(isinstance(t, str) for t in baseline.values()), baseline
            for query, readable in reads.items():
                async with http_client(url + query, headers) as client:
                    for uri in URIS:
                        got = await _outcome(client, uri, prefix)
                        if (query, uri) in NARROWED:
                            want = prefixed(NARROWED[(query, uri)], prefix or None)
                            assert got == want, (query, headers, uri)
                            continue
                        if uri in readable:
                            assert got == baseline[uri], (query, headers, uri)
                            continue
                        twin = _absent_twin(uri)
                        if uri.startswith("agent://"):
                            twin = twin.replace("prompt://", "agent://")
                        assert isinstance(got, tuple), (query, headers, uri, got)
                        assert got == await _outcome(client, twin, prefix), (
                            query,
                            headers,
                            uri,
                        )


@pytest.mark.integration
async def test_the_prefixed_address_reads_through_both_paths(tmp_path):
    kb = KnowledgeBase(_three(tmp_path), tmp_path / "cache")
    with serve_http(kb) as url:
        async with http_client(url, PREFIX) as client:
            plain = (await client.read_resource("prompt://lib/top.md"))[0].text
            sent = (await client.read_resource("kb+prompt://lib/top.md"))[0].text
            assert sent == plain
            index = (await client.read_resource("kb+prompt://lib/_index.md"))[0].text
            assert "kb+prompt://lib/top.md" in index
            agent = (await client.read_resource("kb+agent://lib/b/helper.md"))[0].text
            assert "helper" in agent
        async with http_client(url, {**PREFIX, "X-MCP-Resources": "off"}) as client:
            result = await client.call_tool(
                "read_resource", {"uri": "kb+prompt://lib/top.md"}
            )
            assert result.content[0].text == plain


@pytest.mark.integration
async def test_two_files_at_one_prompts_place_serve_one(tmp_path):
    config = market(
        tmp_path,
        [{"name": "lib", "source": "./p"}],
        {
            "p/skills/s/SKILL.md": _skill("s"),
            "p/commands/prompts/x.md": CMD,
            "p/prompts/x.md": CMD,
        },
    )
    kb = KnowledgeBase(config, tmp_path / "cache")
    server_of(kb)
    assert [p.name for p in kb.snapshot.prompts] == ["lib_prompts_x"]
    status = kb.status["plugins"]["lib@lib"]
    assert status["prompts"] == 1
    assert status["skipped"] == [
        {
            "path": "prompts/x.md",
            "reason": "prompt://lib/prompts/x.md is already served by commands/prompts/x.md",
        }
    ]
    with serve_http(kb) as url:
        async with http_client(url) as client:
            names = [p.name for p in await client.list_prompts()]
            assert [n for n in names if n in ("lib_prompts_x", "lib_x")] == [
                "lib_prompts_x"
            ]
            index = (await client.read_resource("prompt://lib/prompts/_index.md"))[
                0
            ].text
            assert index.count("prompt://lib/prompts/x.md") == 1


CARD_URIS = {
    "drawio_db_migrator": "agent://drawio/extra/db/migrate.md",
    "drawio_diagrammer": "agent://drawio/diagrammer.md",
    "drawio_diagrammer@extra": "agent://drawio/extra/drawio_diagrammer@extra.md",
    "drawio_twin": "agent://drawio/extra/twin-a.md",
    "lone_solo": "agent://lone/solo.md",
}


@pytest.mark.integration
@pytest.mark.parametrize("headers", [{}, PREFIX], ids=["plain", "prefixed"])
async def test_a_card_and_its_definition_carry_the_agents_address(tmp_path, headers):
    # AGT-7, AGT-9: the address, bare under a prefix too (SKL-41); kb's key unchanged.
    kb = agents_tree(tmp_path).knowledge_base(tmp_path / "cache")
    with serve_http(kb) as url:
        async with http_client(url, headers) as client:
            cards = (await ext_request(client, "agents/list"))["agents"]
            got = await ext_request(client, "agents/get", name="drawio_diagrammer@extra")
    assert {c["name"]: c["_meta"] for c in cards} == {
        name: {"io.kubed/agent": {"uri": uri}} for name, uri in CARD_URIS.items()
    }
    assert got["_meta"]["io.kubed/agent"]["uri"] == CARD_URIS["drawio_diagrammer@extra"]
    assert "uri" not in got["_meta"]["io.kubed.mcp-kb/agent"]


TOP = {
    "name": "lib_top",
    "arguments": [
        {
            "name": "arguments",
            "description": "Everything typed after the command.",
            "required": False,
        }
    ],
    "uri": "prompt://lib/top.md",
    "uriTemplate": "prompt://lib/top.md{?arguments}",
}


@pytest.mark.integration
@pytest.mark.parametrize("headers", [{}, PREFIX], ids=["plain", "prefixed"])
async def test_a_prompt_row_carries_its_address(tmp_path, headers):
    # PRM-65: bare in prompts/list, the gateway form in _index.json.
    p = headers.get("Kb-Resource-Prefix", "")
    kb = KnowledgeBase(_three(tmp_path), tmp_path / "cache")
    with serve_http(kb) as url:
        async with http_client(url, headers) as client:
            listed = {x.name: x.meta for x in await client.list_prompts()}
            rows = json.loads(
                (await client.read_resource(f"{p}prompt://lib/_index.json"))[0].text
            )
    assert listed["lib_top"]["io.kubed/prompt"] == TOP
    row = next(r for r in rows if r["name"] == "lib_top")
    assert row["_meta"]["io.kubed/prompt"] == {
        **TOP,
        "uri": f"{p}prompt://lib/top.md",
        "uriTemplate": f"{p}prompt://lib/top.md{{?arguments}}",
    }
