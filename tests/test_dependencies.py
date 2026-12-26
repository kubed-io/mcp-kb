"""LIB-34 to LIB-38 and LIB-41: which plugins a library pulls in, and why one did not resolve."""

from kubed.mcp_kb.catalogue.dependencies import pull_dependencies
from kubed.mcp_kb.catalogue.snapshot import MarketplaceState, Pick
from kubed.mcp_kb.config import Config, LibraryConfig
from kubed.mcp_kb.plugins.manifest import Dependency
from tests.conftest import fake_plugin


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
