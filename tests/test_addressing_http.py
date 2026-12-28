"""Addresses in text follow the request's gateway prefix, over real HTTP."""

import contextlib
import hashlib
import json
import re
import socket
import threading

import frontmatter
import pytest
import uvicorn
from fastmcp import Client
from fastmcp.client.transports import StreamableHttpTransport
from kubed.mcp.protocol import types

from kubed.mcp_kb import KnowledgeBase
from tests.conftest import VIA_EXTENSION, make_config, server_of
from tests.test_server import DELIVERY_META, VS_CODE
from tests.test_skills_extension import request

PIN = {"Kb-Library": "flatsource"}
PREFIX = {"Kb-Resource-Prefix": "kb+"}
ALPHA_DESCRIPTION = "First skill, see skill://kb/flatsource/beta/SKILL.md now"
BOTH = {**PIN, **PREFIX}


def _free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


@pytest.fixture(scope="module")
def server_url(skills_dir_module, prompts_dir_module):
    port = _free_port()
    # Addresses in prose, so a translated body differs from the canonical one.
    alpha = skills_dir_module / "flatsource" / "alpha"
    (alpha / "SKILL.md").write_text(
        "---\nname: alpha\n"
        "description: First skill, see skill://flatsource/beta/SKILL.md now\n---\n\n"
        "See skill://flatsource/beta/SKILL.md.\n"
    )
    (alpha / "notes.md").write_text("Also skill://flatsource/alpha/SKILL.md.\n")
    # A folder inside a skill, whose index is kubed-mcp's (SKL-57).
    (alpha / "refs").mkdir()
    (alpha / "refs" / "x.md").write_text("See skill://flatsource/beta/SKILL.md.\n")
    (skills_dir_module / "flatsource" / "beta" / "already.md").write_text(
        "kb+skill://flatsource/beta/SKILL.md and myskill://flatsource/beta.\n"
    )
    # Only this module's server sees it; the shared tree's counts stay put.
    (prompts_dir_module / "flatsource" / "cite.md").write_text(
        "---\ndescription: Cite a shared file.\n---\n"
        "Read ${CLAUDE_PLUGIN_ROOT}/shared/x.md.\n"
    )
    config = make_config(skills_dir_module, prompts_dir_module)
    app = server_of(KnowledgeBase(config, skills_dir_module / "_cache")).http_app()
    server = uvicorn.Server(
        uvicorn.Config(app, host="127.0.0.1", port=port, log_level="error")
    )
    thread = threading.Thread(target=server.run, daemon=True)
    thread.start()
    for _ in range(100):
        if server.started:
            break
        threading.Event().wait(0.05)
    yield f"http://127.0.0.1:{port}/mcp"
    server.should_exit = True
    thread.join(timeout=5)


def _client(url, headers=None, client_info=None):
    return Client(
        StreamableHttpTransport(url, headers=headers or {}), client_info=client_info
    )


async def listing(url, headers=None):
    async with _client(url, headers) as client:
        return [(str(r.uri), r.name) for r in await client.list_resources()]


async def read(url, uri, headers=None):
    async with _client(url, headers) as client:
        return (await client.read_resource(uri))[0].text


@pytest.mark.integration
async def test_defaults_are_unchanged(server_url):
    assert (
        "skill://flatsource/alpha/SKILL.md",
        "flatsource/alpha/SKILL.md",
    ) in await listing(server_url)
    body = await read(server_url, "skill://flatsource/_index.md")
    assert "skill://flatsource/alpha/SKILL.md" in body


@pytest.mark.integration
async def test_a_library_pin_changes_no_address(server_url):
    rows = await listing(server_url, PIN)
    assert sorted(rows) == [
        ("skill://flatsource/alpha/SKILL.md", "flatsource/alpha/SKILL.md"),
        ("skill://flatsource/beta/SKILL.md", "flatsource/beta/SKILL.md"),
    ]
    pinned = await read(server_url, "skill://flatsource/_index.md", PIN)
    assert pinned == await read(server_url, "skill://flatsource/_index.md")
    assert "skill://flatsource/alpha/SKILL.md" in pinned


@pytest.mark.integration
async def test_prefix_only_bodies_and_prefixed_reads(server_url):
    uris = [u for u, _ in await listing(server_url, PREFIX)]
    assert "skill://flatsource/alpha/SKILL.md" in uris
    body = await read(server_url, "skill://flatsource/_index.md", PREFIX)
    assert "skill://kb/flatsource/alpha/SKILL.md" in body
    plain = await read(server_url, "skill://flatsource/beta/SKILL.md")
    got = await read(server_url, "kb+skill://flatsource/beta/SKILL.md", PREFIX)
    assert got == plain


@pytest.mark.integration
async def test_behind_a_simulated_gateway(server_url):
    headers = {**PIN, **PREFIX}
    body = await read(server_url, "skill://flatsource/_index.md", headers)
    links = re.findall(r"skill://kb/\S+?(?=[:\s]|$)", body)
    assert links
    for link in links:
        assert await read(server_url, link, headers)
    assert await read(server_url, "skill://flatsource/alpha/_manifest", headers)


@pytest.mark.integration
async def test_no_double_prefix(server_url):
    uri = "skill://flatsource/beta/already.md"
    body = await read(server_url, uri, PREFIX)
    # GW-13: the pre-1.8 `kb+skill://` is written in the new form; the rest stays.
    assert body == (await read(server_url, uri)).replace("kb+skill://", "skill://kb/")
    assert "kb+kb+" not in body


@pytest.mark.integration
async def test_invalid_prefix_is_ignored(server_url):
    bad = await read(
        server_url, "skill://flatsource/_index.md", {"Kb-Resource-Prefix": "kb"}
    )
    assert bad == await read(server_url, "skill://flatsource/_index.md")


# A library, a folder, a skill's root and a folder inside a skill.
DIRECTORIES = (
    "skill://flatsource",
    "skill://deepsource/plugin-a",
    "skill://flatsource/alpha",
    "skill://flatsource/alpha/refs",
)
# The files a hint names: an index, a skill's SKILL.md or _manifest, _files.md.
_HINTED = re.compile(r"\S*skill://\S*?(?:_index\.md|SKILL\.md|_manifest|_files\.md)")
# How a directory is sent: with no prefix, and behind kb+ in the gateway and the
# pre-1.8 form.
SENT = {
    "unprefixed": (lambda d: d, {}),
    "gateway": (lambda d: d.replace("skill://", "skill://kb/"), PREFIX),
    "pre-1.8": (lambda d: f"kb+{d}", PREFIX),
}


async def _missed(url, uri, headers, tools):
    """The error a read of directory ``uri`` fails with, as a resource or a tool."""
    with pytest.raises(Exception) as missed:
        if tools:
            await tool(url, "read_resource", {"uri": uri}, headers)
        else:
            await read(url, uri, headers)
    return str(missed.value)


@pytest.mark.integration
@pytest.mark.parametrize("tools", [False, True], ids=["resources", "tools"])
@pytest.mark.parametrize("sent", SENT.values(), ids=SENT.keys())
@pytest.mark.parametrize("directory", DIRECTORIES)
async def test_a_directory_reads_as_its_index(server_url, directory, sent, tools):
    # SKL-70: the index beside it, under the URI as sent, its addresses
    # prefixed once (SKL-41); read_resource returns the same (TOOL-10).
    form, headers = sent
    uri, prefixed = form(directory), bool(headers)
    if tools:
        headers = {**headers, "Kb-Resources": "off"}
        body = await tool(server_url, "read_resource", {"uri": uri}, headers)
        index = await tool(
            server_url, "read_resource", {"uri": f"{uri}/_index.md"}, headers
        )
    else:
        async with _client(server_url, headers) as client:
            (contents,) = await client.read_resource(uri)
            (index,) = await client.read_resource(f"{uri}/_index.md")
        assert str(contents.uri) == uri
        assert contents.mime_type == "text/markdown"
        body, index = contents.text, index.text
    assert body == index
    assert f"{directory}/".replace("skill://", "") in body
    if prefixed:
        assert "skill://kb/" in body and "kb+kb+" not in body
        assert "skill://kb/kb/" not in body
    else:
        assert "skill://kb/" not in body


@pytest.mark.integration
async def test_a_prompt_folder_reads_as_its_index(server_url):
    # SKL-70: kubed-mcp's prompt:// folders read the same way.
    async with _client(server_url) as client:
        (contents,) = await client.read_resource("prompt://flatsource")
        (index,) = await client.read_resource("prompt://flatsource/_index.md")
    assert str(contents.uri) == "prompt://flatsource"
    assert contents.text == index.text
    assert "prompt://flatsource/" in contents.text


@pytest.mark.integration
@pytest.mark.parametrize("tools", [False, True], ids=["resources", "tools"])
async def test_a_directory_that_cannot_name_a_folder_is_a_plain_miss(server_url, tools):
    # SKL-70: a trailing /, a query and an escaped slash read as nothing, and a
    # library with skills gets no hint for them (SKL-34). Only the tool sends an
    # escape raw; resources/read normalises the URI (AnyUrl) before it leaves.
    absent = await _missed(server_url, "skill://nope", PIN, tools)
    uris = ["skill://flatsource/", "skill://flatsource?x=1"]
    if tools:
        uris.append("skill://deepsource%2Fplugin-a")
    for uri in uris:
        message = await _missed(server_url, uri, PIN, tools)
        assert message == absent.replace("skill://nope", uri), message


@pytest.mark.integration
@pytest.mark.parametrize("tools", [False, True], ids=["resources", "tools"])
@pytest.mark.parametrize("sent", ["prefixed", "plain"])
async def test_a_folder_of_library_files_names_files_md_once(server_url, sent, tools):
    # SKL-34: the one directory left with nothing to read, hinted as sent, the
    # prefix written once. A tool's error is written in the gateway form as its
    # result is (kubed-mcp's GW-17), so the tool quotes the address in that form.
    uri = f"{'kb+' if sent == 'prefixed' else ''}skill://deepsource/shared"
    headers = {**PREFIX, **({"Kb-Resources": "off"} if tools else {})}
    message = await _missed(server_url, uri, headers, tools)
    quoted = "skill://kb/deepsource/shared" if tools else uri
    assert f"Resource not found: {quoted!r}" in message, message
    assert _HINTED.findall(message) == ["skill://kb/deepsource/_files.md"], message
    assert "kb+kb+" not in message
    assert await read(server_url, "skill://kb/deepsource/_files.md", PREFIX)


@pytest.mark.integration
@pytest.mark.parametrize("sent", ["prefixed", "plain"])
async def test_a_dotted_directory_reads_the_index_it_resolves_to(server_url, sent):
    # Sent raw: Client.read_resource would resolve the dots in the client. The
    # dots resolve over the whole path (SKL-13), inside the library or across.
    head = f"{'kb+' if sent == 'prefixed' else ''}skill://"
    for path, resolved in (
        ("flatsource/alpha/..", "skill://kb/flatsource/_index.md"),
        ("flatsource/alpha/x/..", "skill://kb/flatsource/alpha/_index.md"),
        ("flatsource/../deepsource", "skill://kb/deepsource/_index.md"),
    ):
        uri = f"{head}{path}"
        async with _client(server_url, PREFIX) as client:
            raw = await client.session.read_resource(uri)
        assert str(raw.contents[0].uri) == uri
        want = await read(server_url, resolved, PREFIX)
        assert raw.contents[0].text == want, uri
        message = await tool(
            server_url, "read_resource", {"uri": uri}, {**PREFIX, "Kb-Resources": "off"}
        )
        assert message == want, uri


@pytest.mark.integration
async def test_read_returns_the_uri_the_client_sent(server_url):
    async with _client(server_url, BOTH) as client:
        for sent in (
            "skill://flatsource/alpha/SKILL.md",
            "kb+skill://flatsource/alpha/SKILL.md",
        ):
            assert str((await client.read_resource(sent))[0].uri) == sent


@pytest.mark.integration
async def test_listing_descriptions_are_addressed(server_url):
    headers = BOTH
    async with _client(server_url, headers) as client:
        rows = {str(r.uri): r.description for r in await client.list_resources()}
    assert rows["skill://flatsource/alpha/SKILL.md"] == ALPHA_DESCRIPTION
    plain = PIN
    async with _client(server_url, plain) as client:
        rows = {str(r.uri): r.description for r in await client.list_resources()}
    assert "kb+" not in rows["skill://flatsource/alpha/SKILL.md"]
    # N4: kubed-mcp's list_resources answers {"resources": rows}.
    tools = json.loads(
        await tool(
            server_url, "list_resources", headers={**headers, "X-MCP-Resources": "off"}
        )
    )["resources"]
    by_uri = {r["uri"]: r["description"] for r in tools}
    assert by_uri["skill://kb/flatsource/alpha/SKILL.md"] == ALPHA_DESCRIPTION


async def tool(url, name, args=None, headers=None):
    async with _client(url, headers) as client:
        result = await client.call_tool(name, args or {})
        return result.content[0].text


@pytest.mark.integration
async def test_tools_mode_with_the_prefix(server_url):
    headers = {**BOTH, "X-MCP-Resources": "off"}
    # N4: kubed-mcp's list_resources answers {"resources": rows}.
    rows = json.loads(await tool(server_url, "list_resources", headers=headers))
    assert sorted(r["uri"] for r in rows["resources"]) == [
        "skill://kb/flatsource/alpha/SKILL.md",
        "skill://kb/flatsource/beta/SKILL.md",
    ]
    bodies = {
        await tool(server_url, "read_resource", {"uri": uri}, headers)
        for uri in (
            "skill://flatsource/alpha/SKILL.md",
            "kb+skill://flatsource/alpha/SKILL.md",
        )
    }
    assert len(bodies) == 1


async def skills_request(url, method, headers, **params):
    from kubed.mcp.protocol import RequestParams, types
    from pydantic import ConfigDict, TypeAdapter

    class Params(RequestParams):
        model_config = ConfigDict(extra="allow")

    async with _client(url, headers) as client:
        return await client.session.send_request(
            types.Request(method=method, params=Params(**params)), TypeAdapter(dict)
        )


@pytest.mark.integration
async def test_skills_extension_with_the_prefix(server_url):
    listed = (
        await skills_request(server_url, "skills/list", {**BOTH, **VIA_EXTENSION})
    )["skills"]
    assert listed
    for entry in listed:
        assert entry["uri"].startswith("skill://flatsource/")
        # Frontmatter is text and may cite addresses; structured fields never do.
        assert "kb+" not in json.dumps({**entry, "frontmatter": None})
        for file in entry["resources"]:
            served = (await read(server_url, file["uri"], BOTH)).encode("utf-8")
            assert file["digest"] == f"sha256:{hashlib.sha256(served).hexdigest()}"
            assert file["size"] == len(served)
    got = await skills_request(
        server_url, "skills/get", BOTH, uri="skill://flatsource/alpha/SKILL.md"
    )
    entry = got["skill"]
    sent = await skills_request(
        server_url, "skills/get", BOTH, uri="kb+skill://flatsource/alpha/SKILL.md"
    )
    assert sent["skill"] == entry
    served_main = await read(server_url, "skill://flatsource/alpha/SKILL.md", BOTH)
    assert entry["frontmatter"] == frontmatter.loads(served_main).metadata
    assert entry["frontmatter"]["description"] == ALPHA_DESCRIPTION
    assert len(entry["resources"]) >= 2
    for file in entry["resources"]:
        served = (await read(server_url, file["uri"], BOTH)).encode("utf-8")
        assert file["digest"] == f"sha256:{hashlib.sha256(served).hexdigest()}"
        assert file["size"] == len(served)
        assert file["uri"].startswith("skill://flatsource/")
        plain = await read(server_url, file["uri"])
        assert plain.encode("utf-8") != served


@pytest.mark.integration
async def test_prompt_renders_the_prefixed_root(server_url):
    async def render(headers):
        async with _client(server_url, headers) as client:
            got = await client.get_prompt("flatsource_cite")
            return got.messages[0].content.text

    assert await render(BOTH) == "Read skill://kb/flatsource/shared/x.md.\n"
    assert await render({}) == "Read skill://flatsource/shared/x.md.\n"


@pytest.mark.integration
async def test_a_plus_in_the_url_parameter_is_a_plus(server_url):
    # In a query string a bare "+" decodes to a space.
    async with _client(f"{server_url}?prefix=kb+") as client:
        body = (await client.read_resource("skill://flatsource/_index.md"))[0].text
    assert "skill://kb/flatsource/alpha/SKILL.md" in body


@contextlib.contextmanager
def _served(knowledge_base):
    port = _free_port()
    server = uvicorn.Server(
        uvicorn.Config(
            server_of(knowledge_base).http_app(),
            host="127.0.0.1",
            port=port,
            log_level="error",
        )
    )
    thread = threading.Thread(target=server.run, daemon=True)
    thread.start()
    for _ in range(100):
        if server.started:
            break
        threading.Event().wait(0.05)
    try:
        yield f"http://127.0.0.1:{port}/mcp"
    finally:
        server.should_exit = True
        thread.join(timeout=5)


@pytest.mark.integration
async def test_every_served_scheme_is_prefixed_in_the_instructions(tmp_path):
    from kubed.mcp_kb.config import Config

    skill = tmp_path / "m" / "p" / "skills" / "s"
    skill.mkdir(parents=True)
    (skill / "SKILL.md").write_text("---\nname: s\ndescription: d\n---\n\nBody.\n")
    (tmp_path / "m" / ".claude-plugin").mkdir()
    (tmp_path / "m" / ".claude-plugin" / "marketplace.json").write_text(
        json.dumps({"name": "m", "plugins": [{"name": "p", "source": "./p"}]})
    )
    config = Config.model_validate(
        {
            "marketplaces": [{"name": "lib", "source": f"file://{tmp_path / 'm'}"}],
            "libraries": [
                {
                    "name": "lib",
                    "marketplace": "lib",
                    "notes": (
                        "Start at skill://lib/s/SKILL.md. "
                        "Ask agent://lib/agents/x.md or prompt://lib/p."
                    ),
                }
            ],
        }
    )
    with _served(KnowledgeBase(config, tmp_path / "cache")) as url:

        async def told(headers):
            async with _client(url, headers) as client:
                return client.instructions

        plain = await told({})
        both = await told({"Kb-Library": "lib", **PREFIX})
    notes = "Start at skill://lib/s/SKILL.md. Ask agent://lib/agents/x.md or prompt://lib/p."
    assert notes in plain
    assert (
        "Start at skill://kb/lib/s/SKILL.md. "
        "Ask kb+agent://lib/agents/x.md or kb+prompt://lib/p."
    ) in both


@pytest.mark.integration
async def test_the_template_description_follows_the_prefix(server_url):
    for headers in (PREFIX, BOTH):
        async with _client(server_url, headers) as client:
            (template,) = await client.list_resource_templates()
        assert template.uri_template == "skill://{library}/{+path}"
        assert "Start at skill://kb/{library}/_index.md;" in template.description
        assert "kb+kb+" not in template.description
    async with _client(server_url) as client:
        (plain,) = await client.list_resource_templates()
    assert "Start at skill://{library}/_index.md;" in plain.description


@pytest.mark.integration
async def test_an_escaped_slash_is_hinted_nothing(server_url):
    for uri in ("kb+skill://flatsource%2Falpha", "skill://flatsource/alpha%2Frefs"):
        message = await _missed(server_url, uri, BOTH, tools=False)
        assert "Resource not found" in message
        assert not _HINTED.findall(message), message


@pytest.mark.integration
async def test_a_foreign_prefix_is_a_bare_miss(server_url):
    for uri, headers in (
        ("other+skill://flatsource/alpha", BOTH),
        ("kb+skill://flatsource/alpha", PIN),
    ):
        message = await _missed(server_url, uri, headers, tools=False)
        assert "Resource not found" in message
        assert not _HINTED.findall(message), message


@pytest.mark.integration
async def test_an_escaped_slash_before_a_dot_segment_is_hinted_nothing(server_url):
    # The hint mirrors GW-4's refusal: it never names an address sent nowhere. Only
    # the tool sends the raw string; a resources/read client normalises the URI
    # (AnyUrl) before it leaves, so the escape never reaches the server.
    for uri in ("skill://flatsource/alpha/x%2F/..", "skill://flatsource/x%2F/.."):
        message = await _missed(server_url, uri, BOTH, tools=True)
        assert "Resource not found" in message
        assert not _HINTED.findall(message), message


@pytest.mark.integration
@pytest.mark.parametrize("sent", ["prefixed", "plain"])
async def test_a_dot_segment_past_the_library_is_hinted_nothing(server_url, sent):
    # Resolved over the whole path, as the gateway does, these name another
    # address than the one kb would hint, so no hint is given.
    for path in ("flatsource/../../alpha", "flatsource/../alpha", "flatsource/.."):
        uri = f"{'kb+' if sent == 'prefixed' else ''}skill://{path}"
        message = await _missed(server_url, uri, BOTH, tools=True)
        assert "Resource not found" in message
        assert not _HINTED.findall(message), message


INPUTS = {
    "kb-header": ({"Kb-Resource-Prefix": "kb+"}, ""),
    "x-mcp-header": ({"X-MCP-Resource-Prefix": "kb+"}, ""),
    "parameter": ({}, "?prefix=kb%2B"),
}


async def _written(url, headers):
    """What each kb writer wrote under ``headers``, one string per writer."""
    async with _client(url, headers) as client:
        (template,) = await client.list_resource_templates()
        (folder,) = await client.read_resource("skill://flatsource/alpha")
        listed = await request(
            client, "resources/directory/read", uri="skill://flatsource"
        )
        return {
            "directory": json.dumps(listed["resources"]),
            "instructions": client.instructions,
            "index": (await client.read_resource("skill://flatsource/_index.md"))[
                0
            ].text,
            "children": (await client.read_resource("skill://flatsource/_index.json"))[
                0
            ].text,
            "template": template.description,
            "prompt": (await client.get_prompt("flatsource_cite"))
            .messages[0]
            .content.text,
            "folder": folder.text,
        }


@pytest.mark.integration
@pytest.mark.parametrize("sent", INPUTS.values(), ids=INPUTS.keys())
async def test_every_kb_writer_follows_each_prefix_input(server_url, sent):
    headers, query = sent
    written = await _written(server_url + query, {**PIN, **headers})
    assert "skill://kb/flatsource/_index.md" in written["instructions"]
    assert "skill://kb/flatsource/alpha/SKILL.md" in written["index"]
    assert '"uri": "skill://kb/flatsource/alpha"' in written["children"]
    # A directory's children carry descriptions that cite an address.
    assert ALPHA_DESCRIPTION in written["directory"]
    assert "Start at skill://kb/{library}/_index.md;" in written["template"]
    assert written["prompt"] == "Read skill://kb/flatsource/shared/x.md.\n"
    assert "skill://kb/flatsource/alpha/SKILL.md" in written["folder"]
    assert "kb+kb+" not in "".join(written.values())


@pytest.mark.integration
async def test_the_header_beats_the_parameter_in_every_writer(server_url):
    for headers in (
        {"Kb-Resource-Prefix": "kb+", "X-MCP-Resource-Prefix": "other+"},
        {"X-MCP-Resource-Prefix": "kb+"},
    ):
        written = await _written(f"{server_url}?prefix=other%2B", {**PIN, **headers})
        for writer, text in written.items():
            assert "skill://kb/" in text, writer
            assert "other+" not in text, writer


async def _echo(client):
    """The delivery echo (HTTP-42). An HTTP client negotiates the modern era by
    default, so there is no initialize answer and the echo is discover's."""
    assert client.initialize_result is None
    return (await request(client, "server/discover"))["_meta"][DELIVERY_META]


@pytest.mark.integration
@pytest.mark.parametrize("sent", INPUTS.values(), ids=INPUTS.keys())
async def test_the_echo_names_the_prefix_every_address_carries(server_url, sent):
    headers, query = sent
    url, headers = server_url + query, {**PIN, **headers}
    alpha = "skill://kb/flatsource/alpha/SKILL.md"
    async with _client(server_url, PIN) as client:
        assert (await _echo(client))["prefix"] is None
    async with _client(url, headers) as client:
        echo = await _echo(client)
        (contents,) = await client.read_resource(alpha)
        index = (await client.read_resource("skill://flatsource/_index.md"))[0].text
    assert echo["prefix"] == "kb+"
    assert str(contents.uri) == alpha
    assert alpha in index
    rows = json.loads(
        await tool(url, "list_resources", headers={**headers, "Kb-Resources": "off"})
    )["resources"]
    assert rows
    assert all(row["uri"].startswith("skill://kb/") for row in rows)
    got = await skills_request(
        url, "skills/get", headers, uri="skill://flatsource/alpha/SKILL.md"
    )
    for file in got["skill"]["resources"]:
        served = (await read(url, file["uri"], headers)).encode("utf-8")
        assert file["digest"] == f"sha256:{hashlib.sha256(served).hexdigest()}"
    assert "kb+kb+" not in json.dumps([echo, contents.text, index, rows, got])


@pytest.mark.integration
async def test_vs_code_can_turn_the_resource_pair_off(server_url):
    """DLV-15: kubed-mcp reads the header before its table of known clients."""
    async with _client(server_url, PIN, VS_CODE) as client:
        assert sorted(t.name for t in await client.list_tools()) == [
            "list_resources",
            "read_resource",
        ]
    on = {**PIN, "Kb-Resources": "on"}
    async with _client(server_url, on, VS_CODE) as client:
        assert await client.list_tools() == []


GEMINI = types.Implementation(name="Gemini", version="1")
CLAUDE_AI = types.Implementation(name="Anthropic/ClaudeAI", version="1")
GEMINI_CLI = types.Implementation(name="gemini-cli-mcp-client", version="1")
UNKNOWN = types.Implementation(name="t", version="1")
READ_SENTENCE = "Read one resource by its URI, as resources/read does."
TOOLS_FOOTER = "Read these with read_resource."
RESOURCES_FOOTER = (
    "Read a listed skill at skill://<library>/<path>/SKILL.md; read its _manifest"
    " in place of SKILL.md for the other files it ships."
)


async def _seen(url, headers, client_info):
    """The instructions a client gets, and the tools it is listed, by description."""
    async with _client(url, headers, client_info) as client:
        tools = {t.name: t.description for t in await client.list_tools()}
        return client.instructions, tools


@pytest.mark.integration
@pytest.mark.parametrize("headers", [{}, BOTH], ids=["unscoped", "pinned-prefixed"])
async def test_gemini_on_the_web_finds_the_instructions_in_read_resource(
    server_url, headers
):
    # TOOL-2: the pair is listed; INS-15: the Tools footer; TOOL-8, INS-1 and
    # kubed-mcp's DLV-26: read_resource's description carries the instructions.
    instructions, tools = await _seen(server_url, headers, GEMINI)
    assert sorted(tools) == ["list_resources", "read_resource"]
    assert instructions.endswith(TOOLS_FOOTER)
    assert tools["read_resource"] == f"{READ_SENTENCE}\n\n{instructions}"
    assert instructions not in tools["list_resources"]
    if headers:
        assert "skill://kb/flatsource/_index.md" in instructions
        assert "deepsource" not in instructions
        assert "kb+kb+" not in instructions and "skill://kb/kb/" not in instructions
    else:
        assert "skill://flatsource/_index.md" in instructions
        assert "skill://deepsource/_index.md" in instructions


@pytest.mark.integration
async def test_under_local_gemini_on_the_web_gets_the_bare_description(server_url):
    # INS-22: local has no instructions, and an empty text adds nothing (INS-1).
    instructions, tools = await _seen(f"{server_url}?via=local", {}, GEMINI)
    assert not instructions
    assert tools["read_resource"] == READ_SENTENCE


@pytest.mark.integration
@pytest.mark.parametrize(
    ("headers", "client_info"),
    [
        (PIN, CLAUDE_AI),
        # TOOL-2: the User-Agent answers when the clientInfo is not a known one.
        ({**PIN, "User-Agent": "Claude-User/1.0"}, UNKNOWN),
    ],
    ids=["client-info", "user-agent"],
)
async def test_claude_ai_gets_the_pair_and_the_tools_footer(
    server_url, headers, client_info
):
    instructions, tools = await _seen(server_url, headers, client_info)
    assert sorted(tools) == ["list_resources", "read_resource"]
    assert instructions.endswith(TOOLS_FOOTER)
    assert tools["read_resource"] == READ_SENTENCE


@pytest.mark.integration
@pytest.mark.parametrize(
    ("url", "headers", "client_info"),
    [
        # Matched with case, so the Gemini CLI is no Gemini on the web (TOOL-2).
        ("", PIN, GEMINI_CLI),
        # A client that names itself otherwise is not, whatever its clientInfo.
        ("?client=foo", PIN, GEMINI),
        # A resources setting beats the known client (TOOL-4).
        ("", {**PIN, "Kb-Resources": "on"}, CLAUDE_AI),
    ],
    ids=["gemini-cli", "named-otherwise", "resources-on"],
)
async def test_a_client_that_reads_resources_gets_no_tools(
    server_url, url, headers, client_info
):
    instructions, tools = await _seen(server_url + url, headers, client_info)
    assert tools == {}
    assert instructions.endswith(RESOURCES_FOOTER)


@pytest.mark.integration
def test_one_read_the_index(skills_dir, tmp_path):
    # kubed-mcp's plugin layer adds ReadTheIndex unless the server has one; kb adds
    # none, and keeps its own two outermost (AGENTS.md).
    from kubed.mcp.skills import ReadTheIndex

    from kubed.mcp_kb.mcp.resources import LabelKbReads, NameTheFileToRead

    kb = KnowledgeBase(make_config(skills_dir), tmp_path / "cache")
    middleware = server_of(kb).middleware
    assert sum(isinstance(m, ReadTheIndex) for m in middleware) == 1
    assert isinstance(middleware[0], NameTheFileToRead)
    assert isinstance(middleware[1], LabelKbReads)
