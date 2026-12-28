# HTTP and tools

How mcp-kb is reached: the MCP endpoint and the plain HTTP routes beside it, the protocol eras it
answers, the resource tools for clients without resources, and the container it
ships in. What the catalogue holds, how a scope narrows it and what a prompt renders are other
areas, and this file points at them.

## The HTTP surface

**HTTP-1.** Over the `http` transport the server answers MCP Streamable HTTP at `/mcp`, and plain
HTTP routes beside it, among them:

| Route | Answers |
|---|---|
| `GET /health` | what this process is serving |
| `POST /reindex` | a forced rebuild of every fetch, then what is served |
| `GET /openapi.yaml` | kb's OpenAPI document, for `/reindex`, or kubed-mcp's (HTTP-18) |

**HTTP-2.** The plain routes are outside the MCP protocol: they need no MCP client, no session
and no handshake.

**HTTP-3.** The plain routes ignore every scope setting (`Kb-Library`, `Kb-Category`, `Kb-Tag`,
their aliases and query parameters) and are never refused for one. Scope refusal applies to MCP
requests only, as in [scoping-and-instructions.md](scoping-and-instructions.md).

**HTTP-4.** `/health` and `/reindex` read the snapshot current when they are called, never one
captured at startup.

**HTTP-5.** Over the `stdio` transport there are no HTTP routes, no headers and no query
parameters, so every request setting in this file takes its default.

**HTTP-6.** How the server runs is set by the config's top-level `transport` and its `server`
items. Each is set in the file, by its variable or with its flag (CFG-1). `transport`
(`TRANSPORT`, `--transport`) is `stdio` (default) or `http`, the image's (HTTP-34). That is kb's
narrowing of kubed-mcp's four transports: the published schema lists all four, and `sse` or
`streamable-http` is a config error at load (CFG-7). Over `http` the server binds `server.host`
(`HOST`, `--host`, default `0.0.0.0`) and `server.port` (`PORT`, `--port`, default `8000`).
`logging.level` is HTTP-39's. The rest of the config is in
[config-and-sources.md](config-and-sources.md).

## `GET /health`

**HTTP-7.** `/health` always answers `200` with `status: "ok"` while the process serves. A fetch,
plugin or library that failed is reported inside the body, never as a failed request. A `degraded`
catalogue (HTTP-8) changes neither that `status` nor `/ready`, because the rest of it serves.

**HTTP-8.** kb's report, `components.catalogue` of kubed-mcp's `/health`, has exactly these
top-level fields:

| Field | Is |
|---|---|
| `status` | `"ok"`, or `"degraded"` when a library lacks a plugin it should serve: it has `conflicts` (LIB-29) or an `error` (LIB-12), or one of its plugins is `failed` (PLG-19) |
| `generation` | snapshots swapped in since the process started, from `0` |
| `built` | when the current snapshot was assembled |
| `skills` | skills in the current index |
| `prompts` | prompts currently served |
| `agents` | agents currently served, across libraries |
| `rules` | rules currently served, across libraries (HTTP-57) |
| `marketplaces` | one entry per configured marketplace, keyed by name (HTTP-51) |
| `libraries` | one entry per configured library, keyed by name |
| `plugins` | one entry per plugin, declared or from a marketplace, keyed by plugin id |
| `fetches` | one entry per materialised tree, keyed by fetch key |

Beside it kubed-mcp reports `components.store` (the store's `engine` and `prefix`) and
`components.telemetry` (the signals on), which kb's document does not describe.

**HTTP-57.** `rules` at the top level counts the rules the plugin layer serves
(SKL-65), one for each `rule://` address, across libraries, as `agents` counts agents: a plugin
two libraries serve counts its rules in each. Each `libraries` entry has `rules`, the rules it
serves. Each `plugins` entry has `rules`, what the plugin layer serves for it, counted as HTTP-9
counts its `agents`: from the first library that adds it, and `0` for an `ok` plugin that the
plugin layer adds in no library. A `listed` plugin has no `rules`, as it has no other count
(HTTP-52). A rule file the plugin layer skips is counted nowhere, as a skipped skill is not.
`LibraryStatus`, `PluginStatus` and kb's `Health` schema carry the field, so the OpenAPI document
describes it. Every field HTTP-8 and HTTP-9 already name keeps its name, type and meaning. The
line kb logs when a library's counts change, `library <name> is serving …`, names its rules as it
names its agents: only when it serves any, and a change in its rules alone logs the line.

**HTTP-9.** The shape of each `marketplaces`, `libraries`, `plugins` and `fetches`
entry is the one the OpenAPI document publishes (`MarketplaceStatus`, `LibraryStatus`,
`PluginStatus`, `FetchStatus`). A real response MUST validate
against it. A plugin's `skills`, `prompts` and `agents` are what the plugin layer serves for it,
from the first library that adds it, and `0` for an `ok` plugin that the plugin layer adds in no
library. A held plugin's (LIB-42) `files`
are what kb's harvest admitted, whether or not a library serves the plugin. Its `skipped` holds
kb's rows (PLG-18), then the plugin layer's rows for its skill folders, prompt files and agent
files, one row per path, each path plugin-relative and no reason naming a cache path. A
`SKILL.md` deeper than a skill folder is no row. A plugin whose root is its one skill may have a
reason that names that folder's own name, which for a git fetch is the export's version folder.
Its `built` is when this generation harvested it. Its `corrected` is SKL-67's.
A plugin's `tags` and `keywords` are its declaration's or its entry's, never its
`plugin.json`'s (PLG-17).

**HTTP-51.** A `marketplaces` entry holds its fetch key and the ids of the plugins it
lists, in catalogue order. It holds its `skipped` rows (LIB-20) when there are any, its `error` when
its catalogue cannot be read (LIB-12), and its catalogue's own `name` when that differs from the
configured one (LIB-41). A `libraries` entry holds none of a marketplace's skips, and of a
marketplace's error only LIB-12's one line. The shapes are the OpenAPI document's
`MarketplaceStatus` and `LibraryStatus`. A `libraries` entry also holds the
`dependencies` map (LIB-37) and the `unresolved` rows (LIB-36), each present only when not empty.

**HTTP-52.** A plugin that no library holds (LIB-42) has `status: listed`, its fetch
key, its category and labels, and an empty `libraries`. It has no counts, `built`,
`root` or `skipped`, since nothing of it was fetched. `PluginStatus` requires `root` only of a plugin
whose status is not `listed`.

**HTTP-10.** A `cache: live` fetch's counters (`revalidated`, `fetched`, `cooling`) are read when
`/health` is called, not when the snapshot was built.

**HTTP-11.** Nothing in a `/health` body names a cache path or carries a credential.

**HTTP-44.** Each row of a plugin's `skipped` is logged once, at `WARNING`, when it first appears:
`plugin <id> skips '<path>': <reason>`, at boot or at the refresh that adds it. A live re-read
(SKL-37) logs what it changes as a refresh does.

**HTTP-53.** A marketplace's `error` (HTTP-51) is logged at `WARNING` by the build
where it differs from the previous generation's, at boot or at a refresh: `marketplace <name>:
<error>`. An error that stays the same is not logged again. A marketplace's `skipped` rows are not
logged.

**HTTP-45.** Each skip kb reports logs one line, kb's. The plugin layer's own line for that skip is
dropped, matched on its template and its number of arguments: a skipped command file, a skipped
agent file (of a plugin or of the whole set), a prompt left out of the set, a duplicate claim, a
duplicate skill folder, an
`agent_meta` refusal, and the `ERROR` for a skill folder it does not load. The plugin layer logs no line for a
`SKILL.md` deeper than a skill folder.

A rename (AGT-8, PRM-44) logs one line too, kb's, at `INFO`: `library <name> serves <agent or
prompt> <served name>: <reason>`. An `unserved` row logs one at `WARNING`.

**HTTP-46.** A skill folder or agent file the plugin layer skips that kb's harvest never found is
no row. kb logs it once, `'<path>' of plugin <id> is not served: <reason>`, unless it is an agent
`agent_meta` refused, which AGT-6 logs, or one whose rename or address is taken, which the library's
`unserved` line says.

**HTTP-47.** Three kinds of skip are logged by nobody: a command file kb did not select (PRM-4),
whether kb's reader skips it or the plugin layer does before the reader sees it; each skip met
by a plugin the layer refuses in every library, whose conflict line (LIB-29) says it serves
nothing; and each skill folder or agent file kb never found, in a plugin whose `commands`
entries include `.`, which covers every path.

## `POST /reindex`

**HTTP-12.** `/reindex` takes no input. It forces a rebuild of every fetch of this
generation, the marketplaces' and the held plugins' (LIB-42), without first comparing
fingerprints.

**HTTP-13.** A successful `/reindex` answers `200` with the `/health` body plus `rebuilt`: the fetch
keys rebuilt by this pass.

**HTTP-14.** `rebuilt` leaves out a fetch whose rebuild failed with the same status and error it
already had. It includes a fetch first materialised in this pass because a re-read
marketplace gained an entry on another repository that a library holds.

**HTTP-15.** When nothing is rebuilt, no snapshot is swapped in and `generation` does not move.

**HTTP-16.** A `/reindex` and the background refresh never rebuild at the same time; refreshes are
serialised and each swaps in one whole snapshot.

**HTTP-17.** If the rebuild raises, `/reindex` answers `500` with exactly
`{"status": "error", "error": "reindex failed; see the server log"}`. The exception and its
traceback go to the log at `ERROR`, with every configured credential redacted, and never into the
body.

## `GET /openapi.yaml`

**HTTP-18.** While `server.openapi` (`OPENAPI`, `--openapi`) is `false`, its default,
`/openapi.yaml` serves kb's OpenAPI `3.1.0` document as `text/yaml`. It is built once, when the
routes are registered, and the same text is served for the life of the process. When it is
`true`, kb registers no `/openapi.yaml` route of its own, because kubed-mcp refuses to start
beside a second route on its document's paths. kubed-mcp's own document answers
`/openapi.yaml`, and kubed-mcp serves `/openapi.json` and `/config.schema.json` besides. That
document leaves out `/reindex`.

**HTTP-19.** kb's document describes `/reindex`, and its `Health` schema is `components.catalogue`
of `/health`. Every plain route kb registers except `/openapi.yaml` itself MUST appear in its
`paths`. `/health`, `/started` and `/ready` are kubed-mcp's, and only kubed-mcp's own document
describes them.

**HTTP-20.** `info.title` is `mcp-kb`. `info.version` and `info.description` come from the installed
`kubed-mcp-kb` distribution's metadata; without one they are `0.0.0` and a fixed description.
`info.license` is MIT.

**HTTP-21.** With neither `auth.token` nor `oidc` set, the document declares `security: []`.

**HTTP-59.** With `auth.token` or `oidc` set, the document declares one security
scheme, `type: http` with `scheme: bearer`, whichever of the two is set, since a caller sends either
as a bearer. `/reindex` asks for it and lists a `401` response (HTTP-58). The document
itself keeps a top-level `security: []`, as it answers without a bearer (HTTP-56).

**HTTP-50.** The document's one server is `http://localhost:8000`, the Quick start's address. It
names no deployment's address.

**HTTP-22.** `openapi.yaml` in the repository is a generated copy for linting and is not committed.
It, and the wiki's Endpoints page, show the document as it is with sign-in set
(HTTP-59), so the bearer scheme and `/reindex`'s `401` are linted and shown; the page says they
apply only then.

## Sign-in

**HTTP-23.** With neither `auth.token` (CFG-22) nor `oidc` (CFG-23) set, no route and no MCP
request is authenticated, and the server's only credentials are the sources' outbound `auth`
(CFG-25). On stdio nothing is authenticated, whatever is set. The server has no write path.

**HTTP-54.** Over HTTP with `auth.token` or `oidc` set, a request to `/mcp` whose
bearer does not get in is refused with `401`, as kubed-mcp's AUTH-5 to AUTH-7 say, before kb reads
anything for it. With both set, a bearer that either lets in gets in.

**HTTP-55.** Whoever gets in is served the same. Who the caller is narrows no scope,
selects no library and changes no body, index, listing or instructions: a request's scope comes
from its own headers and query alone (SCP-1).

**HTTP-56.** `/health`, `/started`, `/ready` and `/openapi.yaml` answer without a
bearer, whatever is set, and so do the routes kubed-mcp serves its own document at while
`server.openapi` is on (HTTP-18). `/health` answers a caller with no bearer with its whole body,
`components.catalogue` included (HTTP-8).

**HTTP-24.** With neither `auth.token` nor `oidc` set, `/reindex` is open. Because it takes no
input, an unauthenticated caller can only make the server re-read what the config already names.

**HTTP-58.** Over HTTP with `auth.token` or `oidc` set, `/reindex` lets in the bearers
`/mcp` lets in (HTTP-54) and no other. A request whose bearer does not get in is refused before
anything is rebuilt, as kubed-mcp refuses a route it checks (its AUTH-13): `401`, the header
`WWW-Authenticate: Bearer` and the body `{"error": "unauthorized", "detail": null}`.
kubed-mcp's own document still leaves `/reindex` out (HTTP-18).

## Protocol eras

**HTTP-25.** The server answers both MCP eras that its FastMCP release supports: handshake-era
clients, which open with `initialize` and may hold a session (`mcp-session-id`), and modern clients
(MCP `2026-07-28`), which are sessionless and use `server/discover`.

**HTTP-26.** Both `initialize` and `server/discover` answers carry the server `instructions` built
for the caller, as in [scoping-and-instructions.md](scoping-and-instructions.md), in the shape
the request's Via gives (INS-20).

**HTTP-27.** Both handshakes alike advertise the `io.modelcontextprotocol/skills` and
`io.modelcontextprotocol/agents` extensions: the first once a plugin with a skill is served
(SKL-44), the second once one with a skill, an agent, a prompt file or a rule file is (AGT-1). Their methods are in [skills.md](skills.md) and [agents.md](agents.md).

**HTTP-28.** Asking for a missing prompt argument by elicitation happens only on a modern
connection whose client declared form elicitation, as in [prompts.md](prompts.md).

**HTTP-41.** The server names itself `mcp-kb` with the version HTTP-20 gives
`info.version`: the installed `kubed-mcp-kb` distribution's, or `0.0.0` without one. That is the
`serverInfo` of a handshake-era `initialize` answer, and the `io.modelcontextprotocol/serverInfo`
entry FastMCP stamps in a modern-era result's `_meta`. It is never FastMCP's own version.

**HTTP-42.** Both answers also carry `_meta["io.kubed/delivery"]`: kubed-mcp's report of what it
resolved for the request, from the `Kb-` and `X-MCP-` headers, their query parameters, kb's
defaults and its table of known clients. Its `resources` is the setting that lists the resource
pair (TOOL-2), and its `prefix` is the resource prefix every served address carries (GW-4, GW-11),
or `null`. Its `via` is the mode the instructions were written for. Its `max` is the cap resolved for the
request (SCP-3), or `"all"` for none.

**HTTP-29.** Every cacheable result (`tools/list`, `prompts/list`, `resources/list`,
`resources/templates/list`, `resources/read`, `server/discover`) carries `ttlMs` equal to the
shortest `refresh` interval in the config and `cacheScope: "private"`. A config with no `refresh`
sets neither. The Skills and Agents extensions' own results are in [skills.md](skills.md) and
[agents.md](agents.md).

**HTTP-30.** An HTTP request that carries an `mcp-session-id` is told once that the catalogue moved:
on its first request after the generation changes, the server sends
`notifications/resources/list_changed` and `notifications/prompts/list_changed` before answering.

**HTTP-31.** A session's first request records the current generation and announces nothing. An
HTTP request without `mcp-session-id` is never sent a list-changed notification.

**HTTP-32.** Failing to read or record a session's generation never fails the request.

## The container

**HTTP-33.** The image's entrypoint is `mcp-kb`, which serves by default; `mcp-kb schema` prints the
config JSON Schema and exits.

**HTTP-34.** The image sets `CONFIG_FILE=/etc/mcp-kb/config.yaml`, which names the config it ships
(HTTP-37), and `TRANSPORT=http`, its own choice over the `stdio` default. It also sets
`CACHE_DIR=/var/cache/mcp-kb`, `HOST=0.0.0.0` and `PORT=8000`, the same values as their defaults,
and `EXPOSE`s `8000`.

**HTTP-35.** The image runs as `USER 65534`. The user MUST be numeric, because a pod with
`runAsNonRoot: true` cannot verify a named user.

**HTTP-36.** `/var/cache/mcp-kb` exists in the image, is owned by `65534:65534` and is a `VOLUME`.

**HTTP-37.** The image ships an example config at `/etc/mcp-kb/config.yaml`, so it starts with no
config mounted. It bakes in no skills; everything served is read from the config's sources at
start.

**HTTP-43.** The image installs kb's `telemetry` extra, so the profiler and the OpenTelemetry
packages import in it. A plain install of the package carries neither; with a telemetry signal on
(CFG-15), such an install logs one warning per signal that is on, naming the extra, and serves
without that signal.

**HTTP-49.** The image sets `SERVICE_REPOSITORY=https://github.com/kubed-io/mcp-kb` and
`SERVICE_GIT_REF` to the commit it was built from. A build given no commit sets `SERVICE_GIT_REF`
empty, which is no label. Both are set after the image's last `RUN`.

**HTTP-60.** An image built from a commit that a release tag `v<version>` points at
reports that tag's version, as setuptools_scm reads a tag (`v0.4.0` is `0.4.0`): in `/health`'s `version`, in
`info.version` (HTTP-20) and in the `serverInfo` its clients get (HTTP-41). The final image holds
neither `.git` nor `.github/`.

**HTTP-61.** The image build fails when the commit it builds is one a release tag
`v<version>` points at and the version it installed is not that tag's. A build of any other commit
checks nothing.

**HTTP-38.** The process writes only under the cache directory, so the root filesystem MAY be
read-only when the cache directory is a writable mount.

**HTTP-39.** Every log line goes to stderr in one format, `<UTC time> <LEVEL> <logger>: <message>`,
at the level set by `logging.level` (`LOG_LEVEL`, `--log-level`, default `INFO`) for every
logger in the process. `LOG_LEVEL` is read case-insensitively, so `debug` is `DEBUG`.

**HTTP-40.** Per-request traffic lines (uvicorn's access log, httpx's per-request lines) are
written only when the level is `DEBUG`.

**HTTP-48.** On a stop with clients connected, each open `subscriptions/listen` stream ends
cleanly. HTTP calls in flight get `server.graceful_timeout` seconds (`GRACEFUL_TIMEOUT`,
`--graceful-timeout`, 15 by default) to finish. The pod's termination grace period must be longer.

## The resource tools

**TOOL-1.** The server has two tools, kubed-mcp's resource pair (DLV-6). It is registered once kb
adds its first plugin to the plugin set, which needs a plugin with a skill, an agent, a prompt
file or a rule file, and listed by the request's resources setting (DLV-2).

| Tool | Mirrors | Listed when the request says |
|---|---|---|
| `list_resources` | `resources/list` | `Kb-Resources: off`, `X-MCP-Resources: off` or `?resources=off`, or the client is VS Code, claude.ai or Gemini on the web (TOOL-2), or Show names it (TOOL-14) |
| `read_resource` | `resources/read` | `Kb-Resources: off`, `X-MCP-Resources: off` or `?resources=off`, or the client is VS Code, claude.ai or Gemini on the web (TOOL-2), or Show names it (TOOL-14) |

**TOOL-2.** A request that declares nothing sees no tools in `tools/list`, unless
kubed-mcp names its client one that reads no resources (DLV-15): `vscode`, `claude-ai` or
`gemini-web`. It names it by `Kb-Client`, `X-MCP-Client` or `?client=`, in that order; else by a
`clientInfo.name` starting `Visual Studio Code` (`vscode`), `Anthropic/ClaudeAI` (`claude-ai`) or
`Gemini` (`gemini-web`), matched with case, the longest prefix winning, so
`gemini-cli-mcp-client` is no `Gemini`; else, when its `clientInfo` matches no client kubed-mcp
knows or it sends none, by a `User-Agent` whose first product is `Claude-User` (`claude-ai`);
else, only when it sends no `clientInfo`, by one whose first product is `Google` (`gemini-web`),
a last guess. Products are matched without case, and a gateway's own `clientInfo` (a name starting
`agentgateway`, in any case) counts as none. That client is taken to declare resources off, and
sees the resource pair. A client that names itself otherwise (`?client=foo`) is not, whatever its
`clientInfo`. A resources setting the request sends beats the known client, in TOOL-4's order.

**TOOL-3.** `off`, `false`, `0`, `no` and `none` declare resources off, and `on`, `true`, `1` and
`yes` on, ignoring case and surrounding space. Any other value is passed over for the next source
with a warning, and none means on unless TOOL-2's known clients say otherwise (DLV-2).

**TOOL-4.** The `Kb-` header beats the `X-MCP-` one, which beats the query parameter (SCP-3). Only
the first value of the winning one counts, and an empty value counts as not sent.

**TOOL-5.** Hiding is a listing decision only: either tool is callable whether or not it is
listed.

**TOOL-14.** Show (`Kb-Show`, `X-MCP-Show` or `?show=`, read as SCP-3 says; the config's
`delivery.show` with none) is a comma-separated list of tool names, or `none`. A tool it names
is listed whatever the resources setting says, and a name the server has no tool for lists
nothing (DLV-22).

**TOOL-6.** Both tools are annotated `readOnlyHint: true`, `destructiveHint: false`,
`idempotentHint: true` and `openWorldHint: false`, with a title: "List resources" and "Read a
resource" (DLV-6).

**TOOL-7.** Either tool is held to the caller's scope exactly as the feature it mirrors is. A
scope that names nothing refuses a tool call like any other request
([scoping-and-instructions.md](scoping-and-instructions.md)).

## `list_resources` and `read_resource`

**TOOL-8.** `list_resources` takes no arguments and returns a JSON object whose
`resources` is the rows `resources/list` returns for the same request, each as it is on the wire.
Its result shape and both tools' descriptions are kubed-mcp's (DLV-6): kb sets no words of its own
(DLV-25), so they teach neither kb's URI grammar nor its scope settings. For a client kubed-mcp
names `gemini-web`, `read_resource`'s description in `tools/list` is kubed-mcp's, a blank line,
then the instructions INS-1 builds for that `tools/list` request (DLV-26).

**TOOL-10.** `read_resource` takes one argument, `uri`, and reads it through `resources/read`, so
the same middleware, scope and addressing apply. Text comes back as text, a `text/*` or SVG blob
that is UTF-8 as its text, an image blob as image content, and any other blob as a JSON description
saying it is not returned as text (DLV-6).

**TOOL-11.** Both tools are kubed-mcp's (DLV-6). `list_resources` writes the prefix into each
row's `uri` (GW-5); `read_resource` returns what `resources/read` returns, its prefix included
(SKL-41), and taking the prefix off its `uri` is GW-4's. Addressing is in [skills.md](skills.md).

**TOOL-12.** A `read_resource` that finds nothing is an error result (`isError: true`)
carrying the message `resources/read` fails with, hint included, as kubed-mcp hands it on:
`Resource not found: '<uri>'. <hint>` when the URI is a library or a folder of library files with
no `_index.md` in the caller's scope (SKL-34), and `Resource not found: '<uri>'` otherwise. A
directory with an `_index.md` in scope reads as it (SKL-70). Behind a prefix, kubed-mcp writes the error's text in the gateway
form, as it writes a result (GW-17), so `<uri>` is quoted as `skill://kb/…` whichever form was
sent.

**TOOL-13.** An out-of-scope URI and an absent one give the same `read_resource` error.
