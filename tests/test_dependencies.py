"""LIB-34 to LIB-38 and LIB-41: which plugins a library pulls in, and why one did not resolve."""

import json
from collections import Counter
from pathlib import Path

import pytest
from fastmcp import Client

from kubed.mcp_kb import KnowledgeBase
from kubed.mcp_kb.catalogue import harvest
from kubed.mcp_kb.catalogue.dependencies import pull_dependencies
from kubed.mcp_kb.catalogue.snapshot import MarketplaceState, Pick
from kubed.mcp_kb.config import Config, LibraryConfig
from kubed.mcp_kb.plugins.manifest import Dependency
from tests.conftest import (
    commit_all,
    fake_plugin,
    http_client,
    serve_http,
    server_of,
)
from tests.test_assembly import (
    _catalog,
    _config,
    _elsewhere,
    _health,
    _read,
    _recording,
    _skill,
    _skills,
    _write,
)


def _plugin(tmp_path, name, marketplace="m", needs=()):
    """A plugin of `marketplace` (None: declared) needing `needs`, each a
    name or a (name, marketplace) pair."""
    deps = tuple(Dependency(*n) if isinstance(n, tuple) else Dependency(n) for n in needs)
    pid = name if marketplace is None else f"{name}@{marketplace}"
    return pid, fake_plugin(
        name, tmp_path, id=pid, marketplace=marketplace, dependencies=deps
    )


def _index(tmp_path, *specs):
    return dict(_plugin(tmp_path, *spec) for spec in specs)


def _pick(*own, switch=True, main=None):
    library = LibraryConfig(
        name="lib", plugins=list(own), resolveDependencies=switch
    )
    return Pick(library, tuple(own), (), main)


def _states(*names):
    return [MarketplaceState(name=n, fetch=n, plugins=()) for n in names]


def _pull(pick, plugins, states=None):
    states = states or _states("m")
    return pull_dependencies([pick], plugins, states)[0]


def test_drawio_pulls_in_modeling(tmp_path):
    plugins = _index(
        tmp_path, ("drawio", "ts", ["modeling"]), ("modeling", "ts")
    )

    pulled = _pull(_pick("drawio@ts"), plugins, _states("ts"))

    assert pulled.plugins == ("drawio@ts", "modeling@ts")
    assert pulled.dependencies == {"modeling@ts": ("drawio@ts",)}
    assert pulled.unresolved == ()


def test_a_chain_is_followed_breadth_first(tmp_path):
    plugins = _index(
        tmp_path,
        ("a", "m", ["b", "c"]),
        ("b", "m", ["d"]),
        ("c", "m"),
        ("d", "m"),
    )

    assert _pull(_pick("a@m"), plugins).plugins == ("a@m", "b@m", "c@m", "d@m")


def test_two_askers_are_both_listed(tmp_path):
    plugins = _index(
        tmp_path, ("a", "m", ["c"]), ("b", "m", ["c"]), ("c", "m")
    )

    pulled = _pull(_pick("a@m", "b@m"), plugins)

    assert pulled.plugins == ("a@m", "b@m", "c@m")
    assert pulled.dependencies == {"c@m": ("a@m", "b@m")}


def test_a_cycle_ends(tmp_path):
    plugins = _index(tmp_path, ("a", "m", ["b"]), ("b", "m", ["a"]))

    pulled = _pull(_pick("a@m"), plugins)

    assert pulled.plugins == ("a@m", "b@m")
    assert pulled.dependencies == {"b@m": ("a@m",)}


def test_a_self_dependency_is_ignored(tmp_path):
    plugins = _index(tmp_path, ("a", "m", ["a"]))

    pulled = _pull(_pick("a@m"), plugins)

    assert pulled.plugins == ("a@m",)
    assert pulled.dependencies == {}
    assert pulled.unresolved == ()


def test_a_pulled_in_self_dependency_is_ignored(tmp_path):
    plugins = _index(tmp_path, ("a", "m", ["b"]), ("b", "m", ["b"]))

    pulled = _pull(_pick("a@m"), plugins)

    assert pulled.plugins == ("a@m", "b@m")
    assert pulled.dependencies == {"b@m": ("a@m",)}


def test_an_own_pick_keeps_its_place_and_is_not_listed(tmp_path):
    plugins = _index(tmp_path, ("a", "m", ["b"]), ("b", "m"))

    pulled = _pull(_pick("a@m", "b@m"), plugins)

    assert pulled.plugins == ("a@m", "b@m")
    assert pulled.dependencies == {}


def test_a_declared_plugins_bare_name_is_a_declared_plugin(tmp_path):
    plugins = _index(
        tmp_path, ("kit", None, ["core"]), ("core", None), ("core", "m")
    )

    pulled = _pull(_pick("kit"), plugins)

    assert pulled.plugins == ("kit", "core")
    assert pulled.dependencies == {"core": ("kit",)}


def test_a_marketplace_is_named_by_its_configured_or_its_catalogue_name(tmp_path):
    plugins = _index(
        tmp_path,
        ("a", "m", [("x", "ts")]),
        ("b", "m", [("x", "talent-show")]),
        ("x", "ts"),
    )
    states = [
        MarketplaceState(name="m", fetch="m"),
        MarketplaceState(name="ts", fetch="ts", catalogue_name="talent-show"),
    ]

    pulled = _pull(_pick("a@m", "b@m"), plugins, states)

    assert pulled.plugins == ("a@m", "b@m", "x@ts")
    assert pulled.dependencies == {"x@ts": ("a@m", "b@m")}


def test_a_configured_name_never_answers_for_another_catalogue(tmp_path):
    plugins = _index(tmp_path, ("a", "m", [("x", "m2")]), ("x", "m1"), ("x", "m2"))
    states = [
        MarketplaceState(name="m1", fetch="m1", catalogue_name="m2"),
        MarketplaceState(name="m2", fetch="m2"),
    ]

    assert _pull(_pick("a@m"), plugins, states).plugins == ("a@m", "x@m2")


def test_two_catalogues_sharing_a_name_answer_in_marketplace_order(tmp_path):
    plugins = _index(
        tmp_path, ("p", "m", [("x", "shared")]), ("x", "a"), ("x", "b")
    )
    states = [
        MarketplaceState(name="a", fetch="a", catalogue_name="shared"),
        MarketplaceState(name="b", fetch="b", catalogue_name="shared"),
    ]

    assert _pull(_pick("p@m"), plugins, states).plugins == ("p@m", "x@a")


def test_each_unresolved_reason(tmp_path):
    plugins = _index(
        tmp_path,
        (
            "e",
            "m",
            ["gone", ("x", "nowhere"), ("y", "broken"), ("z", "ok")],
        ),
        ("d", None, ["ghost"]),
    )
    states = [
        MarketplaceState(name="m", fetch="m"),
        MarketplaceState(name="broken", fetch="broken", error="no catalogue"),
        MarketplaceState(name="ok", fetch="ok"),
    ]

    pulled = pull_dependencies([_pick("e@m", "d")], plugins, states)[0]

    assert pulled.plugins == ("e@m", "d")
    assert pulled.dependencies == {}
    assert pulled.unresolved == (
        {"plugin": "e@m", "dependency": "gone", "reason": "m lists no plugin gone"},
        {
            "plugin": "e@m",
            "dependency": "x@nowhere",
            "reason": "no marketplace named nowhere is declared",
        },
        {
            "plugin": "e@m",
            "dependency": "y@broken",
            "reason": "marketplace broken could not be read",
        },
        {"plugin": "e@m", "dependency": "z@ok", "reason": "ok lists no plugin z"},
        {
            "plugin": "d",
            "dependency": "ghost",
            "reason": "no plugin named ghost is declared",
        },
    )


def test_the_switch_off_changes_nothing(tmp_path):
    plugins = _index(tmp_path, ("a", "m", ["b", "nope"]), ("b", "m"))
    pick = _pick("a@m", switch=False)

    assert _pull(pick, plugins) == pick


def test_main_is_never_moved(tmp_path):
    plugins = _index(tmp_path, ("a", "m", ["lib"]), ("lib", "m"))

    pulled = _pull(_pick("a@m"), plugins)

    assert pulled.plugins == ("a@m", "lib@m")
    assert pulled.main is None


def test_resolve_dependencies_defaults_on():
    assert LibraryConfig(name="lib", plugins=["a"]).resolve_dependencies is True
    assert (
        LibraryConfig.model_validate(
            {"name": "lib", "plugins": ["a"], "resolveDependencies": False}
        ).resolve_dependencies
        is False
    )
    config = Config.model_validate(
        {
            "marketplaces": [
                {"name": "m", "source": "file:///tmp/m", "library": True}
            ]
        }
    )
    assert config.served_libraries[0].resolve_dependencies is True


# -- the assembly follows them (LIB-2, LIB-4, LIB-42, LIB-44) -------------------


def _entry(name, **extra):
    return {"name": name, "source": f"./{name}", **extra}


def _manifest(root, name, needs):
    _write(
        root,
        ".claude-plugin/plugin.json",
        json.dumps({"name": name, "dependencies": list(needs)}),
    )


@pytest.fixture
def talent(tmp_path):
    """The `file://` marketplace `ts`: drawio, which depends on modeling,
    modeling, and other, which nothing picks; each ships one skill."""
    root = tmp_path / "ts"
    for name in ("drawio", "modeling", "other"):
        _skill(root, f"{name}/skills/{name}-skill", f"{name}-skill")
    _manifest(root / "drawio", "drawio", ["modeling"])
    _catalog(root, _entry("drawio"), _entry("modeling"), _entry("other"))
    return root


def _ts(talent, *libraries, **extra):
    """`talent` declared as `ts`, beside the `lab` source over `tmp_path`."""
    return _config(
        talent.parent,
        marketplaces=[{"name": "ts", "source": f"file://{talent}"}],
        libraries=list(libraries),
        **extra,
    )


def _diagrams(**extra):
    return {"name": "diagrams", "plugins": ["drawio@ts"], **extra}


def _away(talent, entry, url):
    """`talent` with modeling's entry on the repository at `url` (one with
    modeling's skill), and other's on a third repository."""
    _skill(Path(url.removeprefix("file://")), "skills/modeling-skill", "modeling-skill")
    commit_all(Path(url.removeprefix("file://")))
    tmp_path = talent.parent
    _skill(tmp_path / "other", "skills/other-skill", "other-skill")
    commit_all(tmp_path / "other")
    _catalog(
        talent,
        _entry("drawio"),
        {**entry, "source": {"source": "url", "url": url}},
        _elsewhere("other", tmp_path),
    )


def _modeling_away(talent):
    _away(talent, {"name": "modeling"}, f"file://{talent.parent / 'modeling'}")


async def test_a_library_listing_drawio_serves_modeling(talent):
    kb = KnowledgeBase(_ts(talent, _diagrams()), talent.parent / "cache")

    assert kb.status["libraries"]["diagrams"]["plugins"] == ["drawio@ts", "modeling@ts"]
    assert await _skills(kb) == [
        "skill://diagrams/drawio/drawio-skill/SKILL.md",
        "skill://diagrams/modeling/modeling-skill/SKILL.md",
    ]
    assert kb.status["plugins"]["other@ts"]["status"] == "listed"


async def test_a_dependencys_own_manifest_pulls_in_more(talent, monkeypatch):
    """modeling's own manifest is read once modeling is held, and brings core;
    every plugin is harvested exactly once."""
    _skill(talent, "core/skills/core-skill", "core-skill")
    _manifest(talent / "modeling", "modeling", ["core"])
    _catalog(
        talent, _entry("drawio"), _entry("modeling"), _entry("other"), _entry("core")
    )
    harvested = Counter()
    real = KnowledgeBase._harvest

    def counted(self, plugin, fetch, moves):
        harvested[plugin.id] += 1
        return real(self, plugin, fetch, moves)

    monkeypatch.setattr(KnowledgeBase, "_harvest", counted)
    kb = KnowledgeBase(_ts(talent, _diagrams()), talent.parent / "cache")

    assert kb.status["libraries"]["diagrams"]["plugins"] == [
        "drawio@ts",
        "modeling@ts",
        "core@ts",
    ]
    assert harvested == {"drawio@ts": 1, "modeling@ts": 1, "core@ts": 1}


async def test_only_pulled_in_fetches_are_built(talent, monkeypatch):
    _modeling_away(talent)
    keys = _recording(monkeypatch)
    kb = KnowledgeBase(_ts(talent, _diagrams()), talent.parent / "cache")

    assert keys == [f"file://{talent}", "lab://modeling"]
    assert list(kb.status["fetches"]) == [f"file://{talent}", "lab://modeling"]
    assert kb.status["plugins"]["other@ts"]["status"] == "listed"
    assert "skill://diagrams/modeling/modeling-skill/SKILL.md" in await _skills(kb)


async def test_a_pulled_in_entry_from_a_file_marketplace_fetches_through_the_first_source_that_fits(
    talent,
):
    """A `file://` marketplace has no source of its own, so of the declared
    sources the first whose URL prefixes the entry's is the one (LIB-44)."""
    tmp_path = talent.parent
    _modeling_away(talent)
    config = Config.model_validate(
        {
            "sources": [
                {"name": "far", "url": f"git+file://{tmp_path / 'far'}"},
                {"name": "lab", "url": f"git+file://{tmp_path}"},
                {"name": "late", "url": f"git+file://{tmp_path}"},
            ],
            "marketplaces": [{"name": "ts", "source": f"file://{talent}"}],
            "libraries": [_diagrams()],
        }
    )
    kb = KnowledgeBase(config, tmp_path / "cache")

    assert kb.status["plugins"]["modeling@ts"]["fetch"] == "lab://modeling"
    assert kb.status["plugins"]["modeling@ts"]["status"] == "ok"


@pytest.mark.parametrize(
    ("home", "key"),
    [("markets", "own://modeling"), ("repos", "lab://repos/modeling")],
    ids=["through-its-own", "through-another"],
)
async def test_a_pulled_in_entry_fetches_through_its_marketplaces_source(
    tmp_path, monkeypatch, home, key
):
    """LIB-44 for a pulled-in entry: the marketplace's own source when it fits,
    though `lab`, declared first, fits too; else the first declared that does."""
    markets = tmp_path / "markets"
    talent = markets / "ts"
    _skill(talent, "drawio/skills/drawio-skill", "drawio-skill")
    _manifest(talent / "drawio", "drawio", ["modeling"])
    _away(talent, {"name": "modeling"}, f"file://{tmp_path / home / 'modeling'}")
    commit_all(talent)
    config = Config.model_validate(
        {
            "sources": [
                {"name": "lab", "url": f"git+file://{tmp_path}"},
                {"name": "own", "url": f"git+file://{markets}"},
            ],
            "marketplaces": [{"name": "ts", "source": "own://ts"}],
            "libraries": [_diagrams()],
        }
    )
    keys = _recording(monkeypatch)
    kb = KnowledgeBase(config, tmp_path / "cache")

    assert keys == ["own://ts", key]
    assert kb.status["plugins"]["modeling@ts"]["status"] == "ok"


async def test_the_switch_is_per_library(talent):
    kb = KnowledgeBase(
        _ts(
            talent,
            _diagrams(),
            {"name": "plain", "plugins": ["drawio@ts"], "resolveDependencies": False},
        ),
        talent.parent / "cache",
    )

    assert kb.status["libraries"]["plain"]["plugins"] == ["drawio@ts"]
    assert kb.status["plugins"]["modeling@ts"]["libraries"] == ["diagrams"]
    assert await _skills(kb) == [
        "skill://diagrams/drawio/drawio-skill/SKILL.md",
        "skill://diagrams/modeling/modeling-skill/SKILL.md",
        "skill://plain/drawio/drawio-skill/SKILL.md",
    ]


async def test_a_failed_dependency_is_placed_and_claims_nothing(talent):
    _catalog(
        talent,
        _entry("drawio"),
        {"name": "modeling", "source": "./gone"},
        _entry("other"),
    )
    kb = KnowledgeBase(_ts(talent, _diagrams()), talent.parent / "cache")

    library = kb.status["libraries"]["diagrams"]
    assert library["plugins"] == ["drawio@ts", "modeling@ts"]
    assert "conflicts" not in library
    assert kb.status["plugins"]["modeling@ts"]["status"] == "failed"
    assert await _skills(kb) == ["skill://diagrams/drawio/drawio-skill/SKILL.md"]


@pytest.mark.parametrize("how", ["unparsable-manifest", "harvest-oserror"])
async def test_a_failed_plugin_brings_its_entrys_dependencies_alone(
    talent, monkeypatch, how
):
    """drawio's entry needs modeling and its manifest core. A manifest that
    cannot be read, or a harvest that fails after it was read, leaves drawio
    `failed` with its entry's dependency alone (LIB-34)."""
    _skill(talent, "core/skills/core-skill", "core-skill")
    _catalog(
        talent,
        _entry("drawio", dependencies=["modeling"]),
        _entry("modeling"),
        _entry("core"),
    )
    if how == "unparsable-manifest":
        _write(talent / "drawio", ".claude-plugin/plugin.json", "{not json")
    else:
        _manifest(talent / "drawio", "drawio", ["core"])
        real = harvest.rule_files

        def refused(root):
            if root.name == "drawio":
                raise OSError("unreadable")
            return real(root)

        monkeypatch.setattr(harvest, "rule_files", refused)
    kb = KnowledgeBase(_ts(talent, _diagrams()), talent.parent / "cache")

    assert kb.status["plugins"]["drawio@ts"]["status"] == "failed"
    assert kb.status["libraries"]["diagrams"]["plugins"] == ["drawio@ts", "modeling@ts"]
    assert kb.status["plugins"]["core@ts"]["status"] == "listed"


async def test_a_pulled_in_plugin_named_like_its_library_is_not_its_main_plugin(talent):
    kb = KnowledgeBase(
        _ts(talent, {"name": "modeling", "plugins": ["drawio@ts"]}),
        talent.parent / "cache",
    )

    assert await _skills(kb) == [
        "skill://modeling/drawio/drawio-skill/SKILL.md",
        "skill://modeling/modeling/modeling-skill/SKILL.md",
    ]


async def test_a_refresh_fetches_a_dependency_the_manifest_gained(talent):
    _modeling_away(talent)
    _manifest(talent / "drawio", "drawio", [])
    kb = KnowledgeBase(_ts(talent, _diagrams()), talent.parent / "cache")
    assert "lab://modeling" not in kb.status["fetches"]

    _manifest(talent / "drawio", "drawio", ["modeling"])

    assert kb.refresh(force=True) == [f"file://{talent}", "lab://modeling"]
    assert "skill://diagrams/modeling/modeling-skill/SKILL.md" in await _skills(kb)


async def test_a_reused_index_keeps_the_pulled_in_fetch(talent, monkeypatch):
    _modeling_away(talent)
    config = _ts(talent, _diagrams())
    KnowledgeBase(config, talent.parent / "cache")
    keys = _recording(monkeypatch)

    second = KnowledgeBase(config, talent.parent / "cache")

    assert keys == []
    assert "lab://modeling" in second.status["fetches"]
    assert second.status["plugins"]["modeling@ts"]["status"] == "ok"


async def test_a_library_with_the_switch_off_drops_the_pulled_in_fetch(talent):
    _modeling_away(talent)
    kb = KnowledgeBase(
        _ts(talent, _diagrams(resolveDependencies=False)), talent.parent / "cache"
    )

    assert "lab://modeling" not in kb.status["fetches"]
    assert kb.status["plugins"]["modeling@ts"]["status"] == "listed"


async def test_health_shows_who_pulled_in_what(talent):
    kb = KnowledgeBase(
        _ts(talent, _diagrams(), {"name": "solo", "plugins": ["other@ts"]}),
        talent.parent / "cache",
    )

    libraries = (await _health(kb))["libraries"]

    assert libraries["diagrams"]["dependencies"] == {"modeling@ts": ["drawio@ts"]}
    assert "dependencies" not in libraries["solo"]
    assert "unresolved" not in libraries["diagrams"]


async def test_health_shows_an_unresolved_dependency(talent):
    _manifest(talent / "drawio", "drawio", ["modeling", "nope", "x@elsewhere"])
    kb = KnowledgeBase(_ts(talent, _diagrams()), talent.parent / "cache")

    health = await _health(kb)

    assert health["libraries"]["diagrams"]["unresolved"] == [
        {"plugin": "drawio@ts", "dependency": "nope", "reason": "ts lists no plugin nope"},
        {
            "plugin": "drawio@ts",
            "dependency": "x@elsewhere",
            "reason": "no marketplace named elsewhere is declared",
        },
    ]
    assert health["plugins"]["drawio@ts"]["skills"] == 1


async def test_no_dependency_row_or_note_carries_a_url_or_cache_path(talent):
    _manifest(
        talent / "drawio",
        "drawio",
        [
            "modeling",
            "x@https://u:tok@example.com",
            "https://u:tok@example.com/x",
        ],
    )
    kb = KnowledgeBase(_ts(talent, _diagrams()), talent.parent / "cache")

    health = await _health(kb)

    assert health["plugins"]["drawio@ts"]["notes"] == [
        "dependencies item 2 is not a plugin name",
        "dependencies item 3 is not a plugin name",
    ]
    assert "unresolved" not in health["libraries"]["diagrams"]
    dumped = json.dumps(health)
    # A `file://` marketplace's own fetch key is its path, so the cache is the
    # path that must not appear.
    for forbidden in ("u:tok", "example.com", str(talent.parent / "cache")):
        assert forbidden not in dumped


# -- what the plugin layer serves of a pulled-in plugin (SKL-55, SKL-64, LIB-28, LIB-29, LIB-34) --

MODELING = "skill://diagrams/modeling/modeling-skill/SKILL.md"
DRAWIO = "skill://diagrams/drawio/drawio-skill/SKILL.md"


def _own_folder(talent, name):
    """A plugin of our own, `name`, with one skill `<name>-skill`."""
    root = talent.parent / f"own-{name}"
    _write(
        root,
        f"skills/{name}-skill/SKILL.md",
        f"---\nname: {name}-skill\ndescription: ours.\n---\n",
    )
    return {"name": name, "source": f"file://{root}"}


async def _listed(kb):
    async with Client(server_of(kb)) as client:
        return [str(r.uri) for r in await client.list_resources()]


async def test_a_pulled_in_skill_is_listed_and_reads(talent):
    kb = KnowledgeBase(_ts(talent, _diagrams()), talent.parent / "cache")

    assert MODELING in await _listed(kb)
    assert "modeling-skill." in await _read(kb, MODELING)


async def test_a_qualified_name_resolves_in_what_was_pulled_in(talent):
    _write(
        talent,
        "drawio/skills/drawio-skill/SKILL.md",
        "---\nname: drawio-skill\ndescription: d.\n---\nsee modeling:modeling-skill\n",
    )
    kb = KnowledgeBase(_ts(talent, _diagrams()), talent.parent / "cache")

    assert (await _read(kb, DRAWIO)).endswith(
        "see skill://diagrams/modeling/modeling-skill/SKILL.md\n"
    )


async def test_an_own_pick_beats_a_pulled_in_plugin_of_the_same_name(talent):
    kb = KnowledgeBase(
        _ts(
            talent,
            _diagrams(plugins=["drawio@ts", "modeling"]),
            plugins=[_own_folder(talent, "modeling")],
        ),
        talent.parent / "cache",
    )

    assert list((await _health(kb))["libraries"]["diagrams"]["conflicts"]) == [
        "modeling@ts"
    ]
    assert "ours." in await _read(kb, MODELING)
    assert await _skills(kb) == [DRAWIO, MODELING]


async def test_a_plugin_that_conflicts_still_brings_its_dependencies(talent):
    """LIB-34: drawio@ts loses to the declared drawio, and modeling still comes."""
    kb = KnowledgeBase(
        _ts(
            talent,
            _diagrams(plugins=["drawio", "drawio@ts"]),
            plugins=[_own_folder(talent, "drawio")],
        ),
        talent.parent / "cache",
    )

    library = (await _health(kb))["libraries"]["diagrams"]
    assert list(library["conflicts"]) == ["drawio@ts"]
    assert "modeling-skill." in await _read(kb, MODELING)
    assert "ours." in await _read(kb, DRAWIO)


@pytest.mark.integration
async def test_the_cap_keeps_own_picks_first(talent):
    # `other` sorts after `modeling`, which it pulls in: a cap that sorted by address
    # would keep modeling's skill, one that keeps own picks first keeps other's two.
    _skill(talent, "other/skills/other-two", "other-two")
    _manifest(talent / "other", "other", ["modeling"])
    kb = KnowledgeBase(
        _ts(talent, {"name": "diagrams", "plugins": ["other@ts"]}), talent.parent / "cache"
    )

    with serve_http(kb) as url:
        async with http_client(url, {"Kb-Max": "2"}) as client:
            rows = [str(r.uri) for r in await client.list_resources()]

    assert sorted(u for u in rows if u.endswith("/SKILL.md")) == [
        "skill://diagrams/other/other-skill/SKILL.md",
        "skill://diagrams/other/other-two/SKILL.md",
    ]
