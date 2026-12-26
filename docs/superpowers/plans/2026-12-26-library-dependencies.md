# A library pulls in the plugins its plugins depend on (#173) Implementation Plan

> **History.** Proposed for #173, wave 3 and the last wave of the epic #190, on the branch
> `issue-173` made from `issue-190` after #192 merged there (30d4b2e). The design is the epic's
> [plan](2026-12-26-marketplaces-and-dependencies.md) (D7, D9, D10) and its wave-3 rows, already on
> this branch and approved by the epic's agent. This plan builds them on #192's `pick_libraries`,
> `held` and `_assemble`. Two readings of the rows are written down here (P2's name check, P6's
> description tier). **Shipped** in PR #195, merged into `issue-190`; at its final review LIB-36's
> causes and LIB-38's switch were reworded to match the code, and the epic's agent approved them.

> **For agentic workers:** REQUIRED SUB-SKILL: Use
> skill://ultrapowers/superpowers/subagent-driven-development/SKILL.md (recommended) or
> skill://ultrapowers/superpowers/executing-plans/SKILL.md to implement this plan task by task.
> Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** a library that names one plugin serves it and every plugin it depends on, transitively,
and `/health` says who pulled in what and what could not be found.

**Architecture:** `dependencies` is read from a manifest and an entry into `Plugin` (Task 1). A
pure function in a new module, `catalogue/dependencies.py`, appends each library's dependencies to
its own picks (Task 2). `_assemble` repeats fetch, harvest and that function until nothing new is
held (Task 3). `/health` and the OpenAPI document show the result (Task 4). Task 5 pins what the
plugin layer serves.

**Tech Stack:** Python ≥3.11, pydantic, kubed-mcp's plugin layer, jsonschema, pytest, the GitHub
wiki as the `wiki/` submodule.

**Spec:** the wave-3 rows of [plugins-and-libraries.md](../specs/plugins-and-libraries.md) (PLG-14,
PLG-28, LIB-1's `resolveDependencies`, LIB-2's and LIB-4's dependency clauses, LIB-13's and LIB-19's
dependency rows, LIB-34 to LIB-38, LIB-41's dependency clause, LIB-42's dependency sentence),
[skills.md](../specs/skills.md) (SKL-59's dependency sentence) and
[http-and-tools.md](../specs/http-and-tools.md) (HTTP-51's `dependencies` and `unresolved`). Each
task lists the rows it makes true.

## Decisions

The epic's D7, D9 and D10 hold, and so do the calls its agent approved: breadth-first order, and a
dependency on a marketplace whose catalogue could not be read is unresolved. This plan adds:

- **P1. A dependency is a `Dependency`.** `plugins/manifest.py` gets
  `Dependency(name: str, marketplace: str | None = None)`, a frozen dataclass whose `__str__` is
  `name` or `name@marketplace`. `Components` gains `dependencies: tuple[Dependency, ...] = ()`,
  filled by `read_components`, so a manifest and an entry read it the same way. `Plugin` gains
  `dependencies: tuple[Dependency, ...] = ()`. `marketplace._plugin` sets it from the entry's
  components, and `with_manifest` makes it the manifest's items, then the entry's, each once
  (PLG-28). A failed manifest never reaches that `replace`, so the plugin keeps its entry's alone
  (LIB-34). A plugin whose harvest fails after its manifest was read (`build_plugin`'s `OSError`)
  gets the same: `server._harvest` returns it with `dependencies` set back to the ones it came in
  with, so every failed plugin brings its entry's alone.
- **P2. What PLG-28 drops.** A value that is not a list raises
  `ValueError("dependencies must be a list")`: the manifest's failure (PLG-15), or the entry's skip
  with that reason (LIB-19). An item is kept when it is a string `<name>` or `<name>@<m>`, split at
  its first `@`, or an object with a string `name` and, when present, a string `marketplace`. Both
  `<name>` and `<m>` must match `config.NAME`. Every other item is dropped with the note
  `dependencies item <n> is not a plugin name`, `<n>` its 1-based position. The note quotes no
  item, and every kept part is a plugin name, so no URL reaches a note, a row or `/health`. A
  `version` is never read.
- **P3. The resolver.** `catalogue/dependencies.py`, pure and FastMCP-free:

  ```python
  def pull_dependencies(
      picks: Sequence[Pick],
      plugins: Mapping[str, Plugin],
      marketplaces: Sequence[MarketplaceState],
  ) -> list[Pick]
  ```

  It is called with the libraries' own picks every time, and returns them in the same order. A pick
  whose library has `resolve_dependencies` off comes back unchanged (LIB-38). For the others it
  walks the pick's `plugins` from the top. Each plugin's dependencies are resolved in their order,
  and a target not yet in the list is appended to its end. A target already in the list keeps its
  place. A target that is the asker itself is ignored. `Pick` gains:
  - `dependencies: Mapping[str, tuple[str, ...]] = field(default_factory=dict)`: each pulled-in id
    mapped to the ids that asked for it, in the order found. An own pick is never a key (LIB-37).
  - `unresolved: tuple[Mapping[str, str], ...] = ()`: rows `{plugin, dependency, reason}`. Every
    value goes through `config.scrub`.

  `main` is not touched, so a pulled-in plugin is never the main plugin (SKL-59, LIB-37).
- **P4. Names, and the reasons for an unresolved one** (LIB-35, LIB-36, LIB-41). Each reason names
  a marketplace or an entry, never a URL, a credential or a cache path:

  | The dependency | Resolves to | Unresolved when, and its `reason` |
  |---|---|---|
  | `<name>` on an entry of `m` | `<name>@m` | `m` lists none: `m lists no plugin <name>` |
  | `<name>` on a declared plugin | the declared plugin `<name>` | none is declared: `no plugin named <name> is declared` |
  | `<name>@<x>`, or `marketplace: <x>` | `<name>@<c>`, where `c` is `marketplace_named(x, marketplaces).name` | no marketplace answers: `no marketplace named <x> is declared`; `c`'s catalogue could not be read: `marketplace <c> could not be read`; `c` lists none: `<c> lists no plugin <name>` |

  The row's `dependency` is `str(Dependency)`, as written. An entry its marketplace skipped is not
  listed, so it gets the `lists no plugin` reason, and the marketplace's `skipped` says why.
- **P5. `_assemble` repeats until nothing new is held.** After `own = pick_libraries(...)`, it runs
  these steps until step 2 finds nothing:
  1. `picks = pull_dependencies(own, by_id, list(states.values()))`, where `by_id` maps ids to the
     index's plugins, with each harvested one replaced by its completed self;
  2. `new` is every id of `held(picks)` that is not yet in `harvests`;
  3. each new plugin's fetch is `_fetch_record`'s, with `refusal_is_fatal` as now. Each new
     serving fetch's moves are taken once, through `self.loaders[...].moves`, and each new plugin
     is harvested with `_harvest`. Its completed self goes into `by_id`.

  Each plugin is harvested once. The loop ends because a completed plugin's dependencies are a
  superset of its entry's, so the held set only grows, and the index bounds it. Then `needed` is
  the marketplaces' keys and those of `held(picks)`, every other record is dropped, and `moves` is
  rebuilt for every serving fetch left, from what the loop took. `assemble_libraries(picks, ...)`
  copies each pick's `dependencies` and `unresolved` onto `Library`, which gains the same two fields
  with the same defaults. `KnowledgeBase.fetches`, `refresh`'s `rebuilt`, `SkillServing.publish`'s
  order (SKL-64) and `qualified_names` read `Library.plugins`, so they follow with no change of their
  own.
- **P6. LIB-23's third tier reads every plugin of the library,** pulled-in ones after its own picks:
  the row says "its plugins", and `assemble_libraries` keeps reading `pick.plugins`.
- **P7. `/health`.** `_serve_library` writes `dependencies` (each value a list) and `unresolved`
  (a list of rows) only when not empty (HTTP-51). `LIBRARY_STATUS` documents both, and `plugins`'
  description adds "then the plugins those depend on". `log_changes` logs nothing new.
- **P8. No index change.** `INDEX_VERSION` stays. `config_hash` dumps the new field, so the first
  start after upgrading misses the index once, as wave 1's already does.

## Global Constraints

- **Spec rows.** The task that makes a row true takes its *(proposed)* mark and its `Mismatch:`
  line off. In a row with a leading mark, the mark goes. In a row that marks one sentence (LIB-2,
  LIB-4, LIB-41, LIB-42, SKL-59, HTTP-51), the mark before that sentence goes. In LIB-1, the mark
  after `resolveDependencies` goes, and so does its `Mismatch:` line. In LIB-19, the mark in the
  `dependencies` row goes. No new ID. The one wording change is Task 1's bullet in PLG-26, for the
  note PLG-28 already promises.
- **No cache path, no URL and no credential** in `/health`, a note, a reason or a log line
  (HTTP-11, LIB-20).
- **`catalogue/` and `plugins/` import no FastMCP** (`tests/test_boundaries.py`).
- **The wiki** is edited in place under `wiki/`, with no git run there. `wiki/Configuration.md` and
  `wiki/Endpoints.md` come only from `python scripts/generate_wiki.py`.
- **`CHANGELOG.md`**, `[Unreleased]`, Task 3's two lines, written as given there.
- **No file under `.github/`** is changed.
- **Checks.** Every task passes these from the repository root, with `wiki/` checked out
  (`git submodule update --init wiki`):
  - `ruff check .`
  - `pytest`
  - `python scripts/generate_wiki.py --check`
  - `python3 -I "$CLAUDE_KUBED_RUNNER/../ultrapowers/skills/model-docs/scripts/check.py"
    docs/superpowers/specs --cite docs/superpowers/plans/2026-12-26-marketplaces-and-dependencies.md
    docs/superpowers/plans/2026-12-26-library-dependencies.md`, which prints `ok`.

  Task 4 also runs `lint.yml`'s OpenAPI job: `python scripts/generate_openapi.py && npx --yes
  @redocly/cli@2 lint openapi.yaml`.
- **Failures.** Do not weaken an assertion to make it pass. Stop and report, with the output, if a
  test that names no dependency fails.

## Review Focus

1. **A pulled-in plugin that fails.** Its subdir is missing, so it is `failed`. It is still in the
   library's `plugins` and `dependencies`, claims nothing, and the library serves the rest. Task 3,
   `test_a_failed_dependency_is_placed_and_claims_nothing`.
2. **The switch is per library.** Two libraries hold drawio, and one has `resolveDependencies:
   false`. Only the other serves modeling, and the `libraries` of modeling's row under `/health`'s
   `plugins` names only that one. Task 3, `test_the_switch_is_per_library`.
3. **A refresh brings a new dependency.** drawio's manifest gains a dependency on an entry on
   another repository. The refresh builds that fetch, reports it in `rebuilt`, and serves it. Task 3,
   `test_a_refresh_fetches_a_dependency_the_manifest_gained`.
4. **A hostile dependency item.** `"https://u:tok@example.com/x"` and `"x@https://u:tok@example.com"`
   are each dropped with the positional note, so no row, note or log line quotes them. Tasks 1
   and 4.
5. **A library named like what it pulls in.** The library `modeling` lists only drawio. modeling is
   pulled in and served at `skill://modeling/modeling/<skill>/SKILL.md`, never as the main plugin.
   Task 3, `test_a_pulled_in_plugin_named_like_its_library_is_not_its_main_plugin`.

---

### Task 1: Read `dependencies` from a manifest and an entry

Makes true: PLG-14, PLG-28, LIB-13's dependency sentence, LIB-19's `dependencies` row. PLG-26's
list gains a bullet after the `agents` one: "a `dependencies` item dropped (PLG-28)".

**Files:**
- Modify `kubed/mcp_kb/plugins/manifest.py`: `Dependency`, `Components.dependencies`, and a
  `_dependencies(value, notes)` called from `read_components` (P1, P2). The module docstring
  mentions the eighth field.
- Modify `kubed/mcp_kb/plugins/__init__.py`: `Plugin.dependencies`, with a comment saying who sets
  it.
- Modify `kubed/mcp_kb/plugins/marketplace.py`: `_plugin` passes `dependencies=entry.dependencies`
  (read `_components(raw)` once).
- Modify `kubed/mcp_kb/catalogue/snapshot.py`: `with_manifest`'s `replace` sets
  `dependencies=tuple(dict.fromkeys((*found.dependencies, *listed.dependencies)))`, and its
  docstring says so.
- Test: `tests/test_plugins.py` (manifest), `tests/test_marketplace.py` (entry).
- Modify `wiki/Plugins.md`, "The manifest": a bullet, "`dependencies` names the plugins this one
  needs. A library serves them too; see [Libraries](Libraries#dependencies)." The last paragraph's
  list of wrong types that fail the plugin gains `dependencies`.

**Interfaces:**
- Produces: `Dependency(name, marketplace=None)` with `__str__`; `Components.dependencies` and
  `Plugin.dependencies`, each a `tuple[Dependency, ...]`.

**Seams:**
- `read_manifest(root)`: catches a field read wrong or a bad item kept, and the note's text.
- `read_marketplace(root, ...)` (as `test_marketplace.py` calls it): catches the entry's items not
  reaching `Plugin`, and the skip reason.
- `with_manifest(plugin, root)`: catches the merge order, and an entry's items lost.

- [ ] **Step 1: Write the tests.**
  - `test_a_manifests_dependencies_are_read`: a `plugin.json` holding `"dependencies": ["modeling",
    "core@kit", {"name": "x", "marketplace": "m", "version": "^1"}, {"name": "y"}]` gives
    `components.dependencies == (Dependency("modeling"), Dependency("core", "kit"),
    Dependency("x", "m"), Dependency("y"))` and no note.
  - `test_a_bad_dependency_item_is_dropped_with_a_note`: `["ok", 7, "Not A Name", "a@",
    "https://u:tok@example.com/x", "x@https://u:tok@example.com", {"marketplace": "m"},
    {"name": "z", "marketplace": 3}, {"name": "z", "marketplace": ""}]` keeps
    `(Dependency("ok"),)`. The notes are `dependencies item <n> is not a plugin name` for n = 2 to 9,
    and none of them holds `tok`.
  - `test_dependencies_that_are_not_a_list_fail_the_manifest`: `"dependencies": "modeling"` raises
    `ValueError` with `dependencies must be a list`.
  - `test_an_entrys_dependencies_reach_its_plugin`: an entry with `"dependencies": ["modeling"]`
    gives `plugin.dependencies == (Dependency("modeling"),)`.
  - `test_an_entry_whose_dependencies_are_not_a_list_is_skipped`: `"dependencies": {}` gives the
    skipped row `{"plugin": <name>, "reason": "dependencies must be a list"}`.
  - `test_the_manifests_dependencies_come_before_the_entrys`: entry `["b", "a"]`, manifest `["a",
    "c"]`, so `with_manifest` gives `(a, c, b)`.
- [ ] **Step 2: Run them.** `pytest tests/test_plugins.py tests/test_marketplace.py`. Expected: the
  new tests fail.
- [ ] **Step 3: Implement P1 and P2, take the marks off the four rows, and add PLG-26's bullet.**
  P1's `_harvest` line is Task 3's.
- [ ] **Step 4: Edit `wiki/Plugins.md`, then run the Global Constraints' checks.** Expected: green.

### Task 2: The `resolveDependencies` switch and the resolver

Makes true: LIB-1's `resolveDependencies` key, whose mark and `Mismatch:` line go. What the key
does is LIB-34's and LIB-38's, which Task 3 wires in.

**Files:**
- Modify `kubed/mcp_kb/config.py`: `LibraryConfig.resolve_dependencies: bool =
  Field(True, alias="resolveDependencies", description="Serve the plugins this library's plugins
  depend on, as well.")`. `served_libraries` leaves it at its default (LIB-40).
- Regenerate `config.schema.json` (`python -m kubed.mcp_kb schema > config.schema.json`) and
  `wiki/Configuration.md` (`python scripts/generate_wiki.py`).
- Modify `kubed/mcp_kb/catalogue/snapshot.py`: `Pick` gains `dependencies` and `unresolved` (P3),
  and its docstring says what they hold.
- Create `kubed/mcp_kb/catalogue/dependencies.py`: `pull_dependencies` (P3, P4). A module docstring
  covers what it decides, citing LIB-34 to LIB-38 and LIB-41. It imports `Pick`, `MarketplaceState`
  and `marketplace_named` from `.snapshot`, and `scrub` from `..config`.
- Create `tests/test_dependencies.py`.
- Modify `AGENTS.md`'s layout table: a `⤷ dependencies.py` row under `catalogue/`, "which plugins a
  library pulls in, and why one did not resolve (LIB-34 to LIB-38). Imports no FastMCP".

**Interfaces:**
- Consumes: Task 1's `Dependency` and `Plugin.dependencies`.
- Produces: `LibraryConfig.resolve_dependencies`, `Pick.dependencies`, `Pick.unresolved` and
  `pull_dependencies(picks, plugins, marketplaces) -> list[Pick]`.

**Seams:**
- `pull_dependencies` over `Pick`s from `pick_libraries`, with plugins from `conftest.fake_plugin`
  carrying `marketplace=` and `dependencies=`: catches the order, the map, each reason, and a walk
  that never ends.
- `Config.model_validate` on a library dict: catches the key's name and its default.

- [ ] **Step 1: Write the tests** in `tests/test_dependencies.py`, each a pick of library `lib`
  over marketplace states built directly:
  - `test_drawio_pulls_in_modeling`: own `(drawio@ts,)`, so `plugins == (drawio@ts, modeling@ts)`,
    `dependencies == {"modeling@ts": ("drawio@ts",)}` and `unresolved == ()`.
  - `test_a_chain_is_followed_breadth_first`: a→(b, c), b→d, so `(a, b, c, d)`.
  - `test_two_askers_are_both_listed`: own `(a, b)`, each depending on `c`, so `{"c@m": ("a@m",
    "b@m")}`.
  - `test_a_cycle_ends`: a→b, b→a, so `(a, b)` and `{"b@m": ("a@m",)}`.
  - `test_a_self_dependency_is_ignored`: a→a, so `(a,)` and `{}`.
  - `test_an_own_pick_keeps_its_place_and_is_not_listed`: own `(a, b)`, a→b, so `(a, b)` and `{}`.
  - `test_a_declared_plugins_bare_name_is_a_declared_plugin`: declared `kit`→`core`, declared
    `core`, so `(kit, core)`.
  - `test_a_marketplace_is_named_by_its_configured_or_its_catalogue_name`: configured `ts` with
    catalogue name `talent-show`. `x@ts` and `x@talent-show` both resolve to `x@ts`.
  - `test_a_configured_name_never_answers_for_another_catalogue`: `m1` with catalogue name `m2`, and
    a configured `m2`. `x@m2` resolves to `x@m2`.
  - `test_two_catalogues_sharing_a_name_answer_in_marketplace_order`: `a` and `b`, both with
    catalogue name `shared`. `x@shared` resolves to `x@a`.
  - `test_each_unresolved_reason`: one row for each line of P4's table, with its exact `reason`,
    and `plugins` unchanged.
  - `test_the_switch_off_changes_nothing`: `resolve_dependencies=False`, so the pick is returned
    equal to the one given.
  - `test_main_is_never_moved`: a pick with `main=None` whose dependency is named `lib`. Its `main`
    stays `None`.
  - `test_resolve_dependencies_defaults_on`: `LibraryConfig` without the key is `True`, and
    `resolveDependencies: false` is `False`. A `library: true` marketplace's library is `True`.
- [ ] **Step 2: Run them.** `pytest tests/test_dependencies.py`. Expected: fail on the import.
- [ ] **Step 3: Implement, and take LIB-1's mark off.** Regenerate the schema and the wiki page,
  and edit AGENTS.md.
- [ ] **Step 4: Run the Global Constraints' checks.** Expected: green.

### Task 3: `_assemble` follows the dependencies

Makes true: LIB-2's and LIB-4's dependency clauses, LIB-34, LIB-35,
LIB-38, LIB-41's dependency clause, LIB-42's dependency sentence, SKL-59's dependency sentence. LIB-36
and LIB-37 keep their marks until Task 4 shows them on `/health`.

**Files:**
- Modify `kubed/mcp_kb/server.py`: `_assemble` (P5), and its docstring; `_harvest`'s failed
  `build_plugin` case (P1); `fetches`' docstring says held "and pulled in".
- Modify `kubed/mcp_kb/catalogue/snapshot.py`: `Library` gains `dependencies` and `unresolved` (P3's
  types and defaults), with its docstring. `assemble_libraries` copies them from the pick. Its
  `plugins` stays `pick.plugins` (P6).
- Test: `tests/test_dependencies.py`, through `KnowledgeBase`. Use `file://` and `git+file://`
  fixtures as `tests/test_assembly.py` builds them (`_skill`, `_catalog`, `commit_all`, and
  `_recording` for the materialised keys).
- Modify `wiki/Libraries.md`: in "Resolution happens in three phases", step 3 reads "Only the
  plugins some library picked, and the plugins those depend on (see
  [Dependencies](#dependencies)), are downloaded and read." Line 249's "the picked plugins" becomes
  "the plugins your libraries pick and the ones those depend on". A new `## Dependencies`
  section, before "A remote plugin is never edited here", says four things. A plugin's
  `dependencies` are served in the same library, at `skill://<library>/<plugin>/…`. A bare name is
  in the plugin's own marketplace, and `name@marketplace` is in a marketplace you declared. kb
  never adds a marketplace or a source for one. `resolveDependencies: false` turns it off for one
  library. It links [Operations](Operations#something-is-missing) for `unresolved`, and gives the
  drawio/modeling example.
- Modify the other places that say only a picked plugin is downloaded:
  - `wiki/Operations.md:43`, the `fetches` row: "for a marketplace, a picked plugin or one it
    depends on";
  - `wiki/Operations.md:58`: "No library picks it or depends on it, so it was never downloaded";
  - `wiki/Operations.md:117` and `:126`, and `wiki/Deployment.md:163`: "the picked plugins" or
    "each picked plugin" gains "and the ones they depend on";
  - `scripts/generate_wiki.py:613`: "every marketplace's and held plugin's download", which
    regenerates `wiki/Endpoints.md:18`.
- Modify `CHANGELOG.md`, `[Unreleased]`:
  - `### Added`: `` - A library also serves the plugins its plugins list under `dependencies`. ``
  - `### Changed`: `` - An existing library may now serve plugins it did not list, the ones its
    plugins depend on; set `resolveDependencies: false` on it to keep the old behaviour. ``

**Interfaces:**
- Consumes: Task 2's `pull_dependencies` and `Pick` fields.
- Produces: `Library.dependencies` and `Library.unresolved`, read by Task 4.

**Seams:**
- `KnowledgeBase(config, cache)`, read through `kb.status` and `kb.index.visible()`: catches a
  dependency not fetched or fetched twice, a manifest's dependency not followed, a moved main, and a
  fetch lost from the index.
- `SourceLoader.materialise`, recorded as `test_assembly.py`'s `_recording` does: catches which
  source fetched a pulled-in entry (LIB-44).

- [ ] **Step 1: Write the tests.** A `talent` fixture: a marketplace `ts` at `file://` listing
  `drawio` (`./drawio`, whose `plugin.json` says `"dependencies": ["modeling"]`) and `modeling`
  (`./modeling`), each with one skill (`drawio-skill`, `modeling-skill`), and a third entry `other`
  that nothing picks.
  - `test_a_library_listing_drawio_serves_modeling`: the library `diagrams`, `plugins:
    [drawio@ts]`. `kb.status["libraries"]["diagrams"]["plugins"] == ["drawio@ts", "modeling@ts"]`,
    the visible skills include `modeling-skill` at folder `modeling`, and `other@ts` is `listed`.
  - `test_a_dependencys_own_manifest_pulls_in_more`: modeling's `plugin.json` says `["core"]`, and
    `core` is a fourth entry, so the plugins are `[drawio@ts, modeling@ts, core@ts]`, and each is
    harvested once (count `_harvest` calls with a monkeypatched wrapper).
  - `test_only_pulled_in_fetches_are_built`: modeling's entry sits on another repository (`{source:
    url, url: git+file://<tmp>/modeling}`, under a declared `lab` source), and `other`'s on a third.
    The recorded keys are the marketplace's, then `lab://modeling`, and never `other`'s.
  - `test_a_pulled_in_entry_from_a_file_marketplace_fetches_through_the_first_source_that_fits`:
    the `file://` marketplace above. The key is `lab://modeling` (LIB-44).
  - `test_a_pulled_in_entry_fetches_through_its_marketplaces_own_source_when_it_fits`, and
    `..._through_another_when_its_own_does_not`: the marketplace is read through `own`
    (`git+file://<tmp>/markets`), and modeling's url lies under `own` in the first case and only
    under `lab` (`git+file://<tmp>/repos`) in the second. The keys are `own://…` and `lab://…`.
  - `test_the_switch_is_per_library` (Review Focus 2).
  - `test_a_failed_dependency_is_placed_and_claims_nothing` (Review Focus 1): modeling's entry
    source is `./gone`. modeling is `failed`, `plugins` holds it, and drawio's skill serves.
  - `test_a_failed_plugin_brings_its_entrys_dependencies_alone`: drawio's entry says
    `["modeling"]` and its `plugin.json` is not JSON. drawio is `failed`, and modeling is pulled in.
    A second case: the manifest parses and says `["core"]`, and a monkeypatched
    `harvest.rule_files` raises `OSError` for drawio's root. drawio is `failed`, modeling is pulled
    in, and `core` is not.
  - `test_a_pulled_in_plugin_named_like_its_library_is_not_its_main_plugin` (Review Focus 5).
  - `test_a_refresh_fetches_a_dependency_the_manifest_gained` (Review Focus 3): drawio starts with
    no dependencies. Its `plugin.json` gains `["modeling"]`, with modeling on another repository.
    After `kb.refresh(force=True)`, `rebuilt` holds `lab://modeling` and modeling's skill is
    visible.
  - `test_a_reused_index_keeps_the_pulled_in_fetch`: a second `KnowledgeBase` on the same cache
    records no `materialise` call for `lab://modeling`, and `kb.status["fetches"]` holds it.
  - `test_a_library_with_the_switch_off_drops_the_pulled_in_fetch`: the only library has
    `resolveDependencies: false`. `lab://modeling` is not in `kb.status["fetches"]`, and modeling is
    `listed`.
- [ ] **Step 2: Run them.** `pytest tests/test_dependencies.py`. Expected: the new tests fail on
  the missing plugins.
- [ ] **Step 3: Implement P5 and P6, and take the marks off the rows above.**
- [ ] **Step 4: Edit the wiki, `scripts/generate_wiki.py` and the changelog, regenerate the wiki
  pages, then run the Global Constraints' checks.** Expected: green.

### Task 4: `/health` and the OpenAPI document show who pulled in what

Makes true: LIB-36, LIB-37, HTTP-51's `dependencies` and `unresolved`.

**Files:**
- Modify `kubed/mcp_kb/catalogue/snapshot.py`: `_serve_library` (P7).
- Modify `kubed/mcp_kb/spec/builder.py`: `LIBRARY_STATUS` gains `dependencies` (object of arrays of
  strings: "Present when not empty: each plugin this library pulled in as a dependency, mapped to
  the plugins that asked for it.") and `unresolved` (array of objects, each requiring `plugin`,
  `dependency` and `reason` as strings: "Present when not empty: each dependency no configured
  marketplace lists. The plugin that asked for it still serves."). P7 rewords `plugins`'
  description.
- Regenerate `wiki/Endpoints.md`.
- Modify `tests/test_openapi.py`: `every_status` gains a library whose plugin's manifest names one
  resolvable and one unresolvable dependency, so the real body carries both keys. Its docstring says
  so.
- Modify `wiki/Operations.md`, "Something is missing": a bullet, "A library has `unresolved` rows.
  A plugin depends on one that no marketplace you declared lists: its `reason` says which. The
  plugin that needs it still serves. Declare that marketplace, or list the entry." Another: "A
  library serves a plugin you didn't list. Its `dependencies` says which plugin asked for it."
- Modify `AGENTS.md`'s `/health` paragraph: `libraries` reads "(what each serves, the plugins it
  pulled in and who asked, what it could not resolve, its unresolved dependencies, and the agents
  it `renamed` or left `unserved`)".

**Seams:**
- `/health` through `server_of(kb).http_app()` and `httpx.ASGITransport`, as `test_assembly.py`'s
  `_health` does: catches a key present when empty, a tuple where a list is due, and an unscrubbed
  row.
- `validate("Health", body)` in `tests/test_openapi.py`: catches a shape the document does not
  describe.

- [ ] **Step 1: Write the tests** in `tests/test_dependencies.py`:
  - `test_health_shows_who_pulled_in_what`: `libraries.diagrams.dependencies ==
    {"modeling@ts": ["drawio@ts"]}`, and the key is absent from a library that pulled in nothing.
  - `test_health_shows_an_unresolved_dependency`: drawio also needs `nope` and `x@elsewhere`, so
    `unresolved` is the two rows with P4's reasons, and drawio still serves.
  - `test_no_dependency_row_or_note_carries_a_url_or_cache_path` (Review Focus 4): drawio's
    manifest also lists `"x@https://u:tok@example.com"` and `"https://u:tok@example.com/x"`.
    drawio's `notes` hold the two positional notes, no `unresolved` row names either, and
    `json.dumps(health)` holds neither `tok`, `example.com` nor `str(tmp_path)`.
  - The `every_status` change, checked by `test_a_real_health_response_matches_the_documented_fields`.
- [ ] **Step 2: Run them.** `pytest tests/test_dependencies.py tests/test_openapi.py`. Expected:
  fail on the missing keys.
- [ ] **Step 3: Implement P7, regenerate `wiki/Endpoints.md`, and take the marks off the three
  rows.**
- [ ] **Step 4: Edit the wiki and AGENTS.md, then run the Global Constraints' checks and the
  OpenAPI lint.** Expected: green, and Redocly reports no error.

### Task 5: Pin what the plugin layer serves of a pulled-in plugin

Makes true nothing new: these tests pin SKL-55, SKL-64, LIB-28 and LIB-29 for a pulled-in plugin.
They are expected to pass with no code change. A failure is a bug in Tasks 2 to 4: report it, and
fix it there.

**Files:**
- Test: `tests/test_dependencies.py`, through an MCP `Client(server_of(kb))` as `test_assembly.py`'s
  `_read` does.

**Seams:**
- `resources/list` and `resources/read` through the in-memory client: catches a pulled-in skill
  that is in kb's catalogue but not in the plugin layer, a qualified name left as written, and the
  wrong side of a conflict or the cap.

- [ ] **Step 1: Write the tests** over Task 3's `talent` fixture:
  - `test_a_pulled_in_skill_is_listed_and_reads`: `resources/list` holds
    `skill://diagrams/modeling/modeling-skill/SKILL.md`, and reading it returns its body.
  - `test_a_qualified_name_resolves_in_what_was_pulled_in`: drawio's `SKILL.md` body says `see
    modeling:modeling-skill`, and it reads `see skill://diagrams/modeling/modeling-skill/SKILL.md`.
  - `test_an_own_pick_beats_a_pulled_in_plugin_of_the_same_name`: `diagrams` also lists a declared
    plugin `modeling` (a `file://` folder with a skill `modeling-skill`). The declared one serves,
    `libraries.diagrams.conflicts` holds `modeling@ts`, and its skills read as absent.
  - `test_a_plugin_that_conflicts_still_brings_its_dependencies` (LIB-34): `diagrams` lists a
    declared plugin `drawio` (a `file://` folder with the skill `drawio-skill`) before `drawio@ts`.
    `drawio@ts` is in `conflicts`, and `skill://diagrams/modeling/modeling-skill/SKILL.md` still
    reads.
  - `test_the_cap_keeps_own_picks_first`: drawio has two skills and modeling one, and the request
    sends `Kb-Max: 2` (over `serve_http` as `test_listing.py` does). The listed skills are drawio's
    two.
- [ ] **Step 2: Run them.** `pytest tests/test_dependencies.py`. Expected: PASS.
- [ ] **Step 3: Run the Global Constraints' checks.** Expected: green.
