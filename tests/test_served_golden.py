"""What a fixture catalogue serves, byte for byte, under several keys (kb#125).

The per-key build was made cheaper without changing a byte it serves. This reads
every skill file, index, agent and command of a fixture catalogue under a view
key, a tag-scoped one and a gateway prefix, and compares the lot with a golden
taken before the change. Regenerate it, after a change that should alter the
served text, with ``UPDATE_GOLDEN=1 pytest tests/test_served_golden.py``.
"""

import json
import os
from pathlib import Path

import pytest
from kubed.mcp.protocol import MCPError

from kubed.mcp_kb import KnowledgeBase
from kubed.mcp_kb.config import Config
from kubed.mcp_kb.spec.builder import package_version
from tests.conftest import ext_request, http_client, serve_http

pytestmark = pytest.mark.integration

GOLDEN = Path(__file__).parent / "fixtures" / "served_golden.json"

NAMES = (
    "A kit:writing\nB /kit:writing\nC kit-extra:ops\nD kit:nope\n"
    "E https://kit:writing\nF /kit:db:migrate\nG time 10:30 and a:b:c\n"
    "H ${CLAUDE_PLUGIN_ROOT}/skills/writing/SKILL.md and ${CLAUDE_SKILL_DIR}\n"
    "I ${CLAUDE_PLUGIN_ROOT}/skills/nested and ${CLAUDE_PLUGIN_ROOT}/nothing\n"
)


def _write(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text)


def _skill(name: str, body: str = "") -> str:
    return f"---\nname: {name}\ndescription: Skill {name}.\n---\n\n{body}"


def _config(base: Path) -> Config:
    kit, extra = base / "kit", base / "extra"
    _write(kit / ".claude-plugin/plugin.json", json.dumps({"name": "kit"}))
    _write(kit / "skills/writing/SKILL.md", _skill("writing", "Write.\n"))
    _write(kit / "skills/cite/SKILL.md", _skill("cite", NAMES))
    _write(kit / "skills/cite/references/more.md", "kit:writing stays.\r\nSecond.\r\n")
    _write(kit / "skills/crlf/SKILL.md", _skill("crlf", "kit-extra:ops\r\nmore\r\n"))
    _write(
        kit / "agents/helper.md", "---\nname: helper\ndescription: H.\n---\n" + NAMES
    )
    _write(kit / "commands/cite.md", "---\ndescription: Cite.\n---\n" + NAMES)
    _write(extra / ".claude-plugin/plugin.json", json.dumps({"name": "kit-extra"}))
    _write(extra / "skills/ops/SKILL.md", _skill("ops", "See kit:cite.\n" + NAMES))
    _write(extra / "skills/nested/SKILL.md", _skill("nested", "kit:writing\n"))
    return Config.model_validate(
        {
            "plugins": [
                {"name": "kit", "source": f"file://{kit}", "tags": ["core"]},
                {"name": "kit-extra", "source": f"file://{extra}", "tags": ["extra"]},
            ],
            "libraries": [{"name": "kit", "plugins": ["kit", "kit-extra"]}],
        }
    )


KEYS = {
    "plain": {},
    "tagged": {"Kb-Tag": "core"},
    "other-tag": {"Kb-Tag": "extra"},
    "prefixed": {"Kb-Resource-Prefix": "kb+"},
    "tagged-prefixed": {"Kb-Tag": "extra", "Kb-Resource-Prefix": "gw+"},
}


async def _capture(client, prefix: str) -> dict[str, object]:
    got: dict[str, object] = {}
    skills = (await ext_request(client, "skills/list"))["skills"]
    got["skills/list"] = skills
    reads = [f"{prefix}skill://kit/_index.md"]
    for entry in skills:
        uri = prefix + entry["uri"].removeprefix(prefix)
        reads += [uri, uri.replace("SKILL.md", "references/more.md")]
    for uri in reads:
        try:
            got[uri] = (await client.read_resource(uri))[0].text
        except MCPError as error:
            got[uri] = f"{type(error).__name__}"
    try:
        got["skills/get"] = await ext_request(
            client, "skills/get", uri=f"{prefix}skill://kit/cite/SKILL.md"
        )
    except MCPError as error:
        got["skills/get"] = f"{type(error).__name__}"
    for name in ("kit_helper", "kit_cite"):
        try:
            got[f"agents/get {name}"] = await ext_request(
                client, "agents/get", name=name
            )
        except MCPError as error:
            got[f"agents/get {name}"] = f"{type(error).__name__}"
        try:
            prompt = await client.get_prompt(name)
            got[f"prompt {name}"] = prompt.messages[0].content.text
        except MCPError as error:
            got[f"prompt {name}"] = f"{type(error).__name__}"
    return got


async def test_the_served_text_is_what_it_was(tmp_path):
    kb = KnowledgeBase(_config(tmp_path / "src"), tmp_path / "cache")
    captured: dict[str, object] = {}
    with serve_http(kb) as url:
        for key, headers in KEYS.items():
            async with http_client(url, {**headers, "Kb-Via": "extension"}) as client:
                captured[key] = await _capture(
                    client, headers.get("Kb-Resource-Prefix", "")
                )
    text = json.dumps(captured, indent=1, sort_keys=True, default=str)
    text = text.replace(str(tmp_path), "<tmp>")
    # The version is the checkout's, a new one per commit, not served text.
    text = text.replace(f'"version": "{package_version()}"', '"version": "<version>"')
    if os.environ.get("UPDATE_GOLDEN"):
        GOLDEN.write_text(text + "\n")
    assert text + "\n" == GOLDEN.read_text()
