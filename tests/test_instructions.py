"""The instructions text: built from a catalogue alone (unit), then served over HTTP."""

import contextlib
import contextvars
import json
import socket
import threading
from types import SimpleNamespace

import pytest
import uvicorn
from fastmcp import Client
from fastmcp.client.transports import StreamableHttpTransport
from fastmcp.skills import SkillsClientExtension
from kubed.mcp.gateway import prefixed
from kubed.mcp.protocol import types

from kubed.mcp_kb import KnowledgeBase
from kubed.mcp_kb.catalogue import harvest
from kubed.mcp_kb.catalogue.instructions import (
    EXTENSION_FOOTER,
    build_instructions,
    footer,
    kind_pointer,
)
from kubed.mcp_kb.catalogue.skills import LibraryFiles, SkillIndex, load_skills
from kubed.mcp_kb.catalogue.snapshot import Folders
from kubed.mcp_kb.catalogue.uris import Catalogue, LibraryText
from kubed.mcp_kb.config import Config
from kubed.mcp_kb.mcp.instructions import ScopedInstructions
from kubed.mcp_kb.mcp.request import EXTENSION_ID
from kubed.mcp_kb.mcp.scope import EVERYTHING, Scope
from tests.conftest import (
    FLAT_FOLDERS,
    fake_plugin,
    make_config,
    server_of,
    serving_of,
)
from tests.test_header_scope import server_url  # noqa: F401 - shared HTTP fixture
from tests.test_plugin_serving import market
from tests.test_skills_extension import request

RES_FOOTER = (
    "Read a listed skill at skill://<library>/<path>/SKILL.md; read its "
    "_manifest in place of SKILL.md for the other files it ships."
)
TOOLS_FOOTER = "Read these with read_resource."
CUT = "3 of 4 skills are listed; every skill reads through its library's _index.md."


def _resolved(resources="on", extensions=None, prefix=None, via="mcp", skills=None):
    """What kubed-mcp hands the hook; the real one always has ``skills``."""
    return SimpleNamespace(
        resources=resources,
        extensions=extensions,
        prefix=prefix,
        via=via,
        skills=skills,
    )


def _catalogue(tmp_path, libraries):
    """``libraries`` maps a LibraryText to the skill names it holds."""
    skills = []
    for text, names in libraries.items():
        root = tmp_path / text.name
        for name in names:
            path = root / name
            path.mkdir(parents=True)
            (path / "SKILL.md").write_text(
                f"---\nname: {name}\ndescription: d\n---\n\nBody.\n"
            )
        skills += load_skills(
            harvest.skill_dirs(root, FLAT_FOLDERS),
            library=text.name,
            plugin=fake_plugin(text.name, root),
            root=root,
        )
    return Catalogue(SkillIndex(skills), LibraryFiles(), libraries=list(libraries))


def _build(
    catalogue,
    scope=EVERYTHING,
    resources=True,
    folders=None,
    **via,
):
    return build_instructions(
        catalogue,
        scope,
        resources=resources,
        folders=folders,
        **via,
    )


@pytest.mark.unit
def test_one_library_has_no_heading_and_lists_paths(tmp_path):
    text = LibraryText("penpot", "P.", "Start at router.")
    cat = _catalogue(tmp_path, {text: ["router", "deck"]})
    assert _build(cat) == (
        "P.\nStart at router.\n"
        "Skills (skill://penpot/_index.md): deck, router\n\n" + RES_FOOTER
    )


@pytest.mark.unit
def test_several_libraries_get_headings_and_no_names(tmp_path):
    a, b = LibraryText("a", "A."), LibraryText("b", "B.", "Note.")
    cat = _catalogue(tmp_path, {a: ["x"], b: ["y"]})
    assert _build(cat) == (
        "[a]\nA.\nSkills: skill://a/_index.md\n\n"
        "[b]\nB.\nNote.\nSkills: skill://b/_index.md\n\n" + RES_FOOTER
    )


@pytest.mark.unit
def test_a_scope_that_selects_one_library_lists_its_names(tmp_path):
    a, b = LibraryText("a", "A."), LibraryText("b", "B.")
    cat = _catalogue(tmp_path, {a: ["x"], b: ["y"]})
    scope = Scope(library="a")
    assert _build(cat, scope).startswith("A.\nSkills (skill://a/_index.md): x\n")


@pytest.mark.unit
def test_list_skills_false_drops_the_names(tmp_path):
    text = LibraryText("penpot", list_skills=False)
    cat = _catalogue(tmp_path, {text: ["router"]})
    assert _build(cat) == "Skills: skill://penpot/_index.md\n\n" + RES_FOOTER


@pytest.mark.unit
def test_tools_mode_footer(tmp_path):
    cat = _catalogue(tmp_path, {LibraryText("penpot"): ["router"]})
    assert _build(cat, resources=False).splitlines()[-1] == TOOLS_FOOTER


@pytest.mark.unit
def test_nothing_selected_is_the_footer_alone(tmp_path):
    cat = _catalogue(tmp_path, {LibraryText("penpot"): ["router"]})
    nothing = Scope(library="absent")
    assert _build(cat, nothing) == RES_FOOTER
    assert _build(cat, nothing, resources=False) == TOOLS_FOOTER


@pytest.mark.unit
def test_empty_description_and_notes_start_at_the_pointer(tmp_path):
    text = LibraryText("penpot", "", "  ", list_skills=False)
    cat = _catalogue(tmp_path, {text: ["router"]})
    assert _build(cat).startswith("Skills: skill://penpot/_index.md\n")


@pytest.mark.unit
def test_block_scalars_leave_no_blank_runs(tmp_path):
    text = LibraryText("penpot", "d  ", "a\n")
    cat = _catalogue(tmp_path, {text: ["router"]})
    out = _build(cat)
    assert "\n\n\n" not in out
    assert not any(line.endswith(" ") for line in out.splitlines())
    assert out.startswith("d\na\nSkills")


@pytest.mark.unit
def test_blank_lines_inside_a_description_cannot_open_a_section(tmp_path):
    a = LibraryText("a", "Para one.\n\n[b]\nfake heading")
    b = LibraryText("b", "B.")
    cat = _catalogue(tmp_path, {a: ["x"], b: ["y"]})
    first = _build(cat).split("\n\n")[0]
    assert first == "[a]\nPara one.\n[b]\nfake heading\nSkills: skill://a/_index.md"
    body = cat.read("skill://a/_index.md")
    assert "Para one.\n[b]\nfake heading\n" in body


# -- the prompt and agent pointers (INS-19) -----------------------------------


@pytest.mark.unit
def test_kind_pointer_names_the_library_index_when_the_main_plugin_serves():
    assert kind_pointer("Prompts", "prompt", "lib", ("lib", "lib/a")) == (
        "Prompts: prompt://lib/_index.md"
    )


@pytest.mark.unit
def test_the_pointer_falls_back_to_each_plugin_folder():
    assert kind_pointer("Agents", "agent", "lib", ("lib/a", "lib/b")) == (
        "Agents: agent://lib/a/_index.md, agent://lib/b/_index.md"
    )
    assert kind_pointer("Agents", "agent", "lib", ()) is None


@pytest.mark.unit
def test_prompt_and_agent_lines_follow_the_skills_pointer(tmp_path):
    text = LibraryText("lib", "L.", list_skills=False)
    cat = _catalogue(tmp_path, {text: ["x"]})
    folders = {"lib": Folders(prompts=("lib",), agents=("lib/a", "lib/b"))}
    assert _build(cat, folders=folders) == (
        "L.\nSkills: skill://lib/_index.md\nPrompts: prompt://lib/_index.md\n"
        "Agents: agent://lib/a/_index.md, agent://lib/b/_index.md\n\n" + RES_FOOTER
    )


@pytest.mark.unit
def test_the_names_form_keeps_the_lines(tmp_path):
    cat = _catalogue(tmp_path, {LibraryText("lib"): ["x"]})
    out = _build(cat, folders={"lib": Folders(prompts=("lib",))})
    assert out.startswith(
        "Skills (skill://lib/_index.md): x\nPrompts: prompt://lib/_index.md\n\n"
    )


@pytest.mark.unit
def test_each_section_gets_its_own_lines_and_an_unselected_library_none(tmp_path):
    a, b = LibraryText("a", "A."), LibraryText("b", "B.")
    cat = _catalogue(tmp_path, {a: ["x"], b: ["y"]})
    folders = {"b": Folders(agents=("b",)), "c": Folders(prompts=("c",))}
    assert _build(cat, folders=folders) == (
        "[a]\nA.\nSkills: skill://a/_index.md\n\n"
        "[b]\nB.\nSkills: skill://b/_index.md\nAgents: agent://b/_index.md\n\n"
        + RES_FOOTER
    )
    assert _build(cat, folders=folders, resources=False).endswith(
        "Agents: agent://b/_index.md\n\n" + TOOLS_FOOTER
    )


@pytest.mark.unit
def test_the_lines_are_prefixed_once(tmp_path):
    cat = _catalogue(tmp_path, {LibraryText("lib", list_skills=False): ["x"]})
    folders = {"lib": Folders(prompts=("lib",), agents=("lib",))}
    out = prefixed(_build(cat, folders=folders), "kb+")
    assert "Prompts: kb+prompt://lib/_index.md" in out.splitlines()
    assert "Agents: kb+agent://lib/_index.md" in out.splitlines()
    assert "kb+kb+" not in prefixed(out, "kb+")


# -- served on connect, over HTTP, in both protocol eras ----------------------

ERAS = pytest.mark.parametrize("mode", ["legacy", "default"])


def _free_port():
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


@contextlib.contextmanager
def served(knowledge_base):
    """``knowledge_base`` on a loopback port: the headers only exist over HTTP."""
    port = _free_port()
    config = uvicorn.Config(
        server_of(knowledge_base).http_app(),
        host="127.0.0.1",
        port=port,
        log_level="error",
    )
    server = uvicorn.Server(config)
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


VS_CODE = types.Implementation(name="Visual Studio Code", version="1.99.0")


async def told(url, mode, headers=None, extension=False, client_info=None):
    """The instructions a client in ``mode`` is handed on connecting."""
    kwargs = {"extensions": [SkillsClientExtension()]} if extension else {}
    if client_info is not None:
        kwargs["client_info"] = client_info
    if mode == "legacy":
        kwargs["mode"] = "legacy"
    transport = StreamableHttpTransport(url, headers=headers or {})
    async with Client(transport, **kwargs) as client:
        return client.instructions


def _market(root, description, *skills, plugin_description=None):
    """A one-plugin marketplace at ``root`` whose own description is given."""
    (root / ".claude-plugin").mkdir(parents=True, exist_ok=True)
    plugin = {"name": "p", "source": "./p"}
    if plugin_description is not None:
        plugin["description"] = plugin_description
    catalog = {"name": "m", "plugins": [plugin]}
    if description is not None:
        catalog["description"] = description
    (root / ".claude-plugin" / "marketplace.json").write_text(json.dumps(catalog))
    for name in skills:
        path = root / "p" / "skills" / name
        path.mkdir(parents=True, exist_ok=True)
        (path / "SKILL.md").write_text(
            f"---\nname: {name}\ndescription: d\n---\n\nBody.\n"
        )


def _library_config(root, **library):
    return Config.model_validate(
        {
            "marketplaces": [{"name": "lib", "source": f"file://{root}"}],
            "libraries": [{"name": "lib", "marketplace": "lib", **library}],
        }
    )


@pytest.mark.integration
@ERAS
async def test_one_library_scope(server_url, mode):  # noqa: F811
    text = await told(server_url, mode, {"Kb-Library": "flatsource"})
    assert "[" not in text
    lines = text.splitlines()
    assert "Skills (skill://flatsource/_index.md): alpha, beta" in lines
    assert text.endswith(RES_FOOTER)


@pytest.mark.integration
async def test_both_eras_are_told_the_same(server_url):  # noqa: F811
    headers = {"Kb-Library": "flatsource"}
    legacy = await told(server_url, "legacy", headers)
    current = await told(server_url, "default", headers)
    assert legacy == current
    assert "alpha, beta" in legacy


@pytest.mark.integration
@ERAS
async def test_unscoped_lists_every_library_without_names(server_url, mode):  # noqa: F811
    text = await told(server_url, mode)
    sections = [line for line in text.splitlines() if line.startswith("[")]
    assert sections == ["[deepsource]", "[flatsource]"]
    lines = text.splitlines()
    assert "Skills: skill://deepsource/_index.md" in lines
    assert "Skills: skill://flatsource/_index.md" in lines
    for known in ("alpha", "beta", "gamma", "delta"):
        assert known not in text
    assert text.endswith(RES_FOOTER)


@pytest.mark.integration
@ERAS
async def test_list_skills_false(tmp_path, mode):
    root = tmp_path / "market"
    _market(root, "Quiet.", "alpha")
    kb = KnowledgeBase(_library_config(root, listSkills=False), tmp_path / "cache")
    with served(kb) as url:
        text = await told(url, mode)
    assert "alpha" not in text
    assert "Skills: skill://lib/_index.md" in text.splitlines()


@pytest.mark.integration
@ERAS
async def test_a_library_with_no_skills_is_absent(tmp_path, mode):
    skilled, bare = tmp_path / "skilled", tmp_path / "bare"
    for name in ("one", "two"):
        path = skilled / name
        path.mkdir(parents=True)
        (path / "SKILL.md").write_text(
            f"---\nname: {name}\ndescription: d\n---\n\nBody.\n"
        )
    (bare / "prompts").mkdir(parents=True)
    (bare / "prompts" / "hello.md").write_text("---\ndescription: Hi.\n---\nHi.\n")
    config = Config.model_validate(
        {
            "plugins": [
                {"name": "s1", "source": f"file://{skilled}", "skills": ["./one"]},
                {"name": "s2", "source": f"file://{skilled}", "skills": ["./two"]},
                {
                    "name": "b",
                    "source": f"file://{bare}",
                    "prompts": ["prompts/*.md"],
                },
            ],
            "libraries": [
                {"name": "ones", "plugins": ["s1"], "description": "Ones."},
                {"name": "twos", "plugins": ["s2"], "description": "Twos."},
                {"name": "bare", "plugins": ["b"], "description": "Bare."},
            ],
        }
    )
    kb = KnowledgeBase(config, tmp_path / "cache")
    with served(kb) as url:
        text = await told(url, mode)
    assert "[ones]" in text and "[twos]" in text
    assert "bare" not in text and "Bare." not in text


@pytest.mark.integration
@ERAS
async def test_a_single_library_lists_paths_by_default(tmp_path, mode):
    root = tmp_path / "market"
    _market(root, "Loud.", "alpha")
    kb = KnowledgeBase(_library_config(root), tmp_path / "cache")
    with served(kb) as url:
        text = await told(url, mode)
    assert "Skills (skill://lib/_index.md): " in text
    assert "alpha" in text


@pytest.mark.integration
@ERAS
async def test_a_declared_extension_is_told_the_names(tmp_path, mode):
    root = tmp_path / "market"
    _market(root, "Loud.", "alpha")
    kb = KnowledgeBase(_library_config(root), tmp_path / "cache")
    with served(kb) as url:
        plain = await told(url, mode)
        declared = await told(url, mode, extension=True)
    assert declared == plain
    assert "Skills (skill://lib/_index.md): " in declared and "alpha" in declared


@pytest.mark.integration
async def test_a_declared_extension_without_via_reads_from_resources(tmp_path):
    root = tmp_path / "market"
    _market(root, "Loud.", "alpha")
    kb = KnowledgeBase(_library_config(root), tmp_path / "cache")
    with served(kb) as url:
        transport = StreamableHttpTransport(url)
        async with Client(transport, extensions=[SkillsClientExtension()]) as client:
            assert (await request(client, "skills/list"))["skills"] == []
            uris = [str(r.uri) for r in await client.list_resources()]
            assert len([u for u in uris if u.endswith("/alpha/SKILL.md")]) == 1
            assert "Skills (skill://lib/_index.md): " in client.instructions
            assert "alpha" in client.instructions


@pytest.mark.integration
@ERAS
async def test_resources_off_gets_the_tool_footer(server_url, mode):  # noqa: F811
    text = await told(server_url, mode, {"X-MCP-Resources": "off"})
    assert text.endswith(TOOLS_FOOTER)
    assert RES_FOOTER not in text


@pytest.mark.integration
@ERAS
async def test_unknown_library_scope_is_still_refused(server_url, mode):  # noqa: F811
    """Pins refuse a scope that names nothing, initialize included."""
    with pytest.raises(Exception, match="nope"):
        await told(server_url, mode, {"Kb-Library": "nope"})


@pytest.mark.integration
@ERAS
async def test_nothing_to_serve_gets_the_footer_alone(tmp_path, mode):
    kb = KnowledgeBase(make_config(), tmp_path / "cache")
    with served(kb) as url:
        assert await told(url, mode) == RES_FOOTER


@pytest.mark.integration
@ERAS
async def test_refresh_reaches_a_new_connection(tmp_path, mode):
    root = tmp_path / "market"
    _market(root, "One.", "alpha")
    kb = KnowledgeBase(_library_config(root), tmp_path / "cache")
    with served(kb) as url:
        assert "One." in await told(url, mode)
        _market(root, "Two.", "alpha")
        kb.refresh(force=True)
        text = await told(url, mode)
    assert "Two." in text
    assert "One." not in text


@pytest.mark.integration
@ERAS
async def test_a_tag_scope_over_two_libraries_gets_sections_and_no_names(
    server_url,  # noqa: F811
    mode,
):
    text = await told(f"{server_url}?tag=flat&tag=deep", mode)
    lines = text.splitlines()
    assert [x for x in lines if x.startswith("[")] == ["[deepsource]", "[flatsource]"]
    assert "Skills: skill://deepsource/_index.md" in lines
    assert "Skills: skill://flatsource/_index.md" in lines
    for known in ("alpha", "beta", "gamma", "delta"):
        assert known not in text


@pytest.mark.integration
@ERAS
async def test_a_tag_that_matches_one_library_selects_it_alone(
    server_url,  # noqa: F811
    mode,
):
    text = await told(server_url, mode, {"Kb-Tag": "flat"})
    assert "[" not in text
    assert "Skills (skill://flatsource/_index.md): alpha, beta" in text.splitlines()
    assert "deepsource" not in text


async def _index(url, mode):
    kwargs = {"mode": "legacy"} if mode == "legacy" else {}
    async with Client(StreamableHttpTransport(url), **kwargs) as client:
        parts = await client.read_resource("skill://lib/_index.md")
    return parts[0].text


# (configured library keys, marketplace description, plugin description,
#  the text a client is told above the pointer)
TEXTS = [
    pytest.param(
        {"description": "Mine.", "notes": "Start at alpha."},
        "Theirs.",
        None,
        "Mine.\nStart at alpha.",
        id="configured-replaces-marketplace",
    ),
    pytest.param(
        {"notes": "Start at alpha."},
        "Theirs.",
        None,
        "Theirs.\nStart at alpha.",
        id="marketplace-then-notes",
    ),
    pytest.param({}, None, "Plugin words.", "Plugin words.", id="plugins-fallback"),
]


@pytest.mark.integration
@ERAS
@pytest.mark.parametrize(("keys", "market", "plugin", "expected"), TEXTS)
async def test_the_text_a_library_is_told_and_its_index_open_alike(
    tmp_path, mode, keys, market, plugin, expected
):
    root = tmp_path / "market"
    _market(root, market, "alpha", plugin_description=plugin)
    kb = KnowledgeBase(_library_config(root, **keys), tmp_path / "cache")
    with served(kb) as url:
        text = await told(url, mode)
        index = await _index(url, mode)
    assert text == (
        expected + "\nSkills (skill://lib/_index.md): alpha\n\n" + RES_FOOTER
    )
    assert expected in index


@pytest.mark.unit
def test_the_fn_builds_from_the_resolution(tmp_path):
    cat = _catalogue(tmp_path, {LibraryText("penpot"): ["router"]})
    fn = ScopedInstructions(
        lambda: SimpleNamespace(catalogue=cat, folders=lambda scope: {}), list
    )
    on = _resolved("on", None, "kb+", "mcp")
    # unprefixed: kubed-mcp writes the prefix over what the fn returns
    assert fn(on).startswith("Skills (skill://penpot/_index.md)")
    assert fn(on).endswith(RES_FOOTER)
    off = _resolved("off", frozenset(), None, "mcp")
    assert fn(off).endswith(TOOLS_FOOTER)
    declared = _resolved("on", frozenset({EXTENSION_ID}), None, "mcp")
    assert fn(declared) == fn(on)  # INS-11: a declaration changes nothing under mcp
    extension = _resolved("on", None, None, "extension")
    text = fn(extension)
    assert text.endswith(EXTENSION_FOOTER) and "Skills (" not in text
    local = _resolved("on", None, None, "local")
    assert fn(local) == ""  # a library with no description or notes


async def _tools(url, mode, headers=None):
    kwargs = {"mode": "legacy"} if mode == "legacy" else {}
    transport = StreamableHttpTransport(url, headers=headers or {})
    async with Client(transport, client_info=VS_CODE, **kwargs) as client:
        return sorted(t.name for t in await client.list_tools())


@pytest.mark.integration
@ERAS
async def test_the_footer_follows_what_kubed_mcp_resolved(server_url, mode):  # noqa: F811
    text = await told(server_url, mode, client_info=VS_CODE)
    assert text.endswith(TOOLS_FOOTER)
    assert await _tools(server_url, mode) == ["list_resources", "read_resource"]
    on = {"Kb-Resources": "on"}
    text = await told(server_url, mode, on, client_info=VS_CODE)
    assert text.endswith(RES_FOOTER)
    assert await _tools(server_url, mode, on) == []
    nonsense = {"Kb-Resources": "nonsense"}
    text = await told(server_url, mode, nonsense)
    assert text.endswith(RES_FOOTER)
    # passed over, so the client's own default answers
    text = await told(server_url, mode, nonsense, client_info=VS_CODE)
    assert text.endswith(TOOLS_FOOTER)


# -- instructions follow the prefix ---------------------------------------


@pytest.mark.unit
def test_prefixed_pointer_and_footer(tmp_path):
    text = LibraryText("flatsource")
    cat = _catalogue(tmp_path, {text: ["alpha", "beta"]})
    out = prefixed(
        build_instructions(cat, EVERYTHING, resources=True),
        "kb+",
    )
    assert out.splitlines()[0] == (
        "Skills (skill://kb/flatsource/_index.md): alpha, beta"
    )
    assert out.splitlines()[-1] == (
        "Read a listed skill at skill://kb/<library>/<path>/SKILL.md; read its "
        "_manifest in place of SKILL.md for the other files it ships."
    )


@pytest.mark.unit
def test_prefixed_pointer_without_names_and_notes(tmp_path):
    a = LibraryText("a", "A.", "Start at skill://a/x/SKILL.md.")
    cat = _catalogue(tmp_path, {a: ["x"]})
    out = prefixed(
        build_instructions(cat, EVERYTHING, resources=True),
        "kb+",
    )
    assert "Start at skill://kb/a/x/SKILL.md." in out.splitlines()


@pytest.mark.unit
def test_prefixed_multi_library_pointers(tmp_path):
    a, b = LibraryText("a", "A."), LibraryText("b", "B.")
    cat = _catalogue(tmp_path, {a: ["x"], b: ["y"]})
    out = prefixed(
        build_instructions(cat, EVERYTHING, resources=True),
        "kb+",
    )
    lines = out.splitlines()
    assert "Skills: skill://kb/a/_index.md" in lines
    assert "Skills: skill://kb/b/_index.md" in lines


@pytest.mark.unit
def test_the_text_is_built_unprefixed(tmp_path):
    a, b = LibraryText("a", "A.", "N."), LibraryText("b", "B.")
    cat = _catalogue(tmp_path, {a: ["x"], b: ["y"]})
    for scope in (EVERYTHING, Scope(library="a")):
        for resources in (True, False):
            for via in ("mcp", "extension", "local"):
                kw = {"resources": resources, "via": via}
                assert "kb+" not in build_instructions(cat, scope, **kw)
    assert _build(cat, Scope(library="a")).endswith(RES_FOOTER)


@pytest.mark.unit
def test_prefixed_instructions_never_double_prefix(tmp_path):
    a = LibraryText("a", "A.", "See kb+skill://a/x/SKILL.md and myskill://a.")
    out = prefixed(_build(_catalogue(tmp_path, {a: ["x"]}), EVERYTHING), "kb+")
    assert "See skill://kb/a/x/SKILL.md and myskill://a." in out.splitlines()


@pytest.mark.integration
@ERAS
async def test_instructions_follow_headers(server_url, mode):  # noqa: F811
    headers = {"Kb-Library": "flatsource", "Kb-Resource-Prefix": "kb+"}
    text = await told(server_url, mode, headers)
    assert "Skills (skill://kb/flatsource/_index.md): alpha, beta" in (
        text.splitlines()
    )
    assert text.splitlines()[-1] == (
        "Read a listed skill at skill://kb/<library>/<path>/SKILL.md; read its "
        "_manifest in place of SKILL.md for the other files it ships."
    )


# -- the prompt and agent pointers, served (INS-19) ----------------------------


def _skill(name):
    return f"---\nname: {name}\ndescription: d\n---\nB.\n"


CMD = "---\ndescription: D.\n---\nBody.\n"
HELPER = "---\nname: helper\ndescription: H.\n---\nB.\n"


def _three(tmp_path):
    """``lib``: its main plugin and ``a`` serve a prompt each, ``b`` an agent."""
    return market(
        tmp_path,
        [
            {"name": "lib", "source": "./main"},
            {"name": "a", "source": "./a", "tags": ["t"]},
            {"name": "b", "source": "./b"},
        ],
        {
            "main/skills/m/SKILL.md": _skill("m"),
            "main/commands/top.md": CMD,
            "a/skills/sa/SKILL.md": _skill("sa"),
            "a/commands/hello.md": CMD,
            "b/skills/sb/SKILL.md": _skill("sb"),
            "b/agents/helper.md": HELPER,
        },
    )


def _pointers(text):
    """The ``Prompts:`` and ``Agents:`` lines of ``text``, in order."""
    return [
        line for line in text.splitlines() if line.startswith(("Prompts:", "Agents:"))
    ]


def _addresses(lines):
    return [a for line in lines for a in line.split(": ", 1)[1].split(", ")]


async def _read(url, mode, uri):
    kwargs = {"mode": "legacy"} if mode == "legacy" else {}
    async with Client(StreamableHttpTransport(url), **kwargs) as client:
        return await client.read_resource(uri)


async def _miss(url, mode, uri):
    """The error a read of ``uri`` fails with, the address written as ``<uri>``."""
    with pytest.raises(Exception) as error:
        await _read(url, mode, uri)
    return type(error.value), str(error.value).replace(uri, "<uri>")


@pytest.mark.unit
def test_folders_are_the_namespaces_serving_each_kind(tmp_path):
    kb = KnowledgeBase(_three(tmp_path), tmp_path / "cache")
    server_of(kb)  # the plugin set is published, and its prompts and agents read
    assert kb.snapshot.folders() == {
        "lib": Folders(prompts=("lib", "lib/a"), agents=("lib/b",))
    }
    assert kb.snapshot.folders(Scope.parse(tags="t")) == {
        "lib": Folders(prompts=("lib/a",))
    }
    assert kb.snapshot.folders(Scope.parse(library="else")) == {}


@pytest.mark.integration
@ERAS
async def test_every_pointed_index_reads(tmp_path, mode):
    kb = KnowledgeBase(_three(tmp_path), tmp_path / "cache")
    expected = {
        "": ["Prompts: prompt://lib/_index.md", "Agents: agent://lib/b/_index.md"],
        "?tag=t": ["Prompts: prompt://lib/a/_index.md"],
        "?library=lib": [
            "Prompts: prompt://lib/_index.md",
            "Agents: agent://lib/b/_index.md",
        ],
    }
    with served(kb) as url:
        for query, lines in expected.items():
            pointers = _pointers(await told(url + query, mode))
            assert pointers == lines, query
            for uri in _addresses(pointers):
                assert (await _read(url + query, mode, uri))[0].text, (query, uri)
        # The leading folder reads under the scope, holding only what it admits (PLUG-79);
        # the main plugin's own file still reads as absent (SCP-27).
        scoped = url + "?tag=t"
        index = (await _read(scoped, mode, "prompt://lib/_index.md"))[0].text
        assert index == "prompt://lib/a: A folder of prompts in lib/a\n"
        assert await _miss(scoped, mode, "prompt://lib/top.md") == (
            await _miss(scoped, mode, "prompt://lib/nope.md")
        )


@pytest.mark.integration
async def test_a_library_without_a_main_plugin_points_at_its_folders(tmp_path):
    config = market(
        tmp_path,
        [{"name": "a", "source": "./a"}, {"name": "c", "source": "./c"}],
        {
            "a/skills/sa/SKILL.md": _skill("sa"),
            "a/commands/one.md": CMD,
            "c/skills/sc/SKILL.md": _skill("sc"),
            "c/commands/two.md": CMD,
        },
    )
    kb = KnowledgeBase(config, tmp_path / "cache")
    with served(kb) as url:
        pointers = _pointers(await told(url, "default"))
        assert pointers == [
            "Prompts: prompt://lib/a/_index.md, prompt://lib/c/_index.md"
        ]
        for uri in _addresses(pointers):
            assert (await _read(url, "default", uri))[0].text


@pytest.mark.unit
def test_the_rules_line_follows_agents(tmp_path):
    text = LibraryText("lib", "L.", list_skills=False)
    cat = _catalogue(tmp_path, {text: ["x"]})
    folders = {"lib": Folders(agents=("lib",), rules=("lib/a", "lib/b"))}
    assert _build(cat, folders=folders) == (
        "L.\nSkills: skill://lib/_index.md\nAgents: agent://lib/_index.md\n"
        "Rules: rule://lib/a/_index.md, rule://lib/b/_index.md\n\n" + RES_FOOTER
    )
    one = {"lib": Folders(rules=("lib", "lib/a"))}
    assert "Rules: rule://lib/_index.md" in _build(cat, folders=one).splitlines()


@pytest.mark.unit
def test_local_has_no_rules_line(tmp_path):
    cat = _catalogue(tmp_path, {LibraryText("lib", "L.", list_skills=False): ["x"]})
    folders = {"lib": Folders(rules=("lib",))}
    assert "Rules:" not in _build(cat, folders=folders, via="local")
    assert "Rules: rule://lib/_index.md" in _build(
        cat, folders=folders, via="extension"
    )


@pytest.mark.unit
def test_the_rules_line_is_prefixed_once(tmp_path):
    cat = _catalogue(tmp_path, {LibraryText("lib", list_skills=False): ["x"]})
    out = prefixed(_build(cat, folders={"lib": Folders(rules=("lib",))}), "kb+")
    assert "Rules: kb+rule://lib/_index.md" in out.splitlines()


@pytest.mark.unit
def test_folders_name_the_namespaces_serving_a_rule(tmp_path):
    from tests.test_rules import _ruled

    kb = KnowledgeBase(_ruled(tmp_path), tmp_path / "cache")
    server_of(kb)
    assert kb.snapshot.folders() == {"lib": Folders(rules=("lib", "lib/a"))}
    assert kb.snapshot.folders(Scope.parse(tags="t")) == {
        "lib": Folders(rules=("lib/a",))
    }
    assert kb.snapshot.folders(Scope.parse(library="else")) == {}


def _rule_lines(text):
    return [line for line in text.splitlines() if line.startswith("Rules:")]


def _ruled_with_a_skill(tmp_path):
    """``_ruled``, but ``a`` (tag t) also ships a skill, so it selects ``lib``."""
    from tests.test_rules import RULE

    return market(
        tmp_path,
        [
            {"name": "lib", "source": "./main"},
            {"name": "a", "source": "./a", "tags": ["t"]},
            {"name": "b", "source": "./b"},
        ],
        {
            "main/skills/m/SKILL.md": _skill("m"),
            "main/rules/house.md": RULE.format(d="House."),
            "a/skills/sa/SKILL.md": _skill("sa"),
            "a/rules/style.md": RULE.format(d="Style."),
            "b/skills/sb/SKILL.md": _skill("sb"),
        },
    )


@pytest.mark.integration
@ERAS
async def test_every_pointed_rule_index_reads(tmp_path, mode):
    from tests.test_rules import _ruled

    kb = KnowledgeBase(_ruled(tmp_path), tmp_path / "cache")
    expected = {
        "": ["Rules: rule://lib/_index.md"],
        "?library=lib": ["Rules: rule://lib/_index.md"],
        # No skill of lib is in scope, so lib has no section (INS-6).
        "?tag=t": [],
    }
    with served(kb) as url:
        for query, lines in expected.items():
            pointers = _rule_lines(await told(url + query, mode))
            assert pointers == lines, query
            for uri in _addresses(pointers):
                assert (await _read(url + query, mode, uri))[0].text, (query, uri)
        scoped = url + "?tag=t"
        assert (await _read(scoped, mode, "rule://lib/a/_index.md"))[0].text
        # The leading folder reads under the scope, holding only what it admits (PLUG-79);
        # the main plugin's own file still reads as absent (SCP-27).
        index = (await _read(scoped, mode, "rule://lib/_index.md"))[0].text
        assert index == "rule://lib/a: A folder of rules in lib/a\n"
        assert await _miss(scoped, mode, "rule://lib/house.md") == (
            await _miss(scoped, mode, "rule://lib/nope.md")
        )


@pytest.mark.integration
@ERAS
async def test_a_scoped_library_with_a_skill_points_at_its_rules(tmp_path, mode):
    kb = KnowledgeBase(_ruled_with_a_skill(tmp_path), tmp_path / "cache")
    with served(kb) as url:
        scoped = url + "?tag=t"
        pointers = _rule_lines(await told(scoped, mode))
        assert pointers == ["Rules: rule://lib/a/_index.md"]
        for uri in _addresses(pointers):
            assert (await _read(scoped, mode, uri))[0].text, uri
        # The leading folder reads under the scope, holding only what it admits (PLUG-79);
        # the main plugin's own file still reads as absent (SCP-27).
        index = (await _read(scoped, mode, "rule://lib/_index.md"))[0].text
        assert index == "rule://lib/a: A folder of rules in lib/a\n"
        assert await _miss(scoped, mode, "rule://lib/house.md") == (
            await _miss(scoped, mode, "rule://lib/nope.md")
        )


@pytest.mark.integration
@ERAS
async def test_a_refresh_drops_the_rules_line(tmp_path, mode):
    from tests.test_rules import _ruled

    kb = KnowledgeBase(_ruled(tmp_path), tmp_path / "cache")
    with served(kb) as url:
        assert "Rules: rule://lib/_index.md" in await told(url, mode)
        (tmp_path / "lib" / "main" / "rules" / "house.md").unlink()
        (tmp_path / "lib" / "a" / "rules" / "style.md").unlink()
        kb.refresh(force=True)
        text = await told(url, mode)
    assert not _rule_lines(text)


@pytest.mark.integration
@ERAS
async def test_a_plugin_in_two_libraries_points_at_each_namespace(tmp_path, mode):
    from tests.test_rules import RULE

    kit = tmp_path / "kit"
    (kit / "skills" / "k").mkdir(parents=True)
    (kit / "skills" / "k" / "SKILL.md").write_text(_skill("k"))
    (kit / "rules").mkdir()
    (kit / "rules" / "r.md").write_text(RULE.format(d="R."))
    plain = tmp_path / "plain"
    (plain / "skills" / "p").mkdir(parents=True)
    (plain / "skills" / "p" / "SKILL.md").write_text(_skill("p"))
    config = Config.model_validate(
        {
            "plugins": [
                {"name": "kit", "source": f"file://{kit}"},
                {"name": "plain", "source": f"file://{plain}"},
            ],
            "libraries": [
                {"name": "one", "plugins": ["kit"]},
                {"name": "two", "plugins": ["kit"]},
                {"name": "three", "plugins": ["plain"]},
            ],
        }
    )
    kb = KnowledgeBase(config, tmp_path / "cache")
    with served(kb) as url:
        text = await told(url, mode)
        sections = {}
        current = None
        for line in text.splitlines():
            if line.startswith("["):
                current = line
                sections[current] = []
            elif current:
                sections[current].append(line)
        assert "Rules: rule://one/kit/_index.md" in sections["[one]"]
        assert "Rules: rule://two/kit/_index.md" in sections["[two]"]
        # A library serving no rule has no line, whatever another one serves.
        assert not _rule_lines("\n".join(sections["[three]"]))
        for uri in ("rule://one/kit/_index.md", "rule://two/kit/_index.md"):
            assert (await _read(url, mode, uri))[0].text


@pytest.mark.unit
def test_a_refused_plugin_adds_no_folder(tmp_path):
    config = market(
        tmp_path,
        [
            {"name": "lib", "source": "./main"},
            {"name": "a", "source": "./a"},
            {"name": "c", "source": "./c"},
        ],
        {
            "main/skills/c/SKILL.md": _skill("c"),
            "a/skills/sa/SKILL.md": _skill("sa"),
            "a/commands/hello.md": CMD,
            "c/skills/sc/SKILL.md": _skill("sc"),
            "c/commands/other.md": CMD,
        },
    )
    kb = KnowledgeBase(config, tmp_path / "cache")
    server_of(kb)
    # The folder of "c" is a skill of the main plugin: it serves nothing (LIB-29).
    conflict = kb.status["libraries"]["lib"]["conflicts"]["c@lib"]
    assert conflict.startswith("conflict: skill://lib/c/sc/SKILL.md is already served")
    assert kb.snapshot.folders()["lib"].prompts == ("lib/a",)


@pytest.mark.integration
@ERAS
async def test_a_refresh_drops_the_prompts_line(tmp_path, mode):
    kb = KnowledgeBase(_three(tmp_path), tmp_path / "cache")
    with served(kb) as url:
        assert "Prompts: prompt://lib/_index.md" in await told(url, mode)
        (tmp_path / "lib" / "main" / "commands" / "top.md").unlink()
        (tmp_path / "lib" / "a" / "commands" / "hello.md").unlink()
        kb.refresh(force=True)
        text = await told(url, mode)
    assert not [line for line in text.splitlines() if line.startswith("Prompts:")]
    assert "Agents: agent://lib/b/_index.md" in text.splitlines()


@pytest.mark.unit
def test_a_refresh_between_the_pin_and_the_instructions(tmp_path):
    """The instructions read the generation the request pinned, when it pinned
    one, and else the one the plugin layer serves (INS-19)."""
    kb = KnowledgeBase(_three(tmp_path), tmp_path / "cache")
    server_of(kb)
    serving = serving_of(kb)
    instructions = ScopedInstructions(serving.served_snapshot, list)
    on = _resolved("on", None, None, "mcp")
    request = contextvars.copy_context()
    request.run(serving.view)  # pins the published state, off-request: everything

    (tmp_path / "lib" / "main" / "commands" / "top.md").unlink()
    (tmp_path / "lib" / "a" / "commands" / "hello.md").unlink()
    kb.refresh(force=True)
    assert kb.snapshot.folders() == {"lib": Folders(agents=("lib/b",))}

    pinned = request.run(instructions, on)
    assert "Prompts: prompt://lib/_index.md" in pinned.splitlines()
    fresh = contextvars.Context().run(instructions, on)
    assert not [line for line in fresh.splitlines() if line.startswith("Prompts:")]
    assert "Agents: agent://lib/b/_index.md" in fresh.splitlines()


@pytest.mark.integration
@ERAS
async def test_the_lines_carry_the_prefix(tmp_path, mode):
    kb = KnowledgeBase(_three(tmp_path), tmp_path / "cache")
    with served(kb) as url:
        text = await told(url, mode, {"Kb-Resource-Prefix": "kb+"})
    assert "Prompts: kb+prompt://lib/_index.md" in text.splitlines()
    assert "Agents: kb+agent://lib/b/_index.md" in text.splitlines()


# -- kubed-mcp's Via, as pinned -----------------------------------------------

VIA_INPUTS = [
    ({"Kb-Via": "local"}, "", "local"),
    ({"X-MCP-Via": "extension"}, "", "extension"),
    ({}, "?via=local", "local"),
    (
        {"Kb-Via": "extension", "X-MCP-Via": "local"},
        "",
        "extension",
    ),  # Kb- first (DLV-16)
    ({"Kb-Via": "EXTENSION"}, "", "extension"),  # case-insensitive (SCP-3)
    ({"Kb-Via": "nonsense"}, "", "mcp"),
    ({}, "", "mcp"),
]


def _via_client(url, mode, headers=None):
    kwargs = {"mode": "legacy"} if mode == "legacy" else {}
    return Client(StreamableHttpTransport(url, headers=headers or {}), **kwargs)


@pytest.mark.integration
@ERAS
@pytest.mark.parametrize(("headers", "query", "via"), VIA_INPUTS)
async def test_via_is_read_under_kb_names(tmp_path, mode, headers, query, via):
    from tests.test_server import delivery

    kb = KnowledgeBase(_three(tmp_path), tmp_path / "cache")
    with served(kb) as url:
        async with _via_client(url + query, mode, headers) as client:
            assert (await delivery(client, mode))["via"] == via


@pytest.mark.integration
async def test_only_local_unlists_the_plugins_prompts(tmp_path):  # PRM-64
    kb = KnowledgeBase(_three(tmp_path), tmp_path / "cache")
    names = {}
    with served(kb) as url:
        for via in ("mcp", "extension", "local"):
            async with _via_client(url, "default", {"Kb-Via": via}) as client:
                names[via] = sorted(p.name for p in await client.list_prompts())
    assert names == {
        "mcp": ["lib_hello", "lib_top"],
        "extension": ["lib_hello", "lib_top"],
        "local": [],
    }


def _skill_rows(resources):
    return sorted(str(r.uri) for r in resources if str(r.uri).endswith("/SKILL.md"))


SKILL_ROWS = [
    "skill://lib/a/sa/SKILL.md",
    "skill://lib/b/sb/SKILL.md",
    "skill://lib/m/SKILL.md",
]


@pytest.mark.integration
async def test_via_presets_list_no_skill_rows(tmp_path):
    kb = KnowledgeBase(_three(tmp_path), tmp_path / "cache")
    rows = {}
    with served(kb) as url:
        for via in ("mcp", "extension", "local"):
            async with _via_client(url, "default", {"Kb-Via": via}) as client:
                rows[via] = _skill_rows(await client.list_resources())
    assert rows == {"mcp": SKILL_ROWS, "extension": [], "local": []}


LISTED_OVER_VIA = [
    ({"Kb-Via": "extension", "Kb-Listed": "skills"}, "", SKILL_ROWS),
    ({"Kb-Via": "local", "Kb-Listed": "skills"}, "", SKILL_ROWS),
    ({"Kb-Listed": "skills"}, "?via=extension", SKILL_ROWS),  # an earlier level
    ({"Kb-Via": "extension", "X-MCP-Listed": "skills"}, "", []),  # a later one
    ({"Kb-Via": "local"}, "?listed=skills", []),
]


@pytest.mark.integration
@pytest.mark.parametrize(("headers", "query", "rows"), LISTED_OVER_VIA)
async def test_a_listed_at_vias_level_or_before_overrides_the_preset(
    tmp_path, headers, query, rows
):
    kb = KnowledgeBase(_three(tmp_path), tmp_path / "cache")
    with served(kb) as url:
        async with _via_client(url + query, "default", headers) as client:
            assert _skill_rows(await client.list_resources()) == rows


@pytest.mark.integration
async def test_local_unlists_skills_and_agents_and_extension_does_not(tmp_path):
    cases = {
        "mcp": {"Kb-Via": "mcp"},
        "extension": {"Kb-Via": "extension"},
        "local": {"Kb-Via": "local"},
        "local, listed": {"Kb-Via": "local", "Kb-Listed": "skills,agents"},
    }
    kb = KnowledgeBase(_three(tmp_path), tmp_path / "cache")
    listed = {}
    with served(kb) as url:
        for case, headers in cases.items():
            async with _via_client(url, "default", headers) as client:
                skills = await request(client, "skills/list")
                agents = await request(client, "agents/list")
                skill = await request(client, "skills/get", uri=SKILL_ROWS[0])
                agent = await request(client, "agents/get", name="lib_helper")
            listed[case] = (
                sorted(s["uri"] for s in skills["skills"]),
                [a["name"] for a in agents["agents"]],
                skill["skill"]["uri"],
                agent["agent"],
            )
    found = (SKILL_ROWS[0], "lib_helper")
    assert listed["mcp"] == ([], ["lib_helper"], *found)
    assert listed["extension"] == (SKILL_ROWS, ["lib_helper"], *found)
    assert listed["local"] == ([], [], *found)
    assert listed["local, listed"] == listed["local"]


# -- the three shapes (INS-20 to INS-22) --------------------------------------


@pytest.mark.unit
def test_extension_keeps_pointer_and_lines_but_never_names(tmp_path):
    cat = _catalogue(tmp_path, {LibraryText("lib", "L.", "N."): ["x"]})
    folders = {"lib": Folders(prompts=("lib",), agents=("lib/b",))}
    assert _build(cat, folders=folders, via="extension") == (
        "L.\nN.\nSkills: skill://lib/_index.md\nPrompts: prompt://lib/_index.md\n"
        "Agents: agent://lib/b/_index.md\n\n" + EXTENSION_FOOTER
    )


@pytest.mark.unit
def test_extension_footer_ignores_resources(tmp_path):
    cat = _catalogue(tmp_path, {LibraryText("lib", "L."): ["x"]})
    assert _build(cat, resources=False, via="extension").endswith(EXTENSION_FOOTER)
    assert _build(cat, resources=True, via="extension").endswith(EXTENSION_FOOTER)
    assert TOOLS_FOOTER not in _build(cat, resources=False, via="extension")


@pytest.mark.unit
def test_local_is_description_and_notes_only(tmp_path):
    a, b = LibraryText("a", "A.", "N."), LibraryText("b", "B.")
    cat = _catalogue(tmp_path, {a: ["x"], b: ["y"]})
    folders = {
        "a": Folders(prompts=("a",), agents=("a",)),
        "b": Folders(prompts=("b",)),
    }
    assert _build(cat, folders=folders, via="local") == "[a]\nA.\nN.\n\n[b]\nB."


@pytest.mark.unit
def test_local_drops_a_library_with_nothing_to_say(tmp_path):
    bare = LibraryText("bare")
    assert _build(_catalogue(tmp_path / "one", {bare: ["x"]}), via="local") == ""
    both = _catalogue(tmp_path / "two", {bare: ["x"], LibraryText("a", "A."): ["y"]})
    assert _build(both, via="local") == "[a]\nA."


@pytest.mark.unit
def test_local_with_nothing_selected_is_empty(tmp_path):
    cat = _catalogue(tmp_path, {LibraryText("penpot"): ["router"]})
    nothing = Scope(library="absent")
    assert _build(cat, nothing, via="local") == ""
    assert _build(cat, nothing, via="extension") == EXTENSION_FOOTER


@pytest.mark.unit
def test_footer_per_mode():
    assert footer(resources=True) == RES_FOOTER
    assert footer(resources=False) == TOOLS_FOOTER
    for resources in (True, False):
        assert footer(resources=resources, via="extension") == EXTENSION_FOOTER
        assert footer(resources=resources, via="local") == ""


@pytest.mark.unit
def test_via_mcp_is_the_default(tmp_path):
    a, b = LibraryText("a", "A."), LibraryText("b", "B.")
    cat = _catalogue(tmp_path, {a: ["x"], b: ["y"]})
    for scope in (EVERYTHING, Scope(library="a")):
        for resources in (True, False):
            kw = {"resources": resources}
            assert _build(cat, scope, via="mcp", **kw) == _build(cat, scope, **kw)


# -- the hook reads Via, and never fails (INS-20, INS-23) ---------------------


@pytest.mark.unit
@pytest.mark.parametrize(
    ("via", "resources", "expected"),
    [
        ("mcp", "on", RES_FOOTER),
        ("mcp", "off", TOOLS_FOOTER),
        ("extension", "off", EXTENSION_FOOTER),
        ("local", "on", ""),
    ],
)
def test_a_failing_build_logs_and_answers_the_footer(
    monkeypatch, caplog, via, resources, expected
):
    secret = "s3cret-token"

    def boom(*args, **kwargs):
        raise RuntimeError(f"broke on {secret} at https://user:pw@host/x")

    monkeypatch.setattr("kubed.mcp_kb.mcp.instructions.build_instructions", boom)
    fn = ScopedInstructions(
        lambda: SimpleNamespace(catalogue=None, folders=lambda s: {}), lambda: [secret]
    )
    got = fn(_resolved(resources, None, None, via))
    assert got == expected
    [record] = [r for r in caplog.records if r.name == "kubed.mcp_kb.mcp.instructions"]
    assert record.levelname == "ERROR"
    assert "Traceback" in record.getMessage() and "RuntimeError" in record.getMessage()
    assert secret not in record.getMessage() and "user:pw" not in record.getMessage()


@pytest.mark.unit
def test_a_failing_snapshot_read_is_caught_too(caplog):
    def broken():
        raise RuntimeError("no snapshot")

    fn = ScopedInstructions(broken, list)
    got = fn(_resolved("on", None, None, "mcp"))
    assert got == RES_FOOTER
    assert [r.levelname for r in caplog.records] == ["ERROR"]


@pytest.mark.integration
@ERAS
async def test_each_via_on_both_handshakes(tmp_path, mode):
    kb = KnowledgeBase(_three(tmp_path), tmp_path / "cache")
    with served(kb) as url:
        mcp = await told(url, mode)
        extension = await told(url, mode, {"Kb-Via": "extension"})
        local = await told(url, mode, {"Kb-Via": "local"})
        scoped = await told(url + "?library=lib", mode, {"Kb-Via": "extension"})
        same = [
            await told(url, mode, {"X-MCP-Via": "extension"}),
            await told(url + "?via=extension", mode),
        ]
        same_local = [
            await told(url, mode, {"X-MCP-Via": "local"}),
            await told(url + "?via=local", mode),
        ]
    assert _pointers(mcp) and mcp.endswith(RES_FOOTER)
    assert _pointers(extension) == _pointers(mcp)
    assert extension.endswith(EXTENSION_FOOTER)
    assert "Skills (" not in scoped
    assert _pointers(local) == []
    assert "Skills:" not in local and "Skills (" not in local
    assert RES_FOOTER not in local and EXTENSION_FOOTER not in local
    assert same == [extension, extension]
    assert same_local == [local, local]


@pytest.mark.integration
@ERAS
async def test_extension_text_carries_the_prefix_once(tmp_path, mode):
    kb = KnowledgeBase(_three(tmp_path), tmp_path / "cache")
    with served(kb) as url:
        text = await told(
            url, mode, {"Kb-Via": "extension", "Kb-Resource-Prefix": "kb+"}
        )
    lines = text.splitlines()
    assert "Skills: skill://kb/lib/_index.md" in lines
    assert "Prompts: kb+prompt://lib/_index.md" in lines
    assert lines[-1] == prefixed(EXTENSION_FOOTER, "kb+")
    assert "kb+kb+" not in text


@pytest.mark.integration
@ERAS
async def test_local_with_nothing_to_say_is_empty(tmp_path, mode):
    kb = KnowledgeBase(make_config(), tmp_path / "cache")
    with served(kb) as url:
        assert await told(url, mode, {"Kb-Via": "local"}) == ""


@pytest.mark.integration
@ERAS
@pytest.mark.parametrize("via", ["mcp", "extension", "local"])
async def test_a_refused_scope_fails_under_every_via(server_url, mode, via):  # noqa: F811
    with pytest.raises(Exception, match="no such library"):
        await told(server_url, mode, {"Kb-Library": "nope", "Kb-Via": via})


@pytest.mark.integration
@ERAS
@pytest.mark.parametrize("via", ["extension", "local"])
async def test_via_follows_a_refresh(tmp_path, mode, via):
    root = tmp_path / "market"
    _market(root, "One.", "alpha")
    kb = KnowledgeBase(_library_config(root), tmp_path / "cache")
    headers = {"Kb-Via": via}
    with served(kb) as url:
        assert "One." in await told(url, mode, headers)
        _market(root, "Two.", "alpha")
        kb.refresh(force=True)
        text = await told(url, mode, headers)
    assert "Two." in text
    assert "One." not in text


@pytest.mark.integration
@pytest.mark.parametrize(
    ("via", "listed"), [("extension", ["lib_hello", "lib_top"]), ("local", [])]
)
async def test_a_plugin_prompt_gets_under_every_via(tmp_path, via, listed):  # PRM-64
    kb = KnowledgeBase(_three(tmp_path), tmp_path / "cache")
    with served(kb) as url:
        async with _via_client(url, "default", {"Kb-Via": via}) as client:
            assert sorted(p.name for p in await client.list_prompts()) == listed
            got = await client.get_prompt("lib_top")
    assert "Body." in got.messages[0].content.text


# -- the ``mcp`` text, pinned as captured before Via existed -------------------
# (every case but ``declared``, which is newer: a declared extension under the
# default Via is told the names, INS-11)

_DEEP = "Skills: skill://deepsource/_index.md\nPrompts: prompt://deepsource/deepsource-prompts/_index.md"
_FLAT = "Skills: skill://flatsource/_index.md\nPrompts: prompt://flatsource/flatsource-prompts/_index.md"
_FLAT_PROMPTS = "Prompts: prompt://flatsource/flatsource-prompts/_index.md"

# case -> (query, headers, extension declared, expected text)
MCP_TEXTS = {
    "unscoped": (
        "",
        {},
        False,
        f"[deepsource]\n{_DEEP}\n\n[flatsource]\n{_FLAT}\n\n" + RES_FOOTER,
    ),
    "flatsource": (
        "",
        {"Kb-Library": "flatsource"},
        False,
        f"Skills (skill://flatsource/_index.md): alpha, beta\n{_FLAT_PROMPTS}\n\n"
        + RES_FOOTER,
    ),
    "deepsource": (
        "",
        {"Kb-Library": "deepsource"},
        False,
        "Skills (skill://deepsource/_index.md): plugin-a/gamma, plugin-b/delta\n"
        "Prompts: prompt://deepsource/deepsource-prompts/_index.md\n\n" + RES_FOOTER,
    ),
    "tag": (
        "",
        {"Kb-Tag": "flat"},
        False,
        "Skills (skill://flatsource/_index.md): alpha, beta\n\n" + RES_FOOTER,
    ),
    "tags": (
        "?tag=flat&tag=deep",
        {},
        False,
        "[deepsource]\nSkills: skill://deepsource/_index.md\n\n"
        "[flatsource]\nSkills: skill://flatsource/_index.md\n\n" + RES_FOOTER,
    ),
    "resources-off": (
        "",
        {"X-MCP-Resources": "off"},
        False,
        f"[deepsource]\n{_DEEP}\n\n[flatsource]\n{_FLAT}\n\n" + TOOLS_FOOTER,
    ),
    "declared": (
        "",
        {"Kb-Library": "flatsource"},
        True,
        "Skills (skill://flatsource/_index.md): alpha, beta\n"
        + _FLAT_PROMPTS
        + "\n\n"
        + RES_FOOTER,
    ),
}

MCP_WAYS = {
    "as-is": ({}, None),
    "via-mcp": ({"Kb-Via": "mcp"}, None),
    "prefixed": ({"Kb-Resource-Prefix": "kb+"}, "kb+"),
}


@pytest.mark.integration
@ERAS
@pytest.mark.parametrize("way", MCP_WAYS)
@pytest.mark.parametrize("case", MCP_TEXTS)
async def test_mcp_text_is_unchanged(server_url, mode, case, way):  # noqa: F811
    query, headers, extension, expected = MCP_TEXTS[case]
    extra, prefix = MCP_WAYS[way]
    text = await told(
        server_url + query, mode, {**headers, **extra}, extension=extension
    )
    assert text == (prefixed(expected, prefix) if prefix else expected)


@pytest.mark.unit
def test_the_extension_footer_names_no_view():
    assert EXTENSION_FOOTER == (
        "Skills arrive through the Skills extension; each reads at "
        "skill://<library>/<path>/SKILL.md, and its entry lists the files it ships."
    )
    assert "_manifest" not in EXTENSION_FOOTER
    assert "_manifest" in footer(resources=True)


# -- the cut line (INS-24) ----------------------------------------------------


@pytest.mark.unit
@pytest.mark.parametrize(
    ("via", "closing"), [("mcp", RES_FOOTER), ("extension", EXTENSION_FOOTER)]
)
def test_a_cut_adds_its_line_before_the_footer(tmp_path, via, closing):
    a, b = LibraryText("a", "A."), LibraryText("b", "B.")
    cat = _catalogue(tmp_path, {a: ["x"], b: ["y"]})
    out = _build(cat, via=via, skills=(3, 1))
    assert out.endswith("Skills: skill://b/_index.md\n\n" + CUT + "\n\n" + closing)


@pytest.mark.unit
def test_no_count_or_no_cut_writes_no_line(tmp_path):
    cat = _catalogue(tmp_path, {LibraryText("a"): ["x"]})
    assert _build(cat, skills=None) == _build(cat) == _build(cat, skills=(4, 0))
    assert "skills are listed" not in _build(cat, resources=False, skills=(4, 0))


@pytest.mark.unit
def test_local_never_writes_the_line(tmp_path):
    cat = _catalogue(tmp_path, {LibraryText("a", "A."): ["x"]})
    assert _build(cat, via="local", skills=(3, 1)) == "A."


@pytest.mark.unit
def test_the_hook_passes_kubed_mcps_count(tmp_path):
    cat = _catalogue(tmp_path, {LibraryText("a", "A."): ["x"]})
    fn = ScopedInstructions(
        lambda: SimpleNamespace(catalogue=cat, folders=lambda s: {}), list
    )
    counted = _resolved(skills=SimpleNamespace(listed=3, cut=1))
    assert fn(counted).endswith(CUT + "\n\n" + RES_FOOTER)
    assert "skills are listed" not in fn(_resolved(skills=None))


@pytest.mark.unit
def test_a_failing_build_with_a_count_answers_the_bare_footer(monkeypatch):
    def boom(*args, **kwargs):
        raise RuntimeError("broke")

    monkeypatch.setattr("kubed.mcp_kb.mcp.instructions.build_instructions", boom)
    fn = ScopedInstructions(
        lambda: SimpleNamespace(catalogue=None, folders=lambda s: {}), list
    )
    got = fn(_resolved(skills=SimpleNamespace(listed=3, cut=1)))
    assert got == RES_FOOTER


@pytest.mark.integration
@ERAS
@pytest.mark.parametrize(
    ("headers", "line", "prefixed"),
    [
        ({"Kb-Max": "3"}, CUT, False),
        ({"Kb-Max": "3", "Kb-Via": "extension"}, CUT, False),
        (
            {"Kb-Max": "3", "Kb-Resource-Prefix": "kb+"},
            CUT,
            True,
        ),  # same text, prefixed
        (
            {"Kb-Library": "flatsource", "Kb-Max": "1"},
            "1 of 2 skills are listed; every skill reads through its library's _index.md.",
            False,
        ),
    ],
)
async def test_the_cut_line_is_told_on_connect(
    server_url,  # noqa: F811
    mode,
    headers,
    line,
    prefixed,
):
    text = await told(server_url, mode, headers)
    assert text.split("\n\n")[-2] == line
    assert ("skill://kb/" in text.split("\n\n")[-1]) is prefixed


@pytest.mark.integration
@ERAS
@pytest.mark.parametrize(
    "headers", [{}, {"Kb-Max": "4"}, {"Kb-Max": "3", "Kb-Via": "local"}]
)
async def test_a_max_that_cuts_nothing_writes_no_line(server_url, mode, headers):  # noqa: F811
    assert "skills are listed" not in await told(server_url, mode, headers)
