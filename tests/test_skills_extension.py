"""Skills discovery and integrity through real MCP requests, in both eras.

The Skills extension is FastMCP's, served by kubed-mcp's plugin layer from the
plugin set kb publishes: these check what kb puts in it and that every surface
agrees about it.
"""

from __future__ import annotations

import hashlib
import json

import pytest
from fastmcp import Client
from fastmcp.skills import SkillsClientExtension
from kubed.mcp.gateway import prefixed
from kubed.mcp.protocol import MCPError, RequestParams, types
from pydantic import ConfigDict, TypeAdapter

from kubed.mcp_kb import KnowledgeBase
from kubed.mcp_kb.config import Config
from kubed.mcp_kb.mcp.request import AGENTS_EXTENSION_ID, EXTENSION_ID
from kubed.mcp_kb.mcp.scope import Scope
from tests.conftest import (
    DEEP_YAML,
    VIA_EXTENSION,
    extension_kb,
    make_config,
    server_of,
)
from tests.test_header_scope import server_url  # noqa: F401 - shared HTTP fixture
from tests.test_plugin_serving import market

ALPHA = "skill://flatsource/alpha/SKILL.md"


class ExtensionParams(RequestParams):
    model_config = ConfigDict(extra="allow")


async def request(client, method, **params):
    return await client.session.send_request(
        types.Request(method=method, params=ExtensionParams(**params)),
        TypeAdapter(dict),
    )


def _sha(text: str) -> str:
    return f"sha256:{hashlib.sha256(text.encode('utf-8')).hexdigest()}"


@pytest.mark.parametrize("mode", ["auto", "legacy"])
async def test_discovery_get_and_verified_reads(skills_dir, mode):
    server = extension_kb(make_config(skills_dir), skills_dir / "cache")
    async with Client(server_of(server), mode=mode) as client:
        caps = client.session.server_capabilities
        assert caps.resources is not None
        assert caps.extensions[EXTENSION_ID] == {"directoryRead": True}
        listing = await request(client, "skills/list")
        assert listing["resultType"] == "complete"
        assert listing["ttlMs"] == 0
        assert listing["cacheScope"] == "private"
        assert len(listing["skills"]) == 4
        # Under ``extension`` the skills are in ``skills/list``, not in
        # ``resources/list`` (DLV-9); no other test holds that for this Via.
        rows = [str(r.uri) for r in await client.list_resources()]
        assert not [uri for uri in rows if uri.endswith("/SKILL.md")]
        assert await client.list_tools() == []
        for entry in listing["skills"]:
            got = await request(client, "skills/get", uri=entry["uri"])
            assert got["skill"] == entry
            assert entry["resources"]
            for resource in entry["resources"]:
                result = await client.read_resource(resource["uri"])
                data = result[0].text.encode("utf-8")
                assert resource["size"] == len(data)
                assert (
                    resource["digest"] == f"sha256:{hashlib.sha256(data).hexdigest()}"
                )


async def test_fastmcps_client_reads_every_skill_and_verifies_it(skills_dir):
    """``read_skill`` checks every file against the entry's digest (MD-59)."""
    server = extension_kb(make_config(skills_dir), skills_dir / "cache")
    async with Client(
        server_of(server), extensions=[SkillsClientExtension()]
    ) as client:
        entries = await client.list_skills()
        assert len(entries) == 4
        for entry in entries:
            skill = await client.read_skill(entry.uri)
            assert "SKILL.md" in skill.files


async def test_the_manifest_the_entry_and_the_read_are_one_set_of_bytes(skills_dir):
    """SKL-24 and SKL-47: the ``_manifest`` describes the bytes served."""
    path = skills_dir / "flatsource" / "alpha"
    (path / "SKILL.md").write_bytes(
        b"---\r\nname: alpha\r\ndescription: |\r\n  First line.\r\n"
        b"  Second line.\r\nmetadata:\r\n  audience: [one, two]\r\n---\r\n"
        b"Read ${CLAUDE_SKILL_DIR}/guide.md from ${CLAUDE_PLUGIN_ROOT}.\r\n"
    )
    (path / "guide.md").write_bytes("Café\r\n".encode())
    server = KnowledgeBase(make_config(skills_dir), skills_dir / "cache")
    async with Client(server_of(server)) as client:
        entry = (await request(client, "skills/get", uri=ALPHA))["skill"]
        assert entry["frontmatter"]["description"] == "First line.\nSecond line.\n"
        assert entry["frontmatter"]["metadata"] == {"audience": ["one", "two"]}
        manifest = json.loads(
            (await client.read_resource("skill://flatsource/alpha/_manifest"))[0].text
        )
        # N1: FastMCP's _manifest names the skill by its name.
        assert manifest["skill"] == "alpha"
        assert all(set(f) == {"path", "size", "hash"} for f in manifest["files"])
        hashes = {f"skill://flatsource/alpha/{f['path']}": f for f in manifest["files"]}
        assert set(hashes) == {r["uri"] for r in entry["resources"]}
        for resource in entry["resources"]:
            text = (await client.read_resource(resource["uri"]))[0].text
            assert "${CLAUDE_" not in text
            assert "\r" not in text
            assert resource["digest"] == _sha(text) == hashes[resource["uri"]]["hash"]
            assert (
                resource["size"]
                == len(text.encode())
                == hashes[resource["uri"]]["size"]
            )


async def test_a_skill_holding_a_dot_file_is_offered_without_it(skills_dir):
    """SKL-3: a skill holding a dot file is offered, and its entry names
    every file but the dot file."""
    (skills_dir / "flatsource" / "alpha" / ".env").write_text("secret")
    server = extension_kb(make_config(skills_dir), skills_dir / "cache")
    async with Client(server_of(server)) as client:
        listing = await request(client, "skills/list")
        alpha = await request(client, "skills/get", uri=ALPHA)
        with pytest.raises(MCPError):
            await client.read_resource("skill://flatsource/alpha/.env")
    uris = {entry["uri"] for entry in listing["skills"]}
    assert ALPHA in uris and len(uris) == 4
    assert alpha["skill"]["resources"]
    assert not any("/." in r["uri"] for r in alpha["skill"]["resources"])
    assert "secret" not in json.dumps(alpha)


async def test_direct_get_needs_no_listing_and_follows_refresh(skills_dir):
    server = KnowledgeBase(make_config(skills_dir), skills_dir / "cache")
    async with Client(server_of(server)) as client:
        before = (await request(client, "skills/get", uri=ALPHA))["skill"]
        path = skills_dir / "flatsource" / "alpha" / "SKILL.md"
        path.write_text(
            path.read_text() + "\nUpdated instructions.\n", encoding="utf-8"
        )
        server.refresh(force=True)
        after = (await request(client, "skills/get", uri=ALPHA))["skill"]
        assert before["resources"] != after["resources"]


async def test_skills_get_resolves_a_dot_segment_once(skills_dir):
    """kubed-mcp resolves ``.`` and ``..`` before kb's ``uris.parse`` resolves
    them again (0.4.1): the second pass is a no-op, so a dotted address gets
    the plain one's entry."""
    server = KnowledgeBase(make_config(skills_dir), skills_dir / "cache")
    async with Client(server_of(server)) as client:
        plain = await request(client, "skills/get", uri=ALPHA)
        dotted = await request(
            client, "skills/get", uri="skill://flatsource/./alpha/SKILL.md"
        )
        assert dotted["skill"] == plain["skill"]


async def test_an_unknown_skill_is_fastmcps_error(skills_dir):
    server = KnowledgeBase(make_config(skills_dir), skills_dir / "cache")
    async with Client(server_of(server)) as client:
        for uri in ("skill://flatsource/nope/SKILL.md", "skill://flatsource/_index.md"):
            with pytest.raises(MCPError) as error:
                await request(client, "skills/get", uri=uri)
            assert error.value.code == -32602
            assert str(error.value) == f"Unknown skill URI: {uri}"


async def test_a_skill_folder_is_a_directory_with_its_indexes(skills_dir):
    """SEP-2640 directory resources inside a skill, and the two index files."""
    (skills_dir / "flatsource" / "alpha" / "references").mkdir()
    (skills_dir / "flatsource" / "alpha" / "references" / "a.md").write_text("# A\n")
    server = KnowledgeBase(make_config(skills_dir), skills_dir / "cache")
    root = "skill://flatsource/alpha"
    async with Client(server_of(server)) as client:
        listed = await request(client, "resources/directory/read", uri=root)
        uris = [r["uri"] for r in listed["resources"]]
        assert uris == [f"{root}/SKILL.md", f"{root}/references"]
        inner = await request(
            client, "resources/directory/read", uri=f"{root}/references"
        )
        assert [r["uri"] for r in inner["resources"]] == [f"{root}/references/a.md"]
        index = json.loads((await client.read_resource(f"{root}/_index.json"))[0].text)
        assert index == listed["resources"]
        assert (
            f"{root}/references/a.md: A"
            in (await client.read_resource(f"{root}/references/_index.md"))[0].text
        )
        # SKL-70: the folder's own address reads as its index.
        folder = (await client.read_resource(f"{root}/references"))[0].text
        assert (
            folder
            == (await client.read_resource(f"{root}/references/_index.md"))[0].text
        )
        with pytest.raises(MCPError, match="Directory not found"):
            await request(client, "resources/directory/read", uri=f"{root}/SKILL.md")


async def test_an_invalid_skill_is_not_served_at_all(skills_dir, tmp_path):
    """MD-56: refused by FastMCP, so neither read, listed nor offered."""
    path = skills_dir / "flatsource" / "alpha" / "SKILL.md"
    path.write_text("---\nname: alpha\n---\nMissing description.\n", encoding="utf-8")
    (path.parent / "notes.md").write_text("notes\n")
    server = extension_kb(make_config(skills_dir), skills_dir / "cache")
    async with Client(server_of(server)) as client:
        listing = await request(client, "skills/list")
        assert len(listing["skills"]) == 3
        for uri in (ALPHA, "skill://flatsource/alpha/notes.md"):
            with pytest.raises(MCPError, match="Resource not found"):
                await client.read_resource(uri)
        with pytest.raises(MCPError):
            await request(client, "skills/get", uri=ALPHA)
        index = (await client.read_resource("skill://flatsource/_index.md"))[0].text
        assert "alpha" not in index
    # Under the default Via the skills are ``resources/list`` rows: the refused
    # one's must be left out of them as well.
    default = KnowledgeBase(make_config(skills_dir), tmp_path / "default-cache")
    async with Client(server_of(default)) as client:
        rows = [str(r.uri) for r in await client.list_resources()]
    assert "skill://flatsource/beta/SKILL.md" in rows
    assert all("alpha" not in uri for uri in rows)


async def test_frontmatter_too_deep_for_the_parser_is_not_served(skills_dir):
    path = skills_dir / "flatsource" / "alpha" / "SKILL.md"
    path.write_text(
        f"---\nname: alpha\ndescription: d\nx: {DEEP_YAML}\n---\nBody.\n",
        encoding="utf-8",
    )
    server = extension_kb(make_config(skills_dir), skills_dir / "cache")
    async with Client(server_of(server)) as client:
        listing = await request(client, "skills/list")
        assert listing["skills"]
        assert ALPHA not in {s["uri"] for s in listing["skills"]}
        with pytest.raises(MCPError, match="Resource not found"):
            await client.read_resource(ALPHA)


def test_a_prefix_that_breaks_a_skill_fails_it_under_that_prefix_only(skills_dir):
    """A rewrite can take a description past 1024 characters: kubed-mcp fails
    the skill for that build alone (PLUG-59)."""
    words = "skill://flatsource " + "x" * (1022 - len("skill://flatsource "))
    (skills_dir / "flatsource" / "alpha" / "SKILL.md").write_text(
        f"---\nname: alpha\ndescription: {words}\n---\nBody.\n"
    )
    server = extension_kb(make_config(skills_dir), skills_dir / "cache")

    async def read(url):
        from fastmcp.client.transports import StreamableHttpTransport

        found = []
        for headers in ({}, {"Kb-Resource-Prefix": "kb+"}):
            transport = StreamableHttpTransport(url, headers=headers)
            async with Client(transport) as client:
                listing = await request(client, "skills/list")
            found.append({entry["uri"] for entry in listing["skills"]})
        return found

    import asyncio

    with _serve(server) as url:
        plain, prefixed = asyncio.run(read(url))
    assert ALPHA in plain
    assert ALPHA not in prefixed


@pytest.mark.integration
async def test_http_scope_and_header_precedence(server_url):  # noqa: F811
    from fastmcp.client.transports import StreamableHttpTransport

    transport = StreamableHttpTransport(
        f"{server_url}?library=deepsource",
        headers={"Kb-Library": "flatsource", **VIA_EXTENSION},
    )
    async with Client(transport) as client:
        listing = await request(client, "skills/list")
        assert len(listing["skills"]) == 2
        assert all(
            s["uri"].startswith("skill://flatsource/") for s in listing["skills"]
        )
        for uri in (
            "skill://deepsource/plugin-a/gamma/SKILL.md",
            "skill://missing/nope/SKILL.md",
        ):
            with pytest.raises(MCPError) as error:
                await request(client, "skills/get", uri=uri)
            # Out of scope and absent fail identically (SCP-24).
            assert (error.value.code, str(error.value)) == (
                -32602,
                f"Unknown skill URI: {uri}",
            )
    with pytest.raises(MCPError, match="no such library"):
        async with Client(f"{server_url}?library=missing") as client:
            await request(client, "skills/list")


@pytest.mark.integration
async def test_a_prefixed_address_resolves_in_skills_get_and_reads(server_url):  # noqa: F811
    """SKL-42: the request's own prefix is taken off before any provider looks."""
    from fastmcp.client.transports import StreamableHttpTransport

    headers = {"Kb-Resource-Prefix": "kb+"}
    async with Client(StreamableHttpTransport(server_url, headers=headers)) as client:
        plain = (await request(client, "skills/get", uri=ALPHA))["skill"]
        prefixed = (await request(client, "skills/get", uri=f"kb+{ALPHA}"))["skill"]
        assert prefixed == plain
        assert plain["uri"] == ALPHA
        for resource in plain["resources"]:
            read = await client.read_resource(f"kb+{resource['uri']}")
            assert _sha(read[0].text) == resource["digest"]
        listed = await request(
            client, "resources/directory/read", uri="kb+skill://flatsource/alpha"
        )
        assert listed["resources"][0]["uri"] == ALPHA
    async with Client(StreamableHttpTransport(server_url)) as client:
        with pytest.raises(MCPError, match="Unknown skill URI"):
            await request(client, "skills/get", uri=f"kb+{ALPHA}")


SCOPES = (
    {},
    {"Kb-Library": "flatsource"},
    {"Kb-Library": "deepsource"},
    {"Kb-Tag": "deep"},
    {"Kb-Resource-Prefix": "kb+"},
)


@pytest.mark.integration
@pytest.mark.parametrize("headers", SCOPES)
async def test_every_child_a_directory_names_is_readable(server_url, headers):  # noqa: F811
    """MD-57: listed is a subset of readable, under every scope."""
    from fastmcp.client.transports import StreamableHttpTransport

    async with Client(StreamableHttpTransport(server_url, headers=headers)) as client:
        todo = sorted(
            {"/".join(str(r.uri).split("/")[:3]) for r in await client.list_resources()}
        )
        seen = 0
        while todo:
            folder = todo.pop()
            listed = await request(client, "resources/directory/read", uri=folder)
            index = json.loads(
                (await client.read_resource(f"{folder}/_index.json"))[0].text
            )
            # An index is text, which kb and the plugin layer both write the
            # prefix into (GW-5, one writer); a directory listing's rows are
            # structured. So the index is the listing, as the prefix writes it.
            written = prefixed(
                json.dumps(listed["resources"]), headers.get("Kb-Resource-Prefix")
            )
            assert index == json.loads(written)
            for child in listed["resources"]:
                seen += 1
                if child["mimeType"] == "inode/directory":
                    todo.append(child["uri"])
                else:
                    assert (await client.read_resource(child["uri"]))[
                        0
                    ].text is not None
        assert seen
        for absent in ("skill://nope", "skill://flatsource/nope"):
            with pytest.raises(MCPError, match="Directory not found"):
                await request(client, "resources/directory/read", uri=absent)


@pytest.mark.integration
async def test_out_of_scope_folders_fail_as_absent_ones_do(server_url):  # noqa: F811
    """SCP-24, for the directory surfaces too."""
    from fastmcp.client.transports import StreamableHttpTransport

    headers = {"Kb-Library": "flatsource"}
    async with Client(StreamableHttpTransport(server_url, headers=headers)) as client:
        for uri in ("skill://deepsource", "skill://deepsource/plugin-a/gamma"):
            with pytest.raises(MCPError) as hidden:
                await request(client, "resources/directory/read", uri=uri)
            assert str(hidden.value) == "Directory not found"
            with pytest.raises(MCPError) as hidden:
                await client.read_resource(f"{uri}/_index.json")
            assert str(hidden.value) == f"Resource not found: '{uri}/_index.json'"


@pytest.mark.integration
async def test_the_mirror_reads_what_resources_read_does(server_url):  # noqa: F811
    from fastmcp.client.transports import StreamableHttpTransport

    headers = {"Kb-Resource-Prefix": "kb+"}
    url = f"{server_url}?resources=off"
    async with Client(StreamableHttpTransport(url, headers=headers)) as client:
        for uri in (
            "skill://flatsource/alpha/_manifest",
            "kb+skill://flatsource/alpha/SKILL.md",
            "skill://flatsource/alpha/_index.md",
            "skill://deepsource/_index.json",
            "skill://deepsource/shared/guide.md",
        ):
            tool = await client.call_tool("read_resource", {"uri": uri})
            read = await client.read_resource(uri)
            assert tool.content[0].text == read[0].text
        index = (await client.read_resource("skill://flatsource/alpha/_index.md"))[
            0
        ].text
        assert index.startswith("skill://kb/flatsource/alpha/SKILL.md: ")


def _serve(knowledge_base):
    """``knowledge_base`` on a loopback port, for headers: a context manager."""
    import contextlib
    import threading

    import uvicorn

    from tests.test_header_scope import _free_port

    @contextlib.contextmanager
    def serving():
        port = _free_port()
        app = server_of(knowledge_base).http_app()
        server = uvicorn.Server(
            uvicorn.Config(app, host="127.0.0.1", port=port, log_level="error")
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

    return serving()


async def _named(client) -> set[str]:
    """Every skill:// URI a listing, an entry, an index or a directory names."""
    import re

    named = {str(row.uri) for row in await client.list_resources()}
    for row in (await request(client, "skills/list"))["skills"]:
        named.update(r["uri"] for r in row["resources"])
    indexes = [u for u in named if u.endswith(("/_index.md", "/_files.md"))]
    folders = sorted({"/".join(u.split("/")[:3]) for u in named})
    while indexes:
        text = (await client.read_resource(indexes.pop()))[0].text
        for found in re.findall(r"(?:kb\+)?skill://[^\s`)]+?(?=[:\s`)]|$)", text):
            if found not in named:
                named.add(found)
                if found.endswith(("/_index.md", "/_files.md")):
                    indexes.append(found)
    while folders:
        listed = await request(client, "resources/directory/read", uri=folders.pop())
        for child in listed["resources"]:
            named.add(child["uri"])
            if child["mimeType"] == "inode/directory":
                folders.append(child["uri"])
    return {u for u in named if "/" in u.split("://", 1)[1] and not _is_dir(u, named)}


def _is_dir(uri: str, named: set[str]) -> bool:
    """A directory, which serves nothing: some other named URI sits under it."""
    return any(other.startswith(f"{uri}/") for other in named)


# 1022 characters with one address: 1025 under kb+, 1024 (the limit) under a+.
LONG = "skill://flatsource " + "x" * (1022 - len("skill://flatsource "))
# 1022 characters as written, 1021 with its two spaces collapsed: past the
# limit under kb+ only as written (SKL-69).
SPACED = '"skill://flatsource  ' + "x" * 1002 + '"'


def _alpha_says(skills_dir, description: str) -> KnowledgeBase:
    """A server whose ``flatsource/alpha`` has the YAML ``description``."""
    (skills_dir / "flatsource" / "alpha" / "SKILL.md").write_text(
        f"---\nname: alpha\ndescription: {description}\n---\nBody.\n"
    )
    return KnowledgeBase(make_config(skills_dir), skills_dir / "cache")


async def _alpha_named(skills_dir, description: str, prefix: str | None) -> bool:
    """Whether anything named under ``prefix`` is alpha's, every named URI read."""
    from fastmcp.client.transports import StreamableHttpTransport

    headers = {**VIA_EXTENSION, **({"Kb-Resource-Prefix": prefix} if prefix else {})}
    with _serve(_alpha_says(skills_dir, description)) as url:
        async with Client(StreamableHttpTransport(url, headers=headers)) as client:
            named = await _named(client)
            for uri in named:
                if (await client.read_resource(uri))[0].text is None:
                    pytest.fail(f"{uri} is named but does not read")
    return any("flatsource/alpha" in u for u in named)


@pytest.mark.parametrize(
    ("prefix", "kept"), [("kb+", False), ("a+", True), (None, True)]
)
async def test_a_skill_one_prefix_cannot_build_is_named_nowhere_under_it(
    skills_dir, prefix, kept
):
    """MD-57 per key: listed is a subset of readable under the prefix too, and
    a prefix that keeps the description within the limit keeps the skill."""
    assert await _alpha_named(skills_dir, LONG, prefix) is kept


async def test_the_check_measures_the_description_as_written_over_http(skills_dir):
    assert await _alpha_named(skills_dir, SPACED, "kb+") is False


async def test_a_skill_a_prefix_leaves_out_fails_as_an_absent_one_under_it(skills_dir):
    """SKL-35: its directory misses as an absent skill's does, with no hint;
    without the prefix it reads as its index (SKL-70)."""
    from fastmcp.client.transports import StreamableHttpTransport

    async def miss(client, uri):
        with pytest.raises(MCPError) as error:
            await client.read_resource(uri)
        return error.value.code, str(error.value)

    with _serve(_alpha_says(skills_dir, LONG)) as url:
        prefixed = StreamableHttpTransport(url, headers={"Kb-Resource-Prefix": "kb+"})
        async with Client(prefixed) as client:
            left = await miss(client, "skill://kb/flatsource/alpha")
            absent = await miss(client, "skill://kb/flatsource/nope")
        assert left == (absent[0], absent[1].replace("/nope", "/alpha"))
        async with Client(StreamableHttpTransport(url)) as client:
            assert (await client.read_resource("skill://flatsource/alpha"))[0].text


async def test_instructions_name_no_skill_a_prefix_leaves_out(skills_dir):
    """INS-12's skill names, as SKL-69 leaves them under a prefix."""
    from fastmcp.client.transports import StreamableHttpTransport

    with _serve(_alpha_says(skills_dir, LONG)) as url:
        for headers, named in (({"Kb-Resource-Prefix": "kb+"}, False), ({}, True)):
            transport = StreamableHttpTransport(
                url, headers={"Kb-Library": "flatsource", **headers}
            )
            async with Client(transport) as client:
                [line] = [
                    x
                    for x in client.instructions.splitlines()
                    if x.startswith("Skills (")
                ]
            assert ("alpha" in line) is named
            assert "beta" in line


async def test_a_prompt_names_no_skill_that_is_not_served(tmp_path):
    """SKL-45 for prompt bodies: a name that resolves to a refused skill is
    left as written, as one to an absent skill is (SKL-55)."""
    from kubed.mcp_kb.config import Config

    root = tmp_path / "kit"
    for name, head in (("good", "description: Fine."), ("bad", "")):
        (root / "skills" / name).mkdir(parents=True)
        (root / "skills" / name / "SKILL.md").write_text(
            f"---\nname: {name}\n{head}\n---\nBody.\n"
        )
    (root / "commands").mkdir()
    (root / "commands" / "use.md").write_text(
        "---\ndescription: Use them.\n---\nUse kit:good, then kit:bad.\n"
    )
    config = Config.model_validate(
        {
            "plugins": [{"name": "kit", "source": f"file://{root}"}],
            "libraries": [{"name": "lib", "plugins": ["kit"]}],
        }
    )
    server = KnowledgeBase(config, tmp_path / "cache")
    async with Client(server_of(server)) as client:
        text = (await client.get_prompt("lib_use")).messages[0].content.text
        assert "skill://lib/kit/good/SKILL.md" in text
        assert "kit:bad" in text
        assert "skill://lib/kit/bad" not in text


def test_a_scope_whose_only_skills_are_refused_names_nothing(tmp_path):
    """RefuseEmptyScope counts what is served, not what was harvested: the
    published snapshot is already narrowed to what kubed-mcp serves."""
    from kubed.mcp_kb.config import Config
    from kubed.mcp_kb.mcp.pins import what_is_wrong

    for plugin, head in (("kit", "description: Fine."), ("odd", "")):
        path = tmp_path / plugin / "skills" / plugin
        path.mkdir(parents=True)
        (path / "SKILL.md").write_text(f"---\nname: {plugin}\n{head}\n---\nBody.\n")
    config = Config.model_validate(
        {
            "plugins": [
                {"name": p, "source": f"file://{tmp_path / p}", "tags": [p]}
                for p in ("kit", "odd")
            ],
            "libraries": [{"name": "lib", "plugins": ["kit", "odd"]}],
        }
    )
    server = KnowledgeBase(config, tmp_path / "cache")
    harvested = server.snapshot
    server_of(server)
    odd = Scope.parse(tags=["odd"])

    assert what_is_wrong(odd, config, harvested) is None
    assert "nothing in any library carries" in what_is_wrong(
        odd, config, server.snapshot
    )
    kit = Scope.parse(tags=["kit"])
    assert what_is_wrong(kit, config, server.snapshot) is None


async def test_dot_segments_resolve_for_reads_and_escaped_slashes_for_nothing(
    skills_dir,
):
    """SKL-13: ".." resolves for every resources/read, and for a skill's
    directories too since kubed-mcp 0.4.1; an escaped "/" names nothing
    anywhere."""
    (skills_dir / "flatsource" / "alpha" / "references").mkdir()
    (skills_dir / "flatsource" / "alpha" / "references" / "a.md").write_text("# A\n")
    server = KnowledgeBase(make_config(skills_dir), skills_dir / "cache")
    root = "skill://flatsource/alpha"
    async with Client(server_of(server)) as client:
        listed = await request(client, "resources/directory/read", uri=root)
        assert listed["resources"]
        dotted = await request(
            client, "resources/directory/read", uri=f"{root}/references/.."
        )
        assert dotted["resources"] == listed["resources"]
        sibling = f"{root}/references/../../beta/SKILL.md"
        assert (await client.read_resource(sibling))[0].text
        for escaped in ("skill://flatsource%2Falpha/SKILL.md", f"{root}%2fSKILL.md"):
            with pytest.raises(MCPError, match="Resource not found"):
                await client.read_resource(escaped)
        with pytest.raises(MCPError, match="Directory not found"):
            await request(
                client, "resources/directory/read", uri="skill://flatsource%2Falpha"
            )
        with pytest.raises(MCPError, match="Unknown skill URI"):
            await request(client, "skills/get", uri=f"{root}%2FSKILL.md")
        with pytest.raises(MCPError, match="Resource not found"):  # G2
            await client.read_resource(f"{root}/SKILL.md/")
        with pytest.raises(MCPError, match="Directory not found"):  # G1
            await request(client, "resources/directory/read", uri=f"{root}/")
        # SKL-70: through the tool too, a dotted folder reads as its index.
        folder = await client.call_tool(
            "read_resource", {"uri": f"{root}/x/../references"}, raise_on_error=False
        )
        assert not folder.is_error
        assert f"{root}/references/a.md: A" in folder.content[0].text


_SKILL = "---\nname: x\ndescription: D.\n---\nBody.\n"
_PROMPT = "---\ndescription: D.\n---\nBody.\n"
_AGENT = "---\nname: helper\ndescription: H.\n---\nB.\n"


def _handshake_config(tmp_path, kind):
    if kind == "nothing":
        return make_config()
    files = {
        "skills": {"skills/x/SKILL.md": _SKILL},
        "prompts-only": {"commands/hello.md": _PROMPT},
        "agents-only": {"agents/helper.md": _AGENT},
    }[kind]
    return market(tmp_path, [{"name": "p", "source": "./"}], files)


async def _extensions(server, mode):
    async with Client(server_of(server), mode=mode) as client:
        found = client.session.server_capabilities.extensions or {}
        # The ui id is FastMCP's own and outside SKL-44, AGT-1 and HTTP-27, so the
        # comparison is of the two ids those rows govern, by design.
        ids = (EXTENSION_ID, AGENTS_EXTENSION_ID)
        return {k: v for k, v in found.items() if k in ids}


@pytest.mark.unit
@pytest.mark.parametrize("kind", ["skills", "prompts-only", "agents-only", "nothing"])
async def test_both_handshakes_advertise_the_same_extensions(tmp_path, kind):
    kb = KnowledgeBase(_handshake_config(tmp_path, kind), tmp_path / "cache")
    legacy, current = await _extensions(kb, "legacy"), await _extensions(kb, "auto")
    assert legacy == current
    assert (EXTENSION_ID in legacy) == (kind == "skills")
    assert (AGENTS_EXTENSION_ID in legacy) == (kind != "nothing")


@pytest.mark.unit
async def test_a_refresh_moves_both_handshakes_alike(tmp_path):
    kb = KnowledgeBase(_handshake_config(tmp_path, "prompts-only"), tmp_path / "cache")
    server = server_of(kb)

    async def both():
        out = []
        for mode in ("legacy", "auto"):
            async with Client(server, mode=mode) as client:
                out.append(
                    (client.session.server_capabilities.extensions or {}).get(
                        EXTENSION_ID
                    )
                )
        return out

    assert await both() == [None, None]
    skill = tmp_path / "lib" / "skills" / "x" / "SKILL.md"
    skill.parent.mkdir(parents=True)
    skill.write_text(_SKILL)
    kb.refresh(force=True)
    assert await both() == [{"directoryRead": True}, {"directoryRead": True}]
    skill.unlink()
    kb.refresh(force=True)
    assert await both() == [{"directoryRead": True}, {"directoryRead": True}]


_VIEWS = ("_manifest", "_index.md", "_index.json")


@pytest.mark.unit
@pytest.mark.parametrize(
    "uri",
    [
        "skill://flatsource/alpha",
        "skill://flatsource",
        "skill://deepsource/plugin-a",
    ],
)
async def test_a_directory_read_is_complete(skills_dir, uri):
    """SKL-51: every directory read carries ``resultType: complete``."""
    server = KnowledgeBase(make_config(skills_dir), skills_dir / "cache")
    async with Client(server_of(server)) as client:
        got = await request(client, "resources/directory/read", uri=uri)
        assert got["resultType"] == "complete"


@pytest.mark.unit
async def test_no_entry_lists_a_view_and_each_view_reads(skills_dir):
    """SKL-24, SKL-46, SKL-56, SKL-57: a view is in no entry, and reads at its URI."""
    server = extension_kb(make_config(skills_dir), skills_dir / "cache")
    async with Client(server_of(server)) as client:
        listing = await request(client, "skills/list")
        assert listing["skills"]
        for entry in listing["skills"]:
            for resource in entry["resources"]:
                assert not resource["uri"].endswith(tuple(f"/{v}" for v in _VIEWS))
            root = entry["uri"].removesuffix("/SKILL.md")
            for view in _VIEWS:
                result = await client.read_resource(f"{root}/{view}")
                assert result[0].text


@pytest.mark.unit
async def test_a_fallback_file_reads_and_is_in_no_entry(skills_dir):
    """SKL-30, SKL-33: the plugin-root fallback reads, and no entry lists it."""
    fallback = "skill://deepsource/plugin-a/gamma/README.md"
    server = KnowledgeBase(make_config(skills_dir), skills_dir / "cache")
    async with Client(server_of(server)) as client:
        assert (await client.read_resource(fallback))[0].text == "not a skill\n"
        got = await request(
            client, "skills/get", uri="skill://deepsource/plugin-a/gamma/SKILL.md"
        )
        assert fallback not in {r["uri"] for r in got["skill"]["resources"]}


@pytest.mark.unit
async def test_the_rewriter_writes_no_view(tmp_path):
    """SKL-63: a rewritten name or placeholder is never a view's address."""
    root = tmp_path / "kit"
    for name, body in {
        "alpha": "See flatsource:beta, ${CLAUDE_PLUGIN_ROOT}/x.md and "
        "${CLAUDE_SKILL_DIR}/notes.md.\n",
        "beta": "Body.\n",
    }.items():
        skill = root / "skills" / name
        skill.mkdir(parents=True)
        (skill / "SKILL.md").write_text(
            f"---\nname: {name}\ndescription: The {name}.\n---\n{body}"
        )
    (root / "x.md").write_text("x\n")
    config = Config.model_validate(
        {
            "plugins": [{"name": "flatsource", "source": f"file://{root}"}],
            "libraries": [{"name": "flatsource", "plugins": ["flatsource"]}],
        }
    )
    server = KnowledgeBase(config, tmp_path / "cache")
    async with Client(server_of(server)) as client:
        text = (await client.read_resource(ALPHA))[0].text
        assert "skill://flatsource/beta/SKILL.md" in text
        assert not any(v in text for v in _VIEWS)
