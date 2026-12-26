"""``rule://`` through kb: a plugin of rules alone, its scope, its listing (SKL-65).

The rules are kubed-mcp's (quick-mcp's RUL-1 to RUL-18); these pin them to kb's
view, and to what kb adds to the plugin layer.
"""

import logging

import pytest
from fastmcp import Client

from kubed.mcp_kb import KnowledgeBase
from kubed.mcp_kb.config import Config
from kubed.mcp_kb.mcp.request import AGENTS_EXTENSION_ID, EXTENSION_ID
from kubed.mcp_kb.mcp.scope import Scope
from tests.conftest import ext_request, http_client, serve_http, server_of
from tests.test_assembly import _health
from tests.test_instructions import _skill
from tests.test_openapi import validate
from tests.test_plugin_serving import market

RULE = "---\ntrigger: always_on\ndescription: {d}\n---\n# R\n\nBody.\n"
# A rule kubed-mcp does not serve (quick-mcp's RUL-4).
MANUAL = "---\ntrigger: manual\n---\n# M\n"

HOUSE = "rule://lib/house.md"
STYLE = "rule://lib/a/style.md"


def _ruled(tmp_path):
    """``lib``: its main plugin a skill and a rule, ``a`` (tag t) a rule alone,
    ``b`` a skill alone."""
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
            "a/rules/style.md": RULE.format(d="Style."),
            "b/skills/sb/SKILL.md": _skill("sb"),
        },
    )


def _kb(tmp_path) -> KnowledgeBase:
    return KnowledgeBase(_ruled(tmp_path), tmp_path / "cache")


async def _outcome(client, uri):
    """The text ``uri`` reads, or ``(type, message with the address as <uri>)``."""
    try:
        return (await client.read_resource(uri))[0].text
    except Exception as error:  # noqa: BLE001 - the failure is the datum
        return (type(error).__name__, str(error).replace(uri, "<uri>"))


async def _get(client, uri):
    """``rules/get``'s rule for ``uri``, or its failure with the address as <uri>."""
    try:
        return (await ext_request(client, "rules/get", uri=uri))["rule"]
    except Exception as error:  # noqa: BLE001 - the failure is the datum
        return (type(error).__name__, str(error).replace(uri, "<uri>"))


async def _rule_uris(client) -> list[str]:
    return [rule["uri"] for rule in (await ext_request(client, "rules/list"))["rules"]]


@pytest.mark.unit
def test_the_served_rules_are_recorded_and_held_to_a_scope(tmp_path):
    kb = _kb(tmp_path)
    server_of(kb)
    assert [r.uri for r in kb.snapshot.visible_rules()] == [STYLE, HOUSE]
    assert [r.uri for r in kb.snapshot.visible_rules(Scope.parse(tags="t"))] == [
        STYLE
    ]


@pytest.mark.integration
async def test_a_rules_only_plugin_is_served(tmp_path):
    kb = _kb(tmp_path)
    with serve_http(kb) as url:
        async with http_client(url) as client:
            for uri in (STYLE, HOUSE):
                text = (await client.read_resource(uri))[0].text
                assert "trigger: always_on" in text, uri


@pytest.mark.integration
async def test_an_out_of_scope_rule_reads_as_absent(tmp_path):
    kb = _kb(tmp_path)
    with serve_http(kb) as url:
        async with http_client(url + "?tag=t") as client:
            got = await _outcome(client, HOUSE)
            assert isinstance(got, tuple), got
            assert got == await _outcome(client, "rule://lib/nope.md")
            assert (
                await _outcome(client, "rule://lib/_index.md")
                == "rule://lib/a: A folder of rules in lib/a\n"
            )
            refused = await _get(client, HOUSE)
            assert isinstance(refused, tuple), refused
            assert refused == await _get(client, "rule://lib/nope.md")
            assert "trigger: always_on" in await _outcome(client, STYLE)


@pytest.mark.integration
async def test_listed_rules_lists_the_rule_rows(tmp_path):
    kb = _kb(tmp_path)
    with serve_http(kb) as url:
        async with http_client(url, {"Kb-Listed": "rules"}) as client:
            rows = {str(r.uri) for r in await client.list_resources()}
            assert {HOUSE, STYLE} <= rows, rows
        async with http_client(url) as client:
            rows = {str(r.uri) for r in await client.list_resources()}
            assert not [uri for uri in rows if uri.startswith("rule://")], rows


@pytest.mark.integration
async def test_rules_list_lists_under_every_via(tmp_path):
    kb = _kb(tmp_path)
    with serve_http(kb) as url:
        for via in ("mcp", "extension", "local"):
            async with http_client(url, {"Kb-Via": via}) as client:
                assert sorted(await _rule_uris(client)) == [STYLE, HOUSE], via
        async with http_client(url + "?tag=t") as client:
            assert await _rule_uris(client) == [STYLE]


@pytest.mark.integration
async def test_the_max_never_cuts_a_rule(tmp_path):
    kb = _kb(tmp_path)
    headers = {"Kb-Max": "1", "Kb-Listed": "skills,rules"}
    with serve_http(kb) as url:
        async with http_client(url, headers) as client:
            rows = [str(r.uri) for r in await client.list_resources()]
    assert {HOUSE, STYLE} <= set(rows), rows
    assert len([uri for uri in rows if uri.endswith("/SKILL.md")]) == 1, rows


@pytest.mark.unit
async def test_a_skills_empty_plugin_serves_no_rule_and_says_so(tmp_path, caplog):
    caplog.set_level(logging.WARNING)
    root = tmp_path / "src"
    (root / "rules").mkdir(parents=True)
    (root / "rules/r.md").write_text(RULE.format(d="R."))
    config = Config.model_validate(
        {
            "plugins": [{"name": "solo", "source": f"file://{root}", "skills": []}],
            "libraries": [{"name": "solo", "plugins": ["solo"]}],
        }
    )
    kb = KnowledgeBase(config, tmp_path / "c")
    async with Client(server_of(kb)) as client:
        with pytest.raises(Exception, match="not found"):
            await client.read_resource("rule://solo/r.md")
    ending = "(skills: []), so its rules are not served either"
    lines = [r.getMessage() for r in caplog.records if r.getMessage().endswith(ending)]
    assert len(lines) == 1, [r.getMessage() for r in caplog.records]


def _shared(tmp_path) -> Config:
    """One plugin, ``shared``, of a skill, a served rule and a skipped one, held
    by two libraries."""
    root = tmp_path / "shared"
    (root / "skills/s").mkdir(parents=True)
    (root / "skills/s/SKILL.md").write_text(_skill("s"))
    (root / "rules").mkdir()
    (root / "rules/house.md").write_text(RULE.format(d="House."))
    (root / "rules/manual.md").write_text(MANUAL)
    return Config.model_validate(
        {
            "plugins": [{"name": "shared", "source": f"file://{root}"}],
            "libraries": [
                {"name": "one", "plugins": ["shared"]},
                {"name": "two", "plugins": ["shared"]},
            ],
        }
    )


@pytest.mark.unit
async def test_a_plugin_in_two_libraries_counts_its_rules_in_each(tmp_path):
    """HTTP-57: each library counts the rules it serves, the top level counts
    them once per library, and the plugin counts its own once."""
    health = await _health(KnowledgeBase(_shared(tmp_path), tmp_path / "cache"))
    assert health["rules"] == 2
    assert health["libraries"]["one"]["rules"] == 1
    assert health["libraries"]["two"]["rules"] == 1
    assert health["plugins"]["shared"]["rules"] == 1
    validate("Health", health)


@pytest.mark.unit
async def test_a_rule_the_layer_skips_is_counted_nowhere(tmp_path):
    kb = KnowledgeBase(
        market(tmp_path, [{"name": "lib", "source": "./"}], {"rules/manual.md": MANUAL}),
        tmp_path / "cache",
    )
    health = await _health(kb)
    assert health["rules"] == 0
    assert health["libraries"]["lib"]["rules"] == 0
    assert health["plugins"]["lib@lib"]["rules"] == 0


@pytest.mark.unit
async def test_a_plugin_no_library_adds_counts_no_rules(tmp_path):
    """LIB-33: a ``skills: []`` plugin is in no plugin set, so its rule file,
    which kb's harvest found, is counted nowhere."""
    root = tmp_path / "src"
    (root / "rules").mkdir(parents=True)
    (root / "rules/r.md").write_text(RULE.format(d="R."))
    config = Config.model_validate(
        {
            "plugins": [{"name": "solo", "source": f"file://{root}", "skills": []}],
            "libraries": [{"name": "solo", "plugins": ["solo"]}],
        }
    )
    health = await _health(KnowledgeBase(config, tmp_path / "c"))
    assert health["plugins"]["solo"]["rules"] == 0
    assert health["libraries"]["solo"]["rules"] == 0


@pytest.mark.integration
async def test_a_plugin_with_only_a_rule_brings_the_agents_extension(tmp_path):
    """AGT-1, TOOL-1: a plugin with a rule file and nothing else is added to the
    plugin layer, so the Agents extension is declared, with no agent to list,
    and the resource pair is registered; the Skills extension still waits for a
    skill."""
    kb = KnowledgeBase(
        market(
            tmp_path,
            [{"name": "lib", "source": "./"}],
            {"rules/r.md": RULE.format(d="R.")},
        ),
        tmp_path / "cache",
    )
    async with Client(server_of(kb)) as client:
        caps = client.session.server_capabilities
        assert caps.extensions[AGENTS_EXTENSION_ID] == {"listChanged": False}
        assert EXTENSION_ID not in caps.extensions
        assert (await ext_request(client, "agents/list"))["agents"] == []
        assert not (await client.call_tool("list_resources", {})).is_error
    with serve_http(kb) as url:
        async with http_client(url + "?resources=off") as client:
            names = {tool.name for tool in await client.list_tools()}
            assert {"list_resources", "read_resource"} <= names


@pytest.mark.unit
async def test_a_rule_is_always_on_or_scoped_by_paths(tmp_path, caplog):
    """quick-mcp's RUL-4, through kb (SKL-65): the wiki's `paths:` example is a
    `glob` rule, a rule without frontmatter is `always_on`, and a rule meant for
    its description or for a hand is not served, reads as absent, and is said
    in the log, which kb's own filter leaves alone."""
    caplog.set_level(logging.INFO)
    kb = KnowledgeBase(
        market(
            tmp_path,
            [{"name": "lib", "source": "./"}],
            {
                "rules/yaml.md": '---\npaths: ["**/*.yaml"]\n'
                "description: How we write Kubernetes manifests\n---\n# Y\n",
                "rules/house.md": "# House\n\nBody.\n",
                "rules/manual.md": "---\ntrigger: manual\n---\n# M\n",
                "rules/picked.md": "---\nalwaysApply: false\n"
                "description: When it fits.\n---\n# P\n",
            },
        ),
        tmp_path / "cache",
    )
    async with Client(server_of(kb)) as client:
        rules = (await ext_request(client, "rules/list"))["rules"]
        assert {r["uri"]: r["trigger"] for r in rules} == {
            "rule://lib/yaml.md": "glob",
            "rule://lib/house.md": "always_on",
        }
        absent = await _outcome(client, "rule://lib/nope.md")
        for name in ("manual", "picked"):
            assert await _outcome(client, f"rule://lib/{name}.md") == absent, name
        refused = await _get(client, "rule://lib/nope.md")
        assert isinstance(refused, tuple), refused
        for name in ("manual", "picked"):
            assert await _get(client, f"rule://lib/{name}.md") == refused, name
    said = [r.getMessage() for r in caplog.records if r.name == "kubed.mcp.plugins"]
    for name in ("manual.md", "picked.md"):
        assert [m for m in said if name in m and "write it as one" in m], said
