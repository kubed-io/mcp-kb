# Fetch only the plugins a library holds (#192) Implementation Plan

> **History.** Proposed for #192, wave 2 of the epic #190, on the branch `issue-192` made from
> `issue-190` after #189 merged there (PR #193, 9e0ccea). The design is the epic's
> [plan](2026-12-26-marketplaces-and-dependencies.md) (D5, D11, D12) and its wave-2 spec rows,
> already on this branch and settled with the epic's agent. It plans against #189's `_assemble`,
> `assemble_libraries`, `Config.served_libraries` and `MarketplaceState`. One correction to the
> brief, which the epic's agent accepted: kb never reloads its config at a refresh, so a library
> starts holding a plugin at a refresh only when a marketplace gains an entry it picks; a config
> edit is a cold start. This plan rewords three rows the change makes loose (SRC-37, SRC-40,
> PLG-19) and PLG-17's "are not read", which PLG-14 and PLG-15 contradict. **Shipped** in PR #194
> (a26ae23), merged into `issue-190`. **Overtaken:** Global Constraints says LIB-42 loses its mark
> whole; at the plan's approval the epic's agent had its pull-in sentence kept *(proposed)* for
> #173, and it was.

> **For agentic workers:** REQUIRED SUB-SKILL: Use
> skill://ultrapowers/superpowers/subagent-driven-development/SKILL.md (recommended) or
> skill://ultrapowers/superpowers/executing-plans/SKILL.md to implement this plan task by task.
> Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** kb reads the marketplaces as an index, the libraries pick from it, and only what a library
holds is fetched and harvested. A plugin's labels are its declaration's or its entry's everywhere.

**Architecture:** the manifest stops adding labels (Task 1), so picking needs nothing a fetch
brings. Then `assemble_libraries` splits into a pick before any plugin fetch and a build after it,
`_assemble` fetches and harvests only the held plugins, and `/health` reports the rest as `listed`
(Task 2). Task 3 pins what a refresh and a reused index do with the held set, as #189's Task 6
pinned a parity case: tests that pass with no code change.

**Tech Stack:** Python ≥3.11, pydantic, pygit2, kubed-mcp's plugin layer, jsonschema, pytest, the
GitHub wiki as the `wiki/` submodule.

**Spec:** the epic's wave-2 rows in
[plugins-and-libraries.md](../specs/plugins-and-libraries.md) (LIB-4, LIB-9, LIB-42, LIB-43,
PLG-17), [scoping-and-instructions.md](../specs/scoping-and-instructions.md) (SCP-14, SCP-33),
[config-and-sources.md](../specs/config-and-sources.md) (SRC-48) and
[http-and-tools.md](../specs/http-and-tools.md) (HTTP-9's labels sentence, HTTP-12, HTTP-14,
HTTP-52). Each task lists the rows it makes true.

## Decisions

The epic's D5, D11 and D12 hold. This plan adds:

- **P1. Pick, hold, then build.** `catalogue/snapshot.py` gets:
  - `Pick`, a frozen dataclass: `library: LibraryConfig`, `plugins: tuple[str, ...]` (LIB-4's
    order, duplicates once), `missing: tuple[str, ...]` (LIB-6's ids) and `main: str | None`.
  - `pick_libraries(config, plugins, *, marketplaces=None) -> list[Pick]`, one per
    `config.served_libraries`. It reads only what the index knows: ids, names, `marketplace`, the
    labels (`select`) and the marketplace's entry count. So `main` is decided here, from the
    resolved list and the entry count, and no address moves (D12, SKL-59).
  - `held(libraries: Iterable[Pick] | Iterable[Library]) -> tuple[str, ...]`: every id in a
    library's `plugins`, which both types hold as a tuple of ids, in library order and then each
    library's order, each once. It is the one place the held set is computed (LIB-42). #173
    appends a pick's dependencies to its `plugins` and calls `held` again, one step at a time.
  - `assemble_libraries(picks, plugins, *, marketplaces=None) -> list[Library]`: the build step,
    which loses its `config` parameter. It reads the completed plugins only for LIB-23's third
    tier, and writes the `error` from LIB-12's line and LIB-6's message as today.
- **P2. `_assemble`'s new order.** Whether a plugin is held is decided before anything of it is
  fetched:
  1. read the marketplaces, as now;
  2. `picks = pick_libraries(...)` over `[*declared, *derived]`;
  3. for each held plugin, `_fetch_record` returns the record in hand (reused from the index, or
     kept by a refresh) or builds one. `needed` is the marketplaces' keys and the held plugins'
     keys, and every other record is dropped;
  4. harvest the held plugins alone;
  5. `assemble_libraries(picks, plugins, ...)`.

  It returns every plugin in index order: the held ones completed, the others as listed.
  `refusal_is_fatal` reaches only the fetches step 3 builds, so a refused credential on a plugin no
  library holds stops nothing (SRC-41 stands as written).
- **P3. `KnowledgeBase.fetches`** is the marketplaces' fetches, then those of `held(self._libraries)`.
  `refresh` and the refresh loop's `Schedule.due` both walk it, so neither revalidation nor
  `/reindex` touches a fetch nothing holds (HTTP-12). The existing `rebuilt += [new keys]` line in
  `refresh` then reports only a held plugin's new fetch (HTTP-14).
- **P4. A `listed` row.** `build_snapshot` writes, for a plugin outside `held(libraries)`, exactly
  HTTP-52's fields: `{"status": "listed", "fetch", "category", "tags", "keywords", "libraries":
  []}`. `log_changes` logs nothing for one. `SkillServing`'s publisher already leaves every row
  whose status is not `ok` as it is. `pins.what_is_wrong` already counts every row `/health` holds,
  so a listed plugin's category and tags stay known (SCP-32, SCP-33).
- **P5. `PluginStatus`.** `status` takes `ok`, `failed` or `listed`. `root` leaves `required`, and an
  `"if": {"properties": {"status": {"const": "listed"}}}` with `"else": {"required": ["root"]}`
  requires it of every other row. The description says the counts and `built` are absent when
  `status` is `failed` or `listed`, and `root` when it is `listed`. `fetch` stays required.
- **P6. A manifest's `keywords` are type-checked and otherwise ignored.** `read_manifest` keeps
  parsing them, so a bad type still fails the plugin (PLG-14, PLG-15); only `with_manifest`'s merge
  goes. PLG-17's "Its `keywords` are not read" becomes "Its `keywords` count for nothing beyond
  PLG-15's check", which is what the design means and what PLG-14 and PLG-15 already say.
  `Plugin.labels` stays `tags | keywords`.
- **P7. The index format does not change.** `INDEX_VERSION` and `config_hash` stay. A reused
  index's record for a fetch nothing needs is dropped by step 3 of P2 and never written back.

## Global Constraints

- **Spec rows.** A task takes the *(proposed)* mark and the `Mismatch:` line off each row it makes
  true. LIB-4 is true but for its dependency clause, as wave 1 split LIB-2: its leading mark goes,
  and "the plugins it depends on are appended (LIB-34), each fetched and completed in turn" becomes
  a sentence of its own that starts with *(proposed)*, with a `Mismatch:` line naming that clause
  alone (the code appends no dependency). LIB-42 loses its mark whole: it defines what a library
  holds, which is true while nothing is pulled in, and the pulling in is LIB-34's, which stays
  marked. LIB-2's and LIB-34's to LIB-38's marks stay. No new ID.
- **No cache path and no credential** in `/health`, a log line or an error (HTTP-11).
- **`catalogue/` and `plugins/` import no FastMCP** (`tests/test_boundaries.py`).
- **The wiki** is edited in place under `wiki/`, with no git run there. `wiki/Endpoints.md` comes
  only from `python scripts/generate_wiki.py`.
- **`CHANGELOG.md`:** `[Unreleased]`, `### Changed`, one line from each of Tasks 1 and 2, written as
  given there.
- **No file under `.github/`** is changed.
- **Checks.** Every task passes these from the repository root, with `wiki/` checked out
  (`git submodule update --init wiki`):
  - `ruff check .`
  - `pytest`
  - `python scripts/generate_wiki.py --check`
  - `python3 -I "$CLAUDE_KUBED_RUNNER/../ultrapowers/skills/model-docs/scripts/check.py"
    docs/superpowers/specs --cite docs/superpowers/plans/2026-12-26-marketplaces-and-dependencies.md
    docs/superpowers/plans/2026-12-26-fetch-only-held-plugins.md`, which prints `ok`.

  Task 2 also runs `lint.yml`'s OpenAPI job, where `npx` is available:
  `python scripts/generate_openapi.py && npx --yes @redocly/cli@2 lint openapi.yaml`.
- **Failures.** Do not weaken an assertion to make it pass. Stop and report, with the output, if a
  test that does not mention keywords, a manifest's labels or an unpicked plugin fails.

## Review Focus

1. **Two entries in one repository, one picked.** The shared fetch is built once for the held one;
   the other is `listed`, not harvested. Task 2,
   `test_an_unpicked_entry_beside_a_picked_one_is_listed_on_the_same_fetch`.
2. **The same bad subdir, held and not held.** The held plugin is `failed` with its error; the
   unheld one is `listed`, with no `error`. Task 2, `test_a_bad_subdir_fails_only_a_held_plugin`.
3. **A tag only an unheld plugin carries.** `?tag=` on it is not refused (SCP-33 counts every row
   `/health` reports), and it serves nothing. Task 2,
   `test_a_tag_only_a_listed_plugin_carries_is_known`.
4. **An unheld plugin on a `cache: live` source.** No revalidator is built for it:
   `kb.snapshot.live is None`. Task 2, `test_an_unheld_live_plugin_is_never_revalidated`.
5. **A fetch a held plugin shares with one that stops being held.** The fetch stays, and only the
   plugin goes `listed` (PLG-7, LIB-22). Task 3, `test_a_fetch_a_held_plugin_shares_stays`.

---

### Task 1: A plugin's labels are its declaration's or its entry's

Makes true: PLG-17's `keywords` sentence (reworded as P6 says), LIB-9, LIB-43, SCP-14, SCP-33,
HTTP-9's labels sentence. SCP-27 and AGT-15 read SCP-14's tags, so prompts and agents follow.

**Files:**
- Modify `kubed/mcp_kb/catalogue/snapshot.py`: `with_manifest` drops the `keywords=` line of its
  last `replace`, and its docstring's "Its `keywords` join the plugin's labels -- obra/superpowers
  is tagged nowhere but there --" becomes "Its `keywords` are type-checked and otherwise ignored
  (PLG-17);".
- Modify `kubed/mcp_kb/plugins/__init__.py`: `Plugin.labels`' docstring says the labels are the
  declaration's or the entry's `tags` and `keywords`, never a `plugin.json`'s (D11).
- Modify the tests below, and the spec rows above.
- Modify `wiki/Plugins.md`: the `keywords` bullet of "The manifest" says they are checked for their
  type and otherwise ignored, so tag the plugin where it is listed; the paragraph after the list
  drops "it inherits those labels" and the warning about scoping by the kit's keywords.
  `wiki/Libraries.md:148` and `wiki/Scoping.md:35`: a plugin's `tags` and `keywords` are the ones
  its declaration or its marketplace entry gives, and a `plugin.json`'s `keywords` don't count.
  `wiki/Scoping.md:262`: the drawio plugin's entry carries the tag `diagrams`, not its keywords.
- Modify `CHANGELOG.md`, `[Unreleased]` `### Changed`: `` - A `plugin.json`'s `keywords` no longer
  tag a plugin for `?tag=` or a selector: tag the plugin where it is listed. ``

**Seams:**
- `KnowledgeBase(config, cache)` and `/health` through `server_of(kb).http_app()`: catches a label
  that reaches a selector or a `/health` row from the manifest.
- A real request over uvicorn with `?tag=` (as `test_assembly.py` and `test_agents.py` run one):
  catches a skill, prompt or agent admitted by a manifest keyword, and SCP-33's refusal text.

- [ ] **Step 1: Turn the keyword tests around.** In `tests/test_assembly.py`:
  - the `manifested` fixture's entry gains `"tags": ["entry"]`, and `sp/` gains
    `commands/plan.md` (`---\ndescription: Plan.\n---\nPlan.\n`) and `agents/helper.md` (an agent
    with `name: helper` and `description: Helps.`);
  - `test_a_manifests_keywords_join_the_plugins_labels` becomes
    `test_a_manifests_keywords_tag_nothing`, with the library `tests` picking
    `pluginSelector: {tags: ["tdd"]}` and `entry` picking `pluginSelector: {tags: ["entry"]}`:
    - `/health`'s `sp@obs` has `keywords == []` and `tags == ["entry"]`, and `version == "9.9"`
      still (the manifest is read);
    - `health["libraries"]["tests"]["plugins"] == []` and `health["libraries"]["entry"]["plugins"]
      == ["sp@obs"]`;
    - on `?tag=entry`, `resources/list` holds `obs/tdd/SKILL.md` and `entry/sp/tdd/SKILL.md`,
      `prompts/list` holds `obs_plan` and `entry_plan`, and `agents/list` holds the agent described
      `Helps.`;
    - on `?tag=tdd`, `resources/list` fails with the text `The scope names tag 'tdd', which
      nothing carries.`
  - `test_a_declared_plugin_keeps_its_own_words_over_the_manifests`: `keywords == ["own"]`.
  - `test_an_in_root_symlinked_subdir_and_manifest_still_serve`: the mounted `plugin.json` is
    `{"version": "7"}`, and the assertion is `health["plugins"]["mounted"]["version"] == "7"`.

  In `tests/test_agents.py`, the drawio fixture's keywords (`drawio`, `diagrams.net`, `diagrams`,
  `mxgraph`, `mcp`) move from its `plugin.json` to its marketplace entry, so `?tag=diagrams` still
  scopes the agents tests in `test_agents.py` and `test_agents_extension.py`. In
  `tests/test_example_config.py`, `test_a_marketplace_entry_brings_its_own_plugin_and_its_own_words`
  expects `superpowers`' `keywords` to be `[]`.
- [ ] **Step 2: Run them.** `pytest tests/test_assembly.py tests/test_agents.py
  tests/test_agents_extension.py tests/test_example_config.py`. Expected: the changed tests fail on
  the keywords, `?tag=tdd` included, since the merge still feeds both a selector and SCP-33's
  known tags.
- [ ] **Step 3: Drop the merge, fix both docstrings, reword PLG-17 and take the six marks off.**
- [ ] **Step 4: Edit the wiki and the changelog, then run the full checks.** Expected: green.

### Task 2: Libraries pick before any plugin is fetched, and an unheld plugin is `listed`

Makes true: LIB-4 (all but its dependency clause), LIB-42, SRC-48, HTTP-12, HTTP-14, HTTP-52. Takes
the mark and the `Mismatch:` line off each of the six, splitting LIB-4 as the Global Constraints
say. Rewords three rows the change makes loose:
- SRC-37: "Every plugin is harvested again" becomes "Every held plugin (LIB-42) is harvested
  again";
- SRC-40: "one full fetch of everything" becomes "one full fetch of every marketplace and every
  held plugin";
- PLG-19: "A plugin **fails**" becomes "A plugin a library holds (LIB-42) **fails**".

**Files:**
- Modify `kubed/mcp_kb/catalogue/snapshot.py`: `Pick`, `pick_libraries`, `held` and the new
  `assemble_libraries` (P1); `build_snapshot`'s plugin rows (P4), with a `_listed_status(plugin)`
  beside `_plugin_status`.
- Modify `kubed/mcp_kb/server.py`: `_assemble` (P2), with its docstring; `fetches` (P3), with its
  docstring; `refresh`'s docstring and the comment above `rebuilt +=` say a held plugin; the
  `_cold_start` docstring's "Every plugin is harvested" says every held plugin.
- Modify `kubed/mcp_kb/spec/builder.py`: `PLUGIN_STATUS` (P5).
- Regenerate `wiki/Endpoints.md` (`python scripts/generate_wiki.py`).
- Modify `tests/test_assembly.py`: the `_assembled` and `_assembled_apart` helpers call
  `assemble_libraries(pick_libraries(config, plugins, marketplaces=m), plugins, marketplaces=m)`.
  The tests that use them keep their assertions.
- Modify `wiki/Libraries.md`, "Resolution happens in two phases": a third phase, in which only the
  plugins some library picked are downloaded and read, and the rest stay `listed`.
- Modify `wiki/Operations.md`: the status table gains `listed` (for a plugin: no library holds it,
  so it was never downloaded; served: nothing), and the `fetches` row says a fetch is there only for
  a marketplace or a held plugin. "Something is missing" gains: a plugin is `listed`, so no library
  picks it; pick it to have it downloaded. "Restarts are slow" says a deleted cache costs one
  download of the marketplaces and the picked plugins.
- Modify `wiki/Deployment.md:163`: the first boot clones and copies what the marketplaces and the
  picked plugins need.
- Modify `AGENTS.md`: the `/health` paragraph's `plugins` map adds "or `listed`, with no counts,
  when no library holds it", and `fetches` becomes "one per tree a marketplace or a held plugin
  needs". The `snapshot.py` layout row names `pick_libraries` and `held`. The "Anything that
  changes what the catalogue holds" bullet gains: what is fetched is `held`'s answer, and nothing
  else computes it.
- Modify `CHANGELOG.md`, `[Unreleased]` `### Changed`: `` - A plugin that no library picks is no
  longer downloaded, and `/health` shows it as `listed`; a broken address or refused credentials on
  it no longer stop the server. ``

**Interfaces:**
- Produces: `Pick`, `pick_libraries(config: Config, plugins: Sequence[Plugin], *, marketplaces:
  Mapping[str, MarketplaceState] | None = None) -> list[Pick]`, `held(libraries) -> tuple[str,
  ...]`, `assemble_libraries(picks: Sequence[Pick], plugins: Sequence[Plugin], *, marketplaces=None)
  -> list[Library]`. Task 3 and #173 use `held`.

**Seams:**
- `KnowledgeBase(config, cache)`: its `status`, `fetches` and `snapshot`, with
  `SourceLoader.materialise` wrapped to record the keys it is called with (as
  `test_a_cold_start_reuses_the_index_and_re_reads_the_marketplace` replaces it). Catches a fetch
  built, or a plugin harvested, that no library holds.
- `held(...)`: its order and its once-each. It is the contract #173 builds on, so it gets one unit
  test of its own.
- `/health` validated against `PluginStatus` (`tests/test_openapi.py`'s `validate`): catches a
  `listed` row the document refuses, and a document that stops requiring `root` of the rest.
- `pins.what_is_wrong(scope, config, snapshot)`: catches a listed plugin's tags dropped from the
  known tags.

- [ ] **Step 1: Write the failing tests.**
  - `tests/test_assembly.py::test_only_the_picked_entry_on_another_repository_is_fetched` (case
    1): a marketplace with two `_elsewhere` entries, `other` and `third`, and a library with
    `plugins: ["other@obs"]`. `materialise` is called for `lab://market` and `lab://other` only;
    `status["plugins"]["third@obs"] == {"status": "listed", "fetch": "lab://third", "category":
    None, "tags": [], "keywords": [], "libraries": []}`; `"lab://third" not in status["fetches"]`.
  - `tests/test_assembly.py::test_an_unpicked_entry_beside_a_picked_one_is_listed_on_the_same_fetch`:
    the `market` fixture, a library with `plugins: ["lgtm@obs"]`. `k6@obs` is `listed`, and
    `lab://market` is fetched once and stays under `fetches`.
  - `tests/test_assembly.py::test_a_bad_subdir_fails_only_a_held_plugin` (case 2): two declared
    plugins at `lab://market//nope`, `held` and `loose`, with a library picking `held`. The cold
    start returns; `held` is `failed` with an `error`; `loose` is `listed` and has no `error`,
    `root`, `built` or counts.
  - `tests/test_assembly.py::test_a_tag_only_a_listed_plugin_carries_is_known`: the `market`
    fixture, a library with `plugins: ["k6@obs"]`. `what_is_wrong(Scope.parse(tags=["logs"]),
    config, kb.snapshot)` is None, though `lgtm@obs`, the one plugin tagged `logs`, is listed.
  - `tests/test_assembly.py::test_held_lists_each_pick_once_in_library_order`: two `Pick`s, `["a",
    "b"]` and `["c", "a"]`, give `("a", "b", "c")`.
  - `tests/test_webdav_source.py::test_refused_credentials_on_an_unheld_plugin_stop_nothing` (case
    7): `_served_config` with only the `local` library and the wrong password. `KnowledgeBase`
    returns, `notes` is `listed`, and `KEY` is not under `fetches`.
  - `tests/test_webdav_source.py::test_an_unheld_live_plugin_is_never_revalidated`: the same
    config with the right password and `cache: live` on the source. `kb.snapshot.live is None`.
  - `tests/test_openapi.py`'s `every_status` declares a plugin `loose` in no library, and
    `test_a_real_health_response_matches_the_documented_fields` expects the plugin statuses
    `{"ok", "failed", "listed"}`, then validates as now.
- [ ] **Step 2: Run them.** Expected: each fails on a fetch built, a status, or the schema.
- [ ] **Step 3: Split `assemble_libraries`, then reorder `_assemble`.** Move the `_assembled`
  helpers to the new call, and run `tests/test_assembly.py` before touching `server.py`.
- [ ] **Step 4: `fetches`, the listed row and `PLUGIN_STATUS`;** regenerate the wiki; take the
  six marks off and reword SRC-37, SRC-40 and PLG-19.
- [ ] **Step 5: Edit the wiki pages, `AGENTS.md` and the changelog, then run the full checks and
  the OpenAPI lint.** Expected: green.

### Task 3: Pin what a refresh and a reused index do with the held set

Makes true: nothing new. It pins Task 2's LIB-42, SRC-48 and HTTP-14 against the issue's cases 3, 4
and 6.

**Files:**
- Modify `tests/test_assembly.py` only, unless a test below fails. A fix then goes in `_assemble`
  or `fetches`, never in a second computation of the held set, and the commit says what it fixed.

**Interfaces:**
- Consumes: `held` (Task 2).

**Seams:**
- `KnowledgeBase.refresh()` and `/reindex`'s `rebuilt` (the `_reindex` helper in
  `tests/test_assembly.py`): catches a new fetch built for an entry nothing picks, or one left out
  of `rebuilt`.
- `index.json`, read back with `Index.read(kb.index_path)`, and a second `KnowledgeBase` on the
  same cache: catches a fetch record that outlives the plugin needing it.

- [ ] **Step 1: Write the tests,** in `tests/test_assembly.py`, each on a library `picked` with
  `pluginSelector: {tags: ["want"]}` and the `obs` marketplace with no library of its own:
  - `test_a_refresh_fetches_a_gained_entry_only_when_a_selector_picks_it` (case 3): the catalogue
    gains `_elsewhere("other")` tagged `want` and `_elsewhere("third")` untagged.
    `kb.refresh() == ["lab://market", "lab://other"]`, `third@obs` is `listed`, and `/reindex`'s
    `rebuilt` is `["lab://market", "lab://other"]`.
  - `test_a_plugin_no_longer_held_drops_its_fetch` (case 4): `other` and `third` both tagged
    `want`, then a commit drops `third`'s tag. After `kb.refresh()`, `lab://third` is in neither
    `status["fetches"]` nor `Index.read(kb.index_path).fetches`, and `third@obs` is `listed`.
  - `test_a_fetch_a_held_plugin_shares_stays`: as case 4, with a declared plugin `pinned` at
    `lab://other` that a second library picks. When a commit drops `other`'s tag, `other@obs` is
    `listed` and `lab://other` stays under `fetches` and in `index.json` (PLG-7, LIB-22).
  - `test_a_reused_index_drops_fetches_nothing_holds` (case 6): boot, then write into
    `index.json` a serving record for `lab://third` (`lab://other`'s, with the key changed) under
    the same `config_hash`. A second `KnowledgeBase` on that cache reports no `lab://third` under
    `fetches`, and its `index.json` holds none.
- [ ] **Step 2: Run them.** Expected: they pass with no code change.
- [ ] **Step 3: Run the full checks.** Expected: green.
