"""A prompt's qualified name, read back through a running server (SKL-55).

``<plugin>:<name>`` in a skill, a prompt, an agent or a rule is served as the
``prompt://`` address of the plugin's prompt of that file stem, when no skill
has the name and the caller's scope admits the plugin.
"""

from __future__ import annotations

import json
import re

import pytest

from kubed.mcp_kb import KnowledgeBase
from kubed.mcp_kb.catalogue.harvest import command_place
from kubed.mcp_kb.config import Config
from tests.conftest import http_client, serve_http
from tests.test_plugin_serving import _write

pytestmark = pytest.mark.integration

PROMPT = "---\ndescription: D.\n---\n{}\n"
SKILL = "---\nname: {}\ndescription: S.\n---\n{}\n"

NAMES = (
    "A kit:draw\n"
    "B /kit:draw\n"
    "C pad:draw\n"  # served as lib_draw@pad
    "D pad:only\n"
    "E kit:migrate\n"  # below a folder
    "F kit:pair\n"  # two of the stem, in two folders
    "G kit:both\n"  # a skill and a prompt
    "H kit:broken\n"  # skipped: no frontmatter
    "I pad:left-out\n"  # not one of the plugin's prompts: globs
    "J kit:draw/x.md\n"
    "K pad:loose\n"  # listed by path, outside a commands folder
    "L kit:nope\n"
)
RESOLVED = (
    "A prompt://lib/kit/draw.md\n"
    "B /kit:draw\n"
    "C prompt://lib/pad/lib_draw@pad.md\n"
    "D prompt://lib/pad/only.md\n"
    "E prompt://lib/kit/db/migrate.md\n"
    "F kit:pair\n"
    "G skill://lib/kit/both/SKILL.md\n"
    "H kit:broken\n"
    "I pad:left-out\n"
    "J kit:draw/x.md\n"
    "K prompt://lib/pad/prompts/sub/loose.md\n"
    "L kit:nope\n"
)
# The same to a caller whose scope leaves pad out.
KIT_ALONE = (
    RESOLVED.replace("prompt://lib/pad/lib_draw@pad.md", "pad:draw")
    .replace("prompt://lib/pad/only.md", "pad:only")
    .replace("prompt://lib/pad/prompts/sub/loose.md", "pad:loose")
)

TEXTS = [
    "skill://lib/kit/cite/SKILL.md",
    "skill://lib/kit/cite/references/more.md",
    "prompt://lib/kit/draw.md",
    "agent://lib/kit/helper.md",
    "rule://lib/kit/house.md",
]


def _knowledge_base(base):
    kit = {
        ".claude-plugin/plugin.json": json.dumps({"name": "kit"}),
        "skills/cite/SKILL.md": SKILL.format("cite", NAMES.strip()),
        "skills/cite/references/more.md": NAMES,
        "skills/both/SKILL.md": SKILL.format("both", "Both."),
        "commands/both.md": PROMPT.format("Both."),
        "commands/draw.md": PROMPT.format(NAMES.strip()),
        "commands/db/migrate.md": PROMPT.format("Migrate."),
        "commands/a/pair.md": PROMPT.format("One."),
        "commands/b/pair.md": PROMPT.format("Two."),
        "commands/broken.md": "No frontmatter.\n",
        "agents/helper.md": (
            "---\nname: helper\ndescription: Helps.\n"
            f"skills: [kit:draw, draw, kit:both]\n---\n{NAMES}"
        ),
        "rules/house.md": NAMES,
    }
    pad = {
        "skills/s/SKILL.md": SKILL.format("s", "S."),
        "commands/draw.md": PROMPT.format("Pad's."),
        "commands/only.md": PROMPT.format("Only."),
        "commands/left-out.md": PROMPT.format("Left out."),
        "prompts/sub/loose.md": PROMPT.format("Loose."),
    }
    _write(base / "kit", kit)
    _write(base / "pad", pad)
    # A plugin that opens the library, so neither of the others is at its root.
    _write(base / "lib", {"skills/top/SKILL.md": SKILL.format("top", "Top.")})
    config = {
        "plugins": [
            {"name": "lib", "source": f"file://{base / 'lib'}", "tags": ["core"]},
            {"name": "kit", "source": f"file://{base / 'kit'}", "tags": ["core"]},
            {
                "name": "pad",
                "source": f"file://{base / 'pad'}",
                "tags": ["extra"],
                "prompts": [
                    "prompts/**/*.md",
                    "commands/draw.md",
                    "commands/only.md",
                ],
            },
        ],
        "libraries": [{"name": "lib", "plugins": ["lib", "kit", "pad"]}],
    }
    return KnowledgeBase(Config.model_validate(config), base / "_cache")


@pytest.fixture(scope="module")
def url(tmp_path_factory):
    kb = _knowledge_base(tmp_path_factory.mktemp("prompt-names"))
    with serve_http(kb) as served:
        yield served


async def _read(url, uri, headers=None):
    async with http_client(url, headers) as client:
        return (await client.read_resource(uri))[0].text


@pytest.mark.parametrize("uri", TEXTS)
async def test_a_prompts_name_is_its_address_in_every_text(url, uri):
    assert (await _read(url, uri)).endswith(RESOLVED)


@pytest.mark.parametrize(
    "sent",
    [
        "",
        "?prompts=off",  # an input that does nothing: the prompts still serve
        "?resources=off",
        "?via=local",
        "?tag=core",
    ],
)
async def test_every_address_named_reads_for_the_caller(url, sent):
    body = await _read(url + sent, TEXTS[0])
    assert body.endswith(KIT_ALONE if sent == "?tag=core" else RESOLVED)
    named = re.findall(r"prompt://\S+", body)
    assert named
    async with http_client(url + sent) as client:
        for uri in named:
            assert "description: D." in (await client.read_resource(uri))[0].text


async def test_the_gateway_prefix_is_written_into_the_address(url):
    prefix = {"Kb-Resource-Prefix": "kb+"}
    body = await _read(url, TEXTS[0], prefix)
    assert "A kb+prompt://lib/kit/draw.md\n" in body
    assert "C kb+prompt://lib/pad/lib_draw@pad.md\n" in body
    assert "G skill://kb/lib/kit/both/SKILL.md\n" in body
    assert "Pad's." in await _read(url, "kb+prompt://lib/pad/lib_draw@pad.md", prefix)


async def test_a_rendered_prompt_reads_the_same(url):
    async with http_client(url) as client:
        got = await client.get_prompt("lib_draw")
    assert got.messages[0].content.text == RESOLVED


async def test_an_agents_skills_never_name_a_prompt(url):
    row = json.loads(await _read(url, "agent://lib/kit/_index.json"))
    text = json.dumps(row)
    assert '"kit:both": "skill://lib/kit/both/SKILL.md"' in text
    assert '"kit:draw": ' not in text and '"draw": ' not in text


@pytest.mark.unit
@pytest.mark.parametrize(
    ("path", "dirs", "place"),
    [
        ("commands/draw.md", (), "draw.md"),
        ("commands/db/migrate.md", (), "db/migrate.md"),
        ("commands/db/migrate.md", ("commands/db",), "migrate.md"),
        (".claude/commands/x.md", (), "x.md"),
        ("prompts/sub/x.md", (), "prompts/sub/x.md"),
        ("prompts/sub/x.md", (".",), "prompts/sub/x.md"),
        ("tools/a/x.prompt.md", ("tools",), "a/x.prompt.md"),
    ],
)
def test_a_prompts_place_is_below_its_command_folder(path, dirs, place):
    assert command_place(path, dirs) == place
