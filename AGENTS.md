# AGENTS.md

Agent context for `mcp-kb`. Read this before working in this repo.

An MCP knowledge base: skills, prompts and agent material collected from git,
WebDAV and folders into one catalogue, served as MCP resources — or as tools,
for the clients that have none. The image bakes nothing; a source is a
dependency declared in a config file and read at container **start**, into a
cache volume.

## Read first

**What the system does is [the spec](docs/superpowers/specs/).** One file per
area, numbered requirements (`PRM-12`, `SCP-3`), each one true of the code or
marked *(proposed)*. This file is the operating manual — the rules and
invariants you must not break while changing it.

**How it got that way is [the history](docs/superpowers/plans/):** dated designs
and plans, each headed with what shipped and what has since been overtaken.
Read them for *why*, never for what is true now. Older still is the frozen
[saga](docs/saga/); code comments citing `§C1.n` point into its Chapter 1.

**When behaviour changes**, the spec changes in the same pull request. Add,
reword or mark the requirements it touches, keep IDs stable and never reuse one.
A design brainstormed with superpowers goes to
`docs/superpowers/plans/YYYY-MM-DD-<topic>-design.md` beside its plan, not under
`specs/`, and what it proposes enters the spec as *(proposed)* requirements.
The issue agents follow the same rules on the issue's branch (`issue-<N>`).
The Renovate agent (`agent-renovate.yml`) follows up Renovate's pull requests. There is
no README `## Upgrading` table here: the pins are `pyproject.toml`'s dependencies, the
Dockerfile's base images and `PY_VERSION`, and the workflows' `uses:` lines. Its check
is the lint and the unit suite, not `kubectl build`.

Three other places, and none of them overlaps this file:

- **[The wiki](https://github.com/kubed-io/mcp-kb/wiki)** is the manual — how to
  connect a client, declare a source, deploy it, read `/health`. It is a
  submodule at `wiki/`, and three of its pages are generated from the live code.
- **[CONTRIBUTING.md](CONTRIBUTING.md)** is the loop: setup, what CI runs, how
  the changelog is written, what is generated and what is not.
- **[README.md](README.md)** advertises. It links into the wiki and explains
  nothing.

This repo ships **an image and a Python distribution, and nothing else.** There
are no Kubernetes manifests here and no `deploy/`: a deployment is the
installer's, against whatever image tag it chooses.

## Layout

| Path | What it is |
| --- | --- |
| `kubed/mcp_kb/server.py` | `KnowledgeBase`: cold start, the refresh loop, which snapshot is current. No FastMCP, no tool bodies |
| `kubed/mcp_kb/app.py` | `create_app` — the composition root: the `QuickMCP` (kubed-mcp) over a `KnowledgeBase`, its `ServedTrees` loader, its container's `KnowledgeBase` singleton and `Catalogue` transient, `SkillServing`, and every `register(...)` |
| `kubed/mcp_kb/main.py` | the `mcp-kb` console script: the `serve`/`schema` word, `--help` read off the schema, the `CONFIG` guard, and the run. It parses no item itself |
| `kubed/mcp_kb/routes.py` | the plain-HTTP surface kb owns: `/reindex`, a `mcp.route` kubed-mcp checks whenever sign-in is set, and its own `/openapi.yaml`, a `custom_route` it never checks (kubed-mcp serves `/health`, `/started` and `/ready`, and answers `/openapi.yaml` with its own document only with `server.openapi` on, when kb registers none) |
| `kubed/mcp_kb/health.py` | `report()`, the catalogue report, and `CatalogueHealth`, the component that serves it under `components.catalogue` on `/health`. It has no `ready()`: the first snapshot is built before the server exists |
| `kubed/mcp_kb/config.py` | the config's sections and `load` — the root `Config` and its `SourceConfig`, `MarketplaceConfig`, `PluginConfig`, `LibraryConfig`, `Selector` and `BasicAuth`, and `Config.served_libraries`, the libraries written out then one per `library: true` marketplace, which every reader of the resolved libraries reads; `Server` and `Telemetry`, kubed-mcp's `server` and `telemetry` sections with kb's defaults and guard; `SECTIONS`; `components()`, a fresh `TokenAuth`, `OidcAuth` and `CatalogueHealth` for each load, the first two bringing kubed-mcp's `auth` and `oidc` sections; `load()`, which hands `SECTIONS` and `components()` to kubed-mcp's `load_config` and refuses a `transport` other than `stdio` or `http`, and `schema()`, which composes `SECTIONS` with the sections `components()` brings |
| `kubed/mcp_kb/plugins/` | what the config declares and a marketplace publishes, resolved |
| ⤷ `address.py` | `<source>://<path>[//<subdir>][?ref=]` — `Address`, and the fetch key that makes two plugins one clone |
| ⤷ `__init__.py` | `Fetch`, `Globs`, `Plugin`, and the resolution of a declared plugin. Imports no FastMCP |
| ⤷ `marketplace.py` | somebody else's `marketplace.json`, read as plugins of ours — which entry sources are honoured, and why the rest are skipped |
| ⤷ `manifest.py` | a plugin's own `plugin.json`: the components it says it ships |
| ⤷ `select.py` | `pluginSelector` and `?tag=` — the comma rule, in one place |
| `kubed/mcp_kb/catalogue/` | what is served, and how it is found, addressed and persisted |
| ⤷ `harvest.py` | what counts as a skill (`skill_dirs`, the folders Claude Code and kubed-mcp read), a prompt or a library file, a plugin's rule files (`rule_files`), and a plugin's globs for the prompts and library files |
| ⤷ `skills.py` | the domain — `Skill`, `SkillIndex`, and the scoping rules. Imports no FastMCP |
| ⤷ `conform.py` | what kb corrects in a third-party `SKILL.md` it exports — `name_for`, `served_folder`, `correct`, `tree`, `REVISION` — and the naming rule. Imports no FastMCP |
| ⤷ `uris.py` | the `skill://` address space — `Catalogue`, the grammar |
| ⤷ `agents.py` | `ServedAgent`, what the plugin layer serves of one agent file. Imports no FastMCP |
| ⤷ `rules.py` | `ServedRule`, what kb records of a rule the plugin layer serves. Imports no FastMCP |
| ⤷ `prompts/` | `FilePrompt`, `parse_prompt` (from text, never from disk), `dialect_of`, the dialect seam, rendering — no FastMCP |
| ⤷⤷ `detect.py` | which dialect a file is, strongest signal first |
| ⤷⤷ `mcpkb.py`, `claude.py`, `copilot.py` | one module per dialect: `parse` into `Parsed`, `substitute` back out |
| ⤷ `placeholders.py` | the two `${CLAUDE_*}` placeholders this server is the authority on |
| ⤷ `instructions.py` | `build_instructions` — the server `instructions` for a scope, mode and Via mode, as text, with INS-24's cut line from the skill count. Imports no FastMCP |
| ⤷ `index.py` | `Index`, `FetchRecord`: the on-disk `index.json`, the fetch records a cold start keeps |
| ⤷ `snapshot.py` | `Snapshot`, `Harvest`, `build_snapshot`: the immutable view every request reads, and the in-memory harvest it is built from; `pick_libraries`, each library's picks off the index before anything is fetched, and `held`, the plugins the libraries hold (LIB-42); `MarketplaceState`, one configured marketplace as a generation read it, and `marketplace_named`, which marketplace a name answers to |
| ⤷ `dependencies.py` | which plugins a library pulls in, and why one did not resolve (LIB-34 to LIB-38, LIB-45 to LIB-48). Imports no FastMCP |
| ⤷ `refresh.py` | when a fetch is due to be looked at again, bounded to the shortest configured interval, and what a failure does to the last good one |
| `kubed/mcp_kb/sources/` | where bytes come from, one `Fetch` at a time — a loader per source in `__init__.py`, over `file.py`, `git.py`, `webdav.py`, the shared per-version `export.py`, `errors.py`, and `live.py`, because revalidation is a source concern; and `ServedTrees`, the one loader kubed-mcp is handed, which answers a plugin's address with the tree kb is serving for it and never fetches |
| `kubed/mcp_kb/mcp/` | what an agent sees |
| ⤷ `skills.py` | `SkillServing` — the skills, agents, prompts and rules, served by kubed-mcp's plugin layer: `publish` adds every plugin with a skill, an agent, a prompt or a rule file to a plugin set each generation, its `commands` exactly kb's prompt files (`entry_for`), `view` is kb's scope, `rewrite` its one rewriter (a skill's Markdown files, and an agent's, a command's and a rule's body), `read_command` kb's dialect reader, `agent_meta` adds kb's `_meta` key, the parity guard narrows the catalogue to what is served, and the live re-read; `QuietSelection`, the log filter that drops the layer's own line for each skip kb reports, for a file kb left out, and its note that an upstream skill path kb translated is no folder |
| ⤷ `resources.py` | the resources, which are the interface, and the middleware — `NameTheFileToRead`, `LabelKbReads` |
| ⤷ `tools.py`, `prompts.py` | `prompts.py` `MCPFilePrompt` and `adapt`, the `Prompt` kb's reader hands the plugin layer; `tools.py` names kubed-mcp's resource pair (DLV-6) and the delivery inputs for the wiki, and defines no tool |
| ⤷ `request.py`, `scope.py` | what the current request says about itself, and the `Scope` it becomes |
| ⤷ `instructions.py` | `ScopedInstructions`: the `instructions` hook kubed-mcp calls with each `initialize` and `server/discover` request's resolution, and with each `tools/list` of a `gemini-web` client for `read_resource`'s description (DLV-26), passing its Via on, and kubed-mcp's skill count (`Resolved.skills`) for INS-24's cut line, and never fails a handshake: a failure is logged, credentials masked, and answered with the mode's footer |
| ⤷ `announce.py` | `AnnounceChanges` — telling a session its listing moved |
| ⤷ `pins.py` | `RefuseEmptyScope` — a scope that names nothing fails every request, saying what there is |
| `kubed/mcp_kb/spec/` | `builder.py`, the OpenAPI document for the HTTP surface |
| `scripts/` | `generate_openapi.py` and `generate_wiki.py`; `measure_finding.py`, the finding measure, with its tasks and baseline in `finding/`; and, for the image build, `requirements.py` and `check_version.py`, its release-version check |
| `examples/config.yaml` | the worked config the image ships — four marketplaces, each picked by a library of its name, and one plugin of our own beside penpot's |
| `config.schema.json` | `Config.model_json_schema()`, committed so an editor can validate a config live |
| `wiki/` | the GitHub wiki, as a submodule |

## Where code goes

The split follows the layout proposed in `modelcontextprotocol/python-sdk#1681`:
**MCP wiring separate from tool implementations**, with pure logic factored out
of the handlers. FastMCP has no `APIRouter` equivalent (`PrefectHQ/fastmcp#948`
closed unanswered), so each module exposes a `register(...)` that `create_app` calls.
Mounting sub-servers is the other option and is wrong here: it namespaces tool
names with a prefix, and these names are the agent's API.

- **Adding a tool** → a module of its own in `mcp/` with a `register(...)`
  called from `create_app`, never `server.py` or `app.py`. kb registers none
  today: `list_resources` and `read_resource` are kubed-mcp's (DLV-6), and it
  refuses a tool of either name, so `mcp/tools.py` defines none. But think
  first: the tools are a *mirror* of the resources, and one that is not breaks
  the promise the whole design rests on — that a client which knows how to read
  MCP resources already knows how to drive this server.
- **Changing the URI grammar, or what a URI resolves to** → `catalogue/uris.py`.
  Resources and tools both project from `Catalogue`, so a change there lands on
  both at once, which is the point.
- **Adding an endpoint** → `routes.py`, and its response shape in `spec/`, or
  the published contract starts lying.
- **Changing what counts as a skill, a prompt or a library file** →
  `catalogue/harvest.py` for the rule, `catalogue/uris.py` for where it applies.
- **Correcting a third-party skill** → `catalogue/conform.py`, applied by
  `Exports.ensure` and WebDAV's `download`, never in the harvest or the
  rewriter: kubed-mcp parses a `SKILL.md` off disk when kb adds the plugin,
  before the rewriter runs. A change to what is corrected bumps
  `conform.REVISION`, which rebuilds every export at its next pass. A `file://`
  tree is never written, and its `.mcp-kb-corrections.json` is never read: it
  is an operator's folder, served in place. A folder `conform.tree` renames (SKL-68) is
  recorded in the export's `.mcp-kb-corrections.json`, and an upstream path
  reaches the served tree only through `export.served_path`: in `plugin_root`,
  `with_manifest`'s declared skills and the live pass. `export.folder_map` is
  the one reader of the record's renames, reached through `SourceLoader.moves` and the live
  pass; `FileLoader.moves` reads nothing.
  kubed-mcp reads `plugin.json` itself, so a translated skills path reaches it
  through the entry (`Plugin.moved_skills`), and `QuietSelection` drops its
  "is not a folder" note for one.
- **A new prompt dialect** → one module in `catalogue/prompts/` with a `NAME`, a
  `parse(meta, body) -> Parsed` and a `substitute(body, values)`, registered in
  `DIALECTS`, plus its signal in `detect.py` and its literal in
  `PluginConfig.dialect`. Never a branch inside an existing dialect: the seam is
  what keeps "read every dialect, publish one" true.
- **A new marketplace entry source form** → `plugins/marketplace.py::_where`,
  and it must resolve to a *declared* source. A catalogue does not get to
  introduce a host, because a host is where a credential and a refresh interval
  are configured. Of the declared sources that fit and that the marketplace
  may use (SRC-58), its own is tried first (LIB-44), so a private
  marketplace's entries on its host fetch with its credential once that source
  lists it under `allowMarketplaces`. An entry this server cannot install is
  skipped with a reason, never guessed at.
- **`plugin.json` parity** → `plugins/manifest.py`'s `Components` for what a
  manifest or an entry says a plugin ships, and `snapshot.with_manifest` for
  how the two merge, per kind. The rule is Claude Code's: a plugin means here
  what it means there.
- **A new backend** → a module in `sources/` taking a `Fetch`, its scheme in
  `config.BACKENDS`, and a `SourceLoader` for it in `sources/__init__.py`'s
  `LOADERS`. Everything above it
  sees a directory and nothing else, so nothing in `catalogue/` or `plugins/`
  should need a line.
- **Changing who may see one** → `catalogue/skills.py` for the rule,
  `catalogue/uris.py` for where it is applied. Every `Catalogue` method takes a
  `Scope`, so there is no method that can be called without deciding about it —
  a handler that reimplements that filter is how a pinned client ends up seeing
  another library. What the plugin layer serves is decided by the same
  `Scope.admits`, per plugin, in `SkillServing.view`.
- **Adding a prompt** → a file matching a plugin's `prompts:` globs, its
  manifest's `commands`, or the convention; exposed as `<library>_<name>`
  (PLG-25): the folders below a commands directory then the stem
  (`commands/db/migrate.md` is `<library>_db_migrate`), or else the file stem.
  No code. In this server's own dialect every placeholder must be a declared
  argument and a required argument cannot have a default; the server skips a
  file that breaks either rule, and `tests/test_prompts.py` serves a broken one
  to prove it. A plugin declared `skills: []` is never added to the plugin
  layer, so it serves no prompt either (LIB-33).
- **A library referencing files outside its skills** → a plugin's `files:`.
  They are served at `skill://<library>/<path>` and listed under `_files.md`,
  never indexed as skills. A citation that misses inside a skill is tried once
  against the plugin root, which is that fallback's ceiling — nothing is
  rewritten and a file the skill has always wins. The fallback reads
  through `resources/read` alone. Its file is in no entry, so a host that verifies a skill
  against its entry refuses it (SKL-30). Do not list it in an entry by any workaround.
- **A `<plugin>:<name>` name in served text** → `catalogue/names.py`, resolved
  through `Catalogue.qualified_names`. It is rewritten to an address, never to a
  name, because a client picks its own names for kb's skills. A skill of the name
  answers first, then a prompt whose file stem it is, at the `prompt://` address
  `SkillServing._prompts_of` records (`FilePrompt.uri`). A deep name,
  `<plugin>:<skill>/<path>`, is the address of that skill's file when it is one (SKL-55).
  A command typed with its `/` and bare words are left alone.
- **A new config item** → a field of a section in `config.py`, with its `env`
  and `arg` written out on kubed-mcp's `Field` (imported as `Item`), never
  derived. The file, its env var and its flag then all set it, and `--help`, the
  schema and the wiki read it off the schema. kubed-mcp's loader reads the
  environment for every item; `main.py` loads, and reads `os.environ` for the
  `CONFIG` guard alone. No other kb code reads it: a source's credential is one
  of kubed-mcp's references (`env://NAME`, `file://PATH`), read through
  `BasicAuth.pair()` at each connect and never in a validator, where a read
  would fail the load for a reference that may be missing (CFG-27).
- **A telemetry setting** → kubed-io/quick-mcp's `TelemetrySettings`, never a
  field of kb's. `Telemetry` subclasses kubed-mcp's section for kb's `profiles`
  guard alone, `QuickMCP` reads it off the loaded config, and `config_hash`
  reads the four lists alone, so it changes nothing served.
  Metrics are pushed over OTLP, or scraped from the exporter's own port with
  `OTEL_METRICS_EXPORTER=prometheus` and `OTEL_EXPORTER_PROMETHEUS_HOST=0.0.0.0`
  for a scrape from another pod. The server adds no metrics route. Only the
  image installs the `telemetry` extra.
  The image sets `SERVICE_REPOSITORY` and `SERVICE_GIT_REF` after its last `RUN`, from the bake's
  `GIT_SHA`. `.pyroscope.yaml` is generated in the image by
  `python -m kubed.mcp.pyroscope --write kubed-mcp-kb`, never edited. It goes stale with a
  kubed-mcp, FastMCP or Python bump, and `image.yml` only warns when it does.
- **Anything that changes what the catalogue holds** goes through
  `KnowledgeBase.refresh` and produces a new `Snapshot`; never mutate one. The
  one other swap is `KnowledgeBase.renarrowed`: after a live re-read,
  `SkillServing` swaps in the same generation narrowed again, and only while the
  snapshot it narrowed is still the one served. What is fetched and harvested
  is `held`'s answer (LIB-42), and nothing else computes it.

`catalogue/` and `plugins/` import no FastMCP, deliberately: both are testable
without an MCP client, `tests/test_skills.py` and `tests/test_uris.py` exercise
the scoping rules directly rather than only through a tool call, and
`tests/test_boundaries.py` fails if either package grows the import.

Where FastMCP is used, it arrives through `kubed-mcp`'s facade: kb imports
`kubed.mcp`, `kubed.mcp.protocol`, `kubed.mcp.request`, `kubed.mcp.plugins` (the
plugin set, its view and its rewriter's `Site`), `kubed.mcp.skills`,
`kubed.mcp.agents` (its `parse_agent`, imported by `mcp/skills.py` alone),
`kubed.mcp.gateway`, `kubed.mcp.delivery` (its `Resolved`, for the `mcp.instructions` hook), and `kubed.mcp.auth` (its `TokenAuth` and `OidcAuth`, imported by `config.py` alone), never `fastmcp`, `mcp` or `mcp_types` directly.
`config.py` takes `Component`, `ConfigError` (as `ReadFailed`), `Field` (as `Item`), `config`,
`config_schema`, `load_config`, `LoadedConfig`, `ServerSettings` and `TelemetrySettings` from `kubed.mcp`, never
`kubed.mcp._config` or `kubed.mcp._builtins`. `kubed-mcp` owns the FastMCP pin, so
`pyproject.toml` declares none. A name the facade lacks is added there, in
kubed-io/quick-mcp, not imported around it; `mcp.server` is the FastMCP instance,
for what `QuickMCP` does not pass through (a transform, a custom route).

## The surface, and why the tools are a mirror

Resources are the interface. The tools mirror them and nothing else:
`list_resources()` returns the rows `resources/list` returns and
`read_resource(uri)` takes the URI `resources/read` takes. The pair is
kubed-mcp's (DLV-6), over every resource the server has, so kb defines neither
tool and may not (DLV-7), and the server has no other. A prompt's file is a
resource too: a tools-only client reads it at `prompt://` once
`Kb-Listed: prompts` lists it. An agent that can drive MCP resources can drive
this server without learning anything.

Progressive disclosure lives in the address space, so adding a library adds
no tools:

| call | returns | cost |
| --- | --- | --- |
| list | one `SKILL.md` per skill in scope, plus `_files.md` | grows with the catalogue, up to the max (100 by default) |
| read `skill://grafana/grafana-lgtm/_index.md` | that folder's skills, as URIs | ~4k chars |
| read `skill://grafana/grafana-lgtm/loki/SKILL.md` | the instructions to follow | one file |

`<library>` is the first segment of every skill URI (the MCP Skills
extension's "server-chosen prefix"), `<folder>` is the skill's plugin's name,
empty for the library's main plugin (SKL-10, SKL-59), and the last segment
before the file is always the skill's `name`. A library, a folder or a skill's own
directory is a directory address, and a read of it returns its `_index.md` (SKL-70); see
`catalogue/uris.py`'s module docstring for the grammar in full.

Reads return **only** what was asked for. A skill body may cite
`references/FOO.md`; citing it does not fetch it. That laziness is the point —
keep it when changing this code.

`resources/templates/list` holds one fixed row, `skill://{library}/{+path}`, so a
client with several servers can tell which one serves `skill://` addresses; it
is for discovery and reads nothing. `CatalogueProvider._get_resource_template`
returns None on purpose for a miss: FastMCP asks for a
matching template on every read miss, in the chain and in its own lookup before its
middleware chain, and a template that matched would turn a miss, and its hint, into a
template read. That early lookup also builds every body kb answers a second time, a cost accepted
for now. It returns the read's pattern (CFG-21) only once kb has
served that read, from the holder `LabelKbReads` sets per read, because FastMCP
runs every provider in a child task, where a ContextVar set inside the provider
is lost; so kubed-mcp's read observer labels kb's reads by kind, never by
address. The `uriTemplate` is never prefixed, because a gateway prefixes it
itself and kb doing so as well would prefix it twice; the description is text,
and is prefixed like any other.

**A skill's files are kubed-mcp's to serve** (SKL-58): `mcp/skills.py`'s
`SkillServing.publish` adds every plugin of every library to a kubed-mcp plugin
set each generation, in config order and each library's plugin order, each
plugin as itself at its namespace (`<library>` for the main plugin,
`<library>/<plugin name>` for the rest, SKL-59) and from kb's own address through
`ServedTrees`, and serves the set before the snapshot swaps. kubed-mcp then
serves every file, the `_manifest`, `skills/list` and `skills/get`, and the
folders inside a skill, built per view and prefix. `skills/list` lists skills only to a Via
`extension` request; under the default each skill is a `resources/list` row (DLV-9). kb's scope is the view: the
`(namespace, address)` pairs a request's scope admits, which is the build key,
and every scope admitting nothing shares `EMPTY` (SCP-36). Three rules keep it
one set of bytes:

- **Rewrite when the build is made, never on read** (SKL-60). `SkillServing.rewrite`
  is kb's one rewriter: it renders every Markdown file of a skill (qualified names, then
  placeholders: SKL-55, then SKL-25 and SKL-52, frontmatter as written) and an agent's, a command's or a rule's body
  for the request's scope, and gives every
  text file of a skill LF line endings; kubed-mcp writes the gateway prefix after
  it. So the entry's digests, the `_manifest` and the read agree. A middleware
  that rewrote a `skill://` file on read would break every client that verifies a
  skill.
  A `_manifest`, `_index.md` or `_index.json` is a view and is in no entry (SKL-24), and the
  rewriter never writes one's address into a skill's file (SKL-63).
- **`CatalogueProvider` is registered after it, and never answers a skill's
  file** (`Catalogue.read` answers none): it serves the indexes,
  `_files.md`, library files and the fallbacks. `create_app` attaches
  `SkillServing` before `resources.register` for that reason. kubed-mcp's
  GW-4 hands every provider the plain address (the request's prefix off, and dot
  segments resolved on `resources/read`), because skill URIs are matched
  exactly, and kb's `Catalogue` resolves dots itself in `uris.parse`.
- **The parity guard: a skill kubed-mcp does not serve is not in the catalogue.**
  After the set is staged, kb narrows its catalogue to each added plugin's
  `skills`, logging once anything either side has alone, and that narrowed
  catalogue is the `snapshot.catalogue` every other surface reads, prompts and
  the scope refusal included. So no index, hint or rewritten name points at a
  skill that does not read. The agents are not in the catalogue: each added
  plugin's `agent_files` is recorded in `snapshot.agents`, which `/health` counts
  and the scope refusal reads, and an agent file kb's harvest found that the
  layer neither served nor skipped is logged once. kb's `snapshot.prompts` are what kb's
  reader read as the set was staged, kept to the names kubed-mcp serves, so
  `/health`'s counts and the scope refusal read what is served. A plugin
  kubed-mcp refuses is a conflict in its library (LIB-29). A prompt whose name an
  earlier plugin serves is `<name>@<plugin>` (PRM-44): kb's reader reads it under
  the plain name, so match a served prompt to its read with `_read_name`. A live
  re-read narrows the catalogue again
  and logs what it changed, as a refresh does: on the first request after a
  background pass moved a file, the view re-reads before kb's state and
  kubed-mcp's are pinned (SKL-37), so that request serves the edit. Under a
  prefix, kb's indexes, hints and the instructions' skill names also leave out
  a skill whose description that prefix takes past 1024 characters (SKL-69),
  read through `as_prefixed` in `mcp/resources.py`. A skill a prefix breaks
  any other way is still named there (N15), and so is a skill named by kb's
  rewritten names.

A served prompt's file reads, unlisted, at `prompt://<namespace>/<place>`, the place being its path
below the commands folder it was read from, or the path its manifest lists it by (PRM-63), and an
agent's at `agent://<namespace>/<path>`, and a rule's at `rule://<namespace>/<path below rules/>`
(SKL-65). Every folder holding one has `_index.md` and
`_index.json`. All of it is kubed-mcp's, and kb serves none of the three schemes. `prompt://<library>`
(and `agent://<library>`, `rule://<library>`) is a folder whenever a plugin of the library serves
that kind (kubed-mcp's PLUG-79). It holds only folder rows unless the main plugin serves one, so
INS-19 points at the folders that hold the files, and the instructions' `Prompts:`, `Agents:` and
`Rules:` lines name them. A plugin whose files make a file and a folder at one address is refused
whole (PLUG-80), reported as LIB-29 says. kb parses no rule, and renders its body as an agent's (SKL-65). Two prompt or agent files of one plugin at
one place: the first in kb's path order serves, and the other is a `skipped` row on `/health`
(kubed-mcp's limit, reported to quick-mcp). A rule kubed-mcp skips is in its log alone. A scope reaching only rules is served, not refused
(SCP-31), and a library is selected only by a skill in scope (INS-6), so one whose only in-scope
content is rules gets no section.

kubed-mcp's own types and naming apply to a skill's files: a file that is not
UTF-8 text, or has no or an unknown extension, is a blob (SKL-22), its media type is the plugin layer's (SKL-23), and
`_manifest` names the skill by its `name` (SKL-24). Once a skill is served, `server/discover` and
legacy `initialize` both advertise the Skills extension with `directoryRead` (kubed-mcp mirrors it onto legacy `initialize`, so kb adds no middleware of its own for it).

**The listing cap is kubed-mcp's** (SKL-64). `skills/list`, and the skill rows of
`resources/list` and `list_resources`, hold at most the request's max (`Kb-Max`,
`X-MCP-Max`, `?max=`, `delivery.max`), 100 by default. The rows kept are the first in the
order kb adds plugins, so the config's library and plugin order decides what is cut. A cut
skill still gets, reads and is indexed; `_files.md` is never cut. kb sets no
`delivery.max`, and its only part in this is INS-24's line, from `Resolved.skills`.

The **Agents extension** is kubed-mcp's too: `agents/list` and `agents/get` serve
the subagents Claude-format plugins ship, from the same plugin set, and add no
listing row and no tool; an agent's file reads, unlisted, at
`agent://<namespace>/<path>`, and the instructions name the folder index
(INS-19). kb's rewriter renders an agent's body (AGT-17, PRM-48), and
`SkillServing.agent_meta` adds kb's
`io.kubed.mcp-kb/agent` key beside kubed-mcp's `io.kubed/agent`, its
`frontmatter` read through kubed-mcp's own `parse_agent`, so kb parses no agent
itself; its `skills` names the agent's own plugin's skills alone, because it
never sees a scope (N9). kb's veto is `agent_meta`'s raise (PLUG-73): it reads
the file at the path `harvest.readable` returns, and raises for one that is not
a regular file inside the plugin root or that kb's harvest did not find, so the
set skips that agent. `ServedTrees` hands the layer a directory, and cannot leave
one file of it out.
An agent's name is its library's, claimed in the order kb adds plugins — a later
plugin's clash is `<name>@<plugin>` — and no owner is stored anywhere, so a
plugin appended to a library renames nothing. That `agent://` address is
AGT-18's, and an agent never reads through the plugin-root fallback: one reads
at a `skill://` address only when an operator's `files:` glob names it. No
method takes a scope param; the connection's scope is the only filter, and out
of scope is `Agent not found`, as absent is.
Commands are kb's prompts, and the plugin layer serves them through kb's
`read_command`, kb's dialect reader. kb hands the layer exactly its selection
of prompt files as each entry's `commands`, and the reader holds the layer to
it: a file kb did not select is skipped (`NOT_SELECTED`, kept out of the log by
`QuietSelection` and out of `/health`), and so is one the layer names otherwise
than PLG-25 does (`RENAMED`). Every other file is parsed in the dialect
`dialect_of` decides at the read, and a build re-reads it in that dialect.
Names and `${CLAUDE_PLUGIN_ROOT}` are rendered into the body by `rewrite` when
the build is made, so a render fills in the dialect's placeholders alone.

A client declares it cannot read resources with `?resources=off`,
`Kb-Resources: off` or `X-MCP-Resources: off`, and only then, or for a client
kubed-mcp knows as VS Code, claude.ai or Gemini on the web (DLV-15), does kubed-mcp
list the resource mirror (DLV-2). Gemini on the web shows its model no
instructions, so kubed-mcp writes kb's after `read_resource`'s description for it
(DLV-26); kb sets no words of its own on either tool. The tools stay callable either way: hiding one from a
listing is presentation, refusing to run one would be a different and worse
contract.

Three ways to hard-scope, the first two ceilings the model cannot widen past:

- **A `Scope`, per client** — `?library=`, `?category=`, `?tag=` or the
  `Kb-Library` / `Kb-Category` / `Kb-Tag` headers (the `X-Skill-*` names are
  aliases). A category selects a library listing it in `categories`, or a plugin
  whose own matches. One deployment serves many narrow agents; in n8n it is a
  Header Auth credential on the MCP Client Tool node. Prefer this — a second
  copy of the server is a whole extra pod for something a header solves. A
  scope names a library and nothing below it: folders exist in URIs, not as
  selectors.
- **A config that lists less**, per deployment. Narrower blast radius, but a
  whole pod.
- **A library of your own**, assembled with a `pluginSelector` — a saved query a
  client can then be pinned to by name. Not a boundary on its own; it is what
  makes one nameable.

They compose: the header narrows within whatever the config loads. Header
scoping only exists inside an HTTP request, so it is inert over stdio — which is
why `tests/test_header_scope.py` runs a real uvicorn server.

`GET /health` is kubed-mcp's: `{"status", "name", "version", "components"}`, and kb's part is
`components.catalogue`. Its `status` is `degraded` when a library lacks a plugin it should serve
(HTTP-8), which no probe reads. It reports the skill, prompt, agent and rule counts, the catalogue's
generation and when it was built, and four maps: `marketplaces` (the plugins each
lists, the entries it skipped, and its `error` when its catalogue could not be
read), `libraries` (what each serves, the plugins it pulled in and who asked, what it
could not resolve, its unresolved dependencies, its `conflicts`, and the agents and prompts it
`renamed` or left `unserved`), `plugins` (keyed by id — `<entry>@<marketplace>` for
a marketplace entry — with its fetch, category, tags, what the plugin layer serves
of it and what it skipped, or `listed`, with no counts, when no library holds it)
and `fetches` (one per tree a marketplace or a held plugin needs, with its
status and fingerprint). `POST /reindex` returns the same
report plus `rebuilt`, the fetch keys. Between them they answer the three
questions worth asking of a running instance: did everything configured load,
which generation is being served, and has a refresh picked up an edit yet.

## Things that already cost someone an afternoon

- **`USER` in the Dockerfile must be numeric.** A Kubernetes pod spec with
  `runAsNonRoot: true` refuses a non-numeric user — `image has non-numeric user
  (nobody), cannot verify user is non-root` — and sits in
  `CreateContainerConfigError`. It is `USER 65534` here; an installation's own
  `runAsUser` has to match it.
- **The image build hands a venv between stages, and it has three rules.**
  `/opt/venv` must be copied to the *same absolute path* it was created at — a
  venv records that path in `pyvenv.cfg` and in every console script's shebang,
  so landing it elsewhere points it at an interpreter that is not there. And
  `COPY . .` must stay *after* the dependency install: `.git` is in the build
  context for setuptools_scm, so copying the source first invalidates the
  dependency layer on every commit, docs-only ones included. And
  `.dockerignore` never leaves out a tracked path: setuptools_scm reads one as
  an edit, and a release would report `.devN`. The builder checks the installed
  version against the commit's release tag between `pip install .` and
  `pip uninstall pip`, which is where that check must stay. All three are asserted
  in `tests/test_packaging.py`, because the shape they replace — builder builds
  a wheel, runner installs it and every dependency a second time — reads as
  perfectly ordinary Dockerfile.
- **`kubed/` is a PEP 420 namespace and has no `__init__.py`.** That is what
  lets `kubed.mcp_kb` and the sibling `kubed.selenium_flow` install side by
  side. Adding one breaks the pair silently, in whichever environment resolves
  second; `tests/test_packaging.py` fails if one appears.
- **Do not reach for `ResourcesAsTools`, or back for `SkillsDirectoryProvider`.**
  The resource mirror is kubed-mcp's DLV-6 pair and the skills are its plugin
  layer's. The listing is the plugin layer's, and `SkillsDirectoryProvider` would
  list a second copy. `SkillsDirectoryProvider` also keys a skill
  on its folder name alone, so two libraries shipping a `testing/` collapse into
  one and the loser vanishes from the server entirely, and nothing raises.
- **A provider that stores a `Catalogue` serves the old generation forever** —
  read through the getter (the `catalogue()` `create_app` defines, which returns
  `knowledge_base.snapshot.catalogue` and is handed to `resources.register`),
  or take the container's `Catalogue` transient, never a captured reference.
  `ScopedInstructions` takes `SkillServing.served_snapshot` instead, which
  reads `_reading()`: the pinned state inside a request that pinned, else the
  published one. A
  `Revalidator` has the same shape of bug and a nastier
  symptom: a refresh exports a source to a *new* directory, so one that outlives
  its snapshot goes on revalidating into a tree nothing is serving, and the edit
  never appears. It is built in `build_snapshot`, and `KnowledgeBase.refresh` retires
  it once its snapshot is swapped out.
- **`live` is a per-file ETag revalidation, not fsspec's `filecache`.** Chaining
  `filecache::webdav+https://…` is the off-the-shelf answer and the wrong one:
  it stores files under hashed names in a cache directory of its own, and
  everything downstream of a source here — the harvest, the URI grammar, the
  traversal guard, `_manifest` — needs a real directory tree of `Path`s. ~80
  lines over webdav4 is the cost of keeping that invariant.
- **A fingerprint is published, so it stays small.** `build_snapshot` puts
  `record.fingerprint` straight into `/health` and `index.py` writes it to
  `index.json`. Whatever a new backend's fingerprint returns is a thing an
  operator reads and a thing rewritten to disk on every rebuild — a WebDAV
  source's whole `{path: etag}` map does not belong in either.
- **No network on the request path.** kubed-mcp calls `view()` synchronously on
  the event loop, so a blocking call under it holds every request, `/health`
  included. A `cache: live` fetch is priced only by its `Revalidator`'s one
  background pass (`kb-revalidate`, a daemon thread, one at a time per
  snapshot). `revalidate(path)`, called from `_stamp`, `Catalogue.live_stamp`,
  `LibraryFiles` and `Snapshot.revalidate`, only starts that pass when the fetch
  is due. The pass lists each due fetch once with `webdav.remote_etags` (one
  `Depth: 1` PROPFIND per directory, because Nextcloud refuses `Depth: infinity`
  by default) and downloads what moved with `webdav.download`; `REVALIDATE_TIMEOUT`
  caps one call and `COOLDOWN_SECONDS` stops a wedged server costing anything
  after the first. The next request's view stamps from disk and re-reads. Only
  the pass writes `_Live`; a kick takes the single-flight flag without blocking,
  and `_starting` only while it starts and records the pass's thread, so no
  request waits on a pass. Anything that talks to a server goes in that
  pass, never under a handler.
- **A plugin named like one of its library's main plugin's skills is a
  conflict.** Its namespace, `<library>/<plugin>`, is that skill's own address,
  so its skills sit inside the skill: the later of the two in the library's order
  serves nothing in that library (LIB-28), and kubed-mcp's nesting guard refuses
  the same overlap (LIB-29). Renaming the plugin is the fix; there is no
  setting that moves a namespace.
- **`served_tree` takes no lock, and must not.** `refresh` publishes the new
  plugin set while it holds `KnowledgeBase._lock`, a plain `Lock`, and kubed-mcp
  reaches `served_tree` through `ServedTrees` during that publish, so taking the
  lock there deadlocks the boot publish. `renarrowed` takes none for the same
  reason, and the live re-read takes `SkillServing`'s own lock without blocking,
  never kb's.
- **A skill holding a symlink is not served at all; one holding a hidden file is
  served without it** (SKL-3, N14). kubed-mcp refuses a skill whose folder holds
  a symlink, and the parity guard drops it from the catalogue and logs it once.
  A hidden path (`.gitkeep`, `.env`, `.git/`) is left out by kubed-mcp itself
  from 0.5.2 (quick-mcp's SKL-24): it reads as a missing file and is in no
  folder, `_manifest` or entry. kb has no guard of its own for it any more, so
  that floor in `pyproject.toml` is what keeps a skill's `.env` unserved — never
  lower it below 0.5.2.
- **An export is named by its version, so a rebuild of a version that has not
  moved is a rebuild over a tree being read.** That is the one case a repair
  happens at all — an export that lost files, or one a killed fetch left a temp
  file in. `Exports.ensure` publishes to the next free name (`<version>.1`) for
  exactly this reason; renaming onto `<version>` "for simplicity" brings back 2%
  empty reads under load. `tests/test_exports.py` holds it.
- **wsgidav's ETag is `inode-mtime-size`.** The test server's, not Nextcloud's,
  which is content-derived — so a test that edits a served file must change its
  *length*, or two writes in the same second are one ETag and the revalidation
  test passes for the wrong reason.
- **A glob ending in `**` is written `dir/**/*`.** Before Python 3.13 a trailing
  `**` matches directories only, so the pattern serves nothing on the oldest
  supported interpreter and everything on the newest, with no error either way.
  `harvest._globstar` normalises one in a config; in this repo's own code, write
  it out.
- **`NameTheFileToRead` writes its hint in the gateway form, and nothing renames it.** On
  `resources/read`, kubed-mcp's read seam (outside every FastMCP middleware) takes the prefix
  off before kb's middleware sees the address. On a miss it renames the plain address to the
  sent one throughout the error. On the `read_resource` tool, the nested read arrives as sent,
  and `_TakeThePrefix` takes it off further in. Either way the hint goes through `prefixed`,
  which writes `skill://kb/x`, and the rename never matches that, because it does not contain
  `skill://x`. Writing the hint plain "for the seam to fix" leaves it plain when a client sends
  a plain address under a prefix, and leaves `kb+skill://` (the pre-1.8 form) when a client
  sends that. The old `kb+kb+skill://` came from `prefixed` writing the `kb+skill://` form
  inside a rename. On the tool, kubed-mcp then writes the whole error in the gateway form
  (its GW-17, from 0.13.0), so the quoted address is `skill://kb/x` whichever form was sent,
  and the hint, already in that form, is left as it is.
  `tests/test_addressing_http.py` holds every path and every sent form.
  kubed-mcp's `ReadTheIndex`, which the plugin layer adds inside it, answers a directory with
  its index first, so the hint is only for what still misses: a library or folder of library
  files alone, named by its `_files.md` (SKL-34). kb adds no `ReadTheIndex` of its own, and
  `test_one_read_the_index` fails if a second one appears.
  `LabelKbReads` goes in right after `NameTheFileToRead` (index 1), still outside
  kubed-mcp's FastMCP middleware, so it encloses the read observer and FastMCP's
  provider gather.

## House rules that apply here

- **The changelog is the release notes, not a work log.** `publish.yml` hands
  `[Unreleased]` to `duplocloud/version-bump`, which puts it straight into the
  GitHub Release with no editing pass in between. One short line per entry,
  saying what someone can now do; the reasoning belongs here in `AGENTS.md`.
  Internal work earns no line at all and takes the `no changelog` label. Only
  ever edit `[Unreleased]`, and never write a version heading — `setuptools_scm`
  reads versions from git tags and the release flow owns them. Full rules in
  [CONTRIBUTING.md](CONTRIBUTING.md#the-changelog).
- **`openapi.yaml` is generated and not committed.** It is in `.gitignore`.
  Changes go in `spec/`; `scripts/generate_openapi.py` writes a copy to lint.
- **The wiki is generated where the code knows the answer.**
  `Configuration.md`, `Tools.md` and `Endpoints.md` come from
  `scripts/generate_wiki.py`; hand-written prose for one goes in
  `wiki/notes/<page>.notes.md`. The `.notes.md` suffix is load-bearing: a GitHub
  wiki addresses a page by *basename* whatever directory it is in, so
  `notes/Tools.md` would answer to the same URL as `Tools.md` and GitHub would
  serve the fragment. `tests/test_wiki.py` fails on both drift and shadowing.
- **Run Publish once with `push: false` first.** That is a real dry run: it runs
  the tests, computes the next version, and builds both the image and the
  package without pushing any of them. A failed build after a successful tag
  strands a tag on a nonexistent image, which is exactly what the dry run buys.
- **Nothing fetched is ever executed.** A marketplace entry with
  `source: command` is skipped, and a `!` shell line or a `!{…}` block in a
  prompt is text. A server that ran shell out of a repository it fetched would
  be a supply-chain hole, and "just this one trusted catalogue" is how that
  starts.
- **A credential never reaches a log, an error, a path on disk, the index,
  `/health` or a served body.** That holds for the references a source reads
  and the sign-in token (CFG-22) alike. A backend is
  config-only: no cache path, clone path, WebDAV URL or backend name in a
  served URI, a listing row, a prompt name or a body. A source URL carrying
  its own `user:token@` is refused, and the refusal does not quote it back.
- **Absent and out-of-scope must stay indistinguishable.** Every URI here is
  guessable by design, so knowing a skill's name must not be enough to confirm
  it exists.
- `.github/zizmor.yml` and `.hadolint.yaml` record *why* each relaxed rule is
  relaxed. An ignore without a reason does not belong in either.
- No `Makefile`. Everything is `pyproject.toml` plus the scripts in `scripts/`.
- **Sign-in is kubed-mcp's, and off by default.** With nothing set the server
  is as open as it always was (HTTP-23, HTTP-24); `auth.token`, `oidc` or both
  make `/mcp` and `/reindex` refuse a bearer that does not get in (HTTP-54,
  HTTP-58). Whoever gets in is served the same (HTTP-55), and the probes,
  `/health`'s whole body and `/openapi.yaml` stay open (HTTP-56). kb writes no
  check of its own and reads no `Authorization` header, claim or token: it
  adds kubed-mcp's `TokenAuth` and `OidcAuth` through `config.components()`,
  and a route it wants checked is a `mcp.route`, never a `custom_route` that
  looks at the caller itself.
