"""Two plugins of one library with a prompt of one name: both serve (PRM-44).

The first plugin in the library's order keeps the name and a later one's prompt
is ``<name>@<plugin>``, as an agent's is. The plugin layer decides it, so kb has to
know the prompt it read under the name the layer serves: in its counts, on
``/health``, in the log, and in the check before a live re-read.
"""

from __future__ import annotations

import json
import logging

import pytest
from fastmcp import Client
from kubed.mcp.protocol import MCPError

from kubed.mcp_kb import KnowledgeBase
from kubed.mcp_kb.config import Config
from tests.conftest import http_client, serve_http, server_of
from tests.test_openapi import validate
from tests.test_plugin_serving import _write
from tests.test_skipped import _health

pytestmark = pytest.mark.unit

AGENT = "---\nname: {name}\ndescription: Helps.\n---\nHelp.\n"
SKILL = "---\nname: s\ndescription: S.\n---\nS.\n"


def _command(body, extra=""):
    return f"---\ndescription: D.\n{extra}---\n{body}\n"


def _marketplace(root, trees, needs=None):
    """A marketplace of the plugins ``trees``, each ``{path: text}``, ``needs`` the
    dependencies each one's manifest names."""
    for name, files in trees.items():
        manifest = {"name": name, "dependencies": (needs or {}).get(name, [])}
        files = {".claude-plugin/plugin.json": json.dumps(manifest), **files}
        _write(root / name, files)
    entries = [{"name": name, "source": f"./{name}"} for name in trees]
    listing = json.dumps({"name": root.name, "plugins": entries})
    _write(root, {".claude-plugin/marketplace.json": listing})
    return {"name": root.name, "source": f"file://{root}"}


def _kb(tmp_path, markets, libraries):
    config = {
        "marketplaces": markets,
        "libraries": [{"name": n, "plugins": p} for n, p in libraries.items()],
    }
    return KnowledgeBase(Config.model_validate(config), tmp_path / "cache")


async def _names(kb):
    async with Client(server_of(kb)) as client:
        return sorted(p.name for p in await client.list_prompts())


async def test_a_clash_with_a_dependency_serves_both_in_full(tmp_path):
    """The library names one plugin, and the one it depends on has a prompt of the
    same name: nothing is refused."""
    first = {"skills/s/SKILL.md": SKILL, "commands/review.md": _command("First.")}
    second = {
        "skills/s/SKILL.md": SKILL,
        "agents/a.md": AGENT.format(name="a"),
        "commands/review.md": _command("Second."),
        "commands/draw.md": _command("Draw."),
    }
    market = _marketplace(
        tmp_path / "m", {"kit": first, "pad": second}, {"kit": ["pad"]}
    )
    kb = _kb(tmp_path, [market], {"lib": ["kit@m"]})
    health = await _health(kb)

    assert await _names(kb) == ["lib_draw", "lib_review", "lib_review@pad"]
    assert sorted(p.name for p in kb.prompts) == await _names(kb)
    library = health["libraries"]["lib"]
    assert library["dependencies"] == {"pad@m": ["kit@m"]}
    assert library["plugins"] == ["kit@m", "pad@m"]
    assert "conflicts" not in library and "unserved" not in library
    assert library["renamed"] == {
        "prompt:lib_review@pad": "lib_review is already served by plugin 'kit@m'"
    }
    assert (library["skills"], library["prompts"], library["agents"]) == (2, 3, 1)
    assert health["prompts"] == 3
    assert health["plugins"]["pad@m"]["prompts"] == 2
    assert "skipped" not in health["plugins"]["pad@m"]
    assert health["status"] == "ok"
    validate("Health", health)


async def test_a_renamed_prompt_reads_as_any_other(tmp_path):
    """Its declared arguments, its include, its plugin root and its address, under
    a scope and a gateway prefix too; an error names it as it is served."""
    body = "@${CLAUDE_PLUGIN_ROOT}/notes.md\n\nDo $0 by ${CLAUDE_PLUGIN_ROOT}/x."
    trees = {
        "kit": {"commands/do.md": _command("First.")},
        "pad": {
            "notes.md": "The notes.\n",
            "commands/do.md": _command(body, "arguments: [task]\n"),
            "prompts/need.md": _command("First."),
        },
        "ink": {
            "prompts/need.md": _command(
                "For {{ who }}.", "arguments:\n- name: who\n  required: true\n"
            ),
        },
    }
    market = _marketplace(tmp_path / "m", trees)
    kb = _kb(tmp_path, [market], {"lib": ["kit@m", "pad@m", "ink@m"]})
    async with Client(server_of(kb)) as client:
        rows = {p.name: p for p in await client.list_prompts()}
        got = await client.get_prompt("lib_do@pad", {"task": "it"})
        filled = await client.get_prompt("lib_need@ink", {"who": "you"})
        file = await client.read_resource("prompt://lib/pad/lib_do@pad.md")
        with pytest.raises(MCPError, match="Prompt 'lib_need@ink' needs"):
            await client.get_prompt("lib_need@ink")
    assert [a.name for a in rows["lib_do@pad"].arguments] == ["task", "arguments"]
    text = got.messages[0].content.text
    assert text.startswith("The notes.\n")
    assert "Do it by skill://lib" in text and "CLAUDE_PLUGIN_ROOT" not in text
    assert filled.messages[0].content.text == "For you.\n"
    assert "description: D." in file[0].text
    with serve_http(kb) as url:
        async with http_client(url, {"Kb-Resource-Prefix": "kb+"}) as client:
            prefixed = await client.get_prompt("lib_do@pad", {"task": "it"})
    assert "Do it by skill://kb/lib" in prefixed.messages[0].content.text


async def test_a_prompt_and_an_agent_renamed_alike_are_two_rows(tmp_path):
    files = {
        "agents/review.md": AGENT.format(name="review"),
        "commands/review.md": _command("Review."),
    }
    market = _marketplace(tmp_path / "m", {"kit": files, "pad": files})
    kb = _kb(tmp_path, [market], {"lib": ["kit@m", "pad@m"]})
    health = await _health(kb)

    taken = "lib_review is already served by plugin 'kit@m'"
    assert health["libraries"]["lib"]["renamed"] == {
        "lib_review@pad": taken,
        "prompt:lib_review@pad": taken,
    }


def _taken_twice(tmp_path):
    """Three plugins with a prompt ``x``, the last two both named ``pad``."""
    ours = _marketplace(
        tmp_path / "m",
        {
            "kit": {"commands/x.md": _command("Kit.")},
            "pad": {"commands/x.md": _command("Pad.")},
        },
    )
    theirs = _marketplace(
        tmp_path / "n",
        {"pad": {"commands/x.md": _command("N."), "commands/y.md": _command("Y.")}},
    )
    return _kb(tmp_path, [ours, theirs], {"lib": ["kit@m", "pad@m", "pad@n"]})


async def test_a_prompt_whose_rename_is_taken_is_unserved(tmp_path):
    kb = _taken_twice(tmp_path)
    health = await _health(kb)

    assert await _names(kb) == ["lib_x", "lib_x@pad", "lib_y"]
    library = health["libraries"]["lib"]
    assert library["unserved"] == [
        {
            "plugin": "pad@n",
            "kind": "prompt",
            "path": "commands/x.md",
            "reason": "lib_x@pad is already served by plugin 'pad@m'",
        }
    ]
    assert "conflicts" not in library
    assert "skipped" not in health["plugins"]["pad@n"]
    assert health["plugins"]["pad@n"]["prompts"] == 1
    assert health["status"] == "ok"
    validate("Health", health)


@pytest.mark.parametrize("folder", ["commands", "agents"])
async def test_an_address_another_plugin_serves_is_the_librarys_row(tmp_path, folder):
    """``kit``'s ``pad/x.md`` is at the address of ``pad``'s ``x.md``, though the names
    differ. ``pad`` serves its own in the library before, so only this library's
    row can say it."""
    texts = {"commands": _command("X."), "agents": AGENT.format(name="x")}
    market = _marketplace(
        tmp_path / "m",
        {
            "lib": {f"{folder}/pad/x.md": texts[folder]},
            "pad": {f"{folder}/x.md": texts[folder]},
        },
    )
    kb = _kb(tmp_path, [market], {"solo": ["pad@m"], "lib": ["lib@m", "pad@m"]})
    health = await _health(kb)

    kind = folder.removesuffix("s").replace("command", "prompt")
    assert health["libraries"]["lib"]["unserved"] == [
        {
            "plugin": "pad@m",
            "kind": kind,
            "path": f"{folder}/x.md",
            "reason": f"{kind}://lib/pad/x.md is already served by plugin lib",
        }
    ]
    assert "unserved" not in health["libraries"]["solo"]


async def test_each_rename_and_skip_is_logged_once(tmp_path, caplog):
    with caplog.at_level(logging.INFO):
        kb = _taken_twice(tmp_path)
        server_of(kb)
        kb.refresh(force=True)
    said = [r.getMessage() for r in caplog.records if "lib_x" in r.getMessage()]
    assert said == [
        "library lib serves prompt lib_x@pad:"
        " lib_x is already served by plugin 'kit@m'",
        "library lib: plugin pad@n: prompt commands/x.md is not served:"
        " lib_x@pad is already served by plugin 'pad@m'",
    ]
    assert "did not read it" not in caplog.text
