"""The config file schema: sources, plugins, libraries, and what gets refused."""

import json
import os
import re
import subprocess
import sys
from collections.abc import Mapping
from pathlib import Path

import pytest
from kubed.mcp import TelemetrySettings, config_schema
from kubed.mcp.auth import AuthSettings, OidcSettings
from pydantic import SecretStr, ValidationError
from starlette.testclient import TestClient

from kubed.mcp_kb.app import create_app
from kubed.mcp_kb.config import (
    CREDENTIAL_REFUSAL,
    SECTIONS,
    Config,
    ConfigError,
    LibraryConfig,
    PluginConfig,
    Selector,
    SourceConfig,
    Telemetry,
    load,
    schema,
)
from kubed.mcp_kb.server import KnowledgeBase

SKETCH = """
sources:
- name: nextcloud
  url: webdav+http://nextcloud.example.com:8080/remote.php/dav/files
  cache: live
  refresh: 15m
  auth:
    username: env://NEXTCLOUD_USER
    password: env://NEXTCLOUD_PASSWORD
- name: github
  url: git+https://github.com
  refresh: 1h

plugins:
- name: drive
  description: The ai Team folder in Nextcloud.
  category: homelab
  source: nextcloud://mcp-kb/ai
- name: team-notes
  category: engineering
  tags: [runbooks, oncall]
  source: github://my-team/my-repo//foo?ref=main
  skills: [./runbooks]
  prompts: [prompts/*.md]
  files: [shared/**]
- name: homelab-prompts
  category: observability
  source: file:///srv/prompts/grafana
  prompts: ["*.md"]

marketplaces:
- name: penpot
  source: github://penpot/penpot-ai-kit?ref=efbefc935ee43804502976aa5ec9659a8bb7e207
- name: grafana
  source: github://grafana/skills?ref=51d33e71e191b409bbd25fc7be2684c610d18166

libraries:
- name: penpot
  marketplace: penpot
- name: grafana
  marketplace: grafana
  plugins: [homelab-prompts]
- name: kubed
  description: This homelab's own skills, prompts and agents.
  plugins: [drive]
- name: oncall
  description: Oncall runbooks and notes.
  pluginSelector:
    categories: [engineering, observability]
    tags: ["runbooks,oncall", lgtm]
"""


def write(tmp_path: Path, text: str) -> Path:
    path = tmp_path / "config.yaml"
    path.write_text(text)
    return path


def load_file(path: Path, environ: Mapping[str, str] | None = None) -> Config:
    return load(["--config-file", str(path)], environ=dict(environ or {})).config


def _sources(*extra: str) -> str:
    return "sources:\n- name: gh\n  url: git+https://github.com\n" + "".join(extra)


def _webdav(*extra: str) -> str:
    return (
        "sources:\n- name: nc\n  url: webdav+https://h/dav\n"
        "  auth: {username: me, password: env://P}\n" + "".join(extra)
    )


# -- the sketch ----------------------------------------------------------------


def test_the_sketch_config_parses(tmp_path):
    """The shape §C1.30 settled on: named sources, plugins, libraries."""
    config = load_file(write(tmp_path, SKETCH))

    assert [s.name for s in config.sources] == ["nextcloud", "github"]
    assert [p.name for p in config.plugins] == [
        "drive",
        "team-notes",
        "homelab-prompts",
    ]
    assert [lib.name for lib in config.libraries] == [
        "penpot",
        "grafana",
        "kubed",
        "oncall",
    ]


def test_a_source_carries_its_backend_cache_and_refresh(tmp_path):
    config = load_file(write(tmp_path, SKETCH))

    nextcloud = config.source("nextcloud")
    assert nextcloud.backend == "webdav"
    assert nextcloud.cache == "live"
    assert nextcloud.refresh_seconds == 900
    assert config.source("github").backend == "git"
    assert config.source("github").cache == "snapshot"


def test_a_plugin_source_is_an_address_with_a_subdir_and_a_ref(tmp_path):
    config = load_file(write(tmp_path, SKETCH))
    address = config.plugins[1].address

    assert (address.scheme, address.path) == ("github", "my-team/my-repo")
    assert (address.subdir, address.ref) == ("foo", "main")


def test_a_plugin_carries_the_marketplace_entry_fields_and_its_globs(tmp_path):
    config = load_file(write(tmp_path, SKETCH))
    plugin = config.plugins[1]

    assert plugin.category == "engineering"
    assert plugin.tags == ["runbooks", "oncall"]
    assert plugin.skills == ["./runbooks"]
    assert plugin.prompts == ["prompts/*.md"]
    assert plugin.files == ["shared/**"]
    assert plugin.dialect == "auto"
    assert config.plugins[0].skills is None  # None means "use the conventions"


def test_a_library_selector_reads_categories_as_any_and_commas_as_all(tmp_path):
    config = load_file(write(tmp_path, SKETCH))
    selector = config.library("oncall").plugin_selector

    assert selector.category_set == frozenset({"engineering", "observability"})
    assert selector.tag_groups == frozenset(
        {frozenset({"runbooks", "oncall"}), frozenset({"lgtm"})}
    )


def test_a_library_normalises_its_categories():
    config = Config.model_validate(
        {
            "plugins": [{"name": "p", "source": "file:///p"}],
            "libraries": [
                {"name": "x", "plugins": ["p"], "categories": ["dev", " sp ", ""]}
            ],
        }
    )
    assert config.library("x").categories == ["dev", "sp"]


def test_an_undeclared_library_is_none_not_an_implicit_one(tmp_path):
    """A library is declared or it does not exist: `plugins` name real plugins."""
    config = load_file(write(tmp_path, SKETCH))

    assert config.library("grafana").name == "grafana"
    assert config.library("nope") is None


def test_an_undeclared_source_name_is_a_key_error(tmp_path):
    config = load_file(write(tmp_path, SKETCH))
    with pytest.raises(KeyError):
        config.source("nope")


# -- sources -------------------------------------------------------------------


def test_a_file_source_needs_no_auth_and_no_scheme_entry(tmp_path):
    config = load_file(write(tmp_path, "sources:\n- name: local\n  url: file:///srv\n"))
    assert config.source("local").backend == "file"


def test_a_source_may_not_be_named_for_a_builtin_scheme(tmp_path):
    """`file://` is built in, so a source called `file` could never be addressed."""
    with pytest.raises(ConfigError, match="file"):
        load_file(write(tmp_path, "sources:\n- name: file\n  url: file:///srv\n"))


def test_an_unknown_source_scheme_names_the_schemes_that_exist(tmp_path):
    with pytest.raises(ConfigError, match="webdav\\+https"):
        load_file(write(tmp_path, "sources:\n- name: a\n  url: ftp://a\n"))


def test_a_refused_load_carries_no_unscrubbed_context(tmp_path):
    path = write(
        tmp_path, "sources:\n- name: a\n  url: https://user:token@example.com/x.git\n"
    )
    with pytest.raises(ConfigError) as caught:
        load_file(path)
    assert caught.value.__context__ is None
    assert caught.value.__cause__ is None


def test_a_relative_file_url_is_refused(tmp_path):
    with pytest.raises(ConfigError, match="absolute"):
        load_file(write(tmp_path, "sources:\n- name: a\n  url: file://relative/path\n"))


@pytest.mark.parametrize("name", ["Bad", "-a", "a-", "a" * 65, "a/b", ".."])
def test_a_bad_source_name_is_rejected_not_slugged(tmp_path, name):
    with pytest.raises(ConfigError):
        load_file(write(tmp_path, f"sources:\n- name: '{name}'\n  url: file:///a\n"))


@pytest.mark.parametrize("name", ['"valid\\n"', '"va\\nlid"'])
def test_a_name_carrying_a_newline_is_refused_here_too(tmp_path, name):
    """`NAME` is anchored at both ends, and pydantic-core matches it with the
    Rust engine, whose `$` is the end of the string and nothing else. Python's
    `re` also matches before a *final* newline, which is how the same pattern
    accepted `"valid\n"` in `marketplace.py`. This pins the engine: these
    names stay refused whatever `regex_engine` a later pydantic defaults to."""
    with pytest.raises(ConfigError):
        load_file(write(tmp_path, f"sources:\n- name: {name}\n  url: file:///a\n"))


def test_live_caching_is_refused_on_a_git_source(tmp_path):
    """Revalidation is WebDAV's; on git it would be silently nothing."""
    with pytest.raises(ConfigError, match="webdav"):
        load_file(write(tmp_path, _sources("  cache: live\n")))


def test_live_caching_parses_on_a_webdav_source(tmp_path):
    text = _webdav("  cache: live\n")
    config = load_file(write(tmp_path, text))
    assert config.source("nc").cache == "live"


def test_a_webdav_source_without_auth_is_refused(tmp_path):
    """WebDAV is an authenticated backend; an anonymous one is a typo, not a
    mode -- and one that would only show up as a 401 at cold start."""
    text = "sources:\n- name: nc\n  url: webdav+https://cloud.example/dav/notes\n"
    with pytest.raises(ConfigError, match="auth"):
        load_file(write(tmp_path, text))


def test_an_unknown_cache_mode_is_refused(tmp_path):
    text = _webdav("  cache: sometimes\n")
    with pytest.raises(ConfigError, match="cache"):
        load_file(write(tmp_path, text))


def test_an_unknown_key_is_refused_not_ignored(tmp_path):
    with pytest.raises(ConfigError, match="inculde"):
        load_file(
            write(tmp_path, "sources:\n- name: a\n  url: file:///a\n  inculde: {}\n")
        )


@pytest.mark.parametrize("refresh", ["0s", "5", "5d", "-5m", "5ms", ""])
def test_a_malformed_refresh_interval_is_a_config_error(tmp_path, refresh):
    with pytest.raises(ConfigError):
        load_file(write(tmp_path, _sources(f"  refresh: '{refresh}'\n")))


def test_a_refresh_interval_becomes_seconds(tmp_path):
    config = load_file(write(tmp_path, _sources("  refresh: 2h\n")))
    assert config.source("gh").refresh_seconds == 7200


def test_no_refresh_interval_means_no_refresh(tmp_path):
    config = load_file(write(tmp_path, _sources()))
    assert config.source("gh").refresh is None
    assert config.source("gh").refresh_seconds is None


def test_min_refresh_seconds_is_the_smallest_among_sources(tmp_path):
    text = (
        "sources:\n"
        "- name: a\n  url: file:///a\n  refresh: 5m\n"
        "- name: b\n  url: file:///b\n"
        "- name: c\n  url: file:///c\n  refresh: 30s\n"
    )
    assert load_file(write(tmp_path, text)).min_refresh_seconds == 30


def test_min_refresh_seconds_is_none_when_no_source_has_one(tmp_path):
    assert load_file(write(tmp_path, _sources())).min_refresh_seconds is None


def test_a_credential_embedded_in_a_url_is_refused(tmp_path):
    """`auth` is the one way a credential reaches a remote, and this is why.

    pygit2 saves the clone's remote URL verbatim under the cache, and a source
    URL is interpolated into the errors `/health` publishes -- so a token in the
    URL is a token on disk and in a served body. Refused at the door instead,
    and the refusal itself must not repeat it back.
    """
    text = "sources:\n- name: p\n  url: git+http://x-access-token:ghp-secret@h/x\n"

    with pytest.raises(ConfigError, match="credential") as raised:
        load_file(write(tmp_path, text))

    assert "ghp-secret" not in str(raised.value)
    assert "x-access-token" not in str(raised.value)


def test_a_url_with_no_credential_in_it_is_reported_as_it_is(tmp_path):
    """The redaction must not eat an ordinary refusal: one an operator cannot
    match to a line of their config is no help. kubed-mcp never echoes a value,
    so the line is matched by the item's path and the scheme kb names."""
    with pytest.raises(ConfigError, match="ftp") as raised:
        load_file(write(tmp_path, "sources:\n- name: p\n  url: ftp://a\n"))

    assert "sources[0].url" in str(raised.value)
    assert "unknown source scheme 'ftp'" in str(raised.value)


def test_a_password_containing_an_at_is_not_half_echoed(tmp_path):
    text = (
        "sources:\n- name: notes\n  url: webdav+https://me:hun@ter2@cloud.example/dav\n"
    )
    with pytest.raises(ConfigError, match="credential") as raised:
        load_file(write(tmp_path, text))
    assert "ter2" not in str(raised.value)
    assert "hun" not in str(raised.value)


# -- plugins -------------------------------------------------------------------


def test_a_plugin_scheme_with_no_source_names_the_declared_sources(tmp_path):
    text = _sources() + "plugins:\n- name: p\n  source: nextcloud://a/b\n"
    with pytest.raises(ConfigError, match="nextcloud") as raised:
        load_file(write(tmp_path, text))
    assert "gh" in str(raised.value)


def test_the_builtin_file_scheme_needs_no_source(tmp_path):
    text = "plugins:\n- name: p\n  source: file:///srv/prompts\n"
    config = load_file(write(tmp_path, text))
    assert config.plugins[0].address.path == "/srv/prompts"


def test_a_malformed_plugin_address_is_a_config_error(tmp_path):
    text = "plugins:\n- name: p\n  source: not-an-address\n"
    with pytest.raises(ConfigError, match="address"):
        load_file(write(tmp_path, text))


def test_a_ref_on_a_non_git_source_is_refused(tmp_path):
    """A ref is a git concept; on WebDAV it would be accepted and ignored."""
    text = _webdav() + "plugins:\n- name: p\n  source: nc://folder?ref=main\n"
    with pytest.raises(ConfigError, match="git"):
        load_file(write(tmp_path, text))


def test_a_ref_on_a_git_source_parses(tmp_path):
    """A branch, with no `refresh:` on the source: accepted, not a config error.

    A moving ref is supported on purpose -- a sha pins, a branch floats and a
    restart re-fetches (§C1.17, §C1.18) -- and whether the source is asked "has
    it moved?" on a timer is a separate choice the operator makes. A config
    that refused this would have no way to track a branch at all.
    """
    text = _sources() + "plugins:\n- name: p\n  source: gh://o/r?ref=main\n"
    config = load_file(write(tmp_path, text))
    assert config.plugins[0].address.ref == "main"


@pytest.mark.parametrize("patterns", ["['/etc/**']", "['../x']"])
def test_a_glob_escaping_the_plugin_root_is_refused(tmp_path, patterns):
    text = (
        _sources() + f"plugins:\n- name: p\n  source: gh://o/r\n  files: {patterns}\n"
    )
    with pytest.raises(ConfigError, match="relative"):
        load_file(write(tmp_path, text))


@pytest.mark.parametrize("item", ["skills/*", "skills/?x", "skills/[ab]"])
def test_a_glob_in_skills_is_refused(item):
    """``skills:`` lists folders; a glob there is a config from before, not a path."""
    with pytest.raises(ValueError, match=re.escape(repr(item))):
        PluginConfig(name="p", source="file:///x", skills=["./ok", item])


def test_a_glob_in_prompts_or_files_is_still_a_glob():
    plugin = PluginConfig(
        name="p", source="file:///x", prompts=["prompts/*.md"], files=["shared/**"]
    )
    assert (plugin.prompts, plugin.files) == (["prompts/*.md"], ["shared/**"])


def test_skills_empty_serves_none(tmp_path):
    """``skills: []`` validates, and serves no skill: not even ``skills/<name>/``."""
    from kubed.mcp_kb.catalogue.snapshot import build_plugin, with_manifest
    from kubed.mcp_kb.plugins import plugin_from_config

    skill = tmp_path / "skills" / "a"
    skill.mkdir(parents=True)
    (skill / "SKILL.md").write_text("---\nname: a\ndescription: d\n---\nbody\n")
    declared = PluginConfig(name="p", source=f"file://{tmp_path}", skills=[])
    config = Config.model_validate({"plugins": [declared.model_dump(by_alias=True)]})

    completed, globs = with_manifest(plugin_from_config(config, declared), tmp_path)
    record = build_plugin(completed, tmp_path, globs=globs)

    assert declared.skills == []
    assert globs.skills == ()
    assert record.status == "ok"
    assert record.skills == ()


def test_an_unknown_dialect_is_refused(tmp_path):
    text = _sources() + "plugins:\n- name: p\n  source: gh://o/r\n  dialect: gemini\n"
    with pytest.raises(ConfigError, match="dialect"):
        load_file(write(tmp_path, text))


# -- libraries -----------------------------------------------------------------


def test_a_marketplace_library_may_still_add_a_named_plugin(tmp_path):
    text = (
        _sources() + "plugins:\n- name: mine\n  source: gh://o/r\n"
        "marketplaces:\n- name: lib\n  source: gh://o/r2\n"
        "libraries:\n- name: lib\n  marketplace: lib\n  plugins: [mine]\n"
    )
    config = load_file(write(tmp_path, text))
    assert config.library("lib").plugins == ["mine"]


def test_a_library_that_selects_nothing_is_refused(tmp_path):
    with pytest.raises(ConfigError, match="selects nothing"):
        load_file(write(tmp_path, "libraries:\n- name: empty\n  description: x\n"))


def test_a_library_naming_an_undeclared_plugin_is_refused(tmp_path):
    text = "libraries:\n- name: lib\n  plugins: [ghost]\n"
    with pytest.raises(ConfigError, match="ghost"):
        load_file(write(tmp_path, text))


def test_a_library_may_name_a_marketplace_plugin_which_is_checked_later(tmp_path):
    """`entry@marketplace` is resolved once the marketplace is read, not at load."""
    text = (
        _sources() + "marketplaces:\n- name: up\n  source: gh://o/r\n"
        "libraries:\n- name: up\n  marketplace: up\n"
        "- name: mine\n  plugins: [grafana-lgtm@up]\n"
    )
    config = load_file(write(tmp_path, text))
    assert config.library("mine").plugins == ["grafana-lgtm@up"]


# -- marketplaces --------------------------------------------------------------

MARKET = {"name": "m", "source": "file:///srv/m"}


def test_a_marketplace_is_declared_by_name_source_and_library():
    """LIB-39's three keys, and nothing else; the name is CFG-6's."""
    config = Config.model_validate({"marketplaces": [MARKET]})
    [market] = config.marketplaces
    assert (market.name, market.source, market.library) == ("m", "file:///srv/m", False)

    with pytest.raises(ValidationError, match="Extra inputs are not permitted"):
        Config.model_validate({"marketplaces": [{**MARKET, "plugins": ["x"]}]})
    with pytest.raises(ValidationError, match="should match pattern"):
        Config.model_validate({"marketplaces": [{**MARKET, "name": "Bad_Name"}]})


def test_marketplace_names_are_unique():
    markets = [MARKET, {"name": "m", "source": "file:///srv/other"}]
    with pytest.raises(ValidationError, match="duplicate marketplace name: m"):
        Config.model_validate({"marketplaces": markets})


def test_a_marketplace_address_names_a_declared_source():
    with pytest.raises(
        ValidationError,
        match=re.escape(
            "marketplace m: no source named 'nope' is declared; declared sources: gh"
        ),
    ):
        Config.model_validate(
            {
                "sources": [{"name": "gh", "url": "git+https://github.com"}],
                "marketplaces": [{"name": "m", "source": "nope://x"}],
            }
        )
    with pytest.raises(ValidationError, match="no source named 'nope' is declared"):
        Config.model_validate({"marketplaces": [{"name": "m", "source": "nope://x"}]})


def test_a_library_marketplace_must_be_declared():
    """A blank one too: beside `plugins` it would otherwise do nothing (LIB-3)."""
    for library, named in (
        ({"name": "lib", "marketplace": "m"}, "m"),
        ({"name": "lib", "marketplace": "", "plugins": ["x@other"]}, ""),
    ):
        message = (
            f"library lib: no marketplace named '{named}' is declared;"
            " declared marketplaces: other"
        )
        with pytest.raises(ValidationError, match=re.escape(message)):
            Config.model_validate(
                {
                    "marketplaces": [{"name": "other", "source": "file:///srv/o"}],
                    "libraries": [library],
                }
            )


def test_a_plugins_item_must_name_a_declared_marketplace():
    """Whether the marketplace lists the entry is known only once it is read
    (LIB-6); whether the marketplace is declared is known now (LIB-3)."""
    library = {"name": "lib", "plugins": ["x@m"]}
    message = (
        "library lib: plugin 'x@m' names marketplace 'm', which is not declared;"
        " declared marketplaces: none"
    )
    with pytest.raises(ValidationError, match=re.escape(message)):
        Config.model_validate({"libraries": [library]})

    config = Config.model_validate({"marketplaces": [MARKET], "libraries": [library]})
    assert config.library("lib").plugins == ["x@m"]


ALLOW = "allowCrossMarketplaceDependenciesOn"
TWO_MARKETS = [MARKET, {"name": "n", "source": "file:///srv/n"}]


@pytest.mark.parametrize(
    ("where", "markets", "plugins"),
    [
        ("marketplace m", [{**MARKET, ALLOW: ["ghost"]}, TWO_MARKETS[1]], []),
        (
            "plugin p",
            TWO_MARKETS,
            [{"name": "p", "source": "file:///p", ALLOW: ["ghost"]}],
        ),
    ],
)
def test_an_allowance_naming_no_marketplace_is_refused(where, markets, plugins):
    """As LIB-3 refuses a library's marketplace (LIB-49)."""
    message = (
        f"{where}: no marketplace named 'ghost' is declared;"
        " declared marketplaces: m, n"
    )
    with pytest.raises(ValidationError, match=re.escape(message)):
        Config.model_validate({"marketplaces": markets, "plugins": plugins})


ALLOW_MARKETS = "allowMarketplaces"
AUTH = {"username": "x-access-token", "password": SecretStr("token")}
PRIVATE = {"name": "org", "url": "git+https://github.com", "auth": AUTH}


@pytest.mark.parametrize(
    ("source", "allowed"),
    [
        ({"name": "gh", "url": "git+https://github.com"}, ["m"]),
        ({"name": "gh", "url": "git+https://github.com"}, []),
        ({"name": "nc", "url": "webdav+https://h/dav", "auth": AUTH}, ["m"]),
        ({"name": "local", "url": "file:///srv"}, ["m"]),
    ],
)
def test_allow_marketplaces_needs_a_git_source_with_auth(source, allowed):
    """SRC-3: written at all, [] included, where it means nothing."""
    message = "allowMarketplaces needs a git source with auth"
    with pytest.raises(ValidationError, match=re.escape(message)):
        Config.model_validate(
            {"sources": [{**source, ALLOW_MARKETS: allowed}], "marketplaces": [MARKET]}
        )


def test_an_allow_marketplaces_item_naming_no_marketplace_is_refused():
    message = (
        "source org: no marketplace named 'ghost' is declared;"
        " declared marketplaces: m, n"
    )
    with pytest.raises(ValidationError, match=re.escape(message)):
        Config.model_validate(
            {
                "sources": [{**PRIVATE, ALLOW_MARKETS: ["ghost"]}],
                "marketplaces": TWO_MARKETS,
            }
        )


def test_who_may_use_a_source():
    """SRC-58: a source without auth serves every marketplace, one with it the
    marketplaces it lists."""
    config = Config.model_validate(
        {
            "sources": [
                {"name": "gh", "url": "git+https://github.com"},
                {**PRIVATE, ALLOW_MARKETS: ["m"]},
                {**PRIVATE, "name": "closed"},
            ],
            "marketplaces": TWO_MARKETS,
        }
    )
    open_, listing, closed = config.sources

    assert open_.may_be_used_by("m")
    assert listing.may_be_used_by("m")
    assert not listing.may_be_used_by("n")
    assert not closed.may_be_used_by("m")
    assert not closed.may_be_used_by("n")


def test_a_library_takes_a_marketplace_or_a_selector_not_both():
    message = (
        "library lib: a library with a marketplace takes its shape from the"
        " marketplace; use plugins: to add beside it"
    )
    for selector in ({}, {"categories": ["design"]}):
        with pytest.raises(ValidationError, match=re.escape(message)):
            Config.model_validate(
                {
                    "marketplaces": [MARKET],
                    "libraries": [
                        {"name": "lib", "marketplace": "m", "pluginSelector": selector}
                    ],
                }
            )


def test_library_true_appends_a_library_after_the_written_out_ones():
    """LIB-40: one library per `library: true` marketplace, after `libraries:`,
    in `marketplaces:` order -- served, never written into the field (P1)."""
    config = Config.model_validate(
        {
            "plugins": [{"name": "p", "source": "file:///srv/p"}],
            "marketplaces": [
                {"name": "m1", "source": "file:///srv/m1", "library": True},
                {"name": "m2", "source": "file:///srv/m2"},
                {"name": "m3", "source": "file:///srv/m3", "library": True},
            ],
            "libraries": [{"name": "a", "plugins": ["p"]}],
        }
    )
    assert [lib.name for lib in config.served_libraries] == ["a", "m1", "m3"]
    assert config.served_libraries[1:] == (
        LibraryConfig(name="m1", marketplace="m1"),
        LibraryConfig(name="m3", marketplace="m3"),
    )
    assert config.library("m3") == LibraryConfig(name="m3", marketplace="m3")
    assert config.library("m2") is None
    assert [lib.name for lib in config.libraries] == ["a"]


def test_library_true_is_refused_on_mcp_kb():
    message = (
        "marketplace mcp-kb cannot be library: true: mcp-kb is the server's own name"
    )
    with pytest.raises(ValidationError, match=re.escape(message)):
        Config.model_validate(
            {
                "marketplaces": [
                    {"name": "mcp-kb", "source": "file:///srv/m", "library": True}
                ]
            }
        )


def test_a_library_named_like_a_library_true_marketplace_is_refused():
    message = (
        "library m is also marketplace m's library: true; drop library: true,"
        " or name the library apart"
    )
    with pytest.raises(ValidationError, match=re.escape(message)):
        Config.model_validate(
            {
                "marketplaces": [{**MARKET, "library": True}],
                "libraries": [{"name": "m", "marketplace": "m"}],
            }
        )


def test_a_library_source_is_refused_with_where_it_moved(tmp_path):
    """LIB-3, from a mapping, the file, the env var and the flag alike."""
    message = (
        "source is no longer a library key: declare the marketplace under marketplaces"
    )
    libraries = [{"name": "n", "source": "file:///srv/n"}]
    with pytest.raises(ValidationError, match=message):
        Config.model_validate({"libraries": libraries})
    path = write(tmp_path, "libraries:\n- name: n\n  source: file:///srv/n\n")
    for argv, environ, origin in (
        (["--config-file", str(path)], {}, f"file {path}"),
        ([], {"KB_LIBRARIES": json.dumps(libraries)}, "env KB_LIBRARIES"),
        (["--libraries", json.dumps(libraries)], {}, "arg --libraries"),
    ):
        line = re.escape(f"libraries[0] ({origin}): ") + ".*" + re.escape(message)
        with pytest.raises(ConfigError, match=line):
            load(argv, environ=environ)


def test_marketplaces_are_set_by_env_and_flag():
    """CFG-1: the item reads its env var and its flag, through kubed-mcp's loader."""
    markets = json.dumps([MARKET])
    from_env = load([], environ={"KB_MARKETPLACES": markets}).config
    from_flag = load(["--marketplaces", markets], environ={}).config
    assert [m.name for m in from_env.marketplaces] == ["m"]
    assert [m.name for m in from_flag.marketplaces] == ["m"]


# -- duplicates and the schema -------------------------------------------------


def test_duplicate_source_names_are_refused(tmp_path):
    text = "sources:\n- name: a\n  url: file:///a\n- name: a\n  url: file:///b\n"
    with pytest.raises(ConfigError, match="duplicate"):
        load_file(write(tmp_path, text))


def test_duplicate_plugin_names_are_refused(tmp_path):
    text = "plugins:\n- name: a\n  source: file:///a\n- name: a\n  source: file:///b\n"
    with pytest.raises(ConfigError, match="duplicate"):
        load_file(write(tmp_path, text))


def test_duplicate_library_names_are_refused(tmp_path):
    text = (
        "plugins:\n- name: p\n  source: file:///a\n"
        "libraries:\n- name: a\n  plugins: [p]\n- name: a\n  plugins: [p]\n"
    )
    with pytest.raises(ConfigError, match="duplicate"):
        load_file(write(tmp_path, text))


def test_a_comma_in_a_category_is_refused_with_the_reason(tmp_path):
    text = (
        "libraries:\n- name: lib\n  pluginSelector:\n"
        "    categories: ['design,engineering']\n"
    )
    with pytest.raises(ConfigError, match="a plugin has one category"):
        load_file(write(tmp_path, text))


def test_the_published_schema_names_the_selector_by_its_alias():
    """`config.schema.json` is what an editor validates against, and the file
    says `pluginSelector` -- the field name behind it must not be what ships."""
    published = json.dumps(schema())

    assert "pluginSelector" in published
    assert "plugin_selector" not in published


def test_a_missing_file_is_a_config_error(tmp_path):
    with pytest.raises(ConfigError, match="does not exist"):
        load_file(tmp_path / "nope.yaml")


def test_config_constructs_from_model_instances_not_only_dicts():
    config = Config(
        sources=[SourceConfig(name="a", url="file:///a")],
        plugins=[PluginConfig(name="p", source="a://x")],
    )
    assert config.plugins[0].address.scheme == "a"


def test_a_selector_defaults_to_selecting_without_constraint():
    selector = Selector()
    assert selector.category_set == frozenset()
    assert selector.tag_groups == frozenset()


# -- the pieces kept from before ------------------------------------------------


SECRET = "s3cret-202"


def _auth(username: str, password: str) -> str:
    return _sources(f"  auth:\n    username: {username}\n    password: {password}\n")


@pytest.mark.parametrize("item", ["username", "password"])
@pytest.mark.parametrize("scheme", ["env", "file"])
def test_auth_reads_env_and_file_references(tmp_path, scheme, item):
    """CFG-25: either half is `env://NAME` or `file://PATH`, a file's text trimmed."""
    environ = {"KB_OTHER": "other"}
    if scheme == "env":
        environ["KB_SECRET"] = SECRET
        reference = "env://KB_SECRET"
    else:
        held = tmp_path / "secret"
        held.write_text(f"{SECRET}\n")
        reference = f"file://{held}"
    written = {"username": "me", "password": "env://KB_OTHER", item: reference}

    config = load_file(write(tmp_path, _auth(**written)), environ)

    expected = {"username": "me", "password": "other", item: SECRET}
    assert config.sources[0].auth.pair() == (expected["username"], expected["password"])


def test_a_password_written_in_place_is_refused(tmp_path):
    path = write(tmp_path, _auth("x-access-token", "hunter2"))

    with pytest.raises(ConfigError) as refused:
        load_file(path)

    assert (
        f"sources[0].auth.password (file {path}): password must be a reference:"
        " write env://NAME or file://PATH"
    ) in str(refused.value)
    assert "hunter2" not in str(refused.value)


@pytest.mark.parametrize("item", ["username", "password"])
def test_the_env_form_is_refused_with_what_to_write(tmp_path, item):
    """CFG-28: the words NAME as written, never the variable the old form named."""
    written = {"username": "me", "password": "env://KB_OTHER", item: "{env: KB_GONE}"}
    path = write(tmp_path, _auth(**written))

    with pytest.raises(ConfigError) as refused:
        load_file(path, {"KB_OTHER": "other", "KB_GONE": SECRET})

    assert (
        f"sources[0].auth.{item} (file {path}): {{env: NAME}} is no longer read:"
        " write env://NAME"
    ) in str(refused.value)
    assert "KB_GONE" not in str(refused.value)
    assert SECRET not in str(refused.value)


def test_a_password_with_another_scheme_refuses_the_start(tmp_path):
    """CFG-25: kubed-mcp refuses it at the start, with exit code 1."""
    kit = tmp_path / "tree" / "kit" / "skills" / "alpha"
    kit.mkdir(parents=True)
    (kit / "SKILL.md").write_text("---\nname: alpha\ndescription: A.\n---\nbody\n")
    text = (
        f"sources:\n- name: local\n  url: file://{tmp_path / 'tree'}\n"
        "- name: bad\n  url: git+https://127.0.0.1:9\n"
        "  auth:\n    username: me\n    password: vault://pass-text\n"
        "plugins:\n- name: good\n  source: local://kit\n"
        "- name: other\n  source: bad://org/repo\n"
        "libraries:\n- name: lab\n  plugins: [good, other]\n"
    )
    cache = tmp_path / "cache"
    command = [sys.executable, "-m", "kubed.mcp_kb.main", "serve"]
    command += ["--config-file", str(write(tmp_path, text)), "--cache-dir", str(cache)]
    environ = {k: v for k, v in os.environ.items() if k != "CONFIG"}

    started = subprocess.run(
        command,
        stdin=subprocess.DEVNULL,
        capture_output=True,
        text=True,
        env=environ,
        timeout=60,
    )

    assert started.returncode == 1, started.stderr
    assert "sources[1].auth.password" in started.stderr
    assert "pass-text" not in started.stdout + started.stderr
    cached = [p.read_bytes() for p in cache.rglob("*") if p.is_file()]
    assert not any(b"pass-text" in body for body in cached)


def test_a_username_with_another_scheme_is_its_text(tmp_path):
    """A username is text unless it is an env:// or a file:// reference."""
    config = load_file(
        write(tmp_path, _auth("vault://svc", "env://KB_OTHER")), {"KB_OTHER": "x"}
    )

    auth = config.sources[0].auth
    assert isinstance(auth.username, str)
    assert auth.pair()[0] == "vault://svc"


def test_a_file_url_is_a_file_source_not_a_reference(tmp_path):
    """CFG-29: a source's url is an address, so its file is never read as one."""
    tree = tmp_path / "tree"
    tree.write_text("git+https://elsewhere.example.com\n")
    text = f"sources:\n- name: local\n  url: file://{tree}\n"

    [local] = load_file(write(tmp_path, text)).sources

    assert local.url == f"file://{tree}"
    assert local.backend == "file"


def test_an_env_url_is_no_address(tmp_path):
    """CFG-29: env:// in a url is an unknown scheme, its variable never read."""
    text = "sources:\n- name: gh\n  url: env://KB_URL\n"

    with pytest.raises(ConfigError, match="unknown source scheme 'env'"):
        load_file(write(tmp_path, text), {"KB_URL": "git+https://github.com"})


def test_a_reference_in_kb_sources_is_followed():
    """A config given by its env var follows a reference as the file's does."""
    sources = [
        {
            "name": "gh",
            "url": "git+https://github.com",
            "auth": {"username": "me", "password": "env://TOKEN"},
        }
    ]
    environ = {"KB_SOURCES": json.dumps(sources), "TOKEN": SECRET}

    config = load([], environ=environ).config

    assert config.sources[0].auth.pair()[1] == SECRET


def test_secrets_reads_references_and_skips_a_missing_one(tmp_path):
    held = tmp_path / "secret"
    held.write_text(f"{SECRET}\n")
    text = _auth("env://KB_USER", f"file://{held}") + (
        "- name: other\n  url: git+https://example.com\n"
        "  auth:\n    username: me\n    password: env://ABSENT\n"
    )

    config = load_file(write(tmp_path, text), {"KB_USER": "svc-202"})

    assert sorted(config.secrets()) == ["s3cret-202", "svc-202"]


def test_library_notes_and_list_skills(tmp_path):
    lib = (
        "sources:\n- name: gh\n  url: git+https://github.com\n"
        "plugins:\n- name: p\n  source: gh://o/r\n"
        "libraries:\n- name: a\n  plugins: [p]\n"
    )
    config = load_file(write(tmp_path, lib + "  listSkills: false\n  notes: x\n"))
    [a] = config.libraries
    assert a.list_skills is False and a.notes == "x"

    [plain] = load_file(write(tmp_path, lib)).libraries
    assert plain.list_skills is True and plain.notes == ""

    with pytest.raises(ConfigError, match="list_skills"):
        load_file(write(tmp_path, lib + "  list_skills: false\n"))


def test_a_library_lists_a_category_once_in_the_order_given():
    config = Config.model_validate(
        {
            "plugins": [{"name": "p", "source": "file:///p"}],
            "libraries": [
                {"name": "x", "plugins": ["p"], "categories": ["b", "a", "b", " a "]}
            ],
        }
    )
    assert config.library("x").categories == ["b", "a"]


def test_a_library_named_like_the_server_is_refused():
    with pytest.raises(ValidationError, match="the server's own name"):
        Config.model_validate(
            {
                "marketplaces": [{"name": "mcp-kb", "source": "file:///x"}],
                "libraries": [{"name": "mcp-kb", "marketplace": "mcp-kb"}],
            }
        )


def test_no_telemetry_section_is_every_signal_off(tmp_path):
    config = load_file(write(tmp_path, ""))
    assert config.telemetry == Telemetry()
    assert isinstance(config.telemetry, TelemetrySettings)
    assert config.telemetry.profiles is None and config.telemetry.otel is False


def test_a_telemetry_section_parses(tmp_path):
    config = load_file(
        write(
            tmp_path,
            "telemetry:\n  profiles: http://pyroscope.example.com:4040\n"
            "  otel: true\n  tags: {team: platform}\n",
        )
    )
    assert config.telemetry.profiles.get_secret_value() == (
        "http://pyroscope.example.com:4040"
    )
    assert config.telemetry.otel is True
    assert config.telemetry.tags == {"team": "platform"}
    assert config.telemetry.profile_cpu is True


def test_a_typod_telemetry_key_is_refused(tmp_path):
    text = "telemetry:\n  profile: http://pyroscope.example.com\n"
    with pytest.raises(ConfigError, match="profile"):
        load_file(write(tmp_path, text))


@pytest.mark.parametrize(
    "host",
    ["pyroscope.example.com:4040", "pyroscope:4040", "[::1:4040", "[pyroscope]:4040"],
)
def test_a_credential_in_the_profiles_address_is_refused(tmp_path, host):
    # A short host keeps the token's tail inside pydantic's truncated input repr,
    # and a host urlsplit cannot parse must be refused too, not reported as it is.
    text = f"telemetry:\n  profiles: http://me:s3cret@{host}\n"
    with pytest.raises(ConfigError) as raised:
        load_file(write(tmp_path, text))
    assert "must not embed a credential" in str(raised.value)
    assert "s3cret" not in str(raised.value)


def test_the_schema_carries_the_telemetry_section():
    published = schema()
    assert published["properties"]["telemetry"]["$ref"].endswith("/Telemetry")
    model = published["$defs"]["Telemetry"]
    assert {"profiles", "otel", "tags"} <= set(model["properties"])
    assert model["additionalProperties"] is False


# -- one composed config: the file, env vars and flags ---------------------------


def test_an_env_var_sets_each_kind_of_item(tmp_path):
    environ = {
        "KB_SOURCES": json.dumps([{"name": "local", "url": "file:///srv"}]),
        "CACHE_DIR": str(tmp_path / "c"),
        "PORT": "9001",
        "TELEMETRY_PROFILE_CPU": "false",
        "DELIVERY_VIA": "local",
    }
    config = load([], environ=environ).config
    assert [s.name for s in config.sources] == ["local"]
    assert config.cache_dir == tmp_path / "c"
    assert (config.server.port, config.transport) == (9001, "stdio")
    assert config.server.host == "0.0.0.0"
    assert config.telemetry.profile_cpu is False
    assert config.delivery.via == "local"


def test_a_flag_beats_its_env_var_and_the_file(tmp_path):
    path = write(tmp_path, "server:\n  port: 7000\n")
    loaded = load(
        ["--config-file", str(path), "--port", "9002"], environ={"PORT": "9001"}
    )
    assert loaded.config.server.port == 9002
    assert str(loaded.sources["server.port"]) == "arg --port"


def test_kb_sources_replaces_the_files_list_whole(tmp_path):
    path = write(
        tmp_path,
        "sources:\n- name: a\n  url: file:///a\n- name: b\n  url: file:///b\n",
    )
    env = {"KB_SOURCES": json.dumps([{"name": "c", "url": "file:///c"}])}
    loaded = load(["--config-file", str(path)], environ=env)
    assert [s.name for s in loaded.config.sources] == ["c"]


def test_a_login_in_kb_sources_is_refused_unechoed():
    env = {
        "KB_SOURCES": json.dumps(
            [{"name": "g", "url": "git+https://me:s3cret@example.com"}]
        )
    }
    with pytest.raises(ConfigError) as raised:
        load([], environ=env)
    assert "must not embed a credential" in str(raised.value)
    assert "s3cret" not in str(raised.value) and "me:" not in str(raised.value)


@pytest.mark.parametrize(
    "address",
    [
        "http://me:s3cret@pyroscope.example.com:4040",
        "http://me:s3cret@[pyroscope.example.com",
    ],
)
def test_a_login_in_telemetry_profiles_is_refused_unechoed(address):
    with pytest.raises(ConfigError) as raised:
        load([], environ={"TELEMETRY_PROFILES": address})
    assert CREDENTIAL_REFUSAL in str(raised.value)
    assert "s3cret" not in str(raised.value)


def test_config_file_names_the_file_and_config_is_not_read(tmp_path):
    path = write(tmp_path, "sources:\n- name: local\n  url: file:///srv\n")
    assert load([], environ={"CONFIG": str(path)}).config.sources == []
    named = load([], environ={"CONFIG_FILE": str(path)}).config
    assert [s.name for s in named.sources] == ["local"]
    with pytest.raises(ConfigError, match=r"arg --config\)"):
        load(["--config", str(path)], environ={})


def test_a_missing_named_file_is_refused_by_its_path():
    with pytest.raises(ConfigError, match="config file /nope does not exist"):
        load(["--config-file", "/nope"], environ={})


@pytest.mark.parametrize("transport", ["sse", "streamable-http"])
def test_kb_serves_stdio_or_http_alone(transport):
    with pytest.raises(ConfigError) as by_flag:
        load(["--transport", transport], environ={})
    assert str(by_flag.value) == (
        "the config did not load:\n"
        "  transport (arg --transport): kb serves stdio or http"
    )
    with pytest.raises(ConfigError) as by_env:
        load([], environ={"TRANSPORT": transport})
    assert "  transport (env TRANSPORT): kb serves stdio or http" in str(by_env.value)


def test_a_files_transport_is_refused_by_its_file(tmp_path):
    path = write(tmp_path, "transport: sse\n")
    with pytest.raises(
        ConfigError, match=re.escape(f"transport (file {path}): kb serves")
    ):
        load(["--config-file", str(path)], environ={})


def test_a_plain_load_serves_stdio_and_http_when_asked():
    plain = load([], environ={})
    assert plain.config.transport == "stdio"
    assert load([], environ={"TRANSPORT": "http"}).config.transport == "http"


def test_a_serving_section_is_refused(tmp_path):  # CFG-5
    path = write(tmp_path, "serving:\n  port: 7000\n")
    with pytest.raises(ConfigError, match=re.escape("  serving (")):
        load(["--config-file", str(path)], environ={})


@pytest.mark.parametrize("name", ["STORE_URL", "TASKS_URL", "TASKS_CONCURRENCY"])
def test_a_leftover_store_or_tasks_variable_stops_the_load(name):
    with pytest.raises(ConfigError) as raised:
        load([], environ={name: "redis://me:s3cret@redis:6379"})
    assert f"(env {name}): no item reads it any more" in str(raised.value)
    assert "s3cret" not in str(raised.value)


def test_kubed_mcps_openapi_document_is_off_unless_asked_for():  # HTTP-18
    assert load([], environ={}).config.server.openapi is False
    assert load([], environ={"OPENAPI": "true"}).config.server.openapi is True
    assert load(["--openapi", "true"], environ={}).config.server.openapi is True


@pytest.mark.parametrize(
    "name",
    [
        "OPENAPI_ENABLED",
        "OPENAPI_TITLE",
        "OPENAPI_DESCRIPTION",
        "OPENAPI_SERVERS",
        "HEALTH_READY_TIMEOUT",
        "HEALTH_READY_TTL",
    ],
)
def test_a_leftover_openapi_or_health_variable_stops_the_load(name):
    with pytest.raises(ConfigError, match=re.escape(f"(env {name})")):
        load([], environ={name: "1"})


def test_log_level_reads_case_insensitively_and_a_flag_beats_it():
    assert load([], environ={"LOG_LEVEL": "debug"}).config.logging.level == "DEBUG"
    flagged = load(["--log-level", "error"], environ={"LOG_LEVEL": "debug"})
    assert flagged.config.logging.level == "ERROR"
    assert load([], environ={}).config.logging.level == "INFO"


@pytest.mark.unit
def test_graceful_timeout_is_a_server_item():
    assert load([], environ={}).config.server.graceful_timeout == 15
    assert (
        load([], environ={"GRACEFUL_TIMEOUT": "30"}).config.server.graceful_timeout
        == 30
    )
    flagged = load(["--graceful-timeout", "5"], environ={"GRACEFUL_TIMEOUT": "30"})
    assert flagged.config.server.graceful_timeout == 5


def test_the_schema_is_the_composed_one():
    published = schema()
    assert published == config_schema(*SECTIONS, AuthSettings, OidcSettings)
    props = published["properties"]
    assert {
        "sources",
        "plugins",
        "libraries",
        "cache_dir",
        "transport",
        "server",
        "telemetry",
        "delivery",
        "auth",
        "oidc",
    } <= set(props)
    assert "serving" not in props
    assert (
        props["transport"]["default"],
        props["transport"]["env"],
        props["transport"]["arg"],
    ) == ("stdio", "TRANSPORT", "--transport")
    assert props["transport"]["enum"] == ["stdio", "http", "sse", "streamable-http"]
    assert (props["sources"]["env"], props["sources"]["arg"]) == (
        "KB_SOURCES",
        "--sources",
    )
    assert (props["cache_dir"]["env"], props["cache_dir"]["arg"]) == (
        "CACHE_DIR",
        "--cache-dir",
    )
    server = published["$defs"]["Server"]["properties"]
    assert server["host"]["default"] == "0.0.0.0"
    assert "transport" not in server
    profiles = published["$defs"]["Telemetry"]["properties"]["profiles"]
    assert profiles["sensitive"] is True and "default" not in profiles


# -- sign-in (CFG-22, CFG-23, CFG-24) ------------------------------------------


def _post_mcp(tmp_path, environ, bearer=None, *, before=None):
    loaded = load([], environ=environ)
    app = create_app(KnowledgeBase(loaded.config, tmp_path / "cache"), loaded=loaded)
    if before:
        before()
    headers = {"Authorization": f"Bearer {bearer}"} if bearer else {}
    with TestClient(app.server.http_app()) as http:
        return http.post("/mcp", headers=headers, json={}).status_code


def test_a_token_from_the_environment_closes_mcp(tmp_path):
    env = {"AUTH_TOKEN": "s3cret"}
    assert _post_mcp(tmp_path, env) == 401
    assert _post_mcp(tmp_path, env, "s3cret") != 401


def test_a_token_is_read_once(tmp_path, monkeypatch):
    def change():
        monkeypatch.setenv("AUTH_TOKEN", "other")

    env = {"AUTH_TOKEN": "s3cret"}
    assert _post_mcp(tmp_path, env, "s3cret", before=change) != 401
    assert _post_mcp(tmp_path, env, "other", before=change) == 401


def test_each_way_sets_the_token_and_the_issuer(tmp_path):
    def token(loaded):
        return loaded.config.auth.token.get_secret_value()

    assert token(load([], environ={"AUTH_TOKEN": "t1"})) == "t1"
    assert token(load(["--auth-token", "t2"], environ={})) == "t2"
    path = write(tmp_path, "auth:\n  token: t3\n")
    assert token(load(["--config-file", str(path)], environ={})) == "t3"
    assert load([], environ={"AUTH_TOKEN": ""}).config.auth.token is None
    with pytest.raises(ValidationError, match="token"):
        AuthSettings(token=SecretStr(""))

    items = {
        "issuer": "https://id.example.com",
        "audience": "kb",
        "jwks_uri": "https://id.example.com/jwks",
        "roles_claim": "groups",
    }
    by_env = load(
        [],
        environ={f"OIDC_{k.upper()}": v for k, v in items.items()}
        | {"OIDC_ROLES": "a, b,"},
    )
    argv = ["--oidc-roles", "a, b,"]
    for k, v in items.items():
        argv += ["--oidc-" + k.replace("_", "-"), v]
    by_flag = load(argv, environ={})
    for loaded in (by_env, by_flag):
        oidc = loaded.config.oidc
        assert oidc.issuer == "https://id.example.com"
        assert oidc.audience == "kb"
        assert oidc.jwks_uri == "https://id.example.com/jwks"
        assert oidc.roles == ["a", "b"]
        assert oidc.roles_claim == "groups"


def test_roles_alone_leave_oidc_off(tmp_path):
    env = {"OIDC_ROLES": "mcp"}
    assert load([], environ=env).config.oidc.roles == ["mcp"]
    assert _post_mcp(tmp_path, env) != 401
