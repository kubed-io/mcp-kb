"""Two plugins of one library that would serve one address: the later one fails there.

A library's plugins are taken in its order. A skill URI, a library-level file
URI or a prompt name already served by an earlier plugin fails the later
plugin *in that library* -- ``/health`` names the conflict under the library,
and nothing of it is served there, its other skills and files included, while
the earlier plugin carries on. The same plugin serves normally in any other
library, because addresses are per library.

A library is a namespace (SKL-59): its main plugin's skills sit at
``<library>/<name>`` and every other plugin's at ``<library>/<plugin>/<name>``,
so two plugins' skills meet only where a plugin is named like one of the main
plugin's skills, or a skill and a library file overlap. The trees here are
named so: the first plugin is the main one, ``lib``, unless a test says not.
"""

import httpx
import pytest
from fastmcp import Client

from kubed.mcp_kb import KnowledgeBase
from kubed.mcp_kb.config import Config
from tests.conftest import server_of

pytestmark = pytest.mark.unit


def _write(root, rel, text):
    path = root / rel
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text)


def _skill(root, rel, name, description):
    frontmatter = f"---\nname: {name}\ndescription: {description}\n---\n"
    _write(root, f"{rel}/SKILL.md", frontmatter)


def _pair(
    tmp_path,
    first,
    second,
    files=("shared/**",),
    libraries=None,
    names=("lib", "second"),
):
    """Two plugins feeding library `lib`, in ``names`` order; each gets a tree.

    By default the first is named like the library, and so is its main plugin.
    ``libraries`` replaces the one-library default, for the test that serves
    the second plugin elsewhere as well.
    """
    plugins = []
    for name, build in zip(names, (first, second), strict=True):
        root = tmp_path / name
        root.mkdir()
        build(root)
        plugins.append({"name": name, "source": f"file://{root}", "files": list(files)})
    config = Config.model_validate(
        {
            "plugins": plugins,
            "libraries": libraries or [{"name": "lib", "plugins": list(names)}],
        }
    )
    return KnowledgeBase(config, tmp_path / "c")


async def _health(knowledge_base):
    transport = httpx.ASGITransport(app=server_of(knowledge_base).http_app())
    async with httpx.AsyncClient(transport=transport, base_url="http://kb") as http:
        return (await http.get("/health")).json()["components"]["catalogue"]


async def _serves(knowledge_base, uri):
    async with Client(server_of(knowledge_base)) as client:
        return (await client.read_resource(uri))[0].text


def _conflict(health, library="lib"):
    """What a later plugin collided on in ``library``; every harvest is fine."""
    assert {p["status"] for p in health["plugins"].values()} == {"ok"}
    return health["libraries"][library]["conflicts"]


async def test_a_plugin_named_like_a_main_plugins_skill_fails(tmp_path):
    """Its folder is the skill's directory, so every skill of it would sit
    inside that skill and be read as the skill's files."""
    kb = _pair(
        tmp_path,
        lambda r: _skill(r, "skills/second", "second", "From first."),
        lambda r: (
            _skill(r, "skills/x", "x", "From second."),
            _skill(r, "skills/y", "y", "Only second."),
        ),
    )
    health = await _health(kb)

    assert _conflict(health) == {
        "second": "conflict: skill://lib/second/x/SKILL.md is already served by"
        " plugin 'lib'"
    }
    assert health["libraries"]["lib"]["skills"] == 1
    assert "From first." in await _serves(kb, "skill://lib/second/SKILL.md")
    async with Client(server_of(kb)) as client:
        with pytest.raises(Exception, match="not found"):
            await client.read_resource("skill://lib/second/y/SKILL.md")


async def test_a_conflict_fails_the_plugin_in_that_library_alone(tmp_path):
    """The same two plugins in another library are another question: where
    neither is the main plugin each has a folder of its own and both serve;
    served alone, `second` serves everything it has."""
    kb = _pair(
        tmp_path,
        lambda r: _skill(r, "skills/second", "second", "From first."),
        lambda r: (
            _skill(r, "skills/x", "x", "From second."),
            _skill(r, "skills/y", "y", "Only second."),
        ),
        libraries=[
            {"name": "lib", "plugins": ["lib", "second"]},
            {"name": "mixed", "plugins": ["second", "lib"]},
            {"name": "alone", "plugins": ["second"]},
        ],
    )
    health = await _health(kb)

    assert _conflict(health, "lib") == {
        "second": "conflict: skill://lib/second/x/SKILL.md is already served by"
        " plugin 'lib'"
    }
    assert "conflicts" not in health["libraries"]["mixed"]
    assert health["libraries"]["mixed"]["skills"] == 3
    assert "conflicts" not in health["libraries"]["alone"]
    assert health["libraries"]["alone"]["skills"] == 2
    assert "From first." in await _serves(kb, "skill://lib/second/SKILL.md")
    assert "From first." in await _serves(kb, "skill://mixed/lib/second/SKILL.md")
    assert "From second." in await _serves(kb, "skill://mixed/second/x/SKILL.md")
    assert "Only second." in await _serves(kb, "skill://alone/second/y/SKILL.md")
    assert health["plugins"]["second"]["libraries"] == ["lib", "mixed", "alone"]


async def test_a_second_plugin_serving_a_claimed_file_uri_fails(tmp_path):
    kb = _pair(
        tmp_path,
        lambda r: _write(r, "shared/a.md", "first a\n"),
        lambda r: (
            _write(r, "shared/a.md", "second a\n"),
            _skill(r, "skills/y", "y", "Only second."),
        ),
    )
    health = await _health(kb)

    assert _conflict(health) == {
        "second": "conflict: skill://lib/shared/a.md is already served by"
        " plugin 'lib'"
    }
    assert await _serves(kb, "skill://lib/shared/a.md") == "first a\n"
    assert kb.index.visible() == []


async def test_a_second_plugin_serving_a_claimed_prompt_name_fails(tmp_path):
    kb = _pair(
        tmp_path,
        lambda r: _write(r, "prompts/same.md", "---\ndescription: 1\n---\nfirst\n"),
        lambda r: (
            _write(r, "prompts/same.md", "---\ndescription: 2\n---\nsecond\n"),
            _write(r, "shared/b.md", "second b\n"),
        ),
    )
    health = await _health(kb)

    assert _conflict(health) == {
        "second": "conflict: prompt lib_same is already served by plugin lib"
    }
    async with Client(server_of(kb)) as client:
        prompts = await client.list_prompts()
        rendered = await client.get_prompt("lib_same")
        # The plugin layer's refusal (LIB-29): kb's own files of the refused
        # plugin still serve, as they do for any plugin the layer refuses.
        shared = await client.read_resource("skill://lib/shared/b.md")
    assert [p.name for p in prompts] == ["lib_same"]
    assert "first" in rendered.messages[0].content.text
    assert shared[0].text == "second b\n"


async def test_a_later_file_inside_an_earlier_plugins_skill_fails_its_plugin(tmp_path):
    kb = _pair(
        tmp_path,
        lambda r: _skill(r, "skills/x", "x", "From first."),
        lambda r: (
            _write(r, "x/notes.md", "second notes\n"),
            _write(r, "shared/b.md", "second b\n"),
        ),
        files=("shared/**", "x/**"),
    )
    health = await _health(kb)

    assert _conflict(health) == {
        "second": "conflict: skill://lib/x/notes.md is already served by"
        " plugin 'lib'"
    }
    async with Client(server_of(kb)) as client:
        with pytest.raises(Exception, match="not found"):
            await client.read_resource("skill://lib/shared/b.md")


async def test_a_later_skill_holding_an_earlier_plugins_file_fails_its_plugin(tmp_path):
    """The later plugin is the main one here: being main places its skills,
    and claims nothing ahead of a plugin listed before it."""
    kb = _pair(
        tmp_path,
        lambda r: _write(r, "x/notes.md", "first notes\n"),
        lambda r: _skill(r, "skills/x", "x", "From second."),
        files=("x/**",),
        names=("first", "lib"),
    )
    health = await _health(kb)

    assert _conflict(health) == {
        "lib": "conflict: skill://lib/x/notes.md is already served by plugin 'first'"
    }
    assert await _serves(kb, "skill://lib/x/notes.md") == "first notes\n"


@pytest.mark.parametrize(
    ("names", "message"),
    [
        (("lib", "x"), "skill://lib/x/y/SKILL.md is already served by plugin 'lib'"),
        (("x", "lib"), "skill://lib/x/SKILL.md is already served by plugin 'x'"),
    ],
)
async def test_a_skill_nested_in_another_plugins_skill_fails_the_later_plugin(
    tmp_path, names, message
):
    """Either way round: the nested skill would hide the outer one's files.
    The main plugin `lib` holds the skill `x`, and the plugin `x` holds `y`."""
    trees = {
        "lib": lambda r: _skill(r, "skills/x", "x", "Outer."),
        "x": lambda r: _skill(r, "skills/y", "y", "Inner."),
    }
    kb = _pair(tmp_path, trees[names[0]], trees[names[1]], names=names)
    health = await _health(kb)

    assert _conflict(health) == {names[1]: f"conflict: {message}"}


@pytest.mark.parametrize("file_first", [True, False])
async def test_a_file_at_a_skill_folders_address_fails_the_later_plugin(
    tmp_path, file_first
):
    """A library file `guides` and the plugin `guides`'s skills claim
    overlapping addresses: `skill://lib/guides` would serve the file where the
    plugin's folder is a directory that serves nothing. One plugin cannot hold
    both -- its folder is its name -- so only two plugins can, and the later
    one fails.
    """

    def with_file(r):
        _write(r, "guides", "a file named like a folder")

    def with_skill(r):
        _skill(r, "skills/y", "y", "Under guides.")

    trees = {"lib": with_file, "guides": with_skill}
    names = ("lib", "guides") if file_first else ("guides", "lib")
    kb = _pair(
        tmp_path, trees[names[0]], trees[names[1]], files=("guides",), names=names
    )
    health = await _health(kb)

    assert "skill://lib/guides" in _conflict(health)[names[1]]


@pytest.mark.parametrize("short_first", [True, False])
async def test_a_file_at_another_files_folder_fails_the_later_plugin(
    tmp_path, short_first
):
    """`guides` from one plugin and `guides/a.md` from another cannot both be
    served: the first makes `skill://lib/guides` a file, the second a directory.
    """

    def short(r):
        _write(r, "guides", "a file")

    def long(r):
        _write(r, "guides/a.md", "a file in a folder")

    first, second = (short, long) if short_first else (long, short)
    kb = _pair(tmp_path, first, second, files=("guides", "guides/**/*"))
    health = await _health(kb)

    assert "skill://lib/guides" in _conflict(health)["second"]
