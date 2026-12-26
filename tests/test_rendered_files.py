"""Every Markdown file of a skill, and every rule, rendered by kb's rewriter.

A reference file and a rule cite qualified names and the two placeholders as a
``SKILL.md`` does; the server serves them rendered, in the file's own library
and within the caller's scope (SKL-25, SKL-52, SKL-55, SKL-60, SKL-65). A file
that is not Markdown keeps its text, line endings aside. Scope only exists
inside an HTTP request, so this runs against a real server on a loopback port.
"""

import hashlib
import json

import pytest

from kubed.mcp_kb import KnowledgeBase
from kubed.mcp_kb.config import Config
from tests.conftest import ext_request, http_client, serve_http

pytestmark = pytest.mark.integration

LINKS = (
    "A modeling:uml\n"
    "B modeling:uml/references/class.md\n"
    "C modeling:uml/references/gone.md\n"
    "D ${CLAUDE_PLUGIN_ROOT}/skills/editor/SKILL.md\n"
    "E ${CLAUDE_SKILL_DIR}/references/links.md\n"
    "F drawio:editor\n"
    "G glossary:terms\n"
)
# A head that would render if kb touched it: a name and the plugin root.
HOUSE_DESCRIPTION = "Uses drawio:editor from ${CLAUDE_PLUGIN_ROOT}."
HOUSE_HEAD = f"---\ntrigger: always_on\ndescription: {HOUSE_DESCRIPTION}\n---\n"
HOUSE = (
    HOUSE_HEAD
    + "Use [editor](drawio:editor) from ${CLAUDE_PLUGIN_ROOT} in ${CLAUDE_SKILL_DIR}.\n"
)
DESIGNER = (
    "---\n"
    "name: designer\n"
    "description: Designs diagrams.\n"
    "skills: [editor, modeling:bpmn, glossary:terms, modeling:uml/references/class.md]\n"
    "---\n"
    "Design.\n"
)
LINKS_URI = "skill://drawio/editor/references/links.md"


def _write(root, rel, text):
    path = root / rel
    path.parent.mkdir(parents=True, exist_ok=True)
    # Bytes as given: no newline translation, so a CRLF reaches the server.
    path.write_bytes(text.encode())


def _skill(name):
    return f"---\nname: {name}\ndescription: The {name} skill.\n---\n\nBody.\n"


# A placeholder in the frontmatter block, which SKL-25 serves as written.
EDITOR_HEAD = "---\nname: editor\ndescription: Edits in ${CLAUDE_SKILL_DIR}.\n---\n"


def _build(base):
    drawio = base / "drawio"
    _write(drawio, ".claude-plugin/plugin.json", json.dumps({"name": "drawio"}))
    _write(drawio, "skills/editor/SKILL.md", EDITOR_HEAD + "\nIn ${CLAUDE_SKILL_DIR}.\n")
    _write(drawio, "skills/editor/references/links.md", LINKS)
    _write(drawio, "skills/editor/references/UPPER.MD", "drawio:editor\n")
    _write(
        drawio,
        "skills/editor/scripts/run.sh",
        "python ${CLAUDE_PLUGIN_ROOT}/scripts/x.py modeling:uml\r\n",
    )
    _write(drawio, "skills/editor/data.json", '{"a": "modeling:uml"}\r\n')
    _write(drawio, "rules/house.md", HOUSE)
    _write(drawio, "rules/bare.md", "See drawio:editor.\n")
    _write(drawio, "agents/designer.md", DESIGNER)

    modeling = base / "modeling"
    _write(modeling, ".claude-plugin/plugin.json", json.dumps({"name": "modeling"}))
    _write(modeling, "skills/uml/SKILL.md", _skill("uml"))
    _write(modeling, "skills/uml/references/class.md", "Class.\n")
    _write(modeling, "skills/bpmn/SKILL.md", _skill("bpmn"))
    _write(modeling, "skills/bpmn/references/notes.md", "See modeling:uml.\n")

    glossary = base / "glossary"
    _write(glossary, ".claude-plugin/plugin.json", json.dumps({"name": "glossary"}))
    _write(glossary, "skills/terms/SKILL.md", _skill("terms"))

    return Config.model_validate(
        {
            "plugins": [
                {
                    "name": "drawio",
                    "source": f"file://{drawio}",
                    "tags": ["drawio", "shared"],
                },
                {
                    "name": "modeling",
                    "source": f"file://{modeling}",
                    "tags": ["modeling", "shared"],
                },
                {
                    "name": "glossary",
                    "source": f"file://{glossary}",
                    "tags": ["glossary"],
                },
            ],
            "libraries": [
                {"name": "drawio", "plugins": ["drawio", "modeling"]},
                {"name": "modeling", "plugins": ["modeling"]},
                {"name": "glossary", "plugins": ["glossary"]},
            ],
        }
    )


@pytest.fixture(scope="module")
def url(tmp_path_factory):
    base = tmp_path_factory.mktemp("rendered-files")
    with serve_http(KnowledgeBase(_build(base), base / "_cache")) as served:
        yield served


def _headers(tags=None, prefix=None):
    headers = {"Kb-Tag": tags} if tags else {}
    if prefix:
        headers["Kb-Resource-Prefix"] = prefix
    return headers


async def _read(url, uri, tags=None, prefix=None):
    async with http_client(url, _headers(tags, prefix)) as client:
        return (await client.read_resource(uri))[0].text


async def _ext(url, method, tags=None, **params):
    async with http_client(url, _headers(tags)) as client:
        return await ext_request(client, method, **params)


async def test_a_reference_file_reads_names_as_addresses_in_its_own_library(url):
    assert await _read(url, LINKS_URI) == (
        "A skill://drawio/modeling/uml/SKILL.md\n"
        "B skill://drawio/modeling/uml/references/class.md\n"
        "C modeling:uml/references/gone.md\n"
        "D skill://drawio/editor/SKILL.md\n"
        "E skill://drawio/editor/references/links.md\n"
        "F skill://drawio/editor/SKILL.md\n"
        "G glossary:terms\n"
    )


async def test_the_same_name_reads_as_each_librarys_address(url):
    assert (
        await _read(url, "skill://modeling/bpmn/references/notes.md")
        == "See skill://modeling/uml/SKILL.md.\n"
    )
    assert (
        await _read(url, "skill://drawio/modeling/bpmn/references/notes.md")
        == "See skill://drawio/modeling/uml/SKILL.md.\n"
    )


async def test_a_rewritten_name_takes_the_prefix_once(url):
    body = await _read(
        url, "skill://kb/drawio/editor/references/links.md", prefix="kb+"
    )
    assert "skill://kb/drawio/modeling/uml/SKILL.md" in body
    assert "kb+" not in body and "skill://kb/kb/" not in body


async def test_an_out_of_scope_name_stays_as_written(url):
    body = await _read(url, LINKS_URI, tags="drawio")
    assert "A modeling:uml\n" in body
    assert "B modeling:uml/references/class.md\n" in body
    # The scope narrows what resolves; the file is still rendered.
    assert "F skill://drawio/editor/SKILL.md\n" in body


async def test_only_markdown_files_render(url):
    base = "skill://drawio/editor"
    assert (
        await _read(url, f"{base}/references/UPPER.MD")
        == "skill://drawio/editor/SKILL.md\n"
    )
    assert (
        await _read(url, f"{base}/scripts/run.sh")
        == "python ${CLAUDE_PLUGIN_ROOT}/scripts/x.py modeling:uml\n"
    )
    assert await _read(url, f"{base}/data.json") == '{"a": "modeling:uml"}\n'


async def test_a_frontmatter_block_is_served_as_written(url):
    assert await _read(url, "skill://drawio/editor/SKILL.md") == (
        EDITOR_HEAD + "\nIn skill://drawio/editor.\n"
    )


async def test_the_manifest_describes_the_rendered_bytes(url):
    manifest = json.loads(await _read(url, "skill://drawio/editor/_manifest"))
    (row,) = [f for f in manifest["files"] if f["path"] == "references/links.md"]
    served = (await _read(url, LINKS_URI)).encode()
    assert served != LINKS.encode()
    assert row["size"] == len(served)
    assert row["hash"] == "sha256:" + hashlib.sha256(served).hexdigest()


async def test_a_rule_renders_its_body_and_keeps_its_frontmatter(url):
    house = await _read(url, "rule://drawio/house.md")
    # The frontmatter block as written, its name and placeholder untouched.
    assert house.startswith(HOUSE_HEAD)
    assert "[editor](skill://drawio/editor/SKILL.md)" in house
    assert "from skill://drawio in ${CLAUDE_SKILL_DIR}." in house
    assert (
        await _read(url, "rule://drawio/bare.md")
        == "See skill://drawio/editor/SKILL.md.\n"
    )
    # kubed-mcp re-parses the rendered text: the trigger holds, and the entry
    # describes the bytes the read returned.
    rule = (await _ext(url, "rules/get", uri="rule://drawio/house.md"))["rule"]
    assert rule["trigger"] == "always_on"
    assert rule["description"] == HOUSE_DESCRIPTION
    assert rule["digest"] == "sha256:" + hashlib.sha256(house.encode()).hexdigest()
    bare = (await _ext(url, "rules/get", uri="rule://drawio/bare.md"))["rule"]
    assert bare["trigger"] == "always_on"


async def test_an_agent_lists_another_plugins_skill(url):
    meta = (await _ext(url, "agents/get", name="drawio_designer"))["_meta"]
    assert meta["io.kubed/agent"]["skills"] == {
        "editor": "skill://drawio/editor/SKILL.md",
        "modeling:bpmn": "skill://drawio/modeling/bpmn/SKILL.md",
        "glossary:terms": "skill://glossary/terms/SKILL.md",
    }
    assert meta["io.kubed.mcp-kb/agent"]["skills"] == {
        "editor": "skill://drawio/editor/SKILL.md"
    }
    shared = (await _ext(url, "agents/get", tags="shared", name="drawio_designer"))[
        "_meta"
    ]
    assert "glossary:terms" not in shared["io.kubed/agent"]["skills"]
