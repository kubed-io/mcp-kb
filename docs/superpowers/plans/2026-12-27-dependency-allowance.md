# Say which marketplaces a plugin's dependencies may come from (#197) Implementation Plan

> **History.** Proposed for #197, wave 1 of the epic #203, on the branch `issue-197` made from
> `issue-203` (268a052). The design is the epic's [plan](2026-12-26-dependency-allowance-and-references.md),
> decisions D1 to D6, D11 and D12, and its rows, already on this branch and approved by the epic's
> agent as this issue's spec. This plan adds no spec row and no ID; it finishes none and replaces
> none. The epic's agent let two calls of this plan stand: the allowance travels on the `Plugin`,
> and refused rows keep the order they were found in. **Shipped** in PR #205, merged into
> `issue-203`.

> **For agentic workers:** REQUIRED SUB-SKILL: Use
> skill://ultrapowers/superpowers/subagent-driven-development/SKILL.md (recommended) or
> skill://ultrapowers/superpowers/executing-plans/SKILL.md to implement this plan task by task.
> Steps use checkbox (`- [ ]`) syntax for tracking. The change is small enough to build without
> subagents.

**Goal:** a dependency on another marketplace's plugin is fetched and served only when the config
allows it, at every step of a chain (LIB-45 to LIB-49, LIB-36's new cause, the key in PLG-1's and
LIB-39's tables).

**Architecture:** the config key lives on `MarketplaceConfig` and `PluginConfig`, and is checked
at load beside LIB-3. Each `Plugin` carries its asker's allowance as `allows`, set by its builder,
so LIB-46 needs no lookup and `pull_dependencies` keeps its signature. `_resolve` refuses a
crossing that is not allowed before it looks at the target marketplace's catalogue, and `_pull`
walks allowed edges only, keeping each refused one until the walk is done, when one whose target
the library holds is met (LIB-48). `server.py`'s pull loop changes nothing: the held set still
only grows, because a refused edge adds nothing to it.

**Decisions:**

- **`Plugin.allows: tuple[str, ...] = ()`**, configured marketplace names in the config's order.
  `Plugin` is a frozen dataclass, so a tuple keeps it hashable, and `with_manifest`'s
  `dataclasses.replace` keeps it. `plugin_from_config` sets it from the `PluginConfig`,
  `marketplace._plugin` from the `MarketplaceConfig`; nothing reads a catalogue's key (LIB-49).
- **The check comes first in `_resolve` (LIB-47).** Once `marketplace_named` has found the state
  for a `<name>@<m>` dependency, it crosses when `state.name != asker.marketplace` (always for a
  declared asker, whose `marketplace` is None). Not in `asker.allows`: refused with LIB-47's
  reason, before the `state.error` and listing checks. A bare name never crosses (LIB-35), and a
  marketplace that is not declared keeps its own reason, since there is nothing to protect.
- **A refused outcome carries its would-be target** `f"{name}@{state.name}"`, so `_pull` can meet
  it (LIB-48). `_resolve` returns `(target | None, reason, refused: bool)`; the target of a refused
  outcome is never walked.
- **Met is decided after the walk.** A refused edge whose target is in `seen` once the walk ends
  gives no row and adds nothing to `dependencies`. The rest become `unresolved` rows at the place
  they were found among the others, so a library with no crossing shows what it shows today.
- **The shipped example does not cross.** At their pinned refs, none of `examples/config.yaml`'s
  four marketplaces (n8n-io/skills, grafana/skills, penpot/penpot-ai-kit, obra/superpowers)
  declares `dependencies` in a `marketplace.json` entry or a `plugin.json` (each fetched at its
  pin while this plan was written, every `.json` searched), and `penpot-shared` declares none, so
  the example needs no allowance and stays as it is. The PR says so.

**Tech Stack:** Python ≥3.11, pydantic, pytest, ruff.

**Spec:** [`docs/superpowers/specs/plugins-and-libraries.md`](../specs/plugins-and-libraries.md):
PLG-1's and LIB-39's `allowCrossMarketplaceDependenciesOn` rows, LIB-36's *(proposed)* clause,
LIB-45 to LIB-49.

## Global Constraints

- **The key** is `allowCrossMarketplaceDependenciesOn` in the config, `allow_cross_marketplace_dependencies_on`
  in Python, a `list[str]` defaulting to `[]`, on the `resolve_dependencies` pattern
  (`Field(default_factory=list, alias=..., description=...)`).
- **LIB-47's reasons, word for word:** `marketplace <asker's> does not allow dependencies on <m>`
  and `plugin <asker> does not allow dependencies on <m>`, both names configured ones, scrubbed as
  every `unresolved` value is.
- **LIB-49's refusal** has LIB-3's shape: `marketplace <name>: no marketplace named '<x>' is
  declared; declared marketplaces: <names>`, and `plugin <name>: …` for a declared plugin.
- **`catalogue/` imports no FastMCP** (`tests/test_boundaries.py`).
- **Wiki edits** go on the wiki submodule's `issue-197` branch, made from the commit `wiki/` is
  pinned at (b2d4a14), committed there before the superproject records the pointer (D12).
  `wiki/Configuration.md` comes only from `python scripts/generate_wiki.py`.
- **`config.schema.json`** comes only from `python -m kubed.mcp_kb schema > config.schema.json`.
- **`CHANGELOG.md`:** `[Unreleased]` only.
- **Spec marks.** A task takes *(proposed)* off the rows it builds, and only those; no ID is added
  or renumbered, and no row of #202's (CFG-25 to CFG-30, HTTP-23) is touched.
- **No file under `.github/`** is changed.
- **Checks.** Every task passes these from the repository root, with the wiki checked out
  (`git submodule update --init wiki`, so the wiki tests run instead of skipping):
  - `ruff check . && ruff format --check .`
  - `pytest`
  - `python scripts/generate_wiki.py --check`
  - `python3 -I "$CLAUDE_KUBED_RUNNER/../ultrapowers/skills/model-docs/scripts/check.py"
    docs/superpowers/specs --cite docs/superpowers/plans/2026-12-26-dependency-allowance-and-references.md
    docs/superpowers/plans/2026-12-27-dependency-allowance.md`, which prints `ok`, as the base does.
- **Failures.** Do not weaken an assertion to pass it. A failure this design does not explain is a
  finding: stop and report it with its output.

## Review Focus

1. **A disallowed dependency on a marketplace that could not be read, or that does not list the
   entry.** Both give LIB-47's reason, never `could not be read` or `lists no plugin`. Task 2,
   `test_a_refusal_says_nothing_of_the_marketplace`.
2. **The refused edge found before the allowed one that brings its plugin.** Met all the same, no
   row. Task 2, `test_a_refused_dependency_is_met_by_a_pull_found_after_it`.
3. **A dependency naming the marketplace by its catalogue's `name`.** Allowed or refused by the
   configured name it resolved to. Task 2,
   `test_the_allowance_reads_the_configured_name_whatever_the_dependency_used`.
4. **A pulled-in plugin whose marketplace allows nothing.** Its own crossing is refused though the
   marketplace that pulled it in allows it (LIB-46). Task 2, `test_a_pulled_in_plugin_asks_as_itself`.
5. **A refused dependency's fetch.** Never built, at boot and after a refresh. Task 2,
   `test_a_refused_dependency_is_never_fetched`.

---

### Task 1: The key, its check at load, and the allowance on each plugin

Makes true PLG-1's and LIB-39's `allowCrossMarketplaceDependenciesOn` rows and LIB-49, and takes
their *(proposed)* off.

**Files:**
- Modify: `kubed/mcp_kb/config.py` (`PluginConfig`, `MarketplaceConfig`, and
  `Config._named_plugins_exist`, or a validator beside it)
- Modify: `kubed/mcp_kb/plugins/__init__.py` (`Plugin.allows`, `plugin_from_config`)
- Modify: `kubed/mcp_kb/plugins/marketplace.py` (`_plugin`)
- Regenerate: `config.schema.json`, `wiki/Configuration.md`
- Modify: `docs/superpowers/specs/plugins-and-libraries.md` (the two table rows, LIB-49)
- Test: `tests/test_config.py`, `tests/test_marketplace.py`, `tests/test_plugins.py`

**Interfaces:**
- Produces: `PluginConfig.allow_cross_marketplace_dependencies_on: list[str]`,
  `MarketplaceConfig.allow_cross_marketplace_dependencies_on: list[str]`, and
  `Plugin.allows: tuple[str, ...]`, which Task 2 reads.

**Seams:**
- `Config.model_validate`: the load's refusals and defaults. Catches an unknown name let through,
  the alias not read, the own name refused.
- `plugin_from_config` and `read_marketplace` (through `test_marketplace.read_at`): what a built
  `Plugin` carries. Catches a builder that drops the allowance, or one that reads it off the
  catalogue.

- [ ] **Step 1: Tests at the load.** In `tests/test_config.py`:
  - `test_an_allowance_defaults_to_none`: a marketplace and a plugin without the key have `[]`.
  - `test_an_allowance_names_declared_marketplaces`: `{"name": "m", …,
    "allowCrossMarketplaceDependenciesOn": ["n"]}` beside a marketplace `n` loads, and so does one
    listing `m` itself; the plugin's key the same.
  - `test_an_allowance_naming_no_marketplace_is_refused`: parametrised over a marketplace and a
    declared plugin naming `ghost`, `ValueError` with LIB-49's message, `declared marketplaces: m, n`.
- [ ] **Step 2: Tests at the builders.**
  - `tests/test_plugins.py::test_a_declared_plugin_carries_its_allowance`: `plugin_from_config`
    gives `allows == ("m",)`.
  - `tests/test_marketplace.py::test_an_entry_carries_its_marketplaces_allowance_alone`: `read_at`
    with a `MarketplaceConfig` allowing `("n",)` gives every entry `allows == ("n",)`; a catalogue
    and an entry that each carry their own `allowCrossMarketplaceDependenciesOn: ["x"]` change
    nothing (LIB-49). `read_at` grows an `allows=()` keyword for it.
  - `test_with_manifest_keeps_the_allowance`, beside the `with_manifest` tests: a plugin with a
    `plugin.json` keeps `allows`.
- [ ] **Step 3: Run them, see them fail.** `pytest tests/test_config.py tests/test_plugins.py
  tests/test_marketplace.py -k allowance` fails on the missing field.
- [ ] **Step 4: Build it.** The two fields, the LIB-49 check over every marketplace's and every
  declared plugin's list beside LIB-3's, `Plugin.allows` with its comment (whose allowance it is,
  LIB-46), and the two builders. Regenerate `config.schema.json`. Inside `wiki/`, make the
  `issue-197` branch from b2d4a14, regenerate `wiki/Configuration.md` and commit it there, so the
  superproject records the pointer.
- [ ] **Step 5: Take *(proposed)* off** the two table rows and LIB-49.
- [ ] **Step 6: Run the checks** in Global Constraints; all pass, `tests/test_schema.py` and
  `tests/test_wiki.py` included.

### Task 2: A crossing is refused unless allowed, at every step, and met when held anyway

Makes true LIB-45 to LIB-48 and LIB-36's new clause, and takes their *(proposed)* off.

**Files:**
- Modify: `kubed/mcp_kb/catalogue/dependencies.py` (`_resolve`, `_pull`, the module docstring:
  LIB-45 to LIB-48)
- Modify: `kubed/mcp_kb/catalogue/snapshot.py` (`Pick`'s and the library entry's docstrings,
  lines 81-83 and 673-675: `unresolved` also holds a dependency refused by LIB-47)
- Modify: `kubed/mcp_kb/spec/builder.py:383-387`, the `unresolved` description: "each dependency
  that names no plugin a declared marketplace or plugin answers to, or that crosses marketplaces
  without being allowed"; regenerate `wiki/Endpoints.md` from it, on the wiki's `issue-197` branch
- Modify: `AGENTS.md` (the `dependencies.py` layout row: "LIB-34 to LIB-38, LIB-45 to LIB-48")
- Modify: `docs/superpowers/specs/plugins-and-libraries.md` (LIB-36's clause, LIB-45 to LIB-48)
- Test: `tests/test_dependencies.py`

**Interfaces:**
- Consumes: `Plugin.allows` (Task 1).
- Produces: nothing new; `pull_dependencies(picks, plugins, marketplaces) -> list[Pick]` keeps its
  signature.

**Seams:**
- `pull_dependencies`, with `fake_plugin(..., allows=...)`: the rule itself. Catches a crossing let
  through, a reason that leaks a listing, a chain checked against its root's allowance, a met
  dependency that still shows, and an answer that depends on order.
- `KnowledgeBase(config, cache)` with `_recording` and `_health` on the `talent` fixture, with a
  second `file://` marketplace: what is fetched and what `/health` says. Catches a refused target
  fetched or served, and the allowance lost between the config and the pull.

- [ ] **Step 1: Give the four existing crossing tests an allowance.** In
  `tests/test_dependencies.py`, `_plugin` grows a last parameter `allows=()`, passed to
  `fake_plugin`, so an `_index` spec takes it as a fourth element; the askers of
  `test_a_marketplace_is_named_by_its_configured_or_its_catalogue_name`,
  `test_a_configured_name_never_answers_for_another_catalogue`,
  `test_two_catalogues_sharing_a_name_answer_in_marketplace_order` and
  `test_each_unresolved_reason` (its `e@m`, allowing `broken` and `ok`) allow the marketplaces they
  name. Their assertions do not change.
- [ ] **Step 2: Unit tests at `pull_dependencies`.**
  - `test_a_crossing_needs_an_allowance`: `a@m` needing `x@n`. Without one, `plugins == ("a@m",)`,
    `dependencies == {}`, `unresolved == ({"plugin": "a@m", "dependency": "x@n", "reason":
    "marketplace m does not allow dependencies on n"},)`. With `allows=("n",)`, `x@n` is pulled in.
  - `test_a_pulled_in_plugin_asks_as_itself`: `a@m` (allows `n`) needing `x@n`, `x@n` (allows
    nothing) needing `y@o`: `x@n` pulled in, `y@o` not, one row from `x@n` naming `n` and `o`.
    With `n` allowing `o` too, `y@o` is pulled in.
  - `test_a_refused_dependency_is_met_by_an_own_pick`: picks `a@m`, `x@n`; `a@m` needs `x@n` and
    allows nothing: no row, `dependencies == {}`, `x@n` in its picked place.
  - `test_a_refused_dependency_is_met_by_a_pull_found_after_it` and
    `…_found_before_it`: `a@m` needs `x@n` refused, and an allowed path (`b@m` allowing `n`)
    brings `x@n`; order the picks both ways. No row either way, `dependencies == {"x@n":
    ("b@m",)}`.
  - `test_a_declared_plugin_crosses_with_its_own_allowance`: declared `kit` needing `x@n`:
    refused with `plugin kit does not allow dependencies on n`; with `allows=("n",)`, pulled in.
    Its bare-name dependency on a declared plugin needs none.
  - `test_a_pulled_in_declared_plugin_asks_with_its_own_declaration`: declared `kit` (allows `n`)
    needs `core`, declared `core` (allows nothing) needs `x@n`: `core` pulled in, `x@n` refused
    with `plugin core does not allow dependencies on n` (LIB-46).
  - `test_meeting_is_decided_per_library`: two picks over one index, `lib1` picking `a@m` and
    `x@n`, `lib2` picking `a@m` alone, `a@m` needing `x@n` unallowed: no row in `lib1`, LIB-47's
    row in `lib2`.
  - `test_the_allowance_reads_the_configured_name_whatever_the_dependency_used`: `n`'s catalogue
    is called `talent-show`; `a@m` needing `x@talent-show` is refused naming `n`, and allowed by
    `allows=("n",)`.
  - `test_a_refusal_says_nothing_of_the_marketplace`: `a@m` needing `y@broken` (state `error`) and
    `z@ok` (lists no `z`), allowing neither: both rows carry LIB-47's reason.
  - `test_an_allowance_naming_its_own_marketplace_changes_nothing`: `a@m` allowing `("m",)` needing
    `b` and `x@n`: `b@m` pulled in, `x@n` refused, as without it.
- [ ] **Step 3: Integration tests through `KnowledgeBase`.** A second `file://` marketplace `far`
  beside `ts`, whose one entry, `modeling`, is on the repository at `tmp_path / "modeling"` (a
  `url` source, as `_away` writes one), so its fetch is `lab://modeling` and not the marketplace's
  own; `ts` no longer lists `modeling`, and drawio's manifest needs `modeling@far`:
  - `test_a_refused_dependency_is_never_fetched`: without an allowance, `_recording` holds no
    `lab://modeling`, `modeling@far` is `listed`, no `skill://diagrams/modeling/…` is listed, and
    `/health`'s `libraries.diagrams.unresolved` is LIB-47's row naming `ts` and `far`;
    `kb.refresh(force=True)` rebuilds no `lab://modeling` either.
  - `test_an_allowed_dependency_resolves_as_before`: with `ts` allowing `far`, `modeling@far` is
    served at `skill://diagrams/modeling/…` and listed under `dependencies`.
- [ ] **Step 4: Run them, see them fail** for the missing check: `pytest tests/test_dependencies.py`.
- [ ] **Step 5: Build it** in `dependencies.py` as the Decisions say, and rewrite its docstring.
  Update the two `snapshot.py` docstrings, `builder.py`'s description (then
  `python scripts/generate_wiki.py`, and commit `wiki/Endpoints.md` on the wiki's `issue-197`
  branch) and `AGENTS.md`'s row.
- [ ] **Step 6: Take *(proposed)* off** LIB-36's clause and LIB-45 to LIB-48.
- [ ] **Step 7: Run the checks** in Global Constraints; all pass, `tests/test_boundaries.py`
  included.

### Task 3: The wiki and the changelog

Says what Tasks 1 and 2 built, and where the key is stricter than Claude Code's (D2, D11).

**Files:**
- Modify: `wiki/Libraries.md` "Dependencies" (on the wiki's `issue-197` branch)
- Modify: `wiki/Operations.md`, the `unresolved` bullet
- Modify: `CHANGELOG.md`, `[Unreleased]`

**Seams:** none. Docs only; `tests/test_wiki.py` and `generate_wiki.py --check` already cover the
generated pages and shadowing, and the suite covers the behaviour.

- [ ] **Step 1: `Libraries.md`.** In "Dependencies": the example grows a second marketplace and
  `allowCrossMarketplaceDependenciesOn` on `ts`; the bare-name bullet keeps what it says, and a new
  one says that a dependency on another marketplace is served only when the depending marketplace
  (or a declared plugin's own declaration) lists it, that each plugin pulled in is checked against
  its own marketplace's list, and that a plugin the library holds anyway is served. Say where this
  is stricter than Claude Code, which reads only the first marketplace's list and also reads it from
  the catalogue, and that kb reads only the config's. Replace the last bullet ("A dependency may
  name any marketplace you declared …"): a client pinned to a library sees only what the config
  allowed. Link to the spec's IDs, never copy them.
- [ ] **Step 2: `Operations.md`.** The `unresolved` bullet adds the refused case: its reason names
  the two marketplaces (or the plugin), and the fix is the allowance, or picking the plugin.
- [ ] **Step 3: `CHANGELOG.md`.** Under `[Unreleased]`, a `### Changed` heading and one line:
  `- **BREAKING:** a dependency on another marketplace's plugin is served only when the depending
  marketplace, or declared plugin, lists that marketplace under \`allowCrossMarketplaceDependenciesOn\`.`
- [ ] **Step 4: Commit the wiki edits** on the wiki's `issue-197` branch (Task 1 made it), inside
  `wiki/`, so the superproject records the pointer.
- [ ] **Step 5: Run the checks** in Global Constraints; all pass.
