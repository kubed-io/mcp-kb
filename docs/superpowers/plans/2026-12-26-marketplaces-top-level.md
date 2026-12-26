# Marketplaces as a top-level item (#189) Implementation Plan

> **History.** Proposed for #189, wave 1 of the epic #190, on the branch `issue-189` made from
> `issue-190`. The design is the epic's
> [plan](2026-12-26-marketplaces-and-dependencies.md) (D1-D4, D8, D10, D12) and its wave-1 spec
> rows, already on this branch. This plan finishes them: HTTP-51 is reworded so each sentence names
> what it describes, and HTTP-53 is new. The epic's agent approved the brief and asked for HTTP-51's
> catalogue `name` and LIB-41's tie-breaks in the `/health` and config tasks, and for nothing to be
> published about the `source` alias. The epic's wave 1 says the example config moves its libraries
> to `library: true`; its four libraries set a `description`, so by D2 and LIB-40 they are written
> out with `marketplace:` instead (Task 5). **Shipped** in PR #193 (9e0ccea), merged into
> `issue-190`; the rows it lists are true of the code.

> **For agentic workers:** REQUIRED SUB-SKILL: Use
> skill://ultrapowers/superpowers/subagent-driven-development/SKILL.md (recommended) or
> skill://ultrapowers/superpowers/executing-plans/SKILL.md to implement this plan task by task.
> Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** a top-level `marketplaces:` list fills the plugins kb knows, and a library only picks from
them: every entry of one marketplace (`marketplace:`), single entries (`plugins: [<entry>@<m>]`), or
a selector. A library no longer takes `source`.

**Architecture:** the config gains `MarketplaceConfig` and `LibraryConfig.marketplace` (Task 1).
The reader is keyed by marketplace and tries the marketplace's own source first (Task 2). A library
reads its main plugin and description from the marketplace it names (Task 3). A marketplace's
error and skips move from the library to a `marketplaces` map on `/health` (Task 4). Then the test
fixtures and the example config move, and `source` is refused (Task 5). A parity test pins Claude
Code's reading of a grafana-shaped repository (Task 6), and the docs follow (Task 7).

**Tech Stack:** Python ≥3.11, pydantic, pygit2, kubed-mcp's config loader and plugin layer, pytest,
the GitHub wiki as the `wiki/` submodule.

**Spec:** the epic's wave-1 rows in
[plugins-and-libraries.md](../specs/plugins-and-libraries.md),
[config-and-sources.md](../specs/config-and-sources.md),
[http-and-tools.md](../specs/http-and-tools.md) and [skills.md](../specs/skills.md). Each task
lists the rows it makes true.

## Decisions

The epic's D1-D4, D8, D10 and D12 hold. This plan adds:

- **P1. `Config.served_libraries`.** It is a property: `libraries`, then one
  `LibraryConfig(name=m, marketplace=m)` for each marketplace with `library: true`, in
  `marketplaces:` order (LIB-40). It is never written into the `libraries` field, so `config_hash`,
  the schema and `--help` read what the operator wrote. Every reader of the resolved libraries goes
  through it:
  - `assemble_libraries`;
  - `Config.library(name)`;
  - `pins.what_is_wrong`'s list of libraries;
  - the load checks of LIB-3.
- **P2. The `source` alias lives in Tasks 1 to 4 only, and nothing published mentions it.**
  `Config._library_source_alias` is a `model_validator(mode="before")`. For each library mapping
  holding `source`, it pops the key, sets `marketplace: <the library's name>`, and appends
  `{name: <the library's name>, source: <it>}` to `marketplaces`, in library order. So every
  fixture keeps its ids, addresses and order until Task 5 moves it. `LibraryConfig` has no
  `source` field from Task 1 on, so the schema, the wiki and `--help` never show one, and the
  changelog says nothing about the alias. A library holding both `source` and `marketplace` is
  left as written and fails on the unknown key, and one named like a declared marketplace fails as
  a duplicate marketplace name; no fixture does either. Task 5 removes the alias and adds LIB-3's
  refusal.
- **P3. `MarketplaceState`, one record per configured marketplace per generation** (Task 4). It
  lives in `catalogue/snapshot.py` and replaces the four maps `_assemble` hands to
  `assemble_libraries` (`errors`, `skipped`, `descriptions`, `entries`). It is also what
  `build_snapshot` writes under `status["marketplaces"]`. `KnowledgeBase` keeps the generation's
  states in `self._marketplaces`, beside `self._libraries`:
  - initialised with it in `__init__` (`server.py:122`);
  - assigned with it at the cold start (`server.py:206`) and in `refresh`;
  - restored with it when a build raises;
  - passed to `build_snapshot` by `_build`.
- **P4. LIB-41's resolver is built now** (Task 4). `marketplace_named(name, states)` answers to a
  configured `name` first, else to the first catalogue `name` in `marketplaces:` order. Nothing
  calls it until #173's dependencies do; its tests pin the tie-breaks now, beside the catalogue
  names it reads. Since nothing calls it, LIB-41's dependency sentence keeps its mark.
- **P5. HTTP-53, a marketplace's error in the log.** The detailed error moves off the library, so
  without a line of its own an unreadable `marketplace.json` would reach the log only as LIB-12's
  `marketplace <m> could not be read`. `log_changes` logs it as it logs a library's error. Each
  library that picks the marketplace still logs its own line, as today, so the log says which
  libraries it costs. A marketplace's `skipped` rows are not logged, as a library's are not today.
- **P6. The fixture move is mechanical** (Task 5). It does by hand what P2 does at load: each
  library with `source: s` becomes `marketplace: <its name>` in place, and `{name: <its name>,
  source: s}` goes under `marketplaces:` in the libraries' order. `library: true` is not used for
  the move, because it puts a library after every written-out one, and fixtures assert order.

**Out of this plan (wave 2, "Fetch only the plugins a library holds", and #173):** LIB-4's phase
order, LIB-9, LIB-42, LIB-43, PLG-17's `keywords`, HTTP-9's keywords sentence, HTTP-12, HTTP-14,
HTTP-52, SRC-48, SCP-14, SCP-33, and every dependency row (PLG-14, PLG-28, LIB-34 to LIB-38, and
the dependency clauses of LIB-1, LIB-2, LIB-13, SKL-59 and HTTP-51). Leave their marks. A listed
entry that no library picks is still fetched and harvested, and shows on `/health` with
`libraries: []`.

## Global Constraints

- **Ids and addresses.** An entry's id is `<entry>@<marketplace>`, by the configured `name`
  (LIB-13, LIB-41). A library with `library: true`, or written out with `marketplace: m` under the
  name `m`, serves at the addresses a `source` library had. No alias is kept for an address that
  moves (D12).
- **Messages, exactly:**
  - an undeclared `marketplace`: `library <lib>: no marketplace named '<m>' is declared; declared
    marketplaces: <names, comma-separated, or none>`;
  - an undeclared marketplace in a `plugins` item: `library <lib>: plugin '<item>' names
    marketplace '<m>', which is not declared; declared marketplaces: <names or none>`;
  - `marketplace` with `pluginSelector`: `library <lib>: a library with a marketplace takes its
    shape from the marketplace; use plugins: to add beside it`;
  - a library picking nothing: `library <lib> selects nothing` (unchanged);
  - `library: true` on `mcp-kb`: `marketplace mcp-kb cannot be library: true: mcp-kb is the
    server's own name`;
  - a library named like a `library: true` marketplace: `library <m> is also marketplace <m>'s
    library: true; drop library: true, or name the library apart`;
  - a library holding `source` (Task 5): `source is no longer a library key: declare the
    marketplace under marketplaces` (LIB-3);
  - LIB-12's library line: `marketplace <m> could not be read`;
  - HTTP-53's log line: `marketplace <name>: <error>`.
- **No cache path and no credential** in `/health`, a log line or an error (HTTP-11). A
  marketplace's error goes through `unrooted` and `scrub`, as a library's does today, and its
  `skipped` rows through `scrub`.
- **`catalogue/` and `plugins/` import no FastMCP** (`tests/test_boundaries.py`).
- **Spec rows.** A task takes the *(proposed)* mark and the `Mismatch:` line off each row it makes
  true. Where a row is true only in part, the mark moves: the row's leading *(proposed)* goes, the
  unbuilt clause becomes a sentence that starts with *(proposed)*, and the `Mismatch:` line names
  that clause alone. HTTP-53 is the only new ID. Spec files hold statements
  only.
- **The wiki** is edited in place under `wiki/`, with no git run there. Generated pages come only
  from `python scripts/generate_wiki.py`.
- **`CHANGELOG.md`:** `[Unreleased]` only, with Task 7's lines and no line about the alias.
- **No file under `.github/`** is changed.
- **Checks.** Every task passes these from the repository root, with `wiki/` checked out
  (`git submodule update --init wiki`):
  - `ruff check .`
  - `pytest`
  - `python scripts/generate_wiki.py --check`
  - `python3 -I "$CLAUDE_KUBED_RUNNER/../ultrapowers/skills/model-docs/scripts/check.py"
    docs/superpowers/specs --cite docs/superpowers/plans/2026-12-26-marketplaces-and-dependencies.md
    docs/superpowers/plans/2026-12-26-marketplaces-top-level.md`, which prints `ok`.

  Task 4 also runs `lint.yml`'s OpenAPI job, where `npx` is available:
  `python scripts/generate_openapi.py && npx --yes @redocly/cli@2 lint openapi.yaml`.
- **Failures.** Do not weaken an assertion to make it pass. Stop and report, with the output:
  - if kubed-mcp's loader hands `Config`'s `mode="before"` validator something other than a
    mapping, or skips it for `KB_LIBRARIES` or `--libraries` (P2 depends on it);
  - if a test that changes in Task 5 asserts anything but the config's shape.

## Review Focus

1. **A scope pinned to a `library: true` library** (`?library=svelte`). It must be served, not
   refused as "no such library", because `Config.library` reads `served_libraries`. Task 1,
   `test_a_scope_naming_a_library_true_library_is_not_refused`.
2. **An unreadable marketplace picked two ways by one library** (`marketplace: m` and
   `plugins: [x@m]`). The library's `error` holds both LIB-12's line and LIB-6's, and the library's
   other picks still serve. Task 4, `test_an_unreadable_marketplace_costs_only_its_own_picks`.
3. **A `file://` marketplace whose `github` entry two git sources fit.** It has no own source, so
   the first declared one is used (LIB-44's fallback). Task 2,
   `test_a_file_marketplace_takes_the_first_source_that_fits`.
4. **A warm index across the upgrade.** A config that differs only in `marketplaces` must not
   reuse the index (SRC-36). Task 1, `test_config_hash_changes_with_the_marketplaces`.
5. **A catalogue with no `name`, or the configured one.** `/health` then shows no `name` under the
   marketplace. Task 4, `test_a_marketplace_shows_its_catalogue_name_only_when_it_differs`.

---

### Task 1: The config declares marketplaces

**Files:**
- Modify `kubed/mcp_kb/config.py`:
  - the module docstring's item table gains `marketplaces`, `KB_MARKETPLACES` and
    `--marketplaces`;
  - new `MarketplaceConfig(Strict)`;
  - `LibraryConfig`: `source` and its `_an_address` go, `marketplace: str | None = None` comes,
    and `_selects_something_and_only_one_way` counts it;
  - `Config`: the `marketplaces` item after `sources`, `_library_source_alias` (P2),
    `_names_are_unique`, `_addresses_resolve`, `_named_plugins_exist`, new `served_libraries`,
    and `library`.
- Modify `kubed/mcp_kb/plugins/__init__.py`: `marketplace_fetches`.
- Modify `kubed/mcp_kb/plugins/marketplace.py`: `read_marketplace` and `_plugin` take
  `marketplace: MarketplaceConfig` in place of `library: LibraryConfig`, and read only its
  `name`.
- Modify `kubed/mcp_kb/server.py`: `_assemble` calls `read_marketplace(..., marketplace=...)`.
  Its maps stay keyed by marketplace name.
- Modify `kubed/mcp_kb/catalogue/snapshot.py`: `assemble_libraries` walks
  `config.served_libraries`. It picks `p.marketplace == lib.marketplace` when `lib.marketplace`
  is set, and looks up `errors`, `skipped`, `descriptions` and `entries` by `lib.marketplace`.
- Modify `kubed/mcp_kb/mcp/pins.py`: line 64 lists `config.served_libraries`.
- Modify `kubed/mcp_kb/catalogue/index.py`: `config_hash` includes `"marketplaces"`, and its
  docstring says four lists.
- Modify `scripts/generate_wiki.py`: `MODELS` gains `"MarketplaceConfig"` after
  `"SourceConfig"`, the order `Config` declares its lists in, and the comment above it says four
  lists.
- Regenerate `config.schema.json` (`python -m kubed.mcp_kb schema > config.schema.json`) and
  `wiki/Configuration.md` (`python scripts/generate_wiki.py`).
- Modify the specs: CFG-4, CFG-6, SRC-4, SRC-36, LIB-39, LIB-40, LIB-1 and LIB-3 (see Step 6).
- Test: `tests/test_config.py`, `tests/test_index.py`, `tests/test_schema.py`,
  `tests/test_address_space.py`. These existing tests change with Task 1's code:
  - `tests/test_harvest.py:167` and `tests/test_marketplace.py:99` build
    `LibraryConfig(..., source=...)` directly. They build a `MarketplaceConfig(name=...,
    source=...)` instead.
  - `tests/test_plugins.py::test_marketplace_fetches_are_the_libraries_that_have_a_catalog`
    asserts `market is here.marketplace("grafana")` in place of `here.library("grafana")`.
  - `tests/test_assembly.py`'s `test_description_chain`, `test_fetched_descriptions_are_scrubbed`,
    `test_a_blank_description_falls_through_to_the_next_tier` and
    `test_failed_marketplace_falls_back_to_plugin_descriptions` hand `assemble_libraries` maps
    keyed by a library that has no `marketplace`. That upstream tier is reachable only through a
    marketplace (LIB-23). So each library gains `marketplace: m`, with `m` declared, and its maps
    are keyed `m`; the assertions stay.

**Seams:**
- `Config.model_validate(mapping)`: each LIB-3 and LIB-40 refusal, with its exact message (pydantic
  prefixes it). Also CFG-6's name pattern on a marketplace, and a library holding `source` being
  rewritten by P2.
- `config.load(argv, environ=...)`: `KB_MARKETPLACES` and `--marketplaces` set the item (CFG-1).
  This catches a missing `env` or `arg` on the `Item`.
- `Config.served_libraries` and `Config.library(name)`: the order, and that a `library: true`
  library is found.
- `config_hash(config)`: it changes with `marketplaces`.
- A `KnowledgeBase` read through `/health`'s scope refusal: catches `pins` reading the field, not
  the property.

**Interfaces:**
- Produces, in `kubed/mcp_kb/config.py`:
  - `class MarketplaceConfig(Strict)` with:
    - `name: str = Field(pattern=NAME)`;
    - `source: str`, validated by `_address` as `PluginConfig.source` is;
    - `library: bool = False`;
    - an `address` property returning `_address(self.source)`.
  - `Config.marketplaces: list[MarketplaceConfig] = Item(default_factory=list, doc="Catalogues
    of plugins, read at start: each lists the plugins a library can pick.",
    env="KB_MARKETPLACES", arg="--marketplaces")`.
  - `LibraryConfig.marketplace: str | None = None`.
  - `Config.served_libraries -> tuple[LibraryConfig, ...]` (P1).
  - `Config.marketplace(name: str) -> MarketplaceConfig | None`.
- Produces, in `kubed/mcp_kb/plugins/__init__.py`: `marketplace_fetches(config) -> dict[str,
  tuple[MarketplaceConfig, Fetch, Address]]`, keyed by marketplace name in `marketplaces:` order.
- Produces, in `kubed/mcp_kb/plugins/marketplace.py`: `read_marketplace(root, *, marketplace:
  MarketplaceConfig, fetch, address, config) -> Marketplace`.

- [ ] **Step 1: Write the config tests** in `tests/test_config.py`. Each refusal asserts its
  Global Constraints message with `pytest.raises(ValidationError, match=...)`:
  - `test_a_marketplace_is_declared_by_name_source_and_library`: `{name: m, source:
    "file:///srv/m"}` loads with `library is False`. An extra key fails (LIB-39), and so does a
    name breaking `NAME` (CFG-6).
  - `test_marketplace_names_are_unique`.
  - `test_a_marketplace_address_names_a_declared_source`: `nope://x` fails, listing the declared
    sources.
  - `test_a_library_marketplace_must_be_declared`.
  - `test_a_plugins_item_must_name_a_declared_marketplace`: `x@m` with `m` undeclared fails;
    `x@m` with `m` declared loads, whatever `m` lists.
  - `test_a_library_takes_a_marketplace_or_a_selector_not_both`.
  - `test_a_library_with_only_a_marketplace_selects_something`.
  - `test_library_true_appends_a_library_after_the_written_out_ones`: with `libraries: [{name: a,
    plugins: [p]}]`, `p` declared, and marketplaces `m1` (`library: true`), `m2`, `m3`
    (`library: true`), `served_libraries` names `a, m1, m3`. The two added ones have
    `marketplace` equal to their name, and every other key at its default.
    `config.libraries` still names `a` alone.
  - `test_library_true_is_refused_on_mcp_kb`.
  - `test_a_library_named_like_a_library_true_marketplace_is_refused`.
  - `test_a_library_source_is_read_as_its_own_marketplace_for_now` (P2): `{libraries: [{name: n,
    source: "file:///srv/n"}]}` loads with `marketplaces == [MarketplaceConfig(name="n",
    source="file:///srv/n")]` and `libraries[0].marketplace == "n"`. Task 5 deletes this test.
  - `test_marketplaces_are_set_by_env_and_flag`: `load([], environ={"KB_MARKETPLACES":
    json.dumps([{"name": "m", "source": "file:///srv/m"}])})` and `load(["--marketplaces",
    ...], environ={})` both give one marketplace `m`.
- [ ] **Step 2: Write the hash, schema and scope tests:**
  - `tests/test_index.py`: `test_config_hash_reads_the_three_lists_alone` becomes
    `..._four_lists_alone`. Its literal, and the one in
    `test_config_hash_leaves_the_telemetry_section_out`, gain `"marketplaces": []`. The hash of
    a config with no marketplaces moves once; a deployment refetches once on upgrade, which moving
    a library's `source` costs anyway.
  - `tests/test_index.py`: new `test_config_hash_changes_with_the_marketplaces`.
  - `tests/test_schema.py`: `test_help_names_every_item_and_exits_0` gains `("--marketplaces",
    "KB_MARKETPLACES")`.
  - `tests/test_address_space.py`: new `test_a_scope_naming_a_library_true_library_is_not_refused`,
    over a `file://` marketplace with `library: true`, next to the existing "no such library"
    tests there.
- [ ] **Step 3: Run them and see them fail.** Run `pytest tests/test_config.py tests/test_index.py
  tests/test_schema.py tests/test_address_space.py -q`. Expected: the new tests fail.
- [ ] **Step 4: Implement the Files above.** LIB-3's `@` check reads an item's text after its
  first `@`, as `_no_such_plugins` does (`str.partition`). LIB-40's checks run on `Config` in an `after` validator, after uniqueness.
- [ ] **Step 5: Regenerate** `config.schema.json` and the wiki, then run the full checks. Expected:
  all green; the schema has `MarketplaceConfig` and no library `source`.
- [ ] **Step 6: Mark the spec.**
  - Take the mark and `Mismatch:` off CFG-4, CFG-6, SRC-4, SRC-36, LIB-39 and LIB-40.
  - LIB-1: the `marketplace` row loses its mark. The `source` *(to go)* row stays. The
    `Mismatch:` line becomes `Mismatch: the code has no resolveDependencies, and still reads a
    library's source as a marketplace of the library's name.`
  - LIB-3: the mark moves to its last sentence (the `source` refusal). The `Mismatch:` line
    becomes `Mismatch: the code still reads a library's source as a marketplace of the library's
    name.`

### Task 2: Marketplaces are read by name, through their own source first

**Files:**
- Modify `kubed/mcp_kb/plugins/marketplace.py`. `read_marketplace` finds the marketplace's own
  source: None for a built-in scheme, else `config.source(address.scheme)`. It passes that to
  `_where`, which passes it to `_declared` and `_under`. Each of those returns the own source when
  it is a git source that fits (LIB-44), else the first declared one that fits, as now. The
  module docstring says `<entry>@<marketplace>`.
- Modify `tests/conftest.py`: move `tests/test_assembly.py`'s `_commit` here as
  `commit_all(root: Path, message: str = "seed") -> str`, returning the commit's hex sha.
  `test_assembly.py` imports it.
- Modify the specs: LIB-5, LIB-6, LIB-10, LIB-13 and LIB-44 (see Step 4). LIB-15 already cites
  LIB-44 and carries no mark.
- Test: `tests/test_marketplace.py`, `tests/test_assembly.py`.

**Seams:**
- `read_marketplace(root, marketplace=..., fetch=..., address=..., config=...)`: the id
  `<entry>@<marketplace>`, `Plugin.marketplace`, and which source an entry's fetch goes through.
  The fetch key (`<source>://<path>`) shows the source chosen. No git is needed.
- A `KnowledgeBase` over two `git+file://` sources on one directory, read through
  `status["plugins"]` and the catalogue. This catches the choice surviving `_assemble`: a private
  marketplace's entry is fetched through the private source, and both marketplaces' picks serve
  side by side.

**Interfaces:**
- Consumes: Task 1's `MarketplaceConfig`, `read_marketplace` and `marketplace_fetches`.
- Produces: `conftest.commit_all(root, message="seed") -> str`.

- [ ] **Step 1: Write the reader tests** in `tests/test_marketplace.py`:
  - `test_an_entry_id_names_its_marketplace`: a marketplace `talent` whose catalogue's own `name`
    is `other` reads entry `grafana` as id `grafana@talent`, with `marketplace == "talent"`
    (LIB-13, LIB-41).
  - `test_a_marketplace_entry_goes_through_its_own_source_first`. Sources `pub` and `priv`, both
    `git+https://github.com`, `pub` first. A marketplace at `priv://org/market` reads `{source:
    github, repo: org/x}` as fetch key `priv://org/x`. The same entry in a marketplace at
    `pub://org/market` reads as `pub://org/x`. A `url` entry and a `git-subdir` entry under
    `https://github.com/` do the same.
  - `test_a_file_marketplace_takes_the_first_source_that_fits`: the same entry in a `file://`
    marketplace reads as `pub://org/x`.
  - `test_an_own_source_that_does_not_fit_falls_back`. Sources `pub` (`git+https://github.com`)
    and `gl` (`git+https://gitlab.example.com`). A marketplace at `gl://org/market` reads a
    `github` entry as `pub://org/x`.
- [ ] **Step 2: Write the assembly tests** in `tests/test_assembly.py`:
  - `test_a_private_and_a_public_marketplace_serve_side_by_side`. Repositories under one
    `tmp_path/repos`, each committed with `commit_all`: `public-market`, `private-market`,
    `public-skills` and `private-skills`. Sources `pub` and `priv`, both
    `git+file://<tmp_path>/repos`, `pub` declared first. Marketplaces `public` at
    `pub://public-market` and `private` at `priv://private-market`. Each lists a `url` entry,
    pinned by `sha`, on its own `*-skills` repository. One library has `plugins: [a@public,
    b@private]`. Assert:
    - `status["plugins"]["b@private"]["fetch"]` starts `priv://`;
    - `a@public`'s starts `pub://`;
    - both serve their skills in that library.

    `auth` is left off: a `git+file://` fetch needs none, and the fetch key shows the choice.
  - `test_the_selector_reads_marketplaces_in_their_declared_order` (LIB-5). Declare marketplaces
    `z` then `a`, each with one entry tagged `t`, and a library `pluginSelector: {tags: [t]}`. Its
    plugins are `[x@z, y@a]`, though the libraries name them in the other order.
  - `test_a_missing_entry_names_what_its_marketplace_publishes` (LIB-6): `plugins: [nope@m]` gives
    the library `error` `no plugin named 'nope@m'; m publishes: <names>`.
- [ ] **Step 3: Run them and see them fail**, then implement the Files above, then run the full
  checks. Expected: all green.
- [ ] **Step 4: Mark the spec.**
  - Take the mark and `Mismatch:` off LIB-5, LIB-6, LIB-10 and LIB-44.
  - LIB-13: split its last sentence into `Other entry fields are ignored, except as LIB-14 and
    LIB-31 say.` and `*(proposed)* An entry's dependencies are read as PLG-28 says.` Its
    `Mismatch:` line becomes `Mismatch: the code ignores an entry's dependencies.`

### Task 3: A library picks from the marketplace it names

**Files:**
- Modify `kubed/mcp_kb/catalogue/snapshot.py`. `main_plugin` gains `marketplace: str | None`,
  and its lone-entry clause takes `p.marketplace == marketplace`. `assemble_libraries` passes
  `lib.marketplace`. The `Library` and `main_plugin` docstrings say `marketplace`, not `source`.
- Modify the specs: LIB-2, LIB-23 and SKL-59 (see Step 3).
- Test: `tests/test_assembly.py`, `tests/test_namespaces.py`.

**Seams:**
- `assemble_libraries(config, plugins, ...)` with hand-made `Plugin`s (`fake_plugin`): catches
  the picks, the description tier and the main plugin of a library named apart from its
  marketplace. No disk is needed.
- A `KnowledgeBase` over `file://` marketplaces, read through `status`, the catalogue's addresses
  and `index`: catches what reaches the served catalogue.

**Interfaces:**
- Produces, in `catalogue/snapshot.py`: `main_plugin(library: str, plugins: Sequence[Plugin],
  entries: int | None, marketplace: str | None = None) -> str | None`.

- [ ] **Step 1: Write the tests:**
  - `tests/test_assembly.py::test_one_picked_entry_is_all_that_serves_of_its_marketplace`.
    Marketplace `m` lists `a`, `b` and `c`, each with one skill, and library `lib` has
    `plugins: [b@m]`. Assert:
    - `lib`'s plugins are `["b@m"]`;
    - `index` holds `b`'s skill alone;
    - no address under `skill://lib/` names `a` or `c`;
    - `status["plugins"]["a@m"]["libraries"] == []`.

    `a` and `c` are still fetched until wave 2.
  - `tests/test_assembly.py::test_a_library_named_apart_takes_its_marketplaces_words`. Library
    `obs` has `marketplace: grafana-skills`, whose catalogue has a `description` and one entry
    `lgtm`. `obs`'s description is the catalogue's (LIB-23), and its main plugin is `lgtm@grafana-skills`
    by the lone-entry rule (SKL-59). Its skills sit at `skill://obs/<name>/SKILL.md`.
  - `tests/test_assembly.py::test_a_lone_entry_of_another_marketplace_is_not_the_main_plugin`.
    Library `obs` has `marketplace: m` (two entries) and `plugins: [solo@n]`, where `n` has one
    entry. `obs` has no main plugin.
  - `tests/test_namespaces.py::test_library_true_serves_what_a_written_out_library_serves`. One
    `file://` marketplace `m` with two entries, one named `m`. Build the config twice: once with
    `library: true`, once written out as `{name: m, marketplace: m}`. Both give equal
    `status["libraries"]["m"]`, `status["plugins"]` and sets of served `skill://` addresses, and
    the entry `m` is the main plugin (its skills at `skill://m/<name>`).
- [ ] **Step 2: Run them and see them fail**, then implement the Files above, then run the full
  checks. Expected: all green.
- [ ] **Step 3: Mark the spec.**
  - Take the mark and `Mismatch:` off LIB-23.
  - LIB-2: its last clause becomes a sentence of its own, `*(proposed)* Then the plugins those
    depend on are added (LIB-34).` Its `Mismatch:` line becomes `Mismatch: the code follows no
    dependency.`
  - SKL-59: its clause `and never from a plugin it pulled in as a dependency (LIB-37)` becomes a
    sentence after the main plugin's rule: `*(proposed)* A plugin pulled in as a dependency is
    never the main plugin (LIB-37).` Its `Mismatch:` line becomes `Mismatch: the code pulls in no
    dependency.`

### Task 4: A marketplace reports itself on `/health`

**Files:**
- Modify `kubed/mcp_kb/catalogue/snapshot.py`:
  - new `MarketplaceState` and `marketplace_named` (P3, P4);
  - `Library.skipped` goes;
  - `assemble_libraries` takes `marketplaces: Mapping[str, MarketplaceState]` in place of
    `errors`, `skipped`, `descriptions` and `entries`. A library whose `marketplace` has an
    `error` gets LIB-12's line; the line is joined with any LIB-6 errors by `"; "`, as now;
  - `_serve_library` no longer writes `skipped`;
  - `build_snapshot` gains `marketplaces` and writes `status["marketplaces"]`, in `marketplaces:`
    order;
  - `log_changes` logs HTTP-53's line when a marketplace's `error` appears or changes.
- Modify `kubed/mcp_kb/plugins/marketplace.py`: `Marketplace.name` becomes `str | None`, the
  catalogue's own `name`, None when it has none. It no longer falls back to the configured one.
- Modify `kubed/mcp_kb/server.py`. The `markets` loop of `_assemble` builds one
  `MarketplaceState` per configured marketplace, its `error` built as each `errors[name]` is
  built today. `_assemble` returns them as a fifth element, kept in `self._marketplaces` (P3).
- Modify `kubed/mcp_kb/health.py`: `report` adds `"marketplaces": snapshot.status.get("marketplaces",
  {})` before `libraries`.
- Modify `kubed/mcp_kb/spec/builder.py`:
  - new `MARKETPLACE_STATUS`, registered as `MarketplaceStatus`;
  - `HEALTH` gains `marketplaces`, required, before `libraries`;
  - `LIBRARY_STATUS` loses `skipped`, and its `error` description names LIB-12's line;
  - `PLUGIN_STATUS`'s description says `<entry>@<marketplace>`.
- Regenerate `wiki/Endpoints.md` (`python scripts/generate_wiki.py`).
- Modify the specs: LIB-12, LIB-20, LIB-41, HTTP-8, HTTP-9, HTTP-51 and HTTP-53 (see Step 4).
- Test: `tests/test_assembly.py`, `tests/test_openapi.py`, `tests/test_marketplace.py`, and the
  tests that read a library's `skipped`. Those are `tests/test_assembly.py:129` and `:263`,
  `tests/test_namespaces.py:185`, and `tests/test_git_source.py`'s. They read it off
  `status["marketplaces"][<m>]["skipped"]` instead. So do tests asserting a marketplace's own
  error under a library; they now expect LIB-12's line there. The `tests/test_assembly.py` tests
  that pass `errors=`, `descriptions=` or `entries=` to `assemble_libraries` (Task 1 named four
  of them; find the rest by `grep -n "assemble_libraries(" tests`) pass
  `marketplaces={"m": MarketplaceState(...)}` instead, with the same assertions.

**Seams:**
- `report(knowledge_base)`, validated against `build_spec()`'s `Health` with the validator
  `tests/test_openapi.py` already uses: catches the map's shape and its required fields.
- A `KnowledgeBase` over `file://` marketplaces, read through `status`: catches what goes where
  between `marketplaces` and `libraries`.
- `log_changes(before, after)` with `caplog`: HTTP-53's line, once.
- `marketplace_named(name, states)`: LIB-41's tie-breaks, with hand-made states.

**Interfaces:**
- Produces, in `catalogue/snapshot.py`:

```python
@dataclass(frozen=True)
class MarketplaceState:
    name: str                       # the configured name (LIB-41)
    fetch: str                      # its fetch key
    plugins: tuple[str, ...] = ()   # the ids it lists, in catalogue order
    skipped: tuple[dict[str, str], ...] = ()
    error: str | None = None        # scrubbed, unrooted
    catalogue_name: str | None = None  # its marketplace.json's own name, when it has one
    description: str = ""
    entries: int = 0
```

  - `assemble_libraries(config, plugins, *, marketplaces: Mapping[str, MarketplaceState] |
    None = None) -> list[Library]`;
  - `build_snapshot(config, plugins, libraries, fetches, harvests, generation, marketplaces:
    Mapping[str, MarketplaceState] | None = None) -> Snapshot`;
  - `marketplace_named(name: str, marketplaces: Sequence[MarketplaceState]) ->
    MarketplaceState | None`.
- A `marketplaces` entry on `/health` is `{"fetch", "plugins"}`, plus:
  - `skipped`, when not empty;
  - `error`, when the catalogue could not be read;
  - `name`, when `catalogue_name` is set and differs from the configured one.

- [ ] **Step 1: Write the tests:**
  - `tests/test_assembly.py::test_a_marketplace_holds_its_own_skips_and_its_libraries_none`.
    One entry is skipped (`source: npm`). The row is under `marketplaces.m.skipped`, `plugins`
    lists the other ids in catalogue order, and no library entry has `skipped`.
  - `tests/test_assembly.py::test_an_unreadable_marketplace_costs_only_its_own_picks`. Marketplace
    `m` has an invalid `marketplace.json`. Library `lib` has `marketplace: m`, `plugins: [x@m,
    own]`, and `own` is declared. Assert:
    - `marketplaces.m.error` ends `is not readable JSON: …` and names no cache path;
    - `marketplaces.m.plugins == []`;
    - `lib`'s `error` is `marketplace m could not be read; no plugin named 'x@m'`;
    - `own` serves in `lib`.
  - `tests/test_assembly.py::test_a_marketplace_shows_its_catalogue_name_only_when_it_differs`.
    Catalogue names `other`, `m` (the configured name) and none: only the first marketplace has
    `name == "other"`.
  - `tests/test_assembly.py::test_a_marketplace_error_is_logged_once`. Drive `log_changes` from an
    empty status to one with `marketplaces.m.error`, then again with the same status. `caplog`
    holds one `WARNING` `marketplace m: <error>`.
  - `tests/test_marketplace.py::test_a_name_finds_its_marketplace_as_lib41_says`. With states, in
    order, `a` (catalogue `shared`), `b` (catalogue `a`) and `c` (catalogue `shared`):
    - `marketplace_named("a", ...)` is `a`, since a configured name wins;
    - `"shared"` is `a`, the first catalogue to hold it;
    - `"b"` is `b`;
    - `"nope"` is None.
  - `tests/test_openapi.py`: the existing `/health` validation runs over a config with a
    marketplace that skips an entry and one whose catalogue `name` differs. A new
    `test_the_health_document_names_marketplace_status` asserts that `MarketplaceStatus` is in
    `components.schemas` and that `HEALTH` requires `marketplaces`.
- [ ] **Step 2: Run them and see them fail**, then implement the Files above, then move the tests
  named under **Test**. Run the full checks and the OpenAPI lint. Expected: all green.
- [ ] **Step 3: Regenerate** the wiki (`Endpoints.md`) and rerun `--check`.
- [ ] **Step 4: Mark the spec.**
  - Take the mark and `Mismatch:` off LIB-12, LIB-20 and HTTP-53, and the mark off HTTP-8's
    `marketplaces` row.
  - LIB-41: its third sentence becomes `When its catalogue's own name differs, /health shows that
    one under the marketplace (HTTP-51).` The dependency part becomes the sentence `*(proposed)* A
    dependency may name the marketplace by either (LIB-35): a name that is one marketplace's
    configured name never resolves to another, and of two marketplaces whose catalogues share a
    name, the first in marketplaces: order answers to it.` Keep its code spans. Add `Mismatch: no
    dependency is resolved, so nothing reads a catalogue's name.`
  - HTTP-9: the mark moves to its last sentence (a plugin's `tags` and `keywords`). The
    `Mismatch:` line becomes `Mismatch: a plugin's keywords take in its plugin.json's.`
  - HTTP-51: the mark moves to its sentence on `dependencies` and `unresolved`. The `Mismatch:`
    line becomes `Mismatch: the code has no dependencies map and no unresolved rows.`

### Task 5: The fixtures move, and a library's `source` is refused

**Files:**
- Modify every test and fixture that gives a library `source`, by P6. Find them with
  `grep -rn "source" tests | grep -i librar` and by reading each `libraries` list. Among them:
  - `tests/conftest.py`;
  - `tests/test_assembly.py`, `tests/test_plugins.py`, `tests/test_refresh.py`,
    `tests/test_server.py`, `tests/test_skipped.py`, `tests/test_openapi.py`,
    `tests/test_parity.py`, `tests/test_marketplace.py` and `tests/test_git_source.py`;
  - `tests/fixtures/live/config.yaml`.
- Modify `examples/config.yaml`:
  - `n8n`, `grafana`, `penpot` and `superpowers` become `marketplaces:` entries;
  - the four libraries are written out with `marketplace: <their name>` and keep their
    `description`, `notes`, `categories`, `listSkills: false` and penpot's
    `plugins: [penpot-shared]`;
  - the header comment says four lists, and that a library picks from a marketplace, by id or by
    query;
  - the commented `superpowers-tip` example is a marketplace with `library: true`;
  - the commented `design` selector example still reads as it does.
- Modify `tests/test_example_config.py`: `_rewritten_config` rewrites `plugins` and `marketplaces`
  sources.
- Modify `kubed/mcp_kb/config.py`: delete `_library_source_alias`, and add
  `LibraryConfig._no_source`, a `model_validator(mode="before")`. It raises LIB-3's message when a
  mapping holds `source`, before `extra="forbid"` can answer with its own.
- Modify the specs: LIB-1 and LIB-3 (see Step 4).
- Test: `tests/test_config.py`. Delete `test_a_library_source_is_read_as_its_own_marketplace_for_now`
  and add `test_a_library_source_is_refused_with_where_it_moved`.

**Seams:**
- `Config.model_validate` and `config.load`: the refusal and its exact message, from the file, the
  env and the flag alike.
- The whole suite is the sweep. Once the alias is gone, a fixture still holding a library `source`
  fails with LIB-3's message.
- `tests/test_example_config.py` already pins the example's ids and addresses
  (`penpot@penpot`, `grafana-lgtm@grafana`); they must pass unchanged.

- [ ] **Step 1: Move the fixtures and the example** by P6, with the alias still in place. Run the
  full checks. Expected: green, with the same assertions.
- [ ] **Step 2: Swap the alias for the refusal**, with its test. Run the full checks. Expected:
  green.
- [ ] **Step 3: Load the live fixture**, which CI does not run:
  `python3 -c "import yaml, pathlib; from kubed.mcp_kb.config import Config;
  Config.model_validate(yaml.safe_load(pathlib.Path('tests/fixtures/live/config.yaml').read_text().replace('@ROOT@', '/x')))"`.
  Expected: no error.
- [ ] **Step 4: Mark the spec.**
  - LIB-1: the `source` *(to go)* row goes. The `Mismatch:` line becomes `Mismatch: the code has
    no resolveDependencies.`
  - LIB-3: take the mark and the `Mismatch:` off.

### Task 6: Claude Code's reading of a grafana-shaped repository, pinned by `sha`

Tests only: `harvest.skill_dirs` already reads a declared folder as a skill or as the skills
directly in it, and nothing deeper. No code changes, and no spec row is marked.

**Files:**
- Test: `tests/test_parity.py`.

**Seams:**
- A `KnowledgeBase` over a `git+file://` source, read through `index` and
  `status["plugins"][id]["skills"]`. It catches what kb serves of an entry on another repository,
  pinned by `sha`, against what Claude Code 2.1.341 loads (#189).

- [ ] **Step 1: Write the fixture and the tests.** A repository `skills` with no `plugin.json`
  holds `skills/lgtm/<six skills>` and `skills/k6/<two skills>`, committed with `commit_all`;
  keep its sha. A second commit adds a seventh skill to `skills/lgtm`. A `file://` marketplace
  `talent` lists `url` entries on that repository, each pinned by the first sha. One library picks
  each entry by id. Tests:
  - `test_an_entry_naming_a_group_folder_serves_every_skill_in_it`: `skills: ["./skills/lgtm"]`
    serves exactly the six, not the seventh;
  - `test_an_entry_naming_single_skills_serves_only_those`: `skills: ["./skills/lgtm/loki",
    "./skills/k6/k6-load"]` serves those two;
  - `test_an_entry_naming_no_skills_serves_none`: no `skills` key serves no skill, and the plugin
    is `ok`.
- [ ] **Step 2: Run them.** Expected: they pass with no code change. If one fails, stop and
  report: the epic's reading of `skill_dirs` would be wrong.
- [ ] **Step 3: Run the full checks.** Expected: green.

### Task 7: The docs say how a marketplace is declared and how to move a library's `source`

**Files:**
- Modify `wiki/Libraries.md`, `wiki/Plugins.md`, `wiki/Sources.md`, `wiki/Config-File.md`,
  `wiki/How-It-Works.md`, `wiki/Home.md`, `wiki/Operations.md` (the `/health` maps),
  `wiki/Skills.md` (the main plugin), `wiki/Installing.md`, `wiki/Deployment.md`,
  `wiki/Quick-Start.md` and `wiki/notes/Configuration.notes.md`. Find every library written with
  `source:`, every "marketplace library" and every `<entry>@<library>`. Rewrite each in the
  `marketplaces:` form, and say once, in `Libraries.md`, how to move an old config.
- Modify `README.md`: both config examples that give a library `source` (around lines 51-56 and
  183-185), and the paragraph that leans on the first ("Point a library at a repository…", and
  "the `superpowers` library above needs nothing but its address").
- Modify `AGENTS.md`:
  - the `config.py` layout row names `MarketplaceConfig` and `served_libraries`;
  - the `snapshot.py` layout row names `MarketplaceState` and `marketplace_named`;
  - the `examples/config.yaml` row says four marketplaces, each picked by a library of its name;
  - the "A new marketplace entry source form" bullet adds that the marketplace's own source is
    tried first (LIB-44);
  - the `/health` paragraph says `<entry>@<marketplace>`, and "three maps" becomes four, with
    `marketplaces` (its plugins, skipped entries and error) first.
- Modify `CONTRIBUTING.md`: the "Live checks" paragraph says `marketplaces` where it says
  libraries with `file://@ROOT@/…` sources.
- Modify `CHANGELOG.md` `[Unreleased]`:
  - under `### Added`: `- **Declare marketplaces under marketplaces:**, and let each library pick
    a whole one, single entries by id, or a selector.`
  - under `### Changed`:
    - `- **BREAKING:** a library no longer takes source. Declare it under marketplaces: with
      library: true; a library with its own description, notes, categories or listSkills keeps
      them, with marketplace: set to the marketplace's name. Ids and addresses stay the same.`
    - `- **BREAKING:** /health reports a marketplace's skipped entries and error under
      marketplaces; a library whose marketplace can't be read says so in one line.`
    - `- An entry on another repository is fetched through its marketplace's own source when that
      source covers the host.`

  Write the config words (`marketplaces:`, `source`, `library: true`, `marketplace:`,
  `/health`, the keys) as code spans.
- Regenerate nothing by hand. `python scripts/generate_wiki.py --check` must still pass.

**Seams:** none new. `tests/test_wiki.py` and `tests/test_readme.py` already check the wiki's
shadowing, drift, sidebar and the README's length.

- [ ] **Step 1: Edit the files above.** Send the prose through the natural-writing rules.
- [ ] **Step 2: Run the full checks.** Expected: green.
