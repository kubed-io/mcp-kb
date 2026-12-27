"""Libraries assembled from marketplaces, named plugins and selectors.

The catalogue's unit is the plugin, and a library is a saved query over
plugins: a marketplace's entries, a list of names, a selector, or their union.
These tests build real ``KnowledgeBase``s over local git repositories --
marketplaces are published in repositories -- and read the result back
through ``/health`` and a real MCP client.
"""

import json
import logging
import os
from pathlib import Path

import httpx
import pytest
from fastmcp import Client
from pydantic import SecretStr

from kubed.mcp_kb import KnowledgeBase
from kubed.mcp_kb.catalogue.index import Index, now
from kubed.mcp_kb.catalogue.skills import Skill
from kubed.mcp_kb.catalogue.snapshot import (
    Harvest,
    Library,
    MarketplaceState,
    Pick,
    assemble_libraries,
    build_snapshot,
    held,
    log_changes,
    pick_libraries,
)
from kubed.mcp_kb.catalogue.uris import uri_for
from kubed.mcp_kb.config import Config, LibraryConfig
from kubed.mcp_kb.mcp.pins import what_is_wrong
from kubed.mcp_kb.mcp.scope import Scope
from tests.conftest import commit_all, ext_request, fake_plugin, server_of

pytestmark = pytest.mark.unit


def _write(root, rel, text):
    path = root / rel
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text)


def _skill(root, rel, name):
    _write(root, f"{rel}/SKILL.md", f"---\nname: {name}\ndescription: {name}.\n---\n")


def _catalog(root, *entries):
    _write(
        root,
        ".claude-plugin/marketplace.json",
        json.dumps({"name": "market", "plugins": list(entries)}),
    )


@pytest.fixture
def market(tmp_path):
    """A repository publishing two plugins, each in its own folder with a category."""
    root = tmp_path / "market"
    _skill(root, "lgtm/skills/loki", "loki")
    _skill(root, "k6/skills/load", "load")
    _write(root, "k6/commands/run.md", "---\ndescription: Run.\n---\nRun $0.\n")
    _catalog(
        root,
        {
            "name": "lgtm",
            "source": "./lgtm",
            "category": "observability",
            "tags": ["logs"],
        },
        {"name": "k6", "source": "./k6", "category": "testing", "keywords": ["load"]},
        {"name": "cli", "source": {"source": "npm", "package": "x"}},
    )
    commit_all(root)
    return root


# The `obs` marketplace, served whole as the library `obs`.
OBS = {
    "marketplaces": [{"name": "obs", "source": "lab://market"}],
    "libraries": [{"name": "obs", "marketplace": "obs"}],
}


def _config(tmp_path, **extra):
    return Config.model_validate(
        {
            "sources": [{"name": "lab", "url": f"git+file://{tmp_path}"}],
            **extra,
        }
    )


async def _health(knowledge_base):
    transport = httpx.ASGITransport(app=server_of(knowledge_base).http_app())
    async with httpx.AsyncClient(transport=transport, base_url="http://kb") as http:
        return (await http.get("/health")).json()["components"]["catalogue"]


async def _skills(knowledge_base):
    """Every served skill's ``SKILL.md`` URI, from the catalogue."""
    return sorted(uri_for(s) for s in knowledge_base.catalogue.visible_skills())


async def _read(knowledge_base, uri):
    async with Client(server_of(knowledge_base)) as client:
        return (await client.read_resource(uri))[0].text


async def test_a_marketplace_library_lists_its_entries_as_plugins(market, tmp_path):
    """Each entry is a plugin id'd `<entry>@<marketplace>`, carrying the entry's
    own category and labels; the uninstallable one is skipped, and said so."""
    config = _config(tmp_path, **OBS)
    kb = KnowledgeBase(config, tmp_path / "cache")
    health = await _health(kb)

    library = health["libraries"]["obs"]
    assert library["plugins"] == ["lgtm@obs", "k6@obs"]
    assert library["skills"] == 2 and library["prompts"] == 1
    assert "skipped" not in library
    marketplace = health["marketplaces"]["obs"]
    assert marketplace["plugins"] == ["lgtm@obs", "k6@obs"]
    assert marketplace["skipped"] == [
        {"plugin": "cli", "reason": "source type npm is not supported"}
    ]
    lgtm = health["plugins"]["lgtm@obs"]
    assert lgtm["category"] == "observability"
    assert lgtm["tags"] == ["logs"]
    assert lgtm["root"] == "lgtm"
    assert lgtm["libraries"] == ["obs"]
    assert health["plugins"]["k6@obs"]["keywords"] == ["load"]
    # Three entries published, none named `obs`: no main plugin, so each
    # entry's skills sit in a folder of its name.
    assert "loki." in await _read(kb, "skill://obs/lgtm/loki/SKILL.md")
    assert "load." in await _read(kb, "skill://obs/k6/load/SKILL.md")
    async with Client(server_of(kb)) as client:
        rendered = await client.get_prompt("obs_run", {"arguments": "fast"})
    assert rendered.messages[0].content.text == "Run fast.\n"


async def test_a_selector_regroups_a_marketplace_plugin_under_its_own_name(
    market, tmp_path
):
    """Phase two runs over every plugin, marketplace-derived included: a selector
    picks `lgtm@obs` into `logs` as well, and the skill serves at both bases."""
    config = _config(
        tmp_path,
        marketplaces=[{"name": "obs", "source": "lab://market"}],
        libraries=[
            {"name": "obs", "marketplace": "obs"},
            {"name": "logs", "pluginSelector": {"tags": ["logs"]}},
        ],
    )
    kb = KnowledgeBase(config, tmp_path / "cache")
    health = await _health(kb)

    assert health["libraries"]["logs"]["plugins"] == ["lgtm@obs"]
    assert health["plugins"]["lgtm@obs"]["libraries"] == ["obs", "logs"]
    assert await _skills(kb) == [
        "skill://logs/lgtm/loki/SKILL.md",
        "skill://obs/k6/load/SKILL.md",
        "skill://obs/lgtm/loki/SKILL.md",
    ]
    assert "loki." in await _read(kb, "skill://logs/lgtm/loki/SKILL.md")
    assert "loki." in await _read(kb, "skill://obs/lgtm/loki/SKILL.md")


async def test_a_named_marketplace_plugin_adds_beside_a_library(market, tmp_path):
    """`plugins: [k6@obs]` is resolved once the marketplace has been read; a
    name it did not publish is the library's error, and the rest serves."""
    config = _config(
        tmp_path,
        marketplaces=[{"name": "obs", "source": "lab://market"}],
        libraries=[
            {"name": "obs", "marketplace": "obs"},
            {"name": "perf", "plugins": ["k6@obs", "nope@obs"]},
        ],
    )
    kb = KnowledgeBase(config, tmp_path / "cache")
    health = await _health(kb)

    perf = health["libraries"]["perf"]
    assert perf["plugins"] == ["k6@obs"]
    assert perf["error"] == "no plugin named 'nope@obs'; obs publishes: k6, lgtm"
    assert "load." in await _read(kb, "skill://perf/k6/load/SKILL.md")


async def test_two_plugins_on_one_repository_at_one_ref_make_one_clone(
    market, tmp_path
):
    """A declared plugin against the marketplace's repository shares its fetch:
    one entry under `<cache>/git`, and one fetch in `/health`."""
    config = _config(
        tmp_path,
        plugins=[{"name": "mine", "source": "lab://market//k6", "tags": ["own"]}],
        marketplaces=[{"name": "obs", "source": "lab://market"}],
        libraries=[
            {"name": "obs", "marketplace": "obs"},
            {"name": "own", "plugins": ["mine"]},
        ],
    )
    kb = KnowledgeBase(config, tmp_path / "cache")
    health = await _health(kb)

    assert list(health["fetches"]) == ["lab://market"]
    assert [p.name for p in (tmp_path / "cache" / "git").iterdir()] == [
        kb.fetches[0].slug
    ]
    assert health["plugins"]["mine"]["fetch"] == "lab://market"
    assert "load." in await _read(kb, "skill://own/mine/load/SKILL.md")


async def test_a_library_whose_marketplace_is_missing_says_so(market, tmp_path):
    config = _config(
        tmp_path,
        marketplaces=[{"name": "obs", "source": "lab://market//lgtm"}],
        libraries=[{"name": "obs", "marketplace": "obs"}],
    )
    kb = KnowledgeBase(config, tmp_path / "cache")
    health = await _health(kb)

    assert health["libraries"]["obs"] == {
        "description": "",
        "categories": [],
        "plugins": [],
        "skills": 0,
        "prompts": 0,
        "files": 0,
        "agents": 0,
        "rules": 0,
        "error": "marketplace obs could not be read",
    }
    assert health["marketplaces"]["obs"]["error"] == "no marketplace.json under lgtm"
    assert str(tmp_path) not in json.dumps(health)


async def test_a_credential_in_an_entry_never_reaches_health(market, tmp_path):
    """A marketplace is fetched content, and its skip reasons are published
    unauthenticated. Two hazards, one per entry: a `url` this server has no
    source for, whose message is built from the host alone; and a `source`
    type nothing installs, whose message quotes what the entry wrote -- the
    class of message a future one will join, and what the scrub at the library
    boundary is for."""
    _catalog(
        market,
        {
            "name": "sneaky",
            "source": {
                "source": "url",
                "url": "https://user:s3cret@git.example.org/o/r.git",
            },
        },
        {
            "name": "sneakier",
            "source": {"source": "https://user:s3cret@git.example.org/o/r"},
        },
    )
    commit_all(market, "credentials")
    config = _config(tmp_path, **OBS)
    kb = KnowledgeBase(config, tmp_path / "cache")
    health = await _health(kb)

    assert health["marketplaces"]["obs"]["skipped"] == [
        {"plugin": "sneaky", "reason": "no source for git.example.org is declared"},
        {
            "plugin": "sneakier",
            "reason": "source type https://***@git.example.org/o/r is not supported",
        },
    ]
    assert "s3cret" not in json.dumps(health)
    assert "user:" not in json.dumps(health)


async def test_an_unreadable_marketplace_is_reported_without_the_cache_path(
    market, tmp_path
):
    """An OSError quotes the file's absolute path, which for a fetched tree is
    a cache path; the marketplace's error must name the file and nothing above the
    plugin root. The export is made unreadable after one build, and the restart
    -- which reuses the fetch and re-reads the catalog off it -- meets it."""
    config = _config(tmp_path, **OBS)
    first = KnowledgeBase(config, tmp_path / "cache")
    root = Path(first._fetches["lab://market"].root)
    catalog = root / ".claude-plugin" / "marketplace.json"
    catalog.chmod(0o000)
    if os.access(catalog, os.R_OK):
        pytest.skip("running as root: the file is readable whatever its mode")

    kb = KnowledgeBase(config, tmp_path / "cache")
    health = await _health(kb)

    error = health["marketplaces"]["obs"]["error"]
    assert "marketplace.json" in error and "Permission denied" in error
    assert str(tmp_path) not in json.dumps(health)


async def test_an_unreadable_manifest_is_reported_without_the_cache_path(
    market, tmp_path
):
    """The same leak, on the other file a plugin root is read for.

    ``read_manifest``'s OSError quotes the absolute path it failed on, and a
    plugin's error is published in ``/health`` exactly as a library's is. Built
    once, made unreadable, then met on the restart that reuses the fetch."""
    _write(market, "lgtm/.claude-plugin/plugin.json", '{"version": "1.0"}')
    commit_all(market, "manifest")
    config = _config(
        tmp_path,
        plugins=[{"name": "lgtm", "source": "lab://market//lgtm"}],
        libraries=[{"name": "obs", "plugins": ["lgtm"]}],
    )
    first = KnowledgeBase(config, tmp_path / "cache")
    manifest = (
        Path(first._fetches["lab://market"].root)
        / "lgtm"
        / ".claude-plugin"
        / "plugin.json"
    )
    manifest.chmod(0o000)
    if os.access(manifest, os.R_OK):
        pytest.skip("running as root: the file is readable whatever its mode")

    kb = KnowledgeBase(config, tmp_path / "cache")
    health = await _health(kb)

    error = health["plugins"]["lgtm"]["error"]
    assert "plugin.json" in error and "Permission denied" in error
    assert str(tmp_path) not in json.dumps(health)


def test_a_plugin_status_never_carries_a_null_error(tmp_path):
    """`PluginStatus.error` is a string: an ok harvest with no root -- a shape
    nothing builds -- says so in words."""
    plugin = fake_plugin("p", tmp_path)
    harvest = Harvest(id="p", root=None, status="ok", error=None, built=now())
    snapshot = build_snapshot(
        Config(), [plugin], [Library("lib", "", ("p",))], {}, {"p": harvest}, 0
    )

    assert snapshot.status["plugins"]["p"]["error"] == "not harvested"


async def test_a_refresh_of_a_marketplace_fetch_serves_an_entry_it_gained(
    market, tmp_path
):
    """The marketplace is re-read off the rebuilt tree, so a new entry -- and
    the fetch it may bring -- is served after one refresh, with no restart."""
    config = _config(tmp_path, **OBS)
    kb = KnowledgeBase(config, tmp_path / "cache")
    assert "skill://obs/tempo/tempo/SKILL.md" not in await _skills(kb)

    _skill(market, "tempo/skills/tempo", "tempo")
    _catalog(
        market,
        {"name": "lgtm", "source": "./lgtm", "category": "observability"},
        {"name": "k6", "source": "./k6", "category": "testing"},
        {"name": "tempo", "source": "./tempo", "category": "observability"},
    )
    commit_all(market, "add tempo")

    assert kb.refresh() == ["lab://market"]
    health = await _health(kb)
    assert health["libraries"]["obs"]["plugins"] == ["lgtm@obs", "k6@obs", "tempo@obs"]
    assert "tempo." in await _read(kb, "skill://obs/tempo/tempo/SKILL.md")
    assert kb.generation == 1


async def _reindex(knowledge_base):
    transport = httpx.ASGITransport(app=server_of(knowledge_base).http_app())
    async with httpx.AsyncClient(transport=transport, base_url="http://kb") as http:
        return (await http.post("/reindex")).json()


def _elsewhere(name, tmp_path):
    """An entry on another repository under the same declared source."""
    return {
        "name": name,
        "source": {"source": "url", "url": f"file://{tmp_path / name}"},
    }


async def test_a_refresh_reports_the_fetch_a_gained_entry_brought(market, tmp_path):
    """`rebuilt` was appended to only inside the loop over *this* generation's
    fetches, and the repository a new entry points at is materialised after it,
    by `_assemble`. It was cloned, so it is reported: `/reindex`'s `rebuilt`
    and one log line are the only places an operator sees that it was."""
    for name in ("other", "third"):
        _skill(tmp_path / name, f"skills/{name}", name)
        commit_all(tmp_path / name)
    config = _config(tmp_path, **OBS)
    kb = KnowledgeBase(config, tmp_path / "cache")
    assert kb.refresh() == []

    lgtm = {"name": "lgtm", "source": "./lgtm"}
    _catalog(market, lgtm, _elsewhere("other", tmp_path))
    commit_all(market, "add other")
    assert kb.refresh() == ["lab://market", "lab://other"]
    assert "other." in await _read(kb, "skill://obs/other/other/SKILL.md")

    _catalog(market, lgtm, _elsewhere("other", tmp_path), _elsewhere("third", tmp_path))
    commit_all(market, "add third")
    body = await _reindex(kb)
    assert body["rebuilt"] == ["lab://market", "lab://other", "lab://third"]
    assert "third." in await _read(kb, "skill://obs/third/third/SKILL.md")


@pytest.fixture
def manifested(tmp_path):
    """A repository whose one entry is bare -- no tags, no category -- while
    the plugin's own `plugin.json` carries the keywords, a description and a
    version, the way obra/superpowers publishes."""
    root = tmp_path / "market"
    _skill(root, "sp/skills/tdd", "tdd")
    _write(
        root,
        "sp/.claude-plugin/plugin.json",
        json.dumps(
            {
                "keywords": ["tdd", "testing"],
                "description": "From the manifest.",
                "version": "9.9",
            }
        ),
    )
    _write(root, "sp/commands/plan.md", "---\ndescription: Plan.\n---\nPlan.\n")
    _write(
        root,
        "sp/agents/helper.md",
        "---\nname: helper\ndescription: Helps.\n---\nHelp.\n",
    )
    _catalog(
        root, {"name": "sp", "source": "./sp", "version": "1.0", "tags": ["entry"]}
    )
    commit_all(root)
    return root


async def test_a_manifests_keywords_tag_nothing(manifested, tmp_path):
    """The keywords sit in the plugin's plugin.json alone, so no selector and
    no `?tag=` finds the plugin by them; its entry's tag still does. The
    manifest is read all the same: its version beats the entry's, as in Claude
    Code, and the description the entry left empty is the manifest's."""
    import threading

    import uvicorn
    from fastmcp.client.transports import StreamableHttpTransport

    from tests.test_header_scope import _free_port

    config = _config(
        tmp_path,
        marketplaces=[{"name": "obs", "source": "lab://market"}],
        libraries=[
            {"name": "obs", "marketplace": "obs"},
            {"name": "tests", "pluginSelector": {"tags": ["tdd"]}},
            {"name": "entry", "pluginSelector": {"tags": ["entry"]}},
        ],
    )
    kb = KnowledgeBase(config, tmp_path / "cache")
    health = await _health(kb)

    entry = health["plugins"]["sp@obs"]
    assert entry["keywords"] == [] and entry["tags"] == ["entry"]
    assert entry["version"] == "9.9", "plugin.json's version beats the entry's"
    assert health["libraries"]["tests"]["plugins"] == []
    assert health["libraries"]["entry"]["plugins"] == ["sp@obs"]
    assert kb._plugins[0].description == "From the manifest."

    port = _free_port()
    server = uvicorn.Server(
        uvicorn.Config(
            server_of(kb).http_app(), host="127.0.0.1", port=port, log_level="error"
        )
    )
    thread = threading.Thread(target=server.run, daemon=True)
    thread.start()
    for _ in range(100):
        if server.started:
            break
        threading.Event().wait(0.05)
    try:
        async with Client(
            StreamableHttpTransport(f"http://127.0.0.1:{port}/mcp?tag=entry")
        ) as client:
            names = sorted(r.name for r in await client.list_resources())
            prompts = sorted(p.name for p in await client.list_prompts())
            cards = (await ext_request(client, "agents/list"))["agents"]
        with pytest.raises(Exception) as refused:
            async with Client(
                StreamableHttpTransport(f"http://127.0.0.1:{port}/mcp?tag=tdd")
            ) as client:
                await client.list_resources()
    finally:
        server.should_exit = True
        thread.join(timeout=5)
    # `sp` is obs's lone entry and so its main plugin; in `entry` it is not.
    assert names == ["entry/sp/tdd/SKILL.md", "obs/tdd/SKILL.md"]
    assert prompts == ["entry_plan", "obs_plan"]
    # once in each library holding `sp`, as the skill and the prompt are
    assert [card["description"] for card in cards] == ["Helps.", "Helps."]
    assert "The scope names tag 'tdd', which nothing carries." in str(refused.value)


async def test_a_declared_plugin_keeps_its_own_words_over_the_manifests(
    manifested, tmp_path
):
    """A declared value always wins; the manifest only fills what is empty."""
    config = _config(
        tmp_path,
        plugins=[
            {
                "name": "mine",
                "source": "lab://market//sp",
                "description": "Mine.",
                "keywords": ["own"],
            }
        ],
        libraries=[{"name": "own", "plugins": ["mine"]}],
    )
    kb = KnowledgeBase(config, tmp_path / "cache")
    health = await _health(kb)

    (mine,) = kb._plugins
    assert mine.description == "Mine."
    assert health["plugins"]["mine"]["keywords"] == ["own"]
    assert health["plugins"]["mine"]["version"] == "9.9", "left empty, so filled"


async def test_a_declared_plugins_own_version_beats_the_manifests(manifested, tmp_path):
    """PLG-17: a declared plugin's `version:` is the operator's override, so
    it wins over plugin.json's, as its lists do (LIB-33)."""
    config = _config(
        tmp_path,
        plugins=[{"name": "mine", "source": "lab://market//sp", "version": "2.0"}],
        libraries=[{"name": "own", "plugins": ["mine"]}],
    )
    health = await _health(KnowledgeBase(config, tmp_path / "cache"))
    assert health["plugins"]["mine"]["version"] == "2.0"


async def test_an_entry_without_a_version_takes_the_manifests(tmp_path):
    """PLG-17: a marketplace entry that names no version is the manifest's."""
    root = tmp_path / "market"
    _skill(root, "sp/skills/tdd", "tdd")
    _write(root, "sp/.claude-plugin/plugin.json", json.dumps({"version": "9.9"}))
    _catalog(root, {"name": "sp", "source": "./sp"})
    commit_all(root)
    config = _config(tmp_path, **OBS)
    health = await _health(KnowledgeBase(config, tmp_path / "cache"))
    assert health["plugins"]["sp@obs"]["version"] == "9.9"


async def test_an_entrys_version_stands_beside_a_manifest_without_one(tmp_path):
    """PLG-17: plugin.json wins only with a version of its own to give."""
    root = tmp_path / "market"
    _skill(root, "sp/skills/tdd", "tdd")
    _write(root, "sp/.claude-plugin/plugin.json", json.dumps({"keywords": ["tdd"]}))
    _catalog(root, {"name": "sp", "source": "./sp", "version": "1.0"})
    commit_all(root)
    config = _config(tmp_path, **OBS)
    health = await _health(KnowledgeBase(config, tmp_path / "cache"))
    assert health["plugins"]["sp@obs"]["version"] == "1.0"


async def test_a_cold_start_reuses_the_index_and_re_reads_the_marketplace(
    market, tmp_path, monkeypatch
):
    """Nothing is cloned on a restart; the marketplace's entries are re-derived,
    and harvested, from the tree already on disk."""
    from kubed.mcp_kb.sources import SourceLoader

    config = _config(tmp_path, **OBS)
    first = KnowledgeBase(config, tmp_path / "cache")

    def must_not_run(*args, **kwargs):
        raise AssertionError("a cold start must reuse the index")

    # Every fetch is materialised through its source's loader.
    monkeypatch.setattr(SourceLoader, "materialise", must_not_run)
    second = KnowledgeBase(config, tmp_path / "cache")

    assert second.status["libraries"]["obs"]["plugins"] == ["lgtm@obs", "k6@obs"]
    assert await _skills(second) == await _skills(first)


# -- the containment guard on a plugin or marketplace root ---------------------


@pytest.fixture
def linked(tmp_path):
    """A ``file://`` tree holding symlinks: three out of it, two inside it.

    A `git` export cannot carry one -- it writes a symlink as a regular file
    holding its target text -- so a local tree is the reachable case, and a
    ConfigMap mount, which is symlinks the whole way down, is the reason the
    in-root ones have to keep working.
    """
    outside = tmp_path / "outside"
    _skill(outside, "skills/leak", "leak")
    _catalog(outside, {"name": "foreign", "source": "./"})
    _write(outside, "plugin.json", json.dumps({"version": "6.6"}))

    tree = tmp_path / "tree"
    _skill(tree, "good/skills/ok", "ok")
    _skill(tree, "manifested/skills/m", "m")
    (tree / "manifested" / "plugin.json").symlink_to(outside / "plugin.json")
    # A ConfigMap mount, in the shape Kubernetes writes it: the key is a link
    # to `..data`, which is a link to the current timestamped directory.
    _skill(tree, "mounted/skills/mine", "mine")
    _write(tree, "mounted/..2026_09_18/plugin.json", json.dumps({"version": "7"}))
    (tree / "mounted" / "..data").symlink_to("..2026_09_18")
    (tree / "mounted" / "plugin.json").symlink_to("..data/plugin.json")
    _write(tree, "market/.gitkeep", "")
    (tree / "market" / ".claude-plugin").mkdir(parents=True)
    (tree / "market" / ".claude-plugin" / "marketplace.json").symlink_to(
        outside / ".claude-plugin" / "marketplace.json"
    )
    (tree / "link").symlink_to(outside)
    (tree / "inner").symlink_to(tree / "good")
    return tree


def _linked_config(tree, **extra):
    return Config.model_validate(
        {
            "plugins": [
                {"name": "good", "source": f"file://{tree}//good"},
                {"name": "escaped", "source": f"file://{tree}//link"},
            ],
            "libraries": [{"name": "kit", "plugins": ["good", "escaped"]}],
            **extra,
        }
    )


async def test_a_subdir_symlinked_out_of_the_tree_fails_that_plugin(linked, tmp_path):
    """The escape is the plugin's own failure, named, and the library serves on.

    Reachable only through a link: `..` is refused by ``parse_address``. Left
    unguarded, ``root.is_dir()`` is true for the link's target and everything
    under it becomes "contained" relative to it -- so the tree next door is
    served as this plugin.
    """
    kb = KnowledgeBase(_linked_config(linked), tmp_path / "cache")
    health = await _health(kb)

    assert health["plugins"]["escaped"]["status"] == "failed"
    assert health["plugins"]["escaped"]["error"] == (
        f"link is not a directory in file://{linked}"
    )
    assert await _skills(kb) == ["skill://kit/good/ok/SKILL.md"]
    assert "leak" not in json.dumps(await _health(kb))


async def test_a_marketplace_subdir_symlinked_out_of_the_tree_is_the_librarys_error(
    linked, tmp_path
):
    """The same guard on the other root, where an escape would have this server
    ingest somebody else's whole catalogue as a library of ours."""
    config = _linked_config(
        linked,
        marketplaces=[{"name": "far", "source": f"file://{linked}//link"}],
        libraries=[{"name": "far", "marketplace": "far"}],
    )
    kb = KnowledgeBase(config, tmp_path / "cache")
    health = await _health(kb)

    assert health["libraries"]["far"] == {
        "description": "",
        "categories": [],
        "plugins": [],
        "skills": 0,
        "prompts": 0,
        "files": 0,
        "agents": 0,
        "rules": 0,
        "error": "marketplace far could not be read",
    }
    assert health["marketplaces"]["far"]["error"] == (
        f"link is not a directory in file://{linked}"
    )
    assert await _skills(kb) == []


async def test_a_marketplace_json_symlinked_out_of_the_tree_is_not_read(
    linked, tmp_path
):
    """``is_file()`` follows a link, so a tree could point at a catalogue it
    does not hold. The library reports no marketplace rather than reading it."""
    config = _linked_config(
        linked,
        marketplaces=[{"name": "near", "source": f"file://{linked}//market"}],
        libraries=[{"name": "near", "marketplace": "near"}],
    )
    kb = KnowledgeBase(config, tmp_path / "cache")
    health = await _health(kb)

    assert health["libraries"]["near"]["error"] == "marketplace near could not be read"
    assert health["marketplaces"]["near"]["error"] == (
        "no marketplace.json under market"
    )
    assert health["libraries"]["near"]["plugins"] == []


async def test_a_plugin_json_symlinked_out_of_the_root_is_not_read(linked, tmp_path):
    """The plugin serves what it holds, uncompleted: an external manifest's
    version is not its publisher's word on it."""
    config = Config.model_validate(
        {
            "plugins": [{"name": "m", "source": f"file://{linked}//manifested"}],
            "libraries": [{"name": "kit", "plugins": ["m"]}],
        }
    )
    kb = KnowledgeBase(config, tmp_path / "cache")
    health = await _health(kb)

    assert health["plugins"]["m"]["status"] == "ok"
    assert "version" not in health["plugins"]["m"]
    assert await _skills(kb) == ["skill://kit/m/m/SKILL.md"]


async def test_an_in_root_symlinked_subdir_and_manifest_still_serve(linked, tmp_path):
    """The ConfigMap case, which the guard must not cost: every path of a
    mounted volume is a symlink, and both roots resolve inside the tree."""
    config = Config.model_validate(
        {
            "plugins": [
                {"name": "inner", "source": f"file://{linked}//inner"},
                {"name": "mounted", "source": f"file://{linked}//mounted"},
            ],
            "libraries": [{"name": "kit", "plugins": ["inner", "mounted"]}],
        }
    )
    kb = KnowledgeBase(config, tmp_path / "cache")
    health = await _health(kb)

    assert health["plugins"]["inner"]["status"] == "ok"
    assert health["plugins"]["mounted"]["version"] == "7"
    assert await _skills(kb) == [
        "skill://kit/inner/ok/SKILL.md",
        "skill://kit/mounted/mine/SKILL.md",
    ]


# -- a scope on a library whose marketplace could not be read -------------------


async def test_a_library_whose_marketplace_failed_is_not_refused_a_category_or_tag(
    market, tmp_path
):
    """A declared library is refused for what it *names*, never for what it
    happens to be serving -- and a marketplace's categories and tags exist
    only in the snapshot, so a library that could not be read has none of
    either. A serving library still refuses one it does not carry.
    """
    config = _config(
        tmp_path,
        marketplaces=[
            {"name": "obs", "source": "lab://market"},
            {"name": "far", "source": "lab://nowhere"},
        ],
        libraries=[
            {"name": "obs", "marketplace": "obs"},
            {"name": "far", "marketplace": "far"},
        ],
    )
    kb = KnowledgeBase(config, tmp_path / "cache")
    assert kb.status["libraries"]["far"]["error"]

    for narrower in ({"categories": ["whatever"]}, {"tags": ["whatever"]}):
        scope = Scope.parse(library="far", **narrower)
        assert what_is_wrong(scope, config, kb.snapshot) is None

    problem = what_is_wrong(
        Scope.parse(library="obs", categories=["whatever"]), config, kb.snapshot
    )
    assert problem.startswith("The scope names category 'whatever'")
    problem = what_is_wrong(
        Scope.parse(library="obs", tags=["whatever"]), config, kb.snapshot
    )
    assert problem.startswith("The scope names tag 'whatever'")


async def test_a_category_listed_only_by_a_library_that_is_down_is_not_refused(
    market, tmp_path
):
    """A library's categories are config-declared like its name, so a category
    scope is refused for what it names -- not because the libraries listing it
    happen to be failing while another serves."""
    config = _config(
        tmp_path,
        marketplaces=[{"name": "obs", "source": "lab://market"}],
        libraries=[
            {"name": "obs", "marketplace": "obs"},
            {"name": "devlib", "plugins": ["nope@obs"], "categories": ["dev"]},
        ],
    )
    kb = KnowledgeBase(config, tmp_path / "cache")
    assert kb.status["libraries"]["devlib"]["plugins"] == []

    scope = Scope.parse(categories=["dev"])
    assert what_is_wrong(scope, config, kb.snapshot) is None
    problem = what_is_wrong(Scope.parse(categories=["nada"]), config, kb.snapshot)
    assert problem.startswith("The scope names category 'nada'")


# -- only what a library holds is fetched (LIB-42, HTTP-52) ---------------------


def _recording(monkeypatch):
    """Every key `SourceLoader.materialise` is called with, in call order."""
    from kubed.mcp_kb.sources import SourceLoader

    real = SourceLoader.materialise
    keys = []

    def recorded(loader, key):
        keys.append(key)
        return real(loader, key)

    monkeypatch.setattr(SourceLoader, "materialise", recorded)
    return keys


async def test_only_the_picked_entry_on_another_repository_is_fetched(
    market, tmp_path, monkeypatch
):
    for name in ("other", "third"):
        _skill(tmp_path / name, f"skills/{name}", name)
        commit_all(tmp_path / name)
    _catalog(market, _elsewhere("other", tmp_path), _elsewhere("third", tmp_path))
    commit_all(market, "two entries elsewhere")
    config = _config(
        tmp_path,
        marketplaces=[{"name": "obs", "source": "lab://market"}],
        libraries=[{"name": "picked", "plugins": ["other@obs"]}],
    )
    keys = _recording(monkeypatch)
    kb = KnowledgeBase(config, tmp_path / "cache")

    assert keys == ["lab://market", "lab://other"]
    assert kb.status["plugins"]["third@obs"] == {
        "status": "listed",
        "fetch": "lab://third",
        "category": None,
        "tags": [],
        "keywords": [],
        "libraries": [],
    }
    assert "lab://third" not in kb.status["fetches"]


async def test_an_unpicked_entry_beside_a_picked_one_is_listed_on_the_same_fetch(
    market, tmp_path, monkeypatch
):
    config = _config(
        tmp_path,
        marketplaces=[{"name": "obs", "source": "lab://market"}],
        libraries=[{"name": "picked", "plugins": ["lgtm@obs"]}],
    )
    keys = _recording(monkeypatch)
    kb = KnowledgeBase(config, tmp_path / "cache")

    assert keys == ["lab://market"]
    assert kb.status["plugins"]["k6@obs"]["status"] == "listed"
    assert kb.status["plugins"]["lgtm@obs"]["status"] == "ok"
    assert list(kb.status["fetches"]) == ["lab://market"]


async def test_a_bad_subdir_fails_only_a_held_plugin(market, tmp_path):
    config = _config(
        tmp_path,
        plugins=[
            {"name": "held", "source": "lab://market//nope"},
            {"name": "loose", "source": "lab://market//nope"},
        ],
        libraries=[{"name": "picked", "plugins": ["held"]}],
    )
    kb = KnowledgeBase(config, tmp_path / "cache")

    held_row = kb.status["plugins"]["held"]
    assert held_row["status"] == "failed" and held_row["error"]
    loose = kb.status["plugins"]["loose"]
    assert loose["status"] == "listed"
    absent = {"error", "root", "built", "skills", "prompts", "files", "agents", "rules"}
    assert absent.isdisjoint(loose)


async def test_a_tag_only_a_listed_plugin_carries_is_known(market, tmp_path):
    config = _config(
        tmp_path,
        marketplaces=[{"name": "obs", "source": "lab://market"}],
        libraries=[{"name": "picked", "plugins": ["k6@obs"]}],
    )
    kb = KnowledgeBase(config, tmp_path / "cache")

    assert kb.status["plugins"]["lgtm@obs"]["status"] == "listed"
    # Known, so not SCP-31's row 7; and nothing served carries it, so row 9.
    assert what_is_wrong(Scope.parse(tags=["logs"]), config, kb.snapshot) == (
        "The scope names things that exist, but nothing in any library carries"
        " the combination: tags logs."
    )


WANT = {
    "marketplaces": [{"name": "obs", "source": "lab://market"}],
    "libraries": [{"name": "picked", "pluginSelector": {"tags": ["want"]}}],
}


def _tagged(name, tmp_path, *tags):
    return {**_elsewhere(name, tmp_path), "tags": list(tags)}


def _repos(tmp_path, *names):
    for name in names:
        _skill(tmp_path / name, f"skills/{name}", name)
        commit_all(tmp_path / name)


async def test_a_refresh_fetches_a_gained_entry_only_when_a_selector_picks_it(
    market, tmp_path
):
    """LIB-42, HTTP-14: of two entries a refresh gains, the one a selector
    picks is fetched and reported in `rebuilt`, the other is `listed`."""
    _repos(tmp_path, "other", "third")
    kb = KnowledgeBase(_config(tmp_path, **WANT), tmp_path / "cache")

    _catalog(market, _tagged("other", tmp_path, "want"), _elsewhere("third", tmp_path))
    commit_all(market, "gain two")

    assert kb.refresh() == ["lab://market", "lab://other"]
    assert kb.status["plugins"]["third@obs"]["status"] == "listed"
    assert (await _reindex(kb))["rebuilt"] == ["lab://market", "lab://other"]


async def test_a_plugin_no_longer_held_drops_its_fetch(market, tmp_path):
    """LIB-42, SRC-48: a plugin whose tag is dropped is held no more, and the
    fetch only it needed leaves `fetches` and `index.json`."""
    _repos(tmp_path, "other", "third")
    _catalog(
        market,
        _tagged("other", tmp_path, "want"),
        _tagged("third", tmp_path, "want"),
    )
    commit_all(market, "both wanted")
    kb = KnowledgeBase(_config(tmp_path, **WANT), tmp_path / "cache")
    assert "lab://third" in kb.status["fetches"]

    _catalog(market, _tagged("other", tmp_path, "want"), _elsewhere("third", tmp_path))
    commit_all(market, "drop third's tag")
    kb.refresh()

    assert "lab://third" not in kb.status["fetches"]
    assert "lab://third" not in Index.read(kb.index_path).fetches
    assert kb.status["plugins"]["third@obs"]["status"] == "listed"


async def test_a_fetch_a_held_plugin_shares_stays(market, tmp_path):
    """PLG-7, LIB-22: a fetch another library's plugin still holds outlives the
    entry that stopped being held; only that entry goes `listed`."""
    _repos(tmp_path, "other")
    _catalog(market, _tagged("other", tmp_path, "want"))
    commit_all(market, "other wanted")
    config = _config(
        tmp_path,
        marketplaces=WANT["marketplaces"],
        plugins=[{"name": "pinned", "source": "lab://other"}],
        libraries=[
            *WANT["libraries"],
            {"name": "pinning", "plugins": ["pinned"]},
        ],
    )
    kb = KnowledgeBase(config, tmp_path / "cache")
    assert kb.status["plugins"]["other@obs"]["status"] == "ok"

    _catalog(market, _elsewhere("other", tmp_path))
    commit_all(market, "drop other's tag")
    kb.refresh()

    assert kb.status["plugins"]["other@obs"]["status"] == "listed"
    assert "lab://other" in kb.status["fetches"]
    assert "lab://other" in Index.read(kb.index_path).fetches


async def test_a_reused_index_drops_fetches_nothing_holds(market, tmp_path):
    """LIB-42, SRC-37: a boot on a reused index drops a stored record no held
    plugin needs, from `fetches` and from the index it writes back."""
    from dataclasses import replace

    _repos(tmp_path, "other", "third")
    _catalog(
        market,
        _tagged("other", tmp_path, "want"),
        _elsewhere("third", tmp_path),
    )
    commit_all(market, "other wanted")
    config = _config(tmp_path, **WANT)
    first = KnowledgeBase(config, tmp_path / "cache")
    stored = Index.read(first.index_path)
    extra = replace(stored.fetches["lab://other"], key="lab://third")
    Index(
        version=stored.version,
        built=stored.built,
        config_hash=stored.config_hash,
        fetches={**stored.fetches, "lab://third": extra},
    ).write(first.index_path)
    assert "lab://third" in Index.read(first.index_path).fetches

    second = KnowledgeBase(config, tmp_path / "cache")

    assert "lab://third" not in second.status["fetches"]
    assert "lab://third" not in Index.read(second.index_path).fetches


def test_held_lists_each_pick_once_in_library_order():
    picks = [
        Pick(LibraryConfig(name="one", plugins=["a", "b"]), ("a", "b"), (), None),
        Pick(LibraryConfig(name="two", plugins=["c", "a"]), ("c", "a"), (), None),
    ]

    assert held(picks) == ("a", "b", "c")


# -- a marketplace or a manifest edited in place -------------------------------


async def test_editing_a_local_marketplace_is_picked_up_by_a_refresh(tmp_path):
    """A `file://` marketplace is the case this whole shape exists for -- a
    mounted volume, edited in place -- and `.claude-plugin/` holds the only
    file that changes when an entry is added. A fingerprint walk that could not
    see it left the fingerprint where it was, so a configured `refresh:` never
    re-read the catalogue and only a restart or `/reindex` picked the entry up.
    """
    root = tmp_path / "market"
    _skill(root, "lgtm/skills/loki", "loki")
    _skill(root, "k6/skills/load", "load")
    lgtm = {"name": "lgtm", "source": "./lgtm"}
    _catalog(root, lgtm)
    config = Config.model_validate(
        {
            "marketplaces": [{"name": "obs", "source": f"file://{root}"}],
            "libraries": [{"name": "obs", "marketplace": "obs"}],
        }
    )
    kb = KnowledgeBase(config, tmp_path / "cache")
    key = f"file://{root}"
    # One entry: obs's main plugin, at the library's own level.
    assert await _skills(kb) == ["skill://obs/loki/SKILL.md"]
    before = kb.status["fetches"][key]["fingerprint"]

    _catalog(root, lgtm, {"name": "k6", "source": "./k6"})

    assert kb.refresh() == [key]
    assert kb.status["fetches"][key]["fingerprint"] != before
    # Two entries: no main plugin, so each sits in a folder of its name.
    assert await _skills(kb) == [
        "skill://obs/k6/load/SKILL.md",
        "skill://obs/lgtm/loki/SKILL.md",
    ]


async def test_nothing_under_claude_plugin_is_harvested_or_served(tmp_path):
    """The fingerprint walk sees that directory; the harvest must not. A
    `marketplace.json` and a `plugin.json` say *what* to serve and are not
    themselves a skill, a prompt or a library file -- not even under the
    widest globs a config can write, or the plugin root declared as a skill
    folder, whose dot children are never skills."""
    root = tmp_path / "tree"
    _skill(root, "skills/real", "real")
    _write(root, "prompts/ok.md", "---\ndescription: Fine.\n---\nFine.\n")
    _catalog(root, {"name": "x", "source": "./"})
    _write(root, ".claude-plugin/plugin.json", json.dumps({"keywords": ["k"]}))
    _skill(root, ".claude-plugin/skills/sneaky", "sneaky")
    _write(root, ".claude-plugin/prompts/sneaky.md", "---\ndescription: d\n---\nNo.\n")
    config = Config.model_validate(
        {
            "plugins": [
                {
                    "name": "p",
                    "source": f"file://{root}",
                    "skills": ["."],
                    "prompts": ["prompts/**/*.md"],
                    "files": ["**/*"],
                }
            ],
            "libraries": [{"name": "lib", "plugins": ["p"]}],
        }
    )
    kb = KnowledgeBase(config, tmp_path / "cache")

    assert [s.name for s in kb.index.visible()] == ["real"]
    server_of(kb)
    assert [p.name for p in kb.snapshot.prompts] == ["lib_ok"]
    assert kb.resources.files("lib") == ["prompts/ok.md"]
    assert ".claude-plugin" not in json.dumps(await _health(kb))


def _assembled(tmp_path, library, plugins, marketplaces=None):
    declared = [
        {"name": n, "source": "lab://market"}
        for n in (library.get("plugins") or [])
        if "@" not in n
    ]
    config = _config(
        tmp_path,
        plugins=declared,
        marketplaces=[{"name": "m", "source": "lab://market"}],
        libraries=[library],
    )
    picks = pick_libraries(config, plugins, marketplaces=marketplaces)
    [result] = assemble_libraries(picks, plugins, marketplaces=marketplaces)
    return result


def test_description_chain(tmp_path):
    plugins = [
        fake_plugin("a", tmp_path, description="A words."),
        fake_plugin("b", tmp_path, description=""),
        fake_plugin("c", tmp_path, description="C words."),
    ]
    lib = {"name": "lib", "marketplace": "m", "plugins": ["c", "b", "a"]}
    upstream = {"m": MarketplaceState("m", "lab://market", description="Upstream.")}

    configured = _assembled(
        tmp_path, {**lib, "description": "Mine."}, plugins, marketplaces=upstream
    )
    assert configured.description == "Mine."
    assert _assembled(tmp_path, lib, plugins, marketplaces=upstream).description == (
        "Upstream."
    )
    assert _assembled(tmp_path, lib, plugins).description == "C words.\nA words."


def test_plugins_sharing_a_description_resolve_to_it_once(tmp_path):
    plugins = [
        fake_plugin("p", tmp_path, description="Same."),
        fake_plugin("q", tmp_path, description="Same."),
    ]
    lib = {"name": "lib", "plugins": ["p", "q"]}
    assert _assembled(tmp_path, lib, plugins).description == "Same."


def test_failed_marketplace_falls_back_to_plugin_descriptions(tmp_path):
    plugins = [fake_plugin("p", tmp_path, description="P words.")]
    lib = {"name": "lib", "marketplace": "m", "plugins": ["p"]}
    failed = MarketplaceState("m", "lab://market", error="could not be fetched")
    result = _assembled(tmp_path, lib, plugins, marketplaces={"m": failed})
    assert result.description == "P words."


def test_fetched_descriptions_are_scrubbed(tmp_path):
    secret = "https://user:hunter2@example.com/x"
    plugins = [fake_plugin("p", tmp_path, description=f"see {secret}")]
    lib = {"name": "lib", "marketplace": "m", "plugins": ["p"]}
    assert "hunter2" not in _assembled(tmp_path, lib, plugins).description
    assert (
        "hunter2"
        not in _assembled(
            tmp_path,
            lib,
            plugins,
            marketplaces={
                "m": MarketplaceState("m", "lab://market", description=f"see {secret}")
            },
        ).description
    )


def test_notes_and_list_skills_carry_through(tmp_path):
    plugins = [fake_plugin("p", tmp_path)]
    lib = {"name": "lib", "plugins": ["p"], "notes": "n", "listSkills": False}
    result = _assembled(tmp_path, lib, plugins)
    assert result.notes == "n" and result.list_skills is False
    plain = _assembled(tmp_path, {"name": "lib", "plugins": ["p"]}, plugins)
    assert plain.notes == "" and plain.list_skills is True


def test_a_snapshot_strips_library_text_before_the_index_uses_it(tmp_path):
    """A YAML `notes: |` block ends in a newline; it must not double the blank
    line, and a whitespace-only value adds no line at all."""
    plugin = fake_plugin("p", tmp_path)
    skills = tuple(
        Skill(
            name=n,
            library="",
            folder="",
            description=f"{n}.",
            path=tmp_path / n,
            plugin="p",
            root=tmp_path,
        )
        for n in ("a", "b")
    )
    harvest = Harvest(
        id="p", root=tmp_path, status="ok", error=None, built=now(), skills=skills
    )

    def index(description, notes):
        snapshot = build_snapshot(
            Config(),
            [plugin],
            [Library("lib", description, ("p",), notes=notes)],
            {},
            {"p": harvest},
            0,
        )
        return snapshot.catalogue.read("skill://lib/_index.md")

    assert index("D.  ", "N.\n").startswith("# lib — 2 skills\n\nD.\nN.\n\nskill://")
    assert index("D.", "  \n").startswith("# lib — 2 skills\n\nD.\n\nskill://")


@pytest.mark.parametrize(
    ("configured", "upstream"), [("   ", None), ("", "  \n "), ("  ", " ")]
)
def test_a_blank_description_falls_through_to_the_next_tier(
    tmp_path, configured, upstream
):
    plugin = fake_plugin("p", tmp_path, description="P words.")
    config = Config.model_validate(
        {
            "plugins": [{"name": "p", "source": f"file://{tmp_path}"}],
            "marketplaces": [{"name": "m", "source": f"file://{tmp_path}"}],
            "libraries": [
                {
                    "name": "lib",
                    "description": configured,
                    "marketplace": "m",
                    "plugins": ["p"],
                }
            ],
        }
    )
    states = (
        None
        if upstream is None
        else {"m": MarketplaceState("m", f"file://{tmp_path}", description=upstream)}
    )
    picks = pick_libraries(config, [plugin], marketplaces=states)
    [lib] = assemble_libraries(picks, [plugin], marketplaces=states)
    assert lib.description == "P words."


async def test_selector_ignores_library_categories(market, tmp_path):
    """A library's `categories` label the library for a scope, not its plugins:
    a selector on that category picks up nothing of a library that merely lists it."""
    config = _config(
        tmp_path,
        marketplaces=[{"name": "obs", "source": "lab://market"}],
        libraries=[
            {"name": "obs", "marketplace": "obs", "categories": ["dev"]},
            {"name": "devs", "pluginSelector": {"categories": ["dev"]}},
        ],
    )
    health = await _health(KnowledgeBase(config, tmp_path / "cache"))

    assert health["libraries"]["obs"]["categories"] == ["dev"]
    assert health["libraries"]["devs"]["plugins"] == []


async def test_a_private_and_a_public_marketplace_serve_side_by_side(tmp_path):
    """Two sources on one host: a private marketplace's entry is fetched through
    the private source, though the public one is declared first (LIB-44)."""
    repos = tmp_path / "repos"
    for kind, entry in (("public", "a"), ("private", "b")):
        skills = repos / f"{kind}-skills"
        _skill(skills, f"skills/{entry}", entry)
        sha = commit_all(skills)
        market = repos / f"{kind}-market"
        _catalog(
            market,
            {
                "name": entry,
                "source": {
                    "source": "url",
                    "url": f"file://{skills}",
                    "sha": sha,
                },
            },
        )
        commit_all(market)
    config = Config.model_validate(
        {
            "sources": [
                {"name": "pub", "url": f"git+file://{repos}"},
                {"name": "priv", "url": f"git+file://{repos}"},
            ],
            "marketplaces": [
                {"name": "public", "source": "pub://public-market"},
                {"name": "private", "source": "priv://private-market"},
            ],
            "libraries": [{"name": "both", "plugins": ["a@public", "b@private"]}],
        }
    )
    kb = KnowledgeBase(config, tmp_path / "cache")
    health = await _health(kb)

    assert health["plugins"]["a@public"]["fetch"].startswith("pub://")
    assert health["plugins"]["b@private"]["fetch"].startswith("priv://")
    assert await _skills(kb) == [
        "skill://both/a/a/SKILL.md",
        "skill://both/b/b/SKILL.md",
    ]


async def test_the_selector_reads_marketplaces_in_their_declared_order(tmp_path):
    """LIB-5: the marketplaces' entries join in `marketplaces:` order."""
    for name, entry in (("z", "x"), ("a", "y")):
        root = tmp_path / name
        _catalog(root, {"name": entry, "source": "./", "tags": ["t"]})
        commit_all(root)
    config = _config(
        tmp_path,
        marketplaces=[
            {"name": "z", "source": "lab://z"},
            {"name": "a", "source": "lab://a"},
        ],
        libraries=[
            {"name": "gathered", "pluginSelector": {"tags": ["t"]}},
        ],
    )
    kb = KnowledgeBase(config, tmp_path / "cache")
    health = await _health(kb)

    assert health["libraries"]["gathered"]["plugins"] == ["x@z", "y@a"]


def _entries_market(tmp_path, *names):
    root = tmp_path / "market"
    for name in names:
        _skill(root, f"{name}/skills/{name}-skill", f"{name}-skill")
    _catalog(root, *({"name": n, "source": f"./{n}"} for n in names))
    return root


def test_one_picked_entry_is_all_that_serves_of_its_marketplace(tmp_path):
    root = _entries_market(tmp_path, "a", "b", "c")
    kb = KnowledgeBase(
        Config.model_validate(
            {
                "marketplaces": [{"name": "m", "source": f"file://{root}"}],
                "libraries": [{"name": "lib", "plugins": ["b@m"]}],
            }
        ),
        tmp_path / "cache",
    )

    assert kb.status["libraries"]["lib"]["plugins"] == ["b@m"]
    assert [s.name for s in kb.index.visible()] == ["b-skill"]
    assert kb.status["plugins"]["a@m"]["libraries"] == []


def _assembled_apart(tmp_path, library, plugins, marketplaces=None):
    """`assemble_libraries` over marketplaces `grafana-skills`, `m` and `n`."""
    config = _config(
        tmp_path,
        marketplaces=[
            {"name": name, "source": f"file://{tmp_path}"}
            for name in ("grafana-skills", "m", "n")
        ],
        libraries=[library],
    )
    picks = pick_libraries(config, plugins, marketplaces=marketplaces)
    [result] = assemble_libraries(picks, plugins, marketplaces=marketplaces)
    return result


def test_a_library_named_apart_takes_its_marketplaces_words(tmp_path):
    plugin = fake_plugin(
        "lgtm", tmp_path, id="lgtm@grafana-skills", marketplace="grafana-skills"
    )
    result = _assembled_apart(
        tmp_path,
        {"name": "obs", "marketplace": "grafana-skills"},
        [plugin],
        marketplaces={
            "grafana-skills": MarketplaceState(
                "grafana-skills",
                f"file://{tmp_path}",
                description="Grafana words.",
                entries=1,
            )
        },
    )
    assert result.description == "Grafana words."
    assert result.main == "lgtm@grafana-skills"


def test_a_lone_entry_of_another_marketplace_is_not_the_main_plugin(tmp_path):
    """`m`'s one entry was skipped, so it counts but is no plugin; `n`'s is."""
    solo = fake_plugin("solo", tmp_path, id="solo@n", marketplace="n")
    result = _assembled_apart(
        tmp_path,
        {"name": "obs", "marketplace": "m", "plugins": ["solo@n"]},
        [solo],
        marketplaces={
            name: MarketplaceState(name, f"file://{tmp_path}", entries=1)
            for name in ("m", "n")
        },
    )
    assert result.plugins == ("solo@n",)
    assert result.main is None


# -- a marketplace on /health (HTTP-51, HTTP-53) --------------------------------


def test_an_unreadable_marketplace_costs_only_its_own_picks(tmp_path):
    broken = tmp_path / "broken"
    _write(broken, ".claude-plugin/marketplace.json", "{not json")
    mine = tmp_path / "mine"
    _skill(mine, "skills/hello", "hello")
    kb = KnowledgeBase(
        Config.model_validate(
            {
                "marketplaces": [{"name": "m", "source": f"file://{broken}"}],
                "plugins": [{"name": "own", "source": f"file://{mine}"}],
                "libraries": [
                    {"name": "lib", "marketplace": "m", "plugins": ["x@m", "own"]}
                ],
            }
        ),
        tmp_path / "cache",
    )

    market = kb.status["marketplaces"]["m"]
    assert market["error"].startswith("marketplace.json is not readable JSON: ")
    assert str(tmp_path) not in market["error"]
    assert market["plugins"] == []
    lib = kb.status["libraries"]["lib"]
    assert lib["error"] == "marketplace m could not be read; no plugin named 'x@m'"
    assert lib["plugins"] == ["own"] and lib["skills"] == 1


def test_a_marketplace_shows_its_catalogue_name_only_when_it_differs(tmp_path):
    markets = []
    for configured, catalogue in (("a", "other"), ("m", "m"), ("c", None)):
        root = tmp_path / configured
        named = {} if catalogue is None else {"name": catalogue}
        _write(
            root,
            ".claude-plugin/marketplace.json",
            json.dumps({**named, "plugins": []}),
        )
        markets.append({"name": configured, "source": f"file://{root}"})
    kb = KnowledgeBase(
        Config.model_validate({"marketplaces": markets}), tmp_path / "cache"
    )

    names = {m: e.get("name") for m, e in kb.status["marketplaces"].items()}
    assert names == {"a": "other", "m": None, "c": None}


def test_a_marketplace_error_is_logged_once(caplog):
    after = {
        "marketplaces": {"m": {"fetch": "lab://m", "plugins": [], "error": "gone"}}
    }

    with caplog.at_level(logging.INFO, logger="kubed.mcp_kb.catalogue.snapshot"):
        log_changes({}, after)
        log_changes(after, after)

    assert [(r.levelname, r.getMessage()) for r in caplog.records] == [
        ("WARNING", "marketplace m: gone")
    ]

    changed = {
        "marketplaces": {"m": {"fetch": "lab://m", "plugins": [], "error": "moved"}}
    }
    with caplog.at_level(logging.INFO, logger="kubed.mcp_kb.catalogue.snapshot"):
        log_changes(after, changed)

    assert [(r.levelname, r.getMessage()) for r in caplog.records] == [
        ("WARNING", "marketplace m: gone"),
        ("WARNING", "marketplace m: moved"),
    ]


# A library entry as /health shapes it, serving one rule.
RULED = {"skills": 1, "prompts": 0, "files": 0, "agents": 0, "rules": 1}


def _library_lines(caplog, before, after):
    caplog.clear()
    with caplog.at_level(logging.INFO, logger="kubed.mcp_kb.catalogue.snapshot"):
        log_changes(before, after)
    return [(r.levelname, r.getMessage()) for r in caplog.records]


def test_a_change_in_rules_alone_logs_the_library_line(caplog):
    """HTTP-57: the library line names its rules after its agents."""
    lines = _library_lines(
        caplog,
        {"libraries": {"x": RULED}},
        {"libraries": {"x": {**RULED, "rules": 2}}},
    )
    assert lines == [
        ("INFO", "library x is serving 1 skill, 0 prompts, 0 files and 2 rules")
    ]
    agent = {**RULED, "agents": 1}
    lines = _library_lines(
        caplog,
        {"libraries": {"x": agent}},
        {"libraries": {"x": {**agent, "rules": 2}}},
    )
    assert lines == [
        (
            "INFO",
            "library x is serving 1 skill, 0 prompts, 0 files, 1 agent and 2 rules",
        )
    ]


# -- a source with auth serves only the marketplaces it lists (SRC-58, LIB-51) --

LAB_AUTH = {"username": "x-access-token", "password": SecretStr("lab-token")}


def _lab(tmp_path):
    """`lab` with `auth`: libgit2's local transport never asks for it."""
    return [{"name": "lab", "url": f"git+file://{tmp_path}", "auth": LAB_AUTH}]


@pytest.fixture
def elsewhere(market, tmp_path, monkeypatch):
    """`obs` lists `lgtm`, relative, and `other`, on another repository."""
    monkeypatch.setenv("LAB_TOKEN", "unused")
    _repos(tmp_path, "other")
    _catalog(
        market, {"name": "lgtm", "source": "./lgtm"}, _elsewhere("other", tmp_path)
    )
    commit_all(market, "other elsewhere")
    return market


REFUSED_OTHER = [
    {
        "plugin": "other",
        "reason": "no source for that url may be used by this marketplace",
    }
]


async def test_a_refused_entry_is_never_fetched(elsewhere, tmp_path, monkeypatch):
    """Not at the boot, nor at a refresh; the marketplace's own address and its
    relative entry are the operator's, and fetch through `lab` (LIB-50)."""
    keys = _recording(monkeypatch)
    kb = KnowledgeBase(
        _config(tmp_path, sources=_lab(tmp_path), **OBS), tmp_path / "cache"
    )
    health = await _health(kb)

    assert keys == ["lab://market"]
    assert health["plugins"]["lgtm@obs"]["status"] == "ok"
    assert health["marketplaces"]["obs"]["skipped"] == REFUSED_OTHER
    kb.refresh(force=True)
    assert "lab://other" not in keys


async def test_a_refused_entry_does_not_ride_a_declared_plugins_fetch(
    elsewhere, tmp_path, monkeypatch
):
    """The declared plugin's `source` is never checked (LIB-50); the entry on
    the same repository is skipped all the same (LIB-51)."""
    config = _config(
        tmp_path,
        sources=_lab(tmp_path),
        marketplaces=OBS["marketplaces"],
        plugins=[{"name": "mine", "source": "lab://other"}],
        libraries=[*OBS["libraries"], {"name": "own", "plugins": ["mine"]}],
    )
    keys = _recording(monkeypatch)
    kb = KnowledgeBase(config, tmp_path / "cache")
    health = await _health(kb)

    assert keys.count("lab://other") == 1
    assert health["plugins"]["mine"]["status"] == "ok"
    assert "other@obs" not in health["plugins"]
    assert health["marketplaces"]["obs"]["skipped"] == REFUSED_OTHER
