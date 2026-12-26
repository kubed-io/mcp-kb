"""A plugin read the way Claude Code reads it: config, manifest and entry merged.

One ``plugin.json`` has to mean the same here as in Claude Code for the kinds
this server serves (PLG-20 to PLG-27, LIB-30 to LIB-33). Each test builds a
small tree on disk, serves it through a real ``KnowledgeBase`` and reads the
answer back out of what it serves and its ``status``, which is ``/health``.
"""

import json
import logging
import re
from pathlib import Path

import pytest
from fastmcp import Client

from kubed.mcp_kb import KnowledgeBase
from kubed.mcp_kb.catalogue.snapshot import effective_globs
from kubed.mcp_kb.config import Config
from kubed.mcp_kb.mcp.skills import _frontmatter
from tests.conftest import DEEP_YAML, commit_all, ext_request, server_of

pytestmark = pytest.mark.unit

IGNORED = 'Default {0}/ folder is ignored because the manifest sets "{0}"'
COMMANDS_NOTE = IGNORED.format("commands")
AGENTS_NOTE = IGNORED.format("agents")

# grafana/skills' shape: seven entries on the repository root, each naming its
# own skills, and `skills/template` named by none of them.
GRAFANA_SKILLS = {
    "grafana-lgtm": [
        "./skills/grafana-lgtm/loki",
        "./skills/grafana-lgtm/tempo",
        "./skills/grafana-lgtm/mimir",
    ],
    "grafana-dashboards": ["./skills/grafana-dashboards/panels"],
    "grafana-alerting": ["./skills/grafana-alerting/rules"],
    "grafana-k6": ["./skills/grafana-k6/load"],
    "grafana-oncall": ["./skills/grafana-oncall/schedules"],
    "grafana-faro": ["./skills/grafana-faro/sessions"],
    "grafana-plugins": ["./skills/grafana-plugins/scaffold"],
}

PENPOT_COMMANDS = (
    "brief",
    "audit",
    "tokens",
    "handoff",
    "components",
    "layout",
    "export",
    "review",
)


def _write(root: Path, rel: str, text: str) -> None:
    path = root / rel
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text)


def _skill(root: Path, rel: str) -> None:
    name = rel.rstrip("/").rsplit("/", 1)[-1]
    _write(root, f"{rel}/SKILL.md", f"---\nname: {name}\ndescription: {name}.\n---\n")


def _command(root: Path, rel: str) -> None:
    _write(root, rel, "---\ndescription: A command.\n---\nDo $ARGUMENTS.\n")


def _manifest(root: Path, **fields) -> None:
    _write(root, ".claude-plugin/plugin.json", json.dumps(fields))


def _catalog(root: Path, *entries: dict) -> None:
    _write(
        root,
        ".claude-plugin/marketplace.json",
        json.dumps({"name": "market", "plugins": list(entries)}),
    )


def grafana_root(tmp_path: Path) -> Path:
    root = tmp_path / "grafana"
    for skills in GRAFANA_SKILLS.values():
        for rel in skills:
            _skill(root, rel.removeprefix("./"))
    _skill(root, "template")  # grafana/skills' scaffolding, at its root
    _catalog(
        root,
        *(
            {"name": name, "source": "./", "category": "grafana", "skills": skills}
            for name, skills in GRAFANA_SKILLS.items()
        ),
    )
    return root


def penpot_root(tmp_path: Path) -> Path:
    root = tmp_path / "penpot"
    for name in PENPOT_COMMANDS:
        _command(root, f"prompts/{name}.md")
    _write(root, "prompts/README.md", "# The prompts\n\nRead me.\n")
    _manifest(
        root,
        name="penpot",
        commands=[f"./prompts/{name}.md" for name in PENPOT_COMMANDS],
    )
    _catalog(root, {"name": "penpot", "source": "./", "category": "design"})
    return root


def _marketplace(tmp_path: Path, root: Path, name: str = "lib") -> KnowledgeBase:
    config = Config.model_validate(
        {
            "marketplaces": [{"name": name, "source": f"file://{root}"}],
            "libraries": [{"name": name, "marketplace": name}],
        }
    )
    return KnowledgeBase(config, tmp_path / "cache")


def _config(root: Path, library: str, **fields) -> Config:
    return Config.model_validate(
        {
            "plugins": [{"name": "kit", "source": f"file://{root}", **fields}],
            "libraries": [{"name": library, "plugins": ["kit"]}],
        }
    )


def _declared(
    tmp_path: Path, root: Path, *, library: str = "kit", **fields
) -> KnowledgeBase:
    return KnowledgeBase(_config(root, library, **fields), tmp_path / "cache")


def _prompts(knowledge_base: KnowledgeBase):
    """The prompts served: the plugin layer reads them as the set is published,
    which is also when ``status`` says what it skipped of them."""
    server_of(knowledge_base)
    return knowledge_base.prompts


def _names(knowledge_base: KnowledgeBase) -> list[str]:
    return [prompt.name for prompt in _prompts(knowledge_base)]


def _prompt(knowledge_base: KnowledgeBase, name: str):
    return next(p for p in _prompts(knowledge_base) if p.name == name)


def _served(knowledge_base: KnowledgeBase) -> set[str]:
    return {skill.name for skill in knowledge_base.index.visible()}


def test_a_manifest_skills_list_adds_to_the_conventions(tmp_path):
    root = tmp_path / "kit"
    _skill(root, "skills/a")
    _skill(root, "extra/b")
    _manifest(root, name="kit", skills=["./extra"])

    assert _served(_declared(tmp_path, root)) == {"a", "b"}


@pytest.mark.parametrize("where", ["./", "."])
def test_a_root_skills_path_in_a_manifest_is_the_plugin_root(tmp_path, where):
    root = tmp_path / "kit"
    _skill(root, "a")
    _manifest(root, name="kit", skills=[where])

    knowledge_base = _declared(tmp_path, root)

    assert knowledge_base.status["plugins"]["kit"]["status"] == "ok"
    assert _served(knowledge_base) == {"a"}


def test_a_root_skills_path_in_a_root_entry_is_the_plugin_root(tmp_path):
    root = tmp_path / "market"
    _skill(root, "a")
    _catalog(root, {"name": "kit", "source": "./", "skills": ["./"]})

    knowledge_base = _marketplace(tmp_path, root)

    assert knowledge_base.status["plugins"]["kit@lib"]["status"] == "ok"
    assert _served(knowledge_base) == {"a"}


def test_seven_root_entries_each_serve_their_own_skills(tmp_path):
    knowledge_base = _marketplace(tmp_path, grafana_root(tmp_path), "grafana")

    plugins = knowledge_base.status["plugins"]
    assert {pid: p["status"] for pid, p in plugins.items()} == {
        f"{name}@grafana": "ok" for name in GRAFANA_SKILLS
    }
    assert "conflicts" not in knowledge_base.status["libraries"]["grafana"]
    for name, skills in GRAFANA_SKILLS.items():
        assert plugins[f"{name}@grafana"]["skills"] == len(skills), name
    assert "template" not in _served(knowledge_base)


def test_commands_replace_the_conventions_and_note_the_folder(tmp_path):
    root = tmp_path / "kit"
    _command(root, "cmds/one.md")
    _command(root, "commands/two.md")
    _command(root, "prompts/three.md")
    _manifest(root, name="kit", commands=["./cmds/one.md"])

    knowledge_base = _declared(tmp_path, root)

    assert [p.name for p in _prompts(knowledge_base)] == ["kit_one"]
    assert knowledge_base.status["plugins"]["kit"]["notes"] == [COMMANDS_NOTE]


def test_no_note_when_the_replaced_folder_is_not_there(tmp_path):
    root = tmp_path / "kit"
    _command(root, "cmds/one.md")
    _manifest(root, name="kit", commands=["./cmds/one.md"])

    knowledge_base = _declared(tmp_path, root)

    assert "notes" not in knowledge_base.status["plugins"]["kit"]


def test_the_plugin_root_as_commands_reads_the_folder_and_earns_no_note(tmp_path):
    root = tmp_path / "kit"
    _command(root, "commands/two.md")
    _manifest(root, name="kit", commands=["./"])

    knowledge_base = _declared(tmp_path, root, library="lib")

    assert _names(knowledge_base) == ["lib_two"]
    assert "notes" not in knowledge_base.status["plugins"]["kit"]


def test_commands_in_subfolders_carry_their_folders(tmp_path):
    root = tmp_path / "kit"
    _command(root, "commands/db/migrate.md")
    _command(root, "commands/top.md")

    knowledge_base = _declared(tmp_path, root, library="lib")

    assert sorted(_names(knowledge_base)) == ["lib_db_migrate", "lib_top"]
    assert {p.dialect for p in _prompts(knowledge_base)} == {"claude"}


def test_a_declared_commands_directory_reads_its_subfolders(tmp_path):
    root = tmp_path / "kit"
    _command(root, "cmds/a/b.md")
    _manifest(root, name="kit", commands="./cmds")

    knowledge_base = _declared(tmp_path, root, library="lib")

    assert _names(knowledge_base) == ["lib_a_b"]


def test_the_prompts_convention_still_names_by_stem(tmp_path):
    root = tmp_path / "kit"
    _command(root, "prompts/sub/debug.md")
    _command(root, "prompts/debug.md")

    knowledge_base = _declared(tmp_path, root, library="lib")

    assert _names(knowledge_base) == ["lib_debug"]
    assert _prompt(knowledge_base, "lib_debug").path.name == "debug.md"
    assert knowledge_base.status["plugins"]["kit"]["skipped"] == [
        {
            "path": "prompts/sub/debug.md",
            "reason": "prompt lib_debug is already served by prompts/debug.md",
        }
    ]


def test_a_name_clash_is_on_the_name_not_the_stem(tmp_path):
    root = tmp_path / "kit"
    _command(root, "commands/a/x.md")
    _command(root, "commands/b/x.md")

    knowledge_base = _declared(tmp_path, root, library="lib")

    assert sorted(_names(knowledge_base)) == ["lib_a_x", "lib_b_x"]
    assert "skipped" not in knowledge_base.status["plugins"]["kit"]


def test_penpot_still_serves_its_eight_commands(tmp_path):
    knowledge_base = _marketplace(tmp_path, penpot_root(tmp_path), "penpot")

    assert knowledge_base.status["libraries"]["penpot"]["prompts"] == 8
    assert not any(p.path.name == "README.md" for p in _prompts(knowledge_base))
    assert {p.dialect for p in _prompts(knowledge_base)} == {"claude"}


def test_an_entry_appends_to_its_manifest(tmp_path):
    root = tmp_path / "market"
    _skill(root, "plug/a")
    _skill(root, "plug/b")
    _skill(root, "plug/skills/c")
    _manifest(root / "plug", name="plug", skills=["./a"])
    _catalog(root, {"name": "plug", "source": "./plug", "skills": ["./b"]})

    assert _served(_marketplace(tmp_path, root)) == {"a", "b", "c"}


@pytest.mark.parametrize("key", ["hooks", "outputStyles"])
def test_strict_false_beside_a_manifest_that_names_components_fails(tmp_path, key):
    root = tmp_path / "market"
    _skill(root, "plug/skills/c")
    _manifest(root / "plug", name="plug")
    _catalog(
        root, {"name": "plug", "source": "./plug", "strict": False, key: "./x.json"}
    )

    status = _marketplace(tmp_path, root).status["plugins"]["plug@lib"]

    assert status["status"] == "failed"
    assert status["error"] == "conflicting manifests"


def test_strict_false_naming_no_component_is_ordinary(tmp_path):
    root = tmp_path / "market"
    _skill(root, "plug/skills/c")
    _manifest(root / "plug", name="plug")
    _catalog(root, {"name": "plug", "source": "./plug", "strict": False})

    knowledge_base = _marketplace(tmp_path, root)

    assert knowledge_base.status["plugins"]["plug@lib"]["status"] == "ok"
    assert _served(knowledge_base) == {"c"}


def test_strict_false_without_a_manifest_is_the_manifest(tmp_path):
    root = tmp_path / "market"
    _skill(root, "plug/b")
    _skill(root, "plug/skills/c")
    _catalog(
        root, {"name": "plug", "source": "./plug", "strict": False, "skills": ["./b"]}
    )

    knowledge_base = _marketplace(tmp_path, root)

    assert knowledge_base.status["plugins"]["plug@lib"]["status"] == "ok"
    assert _served(knowledge_base) == {"b", "c"}


def test_a_declared_plugins_skills_add_to_its_manifests_and_the_scan(tmp_path):
    root = tmp_path / "kit"
    _skill(root, "x/one")
    _skill(root, "y/two")
    _skill(root, "skills/three")
    _skill(root, "z/four")
    _manifest(root, name="kit", skills=["./y"])

    served = _served(_declared(tmp_path, root, skills=["./x"]))

    assert served == {"one", "two", "three"}


def test_claude_format(tmp_path):
    bare = tmp_path / "bare"
    _skill(bare, "skills/a")
    assert not _declared(tmp_path / "1", bare)._plugins[0].claude_format

    manifested = tmp_path / "manifested"
    _skill(manifested, "skills/a")
    _manifest(manifested, name="kit")
    assert _declared(tmp_path / "2", manifested)._plugins[0].claude_format

    market = tmp_path / "market"
    _skill(market, "plug/skills/a")
    _catalog(market, {"name": "plug", "source": "./plug"})
    assert _marketplace(tmp_path / "3", market)._plugins[0].claude_format


def test_servers_are_names_from_every_place(tmp_path):
    inline = tmp_path / "inline"
    _skill(inline, "skills/a")
    _write(inline, ".mcp.json", json.dumps({"mcpServers": {"b": {}, "a": {}}}))
    _manifest(inline, name="kit", mcpServers={"c": {}, "a": {}})
    assert _declared(tmp_path / "1", inline)._plugins[0].servers == ("a", "b", "c")

    filed = tmp_path / "filed"
    _skill(filed, "skills/a")
    _write(filed, ".mcp.json", json.dumps({"z": {"command": "x"}}))
    _write(filed, "servers.json", json.dumps({"mcpServers": {"y": {}}}))
    _manifest(filed, name="kit", mcpServers="./servers.json")
    assert _declared(tmp_path / "2", filed)._plugins[0].servers == ("y", "z")


def test_an_entrys_servers_do_not_apply_beside_a_manifest(tmp_path):
    """Claude Code: with a plugin.json, an entry's ``mcpServers`` don't apply."""
    root = tmp_path / "market"
    _skill(root, "plug/skills/a")
    _manifest(root / "plug", name="plug", mcpServers={"b": {}})
    _catalog(root, {"name": "plug", "source": "./plug", "mcpServers": {"a": {}}})

    assert _marketplace(tmp_path, root)._plugins[0].servers == ("b",)


def test_an_entrys_servers_count_without_a_manifest(tmp_path):
    root = tmp_path / "market"
    _skill(root, "plug/skills/a")
    _write(root, "plug/.mcp.json", json.dumps({"mcpServers": {"c": {}}}))
    _catalog(root, {"name": "plug", "source": "./plug", "mcpServers": {"a": {}}})

    assert _marketplace(tmp_path, root)._plugins[0].servers == ("a", "c")


def test_an_unparsable_mcp_json_is_a_note_and_nothing_else(tmp_path):
    root = tmp_path / "kit"
    _skill(root, "skills/a")
    _write(root, ".mcp.json", "{not json")
    _manifest(root, name="kit", mcpServers={"c": {}})

    knowledge_base = _declared(tmp_path, root)
    server_of(knowledge_base)
    status = knowledge_base.status["plugins"]["kit"]

    assert status["status"] == "ok"
    assert _served(knowledge_base) == {"a"}
    assert knowledge_base._plugins[0].servers == ("c",)
    assert len(status["notes"]) == 1
    assert ".mcp.json" in status["notes"][0]
    assert str(tmp_path) not in status["notes"][0]


def test_a_manifest_note_reaches_health_without_a_cache_path(tmp_path):
    root = tmp_path / "kit"
    _skill(root, "skills/a")
    _manifest(root, name="kit", skills=["extra", "../away"])

    notes = _declared(tmp_path, root).status["plugins"]["kit"]["notes"]

    assert notes == [
        "skills path 'extra' does not start with ./",
        "skills path '../away' leaves the plugin root",
    ]


def test_a_note_is_logged_once(tmp_path, caplog):
    root = tmp_path / "kit"
    _skill(root, "skills/a")
    _manifest(root, name="kit", skills=["extra"])

    with caplog.at_level(logging.WARNING, logger="kubed.mcp_kb.catalogue.snapshot"):
        knowledge_base = _declared(tmp_path, root)
        knowledge_base.refresh(force=True)

    messages = [record.getMessage() for record in caplog.records]
    said = [message for message in messages if "does not start" in message]
    assert said == ["plugin kit: skills path 'extra' does not start with ./"]


@pytest.mark.parametrize(
    "text", ["[" * 200000, '{"a": ' + "1" * 5000 + "}"], ids=["deep", "long-int"]
)
def test_an_mcp_json_too_deep_or_too_long_to_parse_is_a_note(tmp_path, text):
    root = tmp_path / "kit"
    _skill(root, "skills/a")
    _write(root, ".mcp.json", text)

    knowledge_base = _declared(tmp_path, root)
    server_of(knowledge_base)
    status = knowledge_base.status["plugins"]["kit"]

    assert status["status"] == "ok"
    assert _served(knowledge_base) == {"a"}
    assert status["notes"] == [".mcp.json is not a JSON object of MCP servers"]


def test_a_manifest_too_deep_to_parse_fails_the_plugin_and_quotes_nothing(
    tmp_path, monkeypatch
):
    _parser_out_of_stack(monkeypatch)
    root = tmp_path / "kit"
    _skill(root, "skills/a")
    _write(root, ".claude-plugin/plugin.json", "[" * 200000)

    knowledge_base = _declared(tmp_path, root)
    server_of(knowledge_base)
    status = knowledge_base.status["plugins"]["kit"]

    assert status["status"] == "failed"
    assert status["error"] == ".claude-plugin/plugin.json is nested too deeply to read"
    assert _served(knowledge_base) == set()


def test_an_object_map_serves_no_prompt_and_still_replaces_the_conventions(tmp_path):
    root = tmp_path / "kit"
    _skill(root, "skills/a")
    _command(root, "prompts/x.md")
    _manifest(root, name="kit", commands={"brief": {"content": "Hi."}})

    knowledge_base = _declared(tmp_path, root)

    assert _prompts(knowledge_base) == ()
    assert knowledge_base.status["plugins"]["kit"]["notes"] == [
        "commands object map is not served"
    ]


def test_a_bare_declared_plugin_has_no_agents(tmp_path):
    root = tmp_path / "kit"
    _skill(root, "skills/a")
    _write(root, "agents/helper.md", "---\nname: helper\n---\nHelp.\n")

    knowledge_base = _declared(tmp_path, root)

    assert effective_globs(knowledge_base._plugins[0], root).agents == ()


def test_a_manifest_agents_list_notes_the_folder(tmp_path):
    root = tmp_path / "kit"
    _skill(root, "skills/a")
    _write(root, "agents/helper.md", "---\nname: helper\n---\nHelp.\n")
    _write(root, "more/other.md", "---\nname: other\n---\nOther.\n")
    _manifest(root, name="kit", agents=["./more/other.md"])

    knowledge_base = _declared(tmp_path, root)

    assert effective_globs(knowledge_base._plugins[0], root).agents == (
        "more/other.md",
    )
    assert knowledge_base.status["plugins"]["kit"]["notes"] == [AGENTS_NOTE]


def test_a_listed_agent_is_a_path_not_a_glob(tmp_path):
    root = tmp_path / "kit"
    _skill(root, "skills/a")
    _write(root, "agents/[draft].md", "---\nname: draft\ndescription: D.\n---\nGo.\n")
    _write(root, "agents/d.md", "---\nname: d\ndescription: D.\n---\nGo.\n")
    _write(root, "agents/x.md", "---\nname: x\ndescription: X.\n---\nGo.\n")
    _manifest(root, name="kit", agents=["./agents/[draft].md", "./agents/*.md"])

    knowledge_base = _declared(tmp_path, root)
    server_of(knowledge_base)

    cards = knowledge_base.snapshot.agents
    assert [card.name for card in cards] == ["kit_draft"]
    assert knowledge_base.status["plugins"]["kit"]["notes"] == [
        "agents entry 'agents/*.md' is not in the plugin"
    ]


def test_a_listed_agent_in_a_dot_folder_is_served_and_one_outside_is_not(tmp_path):
    outside = tmp_path / "elsewhere.md"
    outside.write_text("---\nname: out\ndescription: O.\n---\nGo.\n")
    root = tmp_path / "kit"
    _skill(root, "skills/a")
    _write(root, ".private/wip.md", "---\nname: wip\ndescription: W.\n---\nGo.\n")
    (root / "agents").mkdir()
    (root / "agents/out.md").symlink_to(outside)
    _manifest(root, name="kit", agents=["./.private/wip.md", "./agents/out.md"])

    knowledge_base = _declared(tmp_path, root)
    server_of(knowledge_base)

    cards = knowledge_base.snapshot.agents
    assert [card.name for card in cards] == ["kit_wip"]
    assert knowledge_base.status["plugins"]["kit"]["notes"] == [
        "agents entry 'agents/out.md' is not in the plugin"
    ]


async def test_a_listed_agent_linked_out_of_the_root_is_not_served(tmp_path):
    outside = tmp_path / "elsewhere.md"
    outside.write_text("---\nname: out\ndescription: O.\n---\nGo.\n")
    root = tmp_path / "kit"
    _skill(root, "skills/a")
    _write(root, "agents/in.md", "---\nname: in\ndescription: I.\n---\nGo.\n")
    (root / "agents/out.md").symlink_to(outside)
    _manifest(root, name="kit", agents=["./agents/in.md", "./agents/out.md"])
    knowledge_base = _declared(tmp_path, root)

    async with Client(server_of(knowledge_base)) as client:
        listing = await ext_request(client, "agents/list")

    assert [agent["name"] for agent in listing["agents"]] == ["kit_in"]
    assert len(knowledge_base.snapshot.agents) == 1


def test_kb_reads_no_agent_file_linked_out_of_the_root(tmp_path):
    # kb's own guard, whatever the plugin layer lists: agent_meta raising on
    # a file kb cannot read is kb's veto (PLUG-73).
    outside = tmp_path / "elsewhere.md"
    outside.write_text("---\nname: out\ndescription: O.\n---\nGo.\n")
    root = tmp_path / "kit"
    (root / "agents").mkdir(parents=True)
    (root / "agents/out.md").symlink_to(outside)
    (root / "agents/dir.md").mkdir()
    _write(root, "agents/in.md", "---\nname: in\ndescription: I.\n---\nGo.\n")

    for path in ("agents/out.md", "agents/dir.md", "../elsewhere.md"):
        with pytest.raises(
            ValueError, match=f"kb cannot read agent file {re.escape(path)}"
        ):
            _frontmatter(root, path)
    assert _frontmatter(root, "agents/in.md") == {"name": "in", "description": "I."}


def test_kb_names_the_reason_an_agent_file_it_reads_does_not_parse(tmp_path):
    # AGT-6: the layer's own reason, for a file that changed after it read it.
    root = tmp_path / "kit"
    _write(root, "agents/bad.md", "---\nname: a:b\ndescription: d\n---\nGo.\n")
    (root / "agents/latin.md").write_bytes(b"---\nname: l\ndescription: caf\xe9\n---\n")

    with pytest.raises(ValueError) as bad:
        _frontmatter(root, "agents/bad.md")
    assert str(bad.value) == (
        "agent file agents/bad.md: agent name 'a:b' is not a usable name"
    )
    with pytest.raises(ValueError) as latin:
        _frontmatter(root, "agents/latin.md")
    assert str(latin.value) == "kb cannot read agent file agents/latin.md"


LISTED_COMMANDS = [
    "./cmds/[draft].md",
    "./stars/*.md",
    "./.private/secret.md",
    "./more",
    "./v[1]",
]


def listed_commands_root(root: Path) -> Path:
    """The tree Dr K checked Claude Code 2.1.317 against, for #56."""
    for rel in (
        "cmds/[draft].md",
        "cmds/d.md",
        "stars/a.md",
        ".private/secret.md",
        "more/m.md",
        "more/.h/hid.md",
        "v[1]/go.md",
        "v1/no.md",
    ):
        _command(root, rel)
    _skill(root, "skills/s")
    return root


def test_a_listed_command_is_a_path_not_a_glob(tmp_path):
    root = listed_commands_root(tmp_path / "kit")
    _manifest(root, name="kit", commands=LISTED_COMMANDS)

    knowledge_base = _declared(tmp_path, root)

    assert sorted(_names(knowledge_base)) == [
        "kit_[draft]",
        "kit_go",
        "kit_m",
        "kit_secret",
    ]
    assert {p.dialect for p in _prompts(knowledge_base)} == {"claude"}
    assert knowledge_base.status["plugins"]["kit"]["notes"] == [
        "commands entry 'stars/*.md' is not in the plugin"
    ]


def test_an_entrys_listed_command_is_a_path_not_a_glob(tmp_path):
    root = listed_commands_root(tmp_path / "market")
    _catalog(root, {"name": "kit", "source": "./", "commands": LISTED_COMMANDS})

    knowledge_base = _marketplace(tmp_path, root)

    assert sorted(_names(knowledge_base)) == [
        "lib_[draft]",
        "lib_go",
        "lib_m",
        "lib_secret",
    ]
    assert {p.dialect for p in _prompts(knowledge_base)} == {"claude"}
    assert knowledge_base.status["plugins"]["kit@lib"]["notes"] == [
        "commands entry 'stars/*.md' is not in the plugin"
    ]


def test_a_config_prompts_glob_is_still_a_glob(tmp_path):
    root = listed_commands_root(tmp_path / "kit")
    _manifest(root, name="kit", commands=LISTED_COMMANDS)

    knowledge_base = _declared(tmp_path, root, prompts=["cmds/*.md"])

    assert sorted(_names(knowledge_base)) == ["kit_[draft]", "kit_d"]


def test_a_listed_command_python_refuses_as_a_glob_is_served(tmp_path, monkeypatch):
    _glob_as_on_3_11(monkeypatch)
    root = tmp_path / "kit"
    _skill(root, "skills/a")
    _command(root, "cmds/a**b.md")
    _manifest(root, name="kit", commands=["./cmds/a**b.md"])

    knowledge_base = _declared(tmp_path, root)

    assert _names(knowledge_base) == ["kit_a**b"]
    assert "notes" not in knowledge_base.status["plugins"]["kit"]


def test_a_listed_command_outside_the_plugin_or_a_folder_is_noted(tmp_path):
    outside = tmp_path / "elsewhere.md"
    outside.write_text("---\ndescription: Out.\n---\nGo.\n")
    root = tmp_path / "kit"
    _skill(root, "skills/a")
    (root / "out.md").symlink_to(outside)
    (root / "dir.md").mkdir()
    _manifest(root, name="kit", commands=["./out.md", "./dir.md"])

    knowledge_base = _declared(tmp_path, root)

    assert _names(knowledge_base) == []
    assert knowledge_base.status["plugins"]["kit"]["notes"] == [
        "commands entry 'out.md' is not in the plugin",
        "commands entry 'dir.md' is not in the plugin",
    ]


@pytest.mark.parametrize(
    ("key", "value"),
    [
        ("agents", ["./agents/helper.md"]),
        ("agents", ["./more/other.md", "./agents/helper.md"]),
        ("commands", ["./commands/deploy.md"]),
        ("commands", "./commands/"),
        ("commands", "./"),
    ],
)
def test_a_key_naming_its_default_folder_earns_no_note(tmp_path, key, value):
    # Claude Code: a path inside the folder "names a file in the default
    # folder and produces no warning", and "./commands/" keeps the folder.
    root = tmp_path / "kit"
    _skill(root, "skills/a")
    _command(root, "commands/deploy.md")
    _write(root, "agents/helper.md", "---\nname: helper\n---\nHelp.\n")
    _write(root, "more/other.md", "---\nname: other\n---\nOther.\n")
    _manifest(root, name="kit", **{key: value})

    knowledge_base = _declared(tmp_path, root)

    assert "notes" not in knowledge_base.status["plugins"]["kit"]


# -- fetched content that must not take the server down -------------------------


def _glob_as_on_3_11(monkeypatch) -> None:
    """``Path.glob`` as Python 3.11 and 3.12 have it: a partial ``**`` raises."""
    real = Path.glob

    def glob(self, pattern, *args, **kwargs):
        if any("**" in part and part != "**" for part in str(pattern).split("/")):
            raise ValueError("Invalid pattern: '**' can only be an entire component")
        return real(self, pattern, *args, **kwargs)

    monkeypatch.setattr(Path, "glob", glob)


def _parser_out_of_stack(monkeypatch) -> None:
    """``json.loads`` as a runner with a small stack has it: deep nesting raises.

    Since 3.14 how deep the parser goes depends on the thread's stack size, not
    on the recursion limit, so the same input raises on one runner and parses
    to the end on another. Every other text still goes to the real parser.
    """
    real = json.loads

    def loads(text, *args, **kwargs):
        if isinstance(text, str) and text.startswith("[" * 1000):
            raise RecursionError("maximum recursion depth exceeded")
        return real(text, *args, **kwargs)

    monkeypatch.setattr(json, "loads", loads)


@pytest.mark.parametrize(
    ("key", "paths"),
    [
        ("agents", ["./x**.md", "./agents/good.md"]),
        ("commands", ["./x**.md", "./cmds/ok.md"]),
        ("skills", ["./x**", "./extra"]),
    ],
)
def test_a_component_glob_python_refuses_matches_nothing(
    tmp_path, monkeypatch, key, paths
):
    _glob_as_on_3_11(monkeypatch)
    root = tmp_path / "kit"
    _skill(root, "skills/a")
    _skill(root, "extra/b")
    _command(root, "cmds/ok.md")
    _write(root, "agents/good.md", "---\nname: good\ndescription: Good.\n---\nGo.\n")
    _manifest(root, name="kit", **{key: paths})

    knowledge_base = _declared(tmp_path, root)

    assert knowledge_base.status["plugins"]["kit"]["status"] == "ok"
    assert "a" in _served(knowledge_base)
    if key == "agents":
        server_of(knowledge_base)
        cards = knowledge_base.snapshot.agents
        assert [card.name for card in cards] == ["kit_good"]
    if key == "commands":
        assert _names(knowledge_base) == ["kit_ok"]
    if key == "skills":
        assert _served(knowledge_base) == {"a", "b"}


def test_a_marketplace_too_deep_to_parse_fails_the_library_and_quotes_nothing(
    tmp_path, monkeypatch
):
    _parser_out_of_stack(monkeypatch)
    root = tmp_path / "market"
    _write(root, ".claude-plugin/marketplace.json", "[" * 100000)

    knowledge_base = _marketplace(tmp_path, root)

    library = knowledge_base.status["libraries"]["lib"]
    assert library["error"] == "marketplace lib could not be read"
    market = knowledge_base.status["marketplaces"]["lib"]
    assert market["error"] == "marketplace.json is nested too deeply to read"
    assert knowledge_base._plugins == []


NOT_TEXT_KEY = "---\n1: x\ntrue: y\ndescription: d\n---\nBody $ARGUMENTS\n"
KEY_REASON = "frontmatter has a key that is not a string"


def test_a_prompt_file_with_a_key_that_is_not_text_is_skipped(tmp_path):
    root = tmp_path / "kit"
    _skill(root, "skills/a")
    _write(root, "prompts/bad.md", NOT_TEXT_KEY)
    _command(root, "prompts/ok.md")

    knowledge_base = _declared(tmp_path, root)
    server_of(knowledge_base)
    status = knowledge_base.status["plugins"]["kit"]

    assert status["status"] == "ok"
    assert _names(knowledge_base) == ["kit_ok"]
    assert status["skipped"] == [{"path": "prompts/bad.md", "reason": KEY_REASON}]


def test_a_command_file_with_a_key_that_is_not_text_is_skipped(tmp_path):
    root = tmp_path / "kit"
    _skill(root, "skills/a")
    _write(root, "cmds/bad.md", NOT_TEXT_KEY)
    _command(root, "cmds/ok.md")
    _manifest(root, name="kit", commands=["./cmds/bad.md", "./cmds/ok.md"])

    knowledge_base = _declared(tmp_path, root)
    server_of(knowledge_base)
    status = knowledge_base.status["plugins"]["kit"]

    assert status["status"] == "ok"
    assert _names(knowledge_base) == ["kit_ok"]
    assert status["skipped"] == [{"path": "cmds/bad.md", "reason": KEY_REASON}]


def test_a_skill_with_a_key_that_is_not_text_is_read_as_no_frontmatter(tmp_path):
    root = tmp_path / "kit"
    _skill(root, "skills/a")
    _write(root, "skills/odd/SKILL.md", "---\n1: x\nname: named\n---\nBody.\n")

    knowledge_base = _declared(tmp_path, root)

    assert knowledge_base.status["plugins"]["kit"]["status"] == "ok"
    # As a frontmatter block that does not parse: named by its folder.
    assert _served(knowledge_base) == {"a", "odd"}


DEEP = f"---\nname: named\ndescription: d\nx: {DEEP_YAML}\n---\nBody $ARGUMENTS\n"
DEEP_REASON = "frontmatter is nested too deeply to read"


def test_a_prompt_file_too_deep_to_parse_is_skipped_and_quotes_nothing(
    tmp_path, frontmatter_out_of_stack
):
    root = tmp_path / "kit"
    _skill(root, "skills/a")
    _write(root, "prompts/bad.md", DEEP)
    _command(root, "prompts/ok.md")

    knowledge_base = _declared(tmp_path, root)
    server_of(knowledge_base)
    status = knowledge_base.status["plugins"]["kit"]

    assert status["status"] == "ok"
    assert _names(knowledge_base) == ["kit_ok"]
    assert status["skipped"] == [{"path": "prompts/bad.md", "reason": DEEP_REASON}]


def test_a_prompt_gone_too_deep_under_a_good_index_does_not_stop_a_cold_start(
    tmp_path, frontmatter_out_of_stack
):
    root = tmp_path / "kit"
    _skill(root, "skills/a")
    _command(root, "prompts/bad.md")
    _command(root, "prompts/ok.md")
    config = _config(root, "kit")
    first = KnowledgeBase(config, tmp_path / "cache")
    assert _names(first) == ["kit_bad", "kit_ok"]
    del first
    # The index still lists it; the cold start parses every prompt again.
    _write(root, "prompts/bad.md", DEEP)

    second = KnowledgeBase(config, tmp_path / "cache")

    assert _names(second) == ["kit_ok"]


def test_a_skill_too_deep_to_parse_is_read_as_no_frontmatter(
    tmp_path, frontmatter_out_of_stack
):
    root = tmp_path / "kit"
    _skill(root, "skills/a")
    _write(root, "skills/odd/SKILL.md", DEEP)

    knowledge_base = _declared(tmp_path, root)

    assert knowledge_base.status["plugins"]["kit"]["status"] == "ok"
    # As a frontmatter block that does not parse: named by its folder.
    assert _served(knowledge_base) == {"a", "odd"}


@pytest.mark.parametrize(
    ("rel", "name"),
    [
        ("commands/my db/x.md", "my db_x"),
        ("commands/a\nb/x.md", "a\nb_x"),
        ("commands/zero\u200bwidth/x.md", "zero\u200bwidth_x"),
        ("commands/x@y/x.md", "x@y_x"),
        ("prompts/a b.md", "a b"),
    ],
)
def test_a_prompt_whose_path_is_not_a_usable_name_is_skipped(tmp_path, rel, name):
    root = tmp_path / "kit"
    _skill(root, "skills/a")
    _command(root, rel)
    ok_rel = "commands/db/ok.md" if rel.startswith("commands/") else "prompts/ok.md"
    _command(root, ok_rel)

    knowledge_base = _declared(tmp_path, root, library="lib")
    server_of(knowledge_base)
    status = knowledge_base.status["plugins"]["kit"]

    assert status["status"] == "ok"
    ok = "lib_db_ok" if rel.startswith("commands/") else "lib_ok"
    assert _names(knowledge_base) == [ok]
    assert status["skipped"] == [
        {"path": rel, "reason": f"prompt name {'lib_' + name!r} is not a usable name"}
    ]


def test_a_skip_whose_path_holds_a_newline_is_one_log_line(tmp_path, caplog):
    root = tmp_path / "kit"
    _skill(root, "skills/a")
    _command(root, "commands/a\nb/x.md")

    with caplog.at_level(logging.WARNING, logger="kubed.mcp_kb"):
        server_of(_declared(tmp_path, root))

    lines = [r.getMessage() for r in caplog.records if "skips" in r.getMessage()]
    assert lines == [
        "plugin kit skips 'commands/a\\nb/x.md': "
        "prompt name 'kit_a\\nb_x' is not a usable name"
    ]


# #189: what Claude Code 2.1.341 loads of an entry on a repository with no
# plugin.json, pinned by `sha`: a declared folder is a skill or the skills
# directly in it, and an entry declaring none loads none.
LGTM = ["grafana-lgtm", "loki", "tempo", "mimir", "pyroscope", "alloy"]


@pytest.fixture
def talent(tmp_path: Path) -> KnowledgeBase:
    root = tmp_path / "skills"
    for name in LGTM:
        _skill(root, f"skills/lgtm/{name}")
    _skill(root, "skills/k6/k6-load")
    _skill(root, "skills/k6/k6-browser")
    sha = commit_all(root)
    _skill(root, "skills/lgtm/faro")
    commit_all(root, "a seventh")
    entries = {
        "group": ["./skills/lgtm"],
        "single": ["./skills/lgtm/loki", "./skills/k6/k6-load"],
        "bare": None,
    }
    _catalog(
        tmp_path / "market",
        *(
            {
                "name": name,
                "source": {"source": "url", "url": f"file://{root}", "sha": sha},
                **({} if skills is None else {"skills": skills}),
            }
            for name, skills in entries.items()
        ),
    )
    commit_all(tmp_path / "market")
    config = Config.model_validate(
        {
            "sources": [{"name": "lab", "url": f"git+file://{tmp_path}"}],
            "marketplaces": [{"name": "talent", "source": "lab://market"}],
            "libraries": [
                {"name": "talent", "plugins": [f"{name}@talent" for name in entries]}
            ],
        }
    )
    return KnowledgeBase(config, tmp_path / "cache")


def _of(knowledge_base: KnowledgeBase, entry: str) -> set[str]:
    return {
        skill.name
        for skill in knowledge_base.index.visible()
        if skill.plugin == f"{entry}@talent"
    }


def test_an_entry_naming_a_group_folder_serves_every_skill_in_it(talent):
    assert _of(talent, "group") == {
        "grafana-lgtm",
        "loki",
        "tempo",
        "mimir",
        "pyroscope",
        "alloy",
    }


def test_an_entry_naming_single_skills_serves_only_those(talent):
    assert _of(talent, "single") == {"loki", "k6-load"}


def test_an_entry_naming_no_skills_serves_none(talent):
    assert _of(talent, "bare") == set()
    assert talent.status["plugins"]["bare@talent"]["status"] == "ok"
