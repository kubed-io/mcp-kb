"""Reading a `marketplace.json`: every entry form, and everything skipped.

The entry shapes here are copied from the marketplaces this server actually
pulls -- grafana/skills, penpot/penpot-ai-kit, obra/superpowers, n8n-io/skills
-- because a catalog is somebody else's file and a hand-invented one proves
only that the reader agrees with the test.
"""

import json

import pytest

from kubed.mcp_kb.config import Config, MarketplaceConfig
from kubed.mcp_kb.plugins import Globs, fetch_for
from kubed.mcp_kb.plugins.address import parse_address
from kubed.mcp_kb.plugins.manifest import Dependency
from kubed.mcp_kb.plugins.marketplace import (
    MARKETPLACE_FILES,
    find_marketplace,
    read_marketplace,
)

SOURCES = {
    "sources": [
        {"name": "github", "url": "git+https://github.com"},
        {"name": "gitlab", "url": "git+https://gitlab.com"},
    ]
}

# grafana/skills' .claude-plugin/marketplace.json, three entries verbatim.
GRAFANA = {
    "name": "grafana-skills",
    "owner": {"name": "Grafana Labs"},
    "plugins": [
        {
            "name": "grafana-lgtm",
            "source": "./",
            "description": "Query Loki, Tempo, Mimir and Pyroscope.",
            "version": "0.1.0",
            "category": "grafana",
            "tags": ["loki", "tempo", "mimir", "pyroscope"],
            "skills": [
                "./skills/grafana-lgtm/loki",
                "./skills/grafana-lgtm/tempo",
                "./skills/grafana-lgtm/mimir",
            ],
        },
        {
            "name": "grafana-dashboards",
            "source": "./",
            "description": "Build dashboards.",
            "version": "0.1.0",
            "category": "grafana",
            "tags": ["dashboards"],
            "skills": ["./skills/grafana-dashboards/panels"],
        },
        {
            "name": "grafana-alerting",
            "source": "./",
            "description": "Alert rules and notifications.",
            "version": "0.1.0",
            "category": "grafana",
            "tags": ["alerting"],
            "skills": ["./skills/grafana-alerting/rules"],
        },
    ],
}

# penpot/penpot-ai-kit: one entry, and no component lists on it at all --
# its .claude-plugin/plugin.json is what names the commands.
PENPOT = {
    "name": "penpot-ai-kit",
    "plugins": [
        {
            "name": "penpot-ai-kit",
            "source": "./",
            "description": "Design with Penpot from Claude.",
            "category": "design",
            "tags": ["design", "penpot", "mcp"],
        }
    ],
}


def config(**extra) -> Config:
    return Config.model_validate({**SOURCES, **extra})


def marketplace(tmp_path, data, *, where=MARKETPLACE_FILES[0], subdir=""):
    root = tmp_path / subdir if subdir else tmp_path
    path = root / where
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data) if not isinstance(data, str) else data)
    return tmp_path


def read(tmp_path, data, *, source="github://grafana/skills?ref=abc", **kwargs):
    """Read a catalog written into ``tmp_path`` for a marketplace at ``source``."""
    here = kwargs.pop("config", config())
    market = MarketplaceConfig(name="grafana", source=source)
    address = parse_address(source)
    root = tmp_path / address.subdir if address.subdir else tmp_path
    marketplace(tmp_path, data, subdir=address.subdir, **kwargs)
    return read_marketplace(
        root,
        marketplace=market,
        fetch=fetch_for(here, address),
        address=address,
        config=here,
    )


def entry(**fields) -> dict:
    return {"plugins": [{"name": "p", "source": "./", **fields}]}


def only(catalog):
    [plugin] = catalog.plugins
    return plugin


def skip_reason(catalog) -> str:
    assert catalog.plugins == ()
    [skipped] = catalog.skipped
    return skipped["reason"]


# -- where the file lives ------------------------------------------------------


@pytest.mark.parametrize("where", MARKETPLACE_FILES)
def test_a_marketplace_is_found_in_each_published_location(tmp_path, where):
    marketplace(tmp_path, GRAFANA, where=where)
    assert find_marketplace(tmp_path) == tmp_path / where


def test_a_tree_with_no_marketplace_has_none(tmp_path):
    (tmp_path / "README.md").write_text("no catalog here\n")
    assert find_marketplace(tmp_path) is None


def test_reading_a_tree_with_no_marketplace_says_where_it_looked(tmp_path):
    with pytest.raises(ValueError, match=r"\.claude-plugin/marketplace\.json"):
        read(tmp_path, {"plugins": []}, where=".github/other.json")


# -- the real shapes -----------------------------------------------------------


def test_grafanas_entries_become_plugins_sharing_one_fetch(tmp_path):
    """Seven plugins in one repository is the shape this whole layer exists for."""
    catalog = read(tmp_path, GRAFANA)

    assert catalog.name == "grafana-skills"
    assert [p.id for p in catalog.plugins] == [
        "grafana-lgtm@grafana",
        "grafana-dashboards@grafana",
        "grafana-alerting@grafana",
    ]
    assert len({p.fetch for p in catalog.plugins}) == 1
    assert catalog.skipped == ()


def test_a_grafana_entry_carries_its_metadata_and_its_skill_paths(tmp_path):
    plugin = read(tmp_path, GRAFANA).plugins[0]

    assert plugin.name == "grafana-lgtm"
    assert plugin.marketplace == "grafana"
    assert plugin.category == "grafana"
    assert plugin.tags == ("loki", "tempo", "mimir", "pyroscope")
    assert plugin.version == "0.1.0"
    assert plugin.description == "Query Loki, Tempo, Mimir and Pyroscope."
    assert plugin.entry.skills == (
        "skills/grafana-lgtm/loki",
        "skills/grafana-lgtm/tempo",
        "skills/grafana-lgtm/mimir",
    )
    assert plugin.globs == Globs()
    assert plugin.subdir == ""


def test_penpots_entry_leaves_its_components_to_its_manifest(tmp_path):
    """No `skills` and no `commands` on the entry: every kind stays None so the
    plugin's own `plugin.json` is what decides."""
    plugin = only(read(tmp_path, PENPOT))

    assert plugin.entry.skills is None
    assert plugin.entry.commands is None
    assert plugin.globs == Globs()
    assert plugin.category == "design"
    assert plugin.tags == ("design", "penpot", "mcp")


def test_an_entrys_commands_become_prompt_patterns(tmp_path):
    """And are remembered as commands: what they select is Claude's whether or
    not it sits in a `commands/` tree."""
    plugin = only(read(tmp_path, entry(commands=["./prompts/brief.md", "commands"])))

    assert plugin.entry.commands == ("commands/**/*.md",)
    assert plugin.entry.command_files == ("prompts/brief.md",)
    assert plugin.entry.command_dirs == ("commands",)
    assert plugin.globs == Globs()


def test_a_field_this_server_has_no_use_for_is_ignored(tmp_path):
    """`files:` is a field of a plugin *we* declare, and inventing it for
    Claude's entry schema is exactly what §C1.34 refuses: a catalogue does not
    get to widen what is served. It is not a reason to skip the entry either --
    an unknown key is somebody else's client's, and the entry is still
    installable here."""
    catalog = read(tmp_path, entry(files=["shared/**/*"], author={"name": "x"}))

    assert only(catalog).entry.skills is None
    assert only(catalog).globs == Globs()
    assert catalog.skipped == ()


def test_an_entrys_keywords_join_its_tags_as_labels(tmp_path):
    plugin = only(read(tmp_path, entry(tags=["design"], keywords=["penpot"])))

    assert plugin.labels == frozenset({"design", "penpot"})


# -- the source forms ----------------------------------------------------------


def test_a_relative_source_shares_the_marketplaces_own_fetch(tmp_path):
    here = config()
    address = parse_address("github://grafana/skills?ref=abc")
    plugin = only(read(tmp_path, entry(source="./plugins/a")))

    assert plugin.fetch == fetch_for(here, address)
    assert plugin.subdir == "plugins/a"


def test_a_relative_source_is_relative_to_the_marketplaces_subdir(tmp_path):
    catalog = read(
        tmp_path,
        {
            "plugins": [
                {"name": "here", "source": "./"},
                {"name": "below", "source": "./plugins/a"},
            ]
        },
        source="github://o/r//catalog?ref=abc",
    )

    assert [p.subdir for p in catalog.plugins] == ["catalog", "catalog/plugins/a"]


def test_a_relative_source_escaping_the_marketplace_is_skipped(tmp_path):
    assert "escapes" in skip_reason(read(tmp_path, entry(source="../elsewhere")))


def test_a_github_entry_resolves_through_the_declared_github_source(tmp_path):
    plugin = only(
        read(tmp_path, entry(source={"source": "github", "repo": "o/r", "ref": "v2"}))
    )

    assert plugin.fetch.url == "https://github.com/o/r"
    assert plugin.fetch.ref == "v2"
    assert plugin.subdir == ""


def test_a_github_entry_dedups_with_a_plugin_declared_on_the_same_repo(tmp_path):
    """Decision: a remote plugin is never edited here -- you declare your own
    against the same repository. That must cost no second clone."""
    here = config(plugins=[{"name": "mine", "source": "github://o/r?ref=v2"}])
    plugin = only(
        read(
            tmp_path,
            entry(source={"source": "github", "repo": "o/r", "ref": "v2"}),
            config=here,
        )
    )

    assert plugin.fetch == fetch_for(here, parse_address("github://o/r?ref=v2"))


def test_a_sha_wins_over_a_ref(tmp_path):
    plugin = only(
        read(
            tmp_path,
            entry(
                source={"source": "github", "repo": "o/r", "ref": "main", "sha": "dead"}
            ),
        )
    )

    assert plugin.fetch.ref == "dead"


@pytest.mark.parametrize("field", ["sha", "ref"])
@pytest.mark.parametrize("value", [123, 1.5, True, ["main"], {"name": "main"}])
def test_a_pin_that_is_not_text_is_skipped_rather_than_dropped(tmp_path, field, value):
    """`sha: 1234567` is a number in YAML and in JSON, and `_fetch` appends
    `?ref=` only for a string -- so the entry used to fall through to the
    default branch, losing the pin its publisher wrote with no word anywhere.
    A pin that cannot be honoured is the entry skipped."""
    catalog = read(
        tmp_path, entry(source={"source": "github", "repo": "o/r", field: value})
    )

    assert skip_reason(catalog) == f"{field} must be text naming a commit or a ref"


def test_a_bad_ref_is_refused_even_when_a_good_sha_would_win(tmp_path):
    """Both are read before either is chosen: a `ref` the publisher meant and
    this server cannot use is not made harmless by a `sha` beside it."""
    catalog = read(
        tmp_path,
        entry(source={"source": "github", "repo": "o/r", "sha": "dead", "ref": 7}),
    )

    assert skip_reason(catalog) == "ref must be text naming a commit or a ref"


def test_a_github_entry_with_no_github_source_declared_is_skipped(tmp_path):
    gitlab_only = Config.model_validate(
        {"sources": [{"name": "gitlab", "url": "git+https://gitlab.com"}]}
    )
    catalog = read(
        tmp_path,
        entry(source={"source": "github", "repo": "o/r"}),
        source="gitlab://g/catalog",
        config=gitlab_only,
    )

    assert skip_reason(catalog) == "no source for github.com is declared"


def test_a_url_entry_resolves_through_the_source_that_prefixes_it(tmp_path):
    plugin = only(
        read(
            tmp_path,
            entry(source={"source": "url", "url": "https://gitlab.com/group/repo.git"}),
        )
    )

    assert plugin.fetch.url == "https://gitlab.com/group/repo"
    assert plugin.fetch.key == "gitlab://group/repo"


def test_a_url_entrys_git_suffix_does_not_cost_a_second_clone(tmp_path):
    """`.../group/repo.git` and `gitlab://group/repo` are one repository, so
    they have to key as one -- the promise a `github` entry already keeps, and
    the whole reason "declare your own plugin against the same repo" is free."""
    here = config(plugins=[{"name": "mine", "source": "gitlab://group/repo"}])
    plugin = only(
        read(
            tmp_path,
            entry(source={"source": "url", "url": "https://gitlab.com/group/repo.git"}),
            config=here,
        )
    )

    assert plugin.fetch == fetch_for(here, parse_address("gitlab://group/repo"))


def test_a_url_entry_on_an_undeclared_host_is_skipped_naming_the_host(tmp_path):
    catalog = read(
        tmp_path,
        entry(source={"source": "url", "url": "https://git.example.org/o/r.git"}),
    )

    assert skip_reason(catalog) == "no source for git.example.org is declared"


def test_a_url_entry_carrying_a_credential_names_only_the_host(tmp_path):
    """A marketplace is somebody else's file, so an entry's url may carry
    `user:token@` -- and this reason is published in that library's `skipped`
    rows, which `/health` serves unauthenticated. `netloc` keeps the userinfo;
    `hostname` is the host and nothing else of the url."""
    catalog = read(
        tmp_path,
        entry(
            source={
                "source": "url",
                "url": "https://user:s3cret@git.example.org:8443/o/r.git",
            }
        ),
    )

    assert skip_reason(catalog) == "no source for git.example.org is declared"


def test_a_git_subdir_entry_keeps_the_path_as_its_subdir(tmp_path):
    plugin = only(
        read(
            tmp_path,
            entry(
                source={
                    "source": "git-subdir",
                    "url": "https://gitlab.com/group/repo",
                    "path": "plugins/x",
                    "ref": "v1",
                }
            ),
        )
    )

    assert plugin.fetch.url == "https://gitlab.com/group/repo"
    assert (plugin.subdir, plugin.fetch.ref) == ("plugins/x", "v1")


def test_a_git_subdir_entry_with_no_path_is_skipped(tmp_path):
    """Falling back to the repository root would publish the whole thing as one
    plugin -- a guess, and this reader never guesses."""
    catalog = read(
        tmp_path,
        entry(source={"source": "git-subdir", "url": "https://gitlab.com/g/r"}),
    )

    assert skip_reason(catalog) == "a git-subdir entry needs a path"


@pytest.mark.parametrize("kind", ["npm", "archive", "command", "carrier-pigeon"])
def test_a_source_type_this_server_does_not_install_is_skipped(tmp_path, kind):
    """`command` is never supported: nothing fetched is ever executed."""
    catalog = read(tmp_path, entry(source={"source": kind, "package": "x"}))

    assert skip_reason(catalog) == f"source type {kind} is not supported"


def test_an_entry_with_no_source_is_skipped(tmp_path):
    catalog = read(tmp_path, {"plugins": [{"name": "p"}]})

    assert "source" in skip_reason(catalog)


def test_an_entrys_dependencies_reach_its_plugin(tmp_path):
    plugin = only(read(tmp_path, entry(dependencies=["modeling"])))

    assert plugin.dependencies == (Dependency("modeling"),)


def test_an_entry_whose_dependencies_are_not_a_list_is_skipped(tmp_path):
    catalog = read(tmp_path, entry(dependencies={}))

    assert catalog.skipped == (
        {"plugin": "p", "reason": "dependencies must be a list"},
    )


# -- the other skips -----------------------------------------------------------


@pytest.mark.unit
def test_a_non_strict_entry_is_a_plugin(tmp_path):
    plugin = only(read(tmp_path, entry(strict=False)))

    assert plugin.strict is False
    assert only(read(tmp_path, entry())).strict is True


@pytest.mark.unit
def test_a_grafana_entry_lists_its_skill_folders(tmp_path):
    plugin = read(tmp_path, GRAFANA).plugins[0]

    assert plugin.entry.skills == (
        "skills/grafana-lgtm/loki",
        "skills/grafana-lgtm/tempo",
        "skills/grafana-lgtm/mimir",
    )


@pytest.mark.unit
def test_an_entrys_agents_and_object_commands_are_read(tmp_path):
    commands = {"ship": {"source": "./commands/ship.md", "description": "Ship it"}}
    plugin = only(read(tmp_path, entry(agents=["./agents/a.md"], commands=commands)))

    assert plugin.entry.agents == ("agents/a.md",)
    assert plugin.entry.commands == ()
    assert plugin.entry.notes == ("commands object map is not served",)

    catalog = read(tmp_path, entry(agents=3))
    assert skip_reason(catalog) == "agents must be a string or a list of strings"


def test_a_strict_true_entry_is_ordinary(tmp_path):
    assert only(read(tmp_path, entry(strict=True))).name == "p"


@pytest.mark.parametrize("name", ["Not A Name", "", "-x", "a/b", "valid\n", "va\nlid"])
def test_an_entry_whose_name_could_not_be_a_library_segment_is_skipped(tmp_path, name):
    """The two newline rows are what `re.match` let through: Python's `$` also
    matches before a final newline, so `"valid\n"` passed a pattern anchored
    at both ends -- and an entry name becomes a plugin id, a `/health` key, a
    `skill://` segment and a log line that splits."""
    catalog = read(tmp_path, {"plugins": [{"name": name, "source": "./"}]})

    assert "name" in skip_reason(catalog)


def test_a_skip_names_the_entry_it_skipped(tmp_path):
    catalog = read(tmp_path, entry(name="ghost", source={"source": "npm"}))

    assert catalog.skipped == (
        {"plugin": "ghost", "reason": "source type npm is not supported"},
    )


def test_a_nameless_entry_is_still_reported(tmp_path):
    catalog = read(tmp_path, {"plugins": [{"source": "./"}]})

    assert catalog.skipped[0]["plugin"] == "?"


def test_one_skipped_entry_does_not_cost_the_others(tmp_path):
    catalog = read(
        tmp_path,
        {
            "plugins": [
                {"name": "good", "source": "./"},
                {"name": "bad", "source": {"source": "npm", "package": "x"}},
            ]
        },
    )

    assert [p.name for p in catalog.plugins] == ["good"]
    assert [s["plugin"] for s in catalog.skipped] == ["bad"]


# -- a file that is not a marketplace ------------------------------------------


def test_a_file_that_is_not_json_is_an_error(tmp_path):
    with pytest.raises(ValueError, match=r"marketplace\.json"):
        read(tmp_path, "{not json")


def test_a_file_with_no_plugins_list_is_an_error(tmp_path):
    with pytest.raises(ValueError, match="plugins"):
        read(tmp_path, {"name": "empty"})


def test_an_unnamed_marketplace_has_no_catalogue_name(tmp_path):
    """LIB-41: the configured name is kb's, so none is borrowed for the catalogue."""
    assert read(tmp_path, {"plugins": []}).name is None


def test_marketplace_description_top_level_then_metadata(tmp_path):
    both = {"description": "top", "metadata": {"description": "meta"}, "plugins": []}
    assert read(tmp_path, both).description == "top"
    meta = {"metadata": {"description": "meta"}, "plugins": []}
    assert read(tmp_path, meta).description == "meta"
    assert read(tmp_path, {"plugins": []}).description == ""


def test_non_string_marketplace_description_is_ignored(tmp_path):
    data = {"description": 3, "metadata": {"description": "m"}, "plugins": []}
    assert read(tmp_path, data).description == "m"
    assert read(tmp_path, {"description": {}, "plugins": []}).description == ""


def test_a_blank_marketplace_description_defers_to_metadata(tmp_path):
    catalog = {
        "name": "m",
        "description": " ",
        "metadata": {"description": "Meta words."},
        "plugins": [],
    }
    assert read(tmp_path, catalog).description == "Meta words."


# -- read by name, through its own source first (LIB-13, LIB-41, LIB-44) --------

TWO_HOSTS = {
    "sources": [
        {"name": "pub", "url": "git+https://github.com"},
        {"name": "priv", "url": "git+https://github.com"},
    ]
}


def read_at(
    tmp_path, source, entries, *, name="talent", allows=(), listing=None, **extra
):
    """Entries read from a marketplace called ``name`` at ``source``, allowed
    ``allows``; ``listing`` adds keys to the catalogue itself."""
    here = config(**{**TWO_HOSTS, **extra})
    address = parse_address(source)
    marketplace(tmp_path, {"name": "other", "plugins": entries, **(listing or {})})
    return read_marketplace(
        tmp_path,
        marketplace=MarketplaceConfig(
            name=name,
            source=source,
            allowCrossMarketplaceDependenciesOn=list(allows),
        ),
        fetch=fetch_for(here, address),
        address=address,
        config=here,
    )


def test_an_entry_id_names_its_marketplace(tmp_path):
    catalog = read_at(
        tmp_path, "pub://org/market", [{"name": "grafana", "source": "./"}]
    )

    plugin = only(catalog)
    assert plugin.id == "grafana@talent"
    assert plugin.marketplace == "talent"


def test_an_entry_carries_its_marketplaces_allowance_alone(tmp_path):
    """Only the config allows (LIB-49): a catalogue's own key, or an entry's,
    is the publisher's and changes nothing."""
    theirs = {"allowCrossMarketplaceDependenciesOn": ["x"]}
    entries = [{"name": "a", "source": "./"}, {"name": "b", "source": "./", **theirs}]

    catalog = read_at(
        tmp_path, "pub://org/market", entries, allows=("n",), listing=theirs
    )
    unallowed = read_at(tmp_path, "pub://org/market", entries, listing=theirs)

    assert [p.allows for p in catalog.plugins] == [("n",), ("n",)]
    assert [p.allows for p in unallowed.plugins] == [(), ()]


ENTRIES = [
    {"name": "g", "source": {"source": "github", "repo": "org/x"}},
    {"name": "u", "source": {"source": "url", "url": "https://github.com/org/x"}},
    {
        "name": "s",
        "source": {
            "source": "git-subdir",
            "url": "https://github.com/org/x",
            "path": "sub",
        },
    },
]


def test_a_marketplace_entry_goes_through_its_own_source_first(tmp_path):
    private = read_at(tmp_path, "priv://org/market", ENTRIES)
    public = read_at(tmp_path, "pub://org/market", ENTRIES)

    assert [p.fetch.key for p in private.plugins] == ["priv://org/x"] * 3
    assert [p.fetch.key for p in public.plugins] == ["pub://org/x"] * 3


def test_a_file_marketplace_takes_the_first_source_that_fits(tmp_path):
    catalog = read_at(tmp_path, f"file://{tmp_path}", ENTRIES[:1])

    assert only(catalog).fetch.key == "pub://org/x"


def test_an_own_source_that_does_not_fit_falls_back(tmp_path):
    catalog = read_at(
        tmp_path,
        "gl://org/market",
        ENTRIES,
        sources=[
            {"name": "pub", "url": "git+https://github.com"},
            {"name": "gl", "url": "git+https://gitlab.example.com"},
        ],
    )

    assert [p.fetch.key for p in catalog.plugins] == ["pub://org/x"] * 3


# -- who may use a source with auth (SRC-58, LIB-50, LIB-51) --------------------

AUTH = {"username": "x-access-token", "password": {"env": "TOKEN"}}
TALENT = [{"name": "talent", "source": "file:///srv/talent"}]
REFUSED = "no source for github.com may be used by this marketplace"


def _private(name="priv", *allowed):
    source = {"name": name, "url": "git+https://github.com", "auth": AUTH}
    return {**source, "allowMarketplaces": list(allowed)} if allowed else source


def test_a_source_with_auth_serves_no_entry_by_default(tmp_path):
    """Whatever the catalogue or an entry says (LIB-50), and the reason names
    the host alone, never the repository or the source (LIB-51)."""
    theirs = {"allowMarketplaces": ["talent"]}
    entries = [{**entry, **theirs} for entry in ENTRIES]

    catalog = read_at(
        tmp_path,
        f"file://{tmp_path}",
        entries,
        listing=theirs,
        sources=[_private("github-org")],
    )

    assert catalog.plugins == ()
    assert catalog.skipped == tuple(
        {"plugin": name, "reason": REFUSED} for name in "gus"
    )


def test_a_source_with_auth_serves_the_marketplaces_it_lists(tmp_path):
    catalog = read_at(
        tmp_path,
        f"file://{tmp_path}",
        ENTRIES,
        sources=[_private("priv", "talent")],
        marketplaces=TALENT,
    )

    assert [p.fetch.key for p in catalog.plugins] == ["priv://org/x"] * 3


def test_a_private_marketplace_keeps_its_entries_once_allowed(tmp_path):
    """Its own source is refused it too, until it lists it; a relative entry
    shares the marketplace's own fetch either way (LIB-50)."""
    entries = [*ENTRIES, {"name": "r", "source": "./"}]

    refused = read_at(tmp_path, "priv://org/market", entries, sources=[_private()])
    allowed = read_at(
        tmp_path,
        "priv://org/market",
        entries,
        sources=[_private("priv", "talent")],
        marketplaces=TALENT,
    )

    assert [p.name for p in refused.plugins] == ["r"]
    assert only(refused).fetch.key == "priv://org/market"
    assert [s["reason"] for s in refused.skipped] == [REFUSED] * 3
    assert [p.fetch.key for p in allowed.plugins] == ["priv://org/x"] * 3 + [
        "priv://org/market"
    ]


def test_a_refused_own_source_falls_back_to_one_the_marketplace_may_use(tmp_path):
    catalog = read_at(
        tmp_path,
        "priv://org/market",
        ENTRIES,
        sources=[_private(), {"name": "pub", "url": "git+https://github.com"}],
    )

    assert [p.fetch.key for p in catalog.plugins] == ["pub://org/x"] * 3


def test_the_fallback_passes_a_refusing_source_to_an_allowed_one(tmp_path):
    catalog = read_at(
        tmp_path,
        f"file://{tmp_path}",
        ENTRIES,
        sources=[_private("a", "other"), _private("b", "talent")],
        marketplaces=[*TALENT, {"name": "other", "source": "file:///srv/other"}],
    )

    assert [p.fetch.key for p in catalog.plugins] == ["b://org/x"] * 3


def test_no_fitting_source_keeps_lib19s_reason(tmp_path):
    gitlab = {"name": "gl", "url": "git+https://gitlab.example.com", "auth": AUTH}

    catalog = read_at(tmp_path, f"file://{tmp_path}", ENTRIES[:1], sources=[gitlab])

    assert skip_reason(catalog) == "no source for github.com is declared"
