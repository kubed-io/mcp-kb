# Changelog

All notable changes to this project will be documented in this file.

The format is based on [Keep a Changelog](https://keepachangelog.com/en/1.1.0/),
and this project adheres to [Semantic Versioning](https://semver.org/spec/v2.0.0.html).

<!--
  These ARE the release notes. One SHORT line per entry, written for a user —
  never a paragraph. Say what someone can now do, not how it was built and not
  why. Only **BREAKING:** may stretch. Internal work — CI, refactors, tests,
  types, docs — usually earns no line at all, and never more than a terse one.
  Deeper detail lives in AGENTS.md or the PR, not here.

  A version may open with a short preamble above its first heading, framing the
  release as a whole. That is prose, and the "never a paragraph" rule does not
  reach it — it is about the entries.

  ONLY EVER EDIT THE [Unreleased] SECTION. Every section below it carries a
  version number and is IMMUTABLE — those notes shipped with a release and must
  never be reworded, reordered, or removed. Add new work under [Unreleased].
  publish.yml (duplocloud/version-bump) rolls [Unreleased] into a dated version
  section at release time. See CONTRIBUTING.md / AGENTS.md.
-->

## [Unreleased]

### Changed

- A prompt's `<plugin>:<name>` in a served text now reads as its `prompt://` address.

## [0.6.0] - 2026-12-28

### Changed

- `/health` says the catalogue is `degraded` when a library lacks a plugin it should serve.
- A plugin left out for a conflict is no longer in the library's `plugins`, only its `conflicts`.
- An `unserved` row in `/health` says its `kind`, `agent` or `prompt`.

### Fixed

- Two plugins of a library with a prompt of one name both serve: the later is `<name>@<plugin>`.

## [0.5.0] - 2026-12-28

### Added

- claude.ai and Gemini on the web get the two resource tools without asking.
- Gemini on the web finds kb's instructions in `read_resource`'s description.

### Changed

- Reading a library's, a folder's or a skill's own address returns its index.

### Fixed

- An image built from a release reports that release's version at `/health` and to MCP clients.

## [0.4.0] - 2026-12-27

### Changed

- **BREAKING:** a dependency on another marketplace's plugin is served only when the depending marketplace, or declared plugin, lists that marketplace under `allowCrossMarketplaceDependenciesOn`. The first start after upgrading refetches every source once.
- **BREAKING:** a marketplace entry that names a repository fetches through a source with `auth` only when that source lists the marketplace under `allowMarketplaces`; add it there to keep a private marketplace's entries.
- **BREAKING:** a source's `auth` takes `env://NAME` or `file://PATH`; `{env: NAME}` is refused, and a password must be a reference.

### Fixed

- An entry for a private or missing repository no longer stops the server from starting: its fetch fails and the rest is served.

## [0.3.0] - 2026-12-26

### Added

- `/health` counts the rules served, in total, for each library and for each plugin.
- **Sign in, off by default:** set `AUTH_TOKEN`, the `OIDC_*` issuer or both, and `/mcp` and `/reindex` ask for a bearer.

### Fixed

- An index read through a gateway prefix no longer names a skill that can't be read under that prefix.

## [0.2.0] - 2026-12-26

### Added

- **Declare marketplaces under `marketplaces:`**, and let each library pick a whole one, single entries by id, or a selector.
- **A library also serves the plugins its plugins depend on**, the ones they list under `dependencies`.

### Changed

- **BREAKING:** a library no longer takes `source`. Move its address to `marketplaces:` with `library: true`, or, for a library with its own `description`, `notes`, `categories` or `listSkills`, keep it under `libraries:` with `marketplace:` set to the marketplace's name. Ids and addresses stay the same, and the first start after upgrading refetches every source once.
- **BREAKING:** `/health` reports a marketplace's `skipped` entries and `error` under `marketplaces`; a library whose marketplace can't be read says so in one line.
- **BREAKING:** a `plugin.json`'s `keywords` no longer tag a plugin for `?tag=` or a selector: tag the plugin where it is listed.
- An entry on another repository is fetched through its marketplace's own source when that source covers the host.
- A plugin or marketplace whose path is in a git submodule now fails with an error that says so.
- A plugin that no library picks is no longer downloaded, and `/health` shows it as `listed`, without a `root`; refused credentials on it no longer stop the server.
- A skill or command line that is only `@${CLAUDE_PLUGIN_ROOT}/…` or, in a skill, `@${CLAUDE_SKILL_DIR}/…` now serves that file's text, as Claude Code reads it.
- `<plugin>:<skill>` and `<plugin>:<skill>/<path>` names and `${CLAUDE_PLUGIN_ROOT}` now read as `skill://` addresses in every Markdown file of a skill and in rules.
- A `SKILL.md`'s frontmatter is now served as written: `${CLAUDE_SKILL_DIR}` and `${CLAUDE_PLUGIN_ROOT}` in it are no longer filled in.
- An existing library may now serve plugins it did not list, the ones its plugins depend on; set `resolveDependencies: false` on it to keep the old behaviour.

### Fixed

- The OpenAPI document lists only `http://localhost:8000` as its server.
- The server refuses to start, naming the folder, when a git or WebDAV source's cache folder can't be written.
- A git source whose repository has submodules now exports; the submodules are skipped.
- A git or WebDAV skill whose `name` breaks the Agent Skills naming rule, or whose frontmatter holds a YAML date, is now served corrected instead of skipped.
- A git or WebDAV skill whose folder name breaks the Agent Skills naming rule is now served from a corrected folder instead of skipped.
- A git or WebDAV skill whose folder name breaks that rule and whose `name` is a date is now served from a folder named after the date.

## [0.1.2] - 2026-12-19

### Changed

- A new one-line description, a README that shows each feature with one example, and a wiki regrouped by what you want to do.

## [0.1.1] - 2026-12-17

### Added

- Pyroscope profiles link each frame to its source at the image's own commit.
- **Install from PyPI, or find it in the MCP Registry**: `pip install kubed-mcp-kb`, `uvx kubed-mcp-kb`, or `io.kubed/mcp-kb`
- A restart with clients connected closes their streams cleanly; `GRACEFUL_TIMEOUT` (15 s) sets how long in-flight calls get.
- Send `Kb-Via: extension` or `local` (or `?via=`) and the instructions point at where your client gets its skills.
- A client now connects knowing what each library in its scope is for; set a library's `description`, `notes` and `listSkills` to shape it.
- Discover and load verified skills in MCP Skills clients through `skills/list` (send `Kb-Via: extension`) and `skills/get`.
- Skill links work behind a multiplexing gateway: set `Kb-Resource-Prefix` (or `?prefix=`), e.g. `kb+`, and kb writes it in front of every address in text.
- A library can list `categories`, and `Kb-Category` (`?category=`) selects every library listing one.
- Commands in subfolders of a plugin's `commands` are served as `<library>_<folder>_<name>`.
- **Discover the agents your plugins ship** through the experimental `agents/list` and `agents/get`, scoped like everything else, with kubed-mcp's `io.kubed/agent` and kb's `io.kubed.mcp-kb/agent` in `_meta` and each agent's file at `agent://<library>/…`.
- A client can tell kb serves `skill://` addresses from `resources/templates/list`.
- A `<plugin>:<skill>` name in a skill, prompt or agent reads as the skill's `skill://` address.
- Browse a library, a folder or a skill's own folders with `resources/directory/read`, or read the `_index.json` beside each.
- **Send profiles to Pyroscope, and traces and metrics over OpenTelemetry**, from a `telemetry` section in the config; the image ships the packages.
- A client's instructions now say where each library's prompts and agents read, at their `prompt://` and `agent://` indexes.
- Choose what `resources/list` lists with `Kb-Listed` (`?listed=`): `skills`, `prompts`, `agents`, `rules` or `none`.
- Rules your plugins ship in `rules/`, always on or scoped by `paths:`, read at `rule://`, list with `Kb-Listed: rules` and through `rules/list`, and the instructions point at them.
- Set any config item from an env var or a flag: `KB_SOURCES`, `KB_PLUGINS`, `KB_LIBRARIES` (JSON), `CACHE_DIR`, `TRANSPORT`, `HOST`, `PORT`, `LOG_LEVEL`, `TELEMETRY_*` and `DELIVERY_*`.
- The config file can set `cache_dir`, `transport`, `server` and `delivery` too.
- Garbage-collection counts and pause times are exported with the other metrics.
- `prompts/list` rows and agent cards carry each prompt's and agent's `prompt://` or `agent://` address in `_meta`.
- `prompt://<library>/_index.md` (and `agent://`, `rule://`) reads whenever a plugin of the library serves one, listing each plugin's folder.
- Read a prompt filled in: `prompt://…/x.md?arguments={"who":"Ann"}` renders it, through `read_resource` too.
- `?client=vscode` (or `Kb-Client: vscode`) lists the resource tools as VS Code's own name does.
- `Kb-Show: read_resource` (or `?show=`) lists that tool to any client, resources on or off.
- Runs on Python 3.15: the image is built on it, and the package supports it.

### Changed

- A VS Code client that sends `?client=<other>` is no longer taken to have resources off.
- **BREAKING:** `GET /health` is kubed-mcp's: kb's report moves to `components.catalogue`, and `GET /ready` and `GET /started` join it; point probes at them.
- **BREAKING:** Behind a prefix (`Kb-Resource-Prefix: kb+`), a skill address is written `skill://kb/x`, as the gateway lists it; `kb+skill://x` still reads.
- **BREAKING:** The log level is `logging.level` in a config file; `LOG_LEVEL` and `--log-level` are as they were.
- **BREAKING:** A deployment serving more than 100 skills now lists only the first 100 (in config order) in `skills/list` and `resources/list` unless `Kb-Max` (`?max=`, `DELIVERY_MAX`) is set, `all` for every one; a cut skill still reads, and the instructions say when the list was cut.
- **BREAKING:** `CONFIG_FILE` and `--config-file` name the config file, in place of `CONFIG` and `--config`; a leftover `CONFIG` stops the boot, and outside the image no file is read unless one is named.
- **BREAKING:** Outside the image, `mcp-kb` serves stdio unless `TRANSPORT=http` (or `--transport http`) is set; the image still serves http.
- `mcp-kb schema` prints the whole config's schema, with each item's env var and flag.
- Under the default `Kb-Via`, a client pinned to one library is told its skills' names, a Skills-extension client included.
- Per-request settings are now `Kb-Library`, `Kb-Category`, `Kb-Tag`, `Kb-Resource-Prefix` and `Kb-Resources`; the old `X-` names are still accepted.
- **BREAKING:** A pin set under an old `X-` name (a gateway route header, a credential) no longer holds against a client-sent `Kb-` header, which now beats it; move such pins to the `Kb-` names.
- **BREAKING:** Library keys are camelCase only: `plugin_selector:` is no longer accepted, use `pluginSelector:`.
- A plugin's `plugin.json` reads as Claude Code reads it: its `skills` add to the usual skill folders, and a marketplace entry's lists append to it.
- **BREAKING:** Skills are found as Claude Code finds them: each folder in `skills/`, then the folders `plugin.json`, the marketplace entry and the config declare; a config's `skills:` lists folders, and a glob there fails the config; `.claude/skills/`, `.github/skills/`, `.agents/skills/` and deeper folders are no longer searched.
- **BREAKING:** A library's plugins other than its main one serve their skills under `skill://<library>/<plugin>/` (a plugin `tidy` in library `superpowers` now serves at `skill://superpowers/tidy/…`).
- Marketplace entries marked `strict: false` now load, unless they conflict with the plugin's own `plugin.json`.
- The issue and pull request agents run from kubed-io/actions' shared workflows.
- **BREAKING:** A skill that fails the Agent Skills checks (strict frontmatter, at most 512 files and 16 MiB), or holds a symlink (as a ConfigMap mounted as a skill's own folder does; mount it with `items` paths), is no longer served at all; the log says why.
- **BREAKING:** A skill's `_manifest` names the skill by its `name`, not its address, and gives the size and hash of the bytes a read returns, the same as its `skills/get` entry.
- **BREAKING:** A skill's file that is not UTF-8 text, or has no or an unrecognised extension (such as `scripts/run`), reads as a blob, and `read_resource` no longer returns its text.
- `list_resources` and `read_resource` are kubed-mcp's, and return the rows and contents `resources/list` and `resources/read` do.
- `list_resources`, `read_resource` and the Agents extension exist only once a plugin with a skill, an agent or a prompt file is served, and the Skills extension once one with a skill is.
- A live agent or prompt saved mid-edit goes on serving its last good version.
- A library can no longer be named `mcp-kb`, the server's own name.
- `skills/get` of a skill that is not served answers `Unknown skill URI: <uri>`.
- Plugin sources (git, WebDAV, `file://`) load through kubed-mcp plugin loaders.
- `resources/list` lists each skill's `SKILL.md` and each library's `_files.md`; the `_index.md` files still read, unlisted.
- Built on kubed-mcp 0.8: VS Code is listed `list_resources` and `read_resource` with no header, and `initialize` and `server/discover` report what they resolved in `_meta["io.kubed/delivery"]`.
- kubed-mcp 0.5.2 or later is required: it is what leaves a skill's hidden files (a `.gitkeep`, a `.env`) out while serving the rest of the skill.
- A plugin whose files put a file and a folder at one `prompt://`, `agent://` or `rule://` address is refused, as a conflict on `/health`.

### Fixed

- A cold pod builds each new view key or gateway prefix several times faster: a skill's plugin map and cited names are worked out once, not per text.
- A pod that has just started keeps answering, `/health` and `server/discover` included, while it builds what its first clients are served.
- A slow Nextcloud no longer stalls other requests or fails health probes: live sources revalidate in the background.
- A command or skill citing a skill of its own plugin through `${CLAUDE_PLUGIN_ROOT}/skills/<skill>/…` now renders an address that reads.
- Docker quick start works without a checkout; native setup documents explicit config and cache paths on Windows and POSIX systems.
- `serverInfo` now reports kb's own version, not FastMCP's.
- A skill or prompt whose frontmatter is nested too deeply no longer stops the server; the prompt is skipped and the skill is named by its folder.
- A `plugin.json` or marketplace entry's listed `commands` are read as paths, not globs, as Claude Code reads them.
- A command, prompt or agent whose folder or file name makes an unusable name (a space, a newline, an `@`) is now skipped and reported in `/health`.
- A marketplace entry on another repository now serves its edited `skills`, `commands`, `agents` or `path` on the next refresh.
- A marketplace plugin's version is now its `plugin.json`'s when both declare one, as in Claude Code.
- `/health` lists the skill folders a plugin cannot serve, and counts no skills, prompts or agents for a plugin that is not served.
- A VS Code client with no header is told to read with `read_resource`, matching the tools it is listed.
- Metrics label kb's index and library-file reads by pattern, so reading more addresses adds no series.
- A session's first request no longer stalls for about 2 seconds.
- A `skill://` address reads with its scheme in any case (`SKILL://…`).

### Removed

- **BREAKING:** `Kb-Listing` (`?listing=`, `?skills=`, `X-Skill-Listing`) is no longer read.
- **BREAKING:** The `list_prompts` and `get_prompt` tools and `Kb-Prompts` (`?prompts=`, `X-MCP-Prompts`) are gone; a tools-only client lists prompt files with `Kb-Listed: prompts` and reads them with `read_resource`.

## [0.1.0] - 2026-09-18

The first release. **mcp-kb** is an MCP knowledge base: skills, prompts and agent
material collected from git, WebDAV and folders into one catalogue, served as MCP
resources — or as tools, for the clients that have none.

The image bakes nothing. One config file names the backends, the folders of
skills and prompts under them and the libraries they group into; the server reads
them at start into a cache volume, and every agent reads them from one address
space.

Everything is new, which is why there is only an *Added* section below —
*Changed* and *Fixed* are relative to a version somebody is running, and there
isn't one.

### Added

- **A config file of sources, plugins and libraries** — `CONFIG`, `/etc/mcp-kb/config.yaml` by default — where a credential is an `{env: NAME}` reference and never a value. `mcp-kb schema` prints its JSON Schema, and `config.schema.json` ships in the repository for an editor to validate against as you type.

- **A source is a backend, named once**: its URL, its credential, its `cache` and its `refresh`, written in one place however many plugins read through it.

- **A plugin is a folder of skills and prompts**, at `<source>://<path>[//<subdir>][?ref=<ref>]` — go-getter's grammar, the one kustomize and Terraform read — carrying the category, tags and keywords a catalogue entry carries. Two plugins on one repository at one ref share one clone.

- **A library is a marketplace, a list of plugins, or a query.** Point one at a repository publishing a `marketplace.json` and its entries arrive as plugins with the words their publisher gave them; add your own beside them with `plugins:`; or assemble one with a `pluginSelector` over every plugin the config knows, marketplace entries included.

- **Your own plugin against somebody else's repository.** Nothing about a marketplace's plugin is editable here — declare your own at the same address and choose its category, its tags and which of its files are served, at no second clone.

- **`file://` plugins**: a directory on this machine, needing no source entry and served in place — including a Kubernetes ConfigMap mount, which is symlinks all the way down.

- **Git sources**: `git+https://`, `git+http://` and `git+file://`, cloned bare — shallow over the network, whole for `git+file://` — and exported at the branch, tag or commit an address pins with `?ref=`, with HTTP Basic `auth` for a private remote.

- **WebDAV sources**: `webdav+https://` and `webdav+http://`, with an app password as `{env:}`; a plugin's path under one is the folder — a Nextcloud Team folder, say — copied into the cache and never downloaded again while its ETags agree.

- **`cache: live` on a WebDAV source** revalidates a file by ETag as it is read, so a file edited in Nextcloud is served on the next read with no refresh and no restart.

- **`skills`, `prompts` and `files` globs per plugin** decide what counts, falling through to the plugin's own `plugin.json` and then to the conventions when a kind is left out — and an empty list turns a kind off. A skills glob may name the directory (`skills/*`) as well as the `SKILL.md`.

- **A plugin root, and a citation that misses is tried against it.** Any non-hidden file under a plugin's root is readable at `skill://<library>/<path>`, and at a skill's own address when the skill has no such file — so a `SKILL.md` citing `shared/api.md` from its repository root resolves instead of dangling. A file the skill has always wins, and `_files.md` still lists only what `files:` names.

- **`${CLAUDE_PLUGIN_ROOT}` and `${CLAUDE_SKILL_DIR}` become addresses** in skill and prompt bodies — `skill://<library>` and `skill://<library>/<folder>/<name>` — so shared material a plugin cites is something its reader can read.

- **A cold start in milliseconds.** `index.json` in the cache records what each fetch and each plugin yielded, so a restart serves from it without touching a remote, then verifies each fingerprint in the background and rebuilds only what moved.

- **`refresh: 30s | 5m | 1h` per source** schedules that check, and `POST /reindex` forces a rebuild of everything now — re-reading every marketplace with it, so a catalogue that gained an entry gains a plugin.

- **The `skill://` address space**, on the [MCP Skills extension](https://modelcontextprotocol.io/extensions/skills/overview)'s grammar: `skill://<library>/<folder>/<skill>/SKILL.md` is the instructions, `/_manifest` is what else that skill ships, `_index.md` and `_files.md` are the indexes, and a library, a folder or a skill's own directory is not found.

- **Prompts as slash commands, in three dialects.** A Claude Code command (`argument-hint`, `$ARGUMENTS`, `$1`), a VS Code Copilot `.prompt.md` (`${input:name:hint}`) and this server's own file (declared arguments, `{{ placeholders }}`) all become the same MCP prompt, exposed as `<library>_<file stem>`. A plugin's `commands` are harvested as prompts.

- **Placeholders only a client can fill are served as written** — `${selection}`, `@path`, `#file:`, `${CLAUDE_PROJECT_DIR}` and the rest — and nothing fetched is ever executed: a `!` shell line is text.

- **A missing required argument can be a question.** On an MCP 2026-07-28 connection whose client declares elicitation, `prompts/get` asks for the argument and renders on the round that answers; every older connection keeps the -32602 naming it.

- **Four mirror tools for clients without resources or prompts** — `list_resources`, `read_resource`, `list_prompts`, `get_prompt` — revealed by `?resources=off` and `?prompts=off` (or the `X-MCP-Resources` / `X-MCP-Prompts` headers) and hidden from every client that has the real feature.

- **`?library=`, `?categories=` and `?tags=`, or `X-Skill-Library` / `X-Skill-Categories` / `X-Skill-Tags`**, narrow a client to one library, to the plugins declaring a category, or to what carries a set of tags — a ceiling the model cannot widen past, enforced on resources, prompts and every mirror tool alike. One comma rule throughout: a comma means all of, a repeated parameter means any of. A header beats the URL.

- **`?skills=full`** (or `X-Skill-Listing: full`) lists every skill rather than the indexes, for clients that sync skills to disk by scanning for `/SKILL.md`.

- **`GET /health`** reports the generation, the skill and prompt counts, and three maps — the libraries and what each serves, the plugins and what each yielded, and the fetches, each `ok`, `stale` or `failed` — with anything shipped but not served listed under `skipped`, and answers 200 whenever the process is serving, so one unreachable remote never takes a working catalogue down.

- **A scope that names nothing is refused**, with what there is instead: a library, category or tag that does not exist fails every request with -32602, so a client with a typo in its URL fails to connect and says why instead of connecting to an empty catalogue.

- **Refused credentials stop the server at boot.** A WebDAV server answering 401 or 403, or a git remote refusing authentication, while a fetch is first built exits the process with code 3 naming it, so Kubernetes restarts it until the account works; an unreachable remote still fails only its own fetch.

- **A log that says what the catalogue did**: one line when a fetch, a plugin or a library comes up, fails, goes stale, recovers or skips something, and nothing while it stays as it was. `LOG_LEVEL` sets one level and one line format for everything the process writes, and holds traffic back to `DEBUG` — a request line per MCP call, a line per WebDAV request.

- **`GET /openapi.yaml`** publishes the HTTP surface as OpenAPI 3.1, generated from the code that serves it.

- **Ships as the `kubed/mcp-kb` image** — the whole artifact: two mounts, a config file and a writable cache — and as a wheel and sdist attached to each release. The manual is the [wiki](https://github.com/kubed-io/mcp-kb/wiki).
