# One marketplace lists everything, and libraries only choose: epic plan

> **History.** Proposed for the epic #190, on its branch `issue-190`. The design is #189's and
> #173's, as Dr K settled them on those issues, read against `main` after #172 merged. #173's
> rulings hold, except that a dependency now resolves in a marketplace, not in "a configured
> marketplace library". #179, which #173 waited for, merged on 2026-12-23; in the assembly it only
> collects each tree's renames in `_assemble`. Dr K approved the plan and settled its three
> questions (D10 to D12). Each sub-issue wrote its own step plan; this one holds the decisions and
> the order. **Shipped** on `issue-190`: wave 1 in PR #193 (#189,
> [plan](2026-12-26-marketplaces-top-level.md)), wave 2 in PR #194 (#192,
> [plan](2026-12-26-fetch-only-held-plugins.md)) and wave 3 in PR #195 (#173,
> [plan](2026-12-26-library-dependencies.md)). Every row this plan proposed is true of the code, and the
> spec carries no *(proposed)* mark. Still open outside this repository: kubed-io/talent-show#72.

**Goal:** every plugin is listed in a marketplace, and a kb config only says which library serves
what. A library that names one plugin serves it and all it needs, third-party skills included, and
nothing no library picks is downloaded.

**Spec:** the *(proposed)* rows in
[plugins-and-libraries.md](../specs/plugins-and-libraries.md),
[config-and-sources.md](../specs/config-and-sources.md),
[http-and-tools.md](../specs/http-and-tools.md) and [skills.md](../specs/skills.md), listed per
wave below.

## Decisions

- **D1. Marketplaces are an index (Dr K, #189).** A top-level `marketplaces:` list fills the set of
  plugins kb knows (LIB-39). A library only picks: by `marketplace`, `plugins` and
  `pluginSelector` (LIB-2). A library's `source` goes, with no alias kept, and a config that still
  has one is refused with a message that says where it moved (LIB-3).
- **D2. `library: true` is shorthand (#189).** It is a library `{name: m, marketplace: m}` with
  every other key at its default, so it serves what a library with `source` serves today, at the
  same addresses (LIB-40, SKL-59). A library that sets a `description`, `notes`, `categories` or
  `listSkills: false`, or `resolveDependencies: false`, is written out under `libraries:` with
  `marketplace: m`, which keeps the same addresses too. A marketplace named `mcp-kb` cannot be
  `library: true`, as no library may have that name. My calls: these libraries come after `libraries:`, in `marketplaces:` order, so a
  library somebody wrote out keeps its place in front of the listing cap (SKL-64); and a library
  whose marketplace cannot be read says so in its own `error` (LIB-12).
- **D3. Ids name the marketplace (#189).** An entry's id is `<entry>@<marketplace>` (LIB-13), as
  in Claude Code. A `plugins` item's marketplace is checked at load; whether that marketplace lists
  the entry is checked once it is read (LIB-3, LIB-6).
- **D4. A marketplace's own source comes first (#189).** An entry on another repository is fetched
  through its marketplace's source when that source fits the host, else through the first declared
  one, as now (LIB-44). This is what lets a private marketplace name another private repository.
- **D5. Fetch only what a library holds (#189).** A library holds what it picks and what it pulls
  in. Reading the marketplaces costs their own fetches. Libraries pick from the index, and only what
  some library holds is fetched and harvested (LIB-42). A plugin no library holds shows on `/health`
  as `listed` (HTTP-52), and a broken address on one goes unseen until a library holds it.
- **D6. Selectors read the index (#189).** A selector matches the declaration's or the entry's
  `category`, `tags` and `keywords`, and never a `plugin.json`'s `keywords` (LIB-43, PLG-17).
  Whoever lists a plugin tags it there. A tag scope and `/health` read the same labels (D11).
- **D7. Dependencies, as #173 settled them.** On by default, `resolveDependencies: false` per
  library (LIB-38). Own picks first, then dependencies, transitively and once each (LIB-34). A bare
  name resolves in the declaring plugin's marketplace, `name@m` in the marketplace `m` (LIB-35).
  kb never adds a marketplace or a source for one, and an unresolved one is reported, not fatal
  (LIB-36). A pulled-in plugin is never the main plugin, and `/health` shows who asked for it
  (LIB-37). Version ranges are ignored (PLG-28). My calls: a plugin that conflicts still brings
  its dependencies, and one that fails brings its entry's alone (LIB-34). Changelog: Added, a
  library serves what its plugins depend on; Changed, an existing library may now serve plugins it
  did not list.
- **D8. A marketplace reports itself.** Its error and its skipped entries move from the library to
  a `marketplaces` map on `/health` (LIB-12, LIB-20, HTTP-51). A library whose `marketplace`
  cannot be read says so in one line of its own `error`, and serves the rest of what it holds; a
  `plugins` item from that marketplace gets LIB-6's error.
- **D10. The configured name (Dr K).** kb names a marketplace by its configured `name`; a
  dependency may name it by that or by its catalogue's `name`, and a difference shows on `/health`
  (LIB-41, LIB-35, HTTP-51).
- **D11. One label set (Dr K).** A plugin's labels are its declaration's or its entry's, for a
  selector, a tag scope and `/health` alike; a `plugin.json`'s `keywords` count for nothing
  (PLG-17, SCP-14). No deployment scopes by tag, and talent-show's entries carry their own
  keywords. Changelog, under Changed: a `plugin.json`'s `keywords` no longer tag a plugin for
  `?tag=` or a selector; tag the plugin where it is listed.
- **D12. No alias for a moved address (Dr K).** kb serves each skill at its one address (SKL-9,
  SKL-33). An address stays where it is when talent-show keeps the author's entry name and the
  library keeps its name (SKL-10, SKL-59); where one moves anyway, the changelog says so, and a
  link written as `<plugin>:<skill>` follows by itself (SKL-55).
- **D9. Dependencies go one way, by convention.** A private plugin may depend on a public one. kb
  checks nothing about the direction: a dependency on a marketplace a deployment does not declare is
  unresolved there, like any other (LIB-36).

## Waves

Each sub-issue leaves the epic's branch working, with its own tests, spec rows, wiki and changelog
lines. All three change `server.py::_assemble` and `catalogue/snapshot.py::assemble_libraries`, so
they go one after the other.

### Wave 1: #189, marketplaces as a top-level item

Makes true: CFG-4, CFG-6, SRC-4, SRC-36, LIB-1 (`source` goes, `marketplace` comes), LIB-2 (all
but its dependency clause), LIB-3, LIB-5, LIB-6, LIB-10, LIB-12, LIB-13 (the id), LIB-15, LIB-20,
LIB-23, LIB-39, LIB-40, LIB-41, LIB-44, SKL-59 (the `marketplace` wording), HTTP-8, HTTP-9 and
HTTP-51 (the marketplace map).

- `config.py`: `MarketplaceConfig`, `Config.marketplaces`, `LibraryConfig.marketplace`, the load
  checks, `config_hash` with `marketplaces`. `config.schema.json` and the generated wiki pages
  regenerated.
- `plugins/__init__.py::marketplace_fetches` and `plugins/marketplace.py` keyed by marketplace;
  `_declared` and `_under` try the marketplace's own source first.
- `assemble_libraries` picks by `marketplace`; `main_plugin` and the description read that
  marketplace's entry count and description.
- `health.py` and `spec/builder.py`: `MarketplaceStatus`; `PluginStatus`'s description names
  `<entry>@<marketplace>`.
- `examples/config.yaml` declares its four marketplaces under `marketplaces:`, and keeps its four
  libraries written out with `marketplace:`, since each sets keys of its own (D2, LIB-40); the
  wiki pages that describe a library's `source` (Libraries, Plugins, Sources, Config-File,
  How-It-Works, Home, Operations, Skills, and `notes/Configuration.notes.md`) follow, and so does
  AGENTS.md (the `config.py` and `examples/config.yaml` layout rows, and the `/health` paragraph's
  `<entry>@<library>` and its maps); the changelog says how to move a library's `source`.
- Leaves working: every listed plugin is still fetched and harvested, as today. LIB-4's phase
  order and the selector's labels are wave 2's.
- Overtakes: #189 is this sub-issue, wave 1 alone: its body's "fetches only the plugins a library
  picks", "a selector matches what the index holds" and the "listed, not loaded" done-when are wave
  2's (Dr K).

### Wave 2: Fetch only the plugins a library holds

Makes true: LIB-4 (pick, then fetch), LIB-9, LIB-42, LIB-43, PLG-17, SCP-14, SCP-33, SRC-48,
HTTP-9 (a plugin's keywords), HTTP-12, HTTP-14, HTTP-52. SCP-27 and AGT-15 read SCP-14's tags, so
the change reaches prompts and agents too; its tests cover a prompt and an agent scoped by tag.

- `server.py::_assemble` picks from the index before any plugin fetch, and builds and harvests
  only the picks; `KnowledgeBase.fetches` lists only this generation's fetches.
- `snapshot.with_manifest` no longer merges the manifest's `keywords` into the labels, so
  `select`, the scopes and `/health` read the index's; the changelog line of D11.
- `/health`: `status: listed`.
- Leaves working: dependencies are not followed yet; a library still needs every plugin listed.
- Needs merged first: #189. Its spec may be written as soon as it is filed; its plan waits until
  #189 has merged, since both change the same assembly (Dr K).

### Wave 3: #173, a library pulls in the plugins its plugins depend on

Makes true: PLG-14, PLG-28, LIB-1 (`resolveDependencies`), LIB-2 (its dependency clause), LIB-4
(its dependency clause), LIB-13 (`dependencies`), LIB-19's new row, LIB-34 to LIB-38, SKL-59 (the
dependency clause), HTTP-51 (the library's `dependencies` and `unresolved`).

- `plugins/manifest.py` and `plugins/marketplace.py` read `dependencies`; `Plugin` carries them.
- `_assemble` follows them one step at a time: a dependency's fetch is built when it is pulled in,
  and its own manifest may name more.
- `Catalogue.qualified_names` reads the resolved list already, so `modeling:<skill>` names resolve
  in a drawio library with no change to #172's code.
- Needs merged first: wave 2. #173's notes predate #189; its agent rebuilds them from these rows.
- Overtakes: #173 is this sub-issue.

### Outside this repository

kubed-io/talent-show#72 lists the third-party plugins in talent-show's marketplace, pinned, each
with a `category` and `tags`. No agent works in talent-show yet, so it is Dr K's. Its entries can
be written at any time; kb reads them once wave 1 has merged and a deployment declares
talent-show under `marketplaces:`. Nothing here waits for it.

## Questions for Dr K

None open.

## Other open issues

- #88 (kb's bundles) is out of scope. A bundle is a library, so it reads the resolved libraries
  and needs nothing of this epic.
- #185 (rules on `/health`) changes `health.py` and `spec/builder.py` too; whichever lands second
  merges the other's schema.
- #182 (ruff format) touches most files. It comes after this epic is in `main` (Dr K).

## Log

- 2026-12-26: plan and spec rows written, checked by a docs-editor and corrected; three questions
  to Dr K, and wave 2 proposed as its own sub-issue.
- 2026-12-26: Dr K took all three recommendations (D10 to D12), kept the other calls, and filed
  wave 2. LIB-41's and PLG-17's `Unsettled:` lines are gone; SCP-14 is marked. #189 starts next.
- 2026-12-26: #189's spec and plan approved (its plan:
  `2026-12-26-marketplaces-top-level.md`, seven tasks; it adds a row on its branch for a
  marketplace's error, logged once). Wave 1's example-config line corrected to follow D2. #192's
  spec is ready; its approval waits until #189 has merged.
- 2026-12-26: #193 merged (wave 1). #192's spec, plan and PR #194 approved and merged (wave 2);
  LIB-42's and LIB-4's pull-in sentences stayed marked for #173.
- 2026-12-26: #173's spec, plan and PR #195 approved (wave 3). PLG-28 states the names-only rule
  and PLG-26 names its note. A refused fetch of a pulled-in plugin at boot exits, as SRC-41 says
  of any fetch built at boot. Every sub-issue here has ended.
