# 📚 mcp-kb

<!-- mcp-name: io.kubed/mcp-kb -->

**An MCP knowledge base.** Skills, prompts and agent material collected from git, WebDAV and folders into one catalogue, served as resources — or as tools, for clients without them. 🗂️

[![🧪 Test](https://github.com/kubed-io/mcp-kb/actions/workflows/test.yml/badge.svg)](https://github.com/kubed-io/mcp-kb/actions/workflows/test.yml)
[![🛡️ Quality](https://github.com/kubed-io/mcp-kb/actions/workflows/quality.yml/badge.svg)](https://github.com/kubed-io/mcp-kb/actions/workflows/quality.yml)
[![📸 Image Builder](https://github.com/kubed-io/mcp-kb/actions/workflows/image.yml/badge.svg)](https://github.com/kubed-io/mcp-kb/actions/workflows/image.yml)
[![📖 Wiki](https://github.com/kubed-io/mcp-kb/actions/workflows/wiki.yml/badge.svg)](https://github.com/kubed-io/mcp-kb/wiki)
[![License: MIT](https://img.shields.io/badge/License-MIT-blue.svg)](LICENSE)
[![Release](https://img.shields.io/github/v/release/kubed-io/mcp-kb?logo=github)](https://github.com/kubed-io/mcp-kb/releases)
[![PyPI](https://img.shields.io/pypi/v/kubed-mcp-kb?logo=pypi&logoColor=white)](https://pypi.org/project/kubed-mcp-kb/)
[![Docker](https://img.shields.io/docker/v/kubed/mcp-kb?sort=semver&logo=docker&logoColor=white&label=docker)](https://hub.docker.com/r/kubed/mcp-kb)
[![MCP Registry](https://img.shields.io/badge/dynamic/json?url=https%3A%2F%2Fregistry.modelcontextprotocol.io%2Fv0.1%2Fservers%2Fio.kubed%252Fmcp-kb%2Fversions%2Flatest&query=%24.server.version&label=MCP%20Registry)](https://registry.modelcontextprotocol.io/v0.1/servers/io.kubed%2Fmcp-kb/versions/latest)
[![FastMCP](https://img.shields.io/badge/FastMCP-4-8a2be2)](https://gofastmcp.com/)

---

## The whole idea, in one breath

Your [Agent Skills](https://code.claude.com/docs/en/skills) and prompts are scattered — a plugin marketplace on GitHub, a folder somebody edits in Nextcloud, a ConfigMap in the cluster. Name them in one config file and every agent reads them from one address space, over MCP.

```
sources (git · WebDAV · folders)  ──▶  plugins  ──▶  libraries  ──▶  agents (resources, or tools)
```

**The image bakes nothing.** A source is a dependency — a URL and a credential that is a *reference* to an environment variable rather than a value — and a plugin is a folder under one, pinned to a commit, fetched at container start into a cache volume. Point a library at somebody's `marketplace.json` and its plugins arrive already split, with the categories and tags they publish. 🪄

---

## 🔤 One address space

Everything served is a `skill://` URI, and reading one is the only operation there is. The grammar follows the [MCP Skills extension](https://modelcontextprotocol.io/extensions/skills/overview): the library and folder are a prefix, and the last segment before the file is always the skill's name.

```
skill://<library>/_index.md                  an index: the library's folders and skills
skill://<library>/<folder>/_index.md         the same, one folder down
skill://<library>/<folder>/<skill>/SKILL.md  that skill's instructions
skill://<library>/<folder>/<skill>/_manifest what else it ships
skill://<library>/<folder>/<skill>/<path>    one of those files
skill://<library>/_files.md                  what the library ships outside its skills
skill://<library>/<path>                     one of those files
```

A library, a folder or a skill's own directory is not a file — reading one is not found, and the error names the file to read instead. Progressive disclosure lives in the addresses rather than in a tool list, so the listing names each skill's `SKILL.md`; indexes read, unlisted.

Skills-aware clients can also use `skills/list` (send `Kb-Via: extension`) and `skills/get`. The server advertises `io.modelcontextprotocol/skills` and returns each skill's frontmatter and complete file manifest, with SHA-256 digests of the bytes served by `resources/read`. The same library, category and tag scopes apply.

Agent-aware clients can call `agents/list` and `agents/get` for the subagents your plugins ship. This is **experimental**: it follows the MCP Agent Discovery draft (agents-wg proposal 0000 at `137d88b`), and the same library, category and tag scopes apply.

📖 [Skills](https://github.com/kubed-io/mcp-kb/wiki/Skills) · [Agents](https://github.com/kubed-io/mcp-kb/wiki/Plugins#agents-experimental)

---

## 🪞 Resources first, tools as a mirror

MCP already has a primitive for material an agent reads, and it is the **resource**. So resources are the interface, and a client that speaks them sees *no tools at all* (VS Code is listed the resource pair).

Many clients only implement tools — n8n's MCP Client Tool above all — and to those a resource-only server looks empty. They get the same interface as two tools, revealed with `?resources=off`:

| Tool | Mirrors |
|---|---|
| `list_resources()` | `resources/list` — the same `uri`/`name`/`description` rows |
| `read_resource(uri)` | `resources/read` — the same URI |

The vocabulary is the protocol's own, so an agent that can drive MCP resources can drive these with nothing new to learn. The pair is hidden from a client that has the real feature, and stays callable either way. A tools-only client reads prompt files with `?listed=prompts`, which lists them, and `read_resource`.

📖 [Tools](https://github.com/kubed-io/mcp-kb/wiki/Tools) · [Installing](https://github.com/kubed-io/mcp-kb/wiki/Installing)

---

## 🎯 One server, many narrow agents

A client can be given part of the catalogue and no more, and the narrowing is a **ceiling the model cannot widen past** — enforced on resources, prompts and both tools alike:

| On the MCP URL | Header | Sees |
|---|---|---|
| `?library=grafana` | `Kb-Library` | that whole library |
| `?category=observability` | `Kb-Category` | every library listing that category, and every plugin declaring it |
| `?tag=oncall,runbooks` | `Kb-Tag` | what carries **both** tags; repeat the parameter for any-of |
| `?library=grafana&tag=oncall` | all three | the tagged part of that one library |

The old `X-Skill-*` header names still work, but a pin set under one no longer holds against a client-sent `Kb-` header: move pins to the `Kb-` names.

A header beats the URL, which is what makes a scope pinned inside a credential something the caller cannot edit away. It is a plumbed constant, never a tool argument — there is no way for a model to ask for material it was not given.

A client connects already knowing what each library in its scope is for: the server's instructions are built from them.

📖 [Scoping](https://github.com/kubed-io/mcp-kb/wiki/Scoping)

---

## 🔌 Sources, plugins, libraries

Three lists. A **source** is a backend named once. A **plugin** is a folder of skills and prompts at a path under it. A **library** is the first segment of every URI, and is a marketplace, a list of plugins, or a query:

```yaml
sources:
- name: github
  url: git+https://github.com

plugins:
- name: house-prompts
  category: operations
  source: file:///srv/prompts
  prompts: ["*.md"]

libraries:
- name: grafana
  source: github://grafana/skills?ref=51d33e71e191b409bbd25fc7be2684c610d18166
  plugins: [house-prompts]
```

| Scheme | Backend |
|---|---|
| `file:///path` | a directory on this machine, served in place — ConfigMap mounts included |
| `git+https://`, `git+http://`, `git+file://` | a git remote, cloned bare — shallow over the network, whole for `git+file://` (libgit2's local transport refuses a shallow fetch) — and exported at a commit |
| `webdav+https://`, `webdav+http://` | a WebDAV folder — Nextcloud above all — copied into the cache |

A plugin's address is `<source>://<path>[//<subdir>][?ref=<ref>]`, go-getter's grammar, the one kustomize reads. Pin a `?ref=` and the image serves the same bytes in a year; track a branch, give the source a `refresh:`, and something goes and looks. `cache: live` on a WebDAV source revalidates its files by ETag in the background, as they are read, so **a file edited in Nextcloud is served within seconds, with no refresh**. A credential lives on the source and is always an `{env: NAME}` reference — a URL carrying its own `user:token@` is refused.

Nothing about a marketplace's plugin is editable here: to change one, declare your own plugin against the same repository, which costs no second clone.

📖 [Plugins](https://github.com/kubed-io/mcp-kb/wiki/Plugins) · [Sources](https://github.com/kubed-io/mcp-kb/wiki/Sources) · [Configuration](https://github.com/kubed-io/mcp-kb/wiki/Configuration)

---

## 💬 Prompts

A skill is read by the model when it decides to. A **prompt** is picked by a person, who fills in a few arguments first — Claude Code lists them as slash commands. Point the server at a Claude Code command, a Copilot `.prompt.md` or one of its own files and **the same MCP prompt comes out**, with the same libraries, tags and scopes as everything else:

```markdown
---
description: Debug a workload's recent logs in Loki with the Grafana MCP server.
arguments:
- name: app
  required: true
- name: since
  default: 1h
---
Investigate the logs of **{{ app }}** over the last {{ since }}.
```

Double braces, because prompt bodies here are full of LogQL and JSON. A Claude command's `$ARGUMENTS` and a Copilot file's `${input:name:hint}` become arguments the same way. `${CLAUDE_PLUGIN_ROOT}` is rendered as an address you can read; `${selection}` and friends name things only a client has, so they are served exactly as written, and nothing fetched is ever executed.

📖 [Prompts](https://github.com/kubed-io/mcp-kb/wiki/Prompts)

---

## 📦 Install

Three ways to run it as a stdio MCP server. Outside the image, set `CONFIG_FILE` to your config and `CACHE_DIR` to a folder you can write; the image serves its built-in example.

```bash
pip install kubed-mcp-kb    # then run: mcp-kb
uvx kubed-mcp-kb
docker run -i --rm kubed/mcp-kb --transport stdio
```

It is `io.kubed/mcp-kb` in the [MCP Registry](https://registry.modelcontextprotocol.io). Client setup is in [Installing](https://github.com/kubed-io/mcp-kb/wiki/Installing#on-your-machine-over-stdio).

---

## 🚀 Running it

With Docker running, start the bundled example from any directory — no clone or host config needed. This command works in PowerShell, Command Prompt and POSIX shells:

```text
docker run --name mcp-kb -d -p 127.0.0.1:8000:8000 --mount type=volume,source=mcp-kb-cache,target=/var/cache/mcp-kb kubed/mcp-kb:latest
```

The first start fetches four pinned GitHub libraries; follow progress with `docker logs -f mcp-kb`. Once ready, check `http://localhost:8000/ready` and connect your MCP client to `http://localhost:8000/mcp`.

For custom config mounts, native Python setup on Windows or POSIX, and container lifecycle commands, see the **[Quick start](https://github.com/kubed-io/mcp-kb/wiki/Quick-Start)**.

📖 [Deployment](https://github.com/kubed-io/mcp-kb/wiki/Deployment) · [Installing](https://github.com/kubed-io/mcp-kb/wiki/Installing)

---

## ⚙️ Configuration

There is one config. Every row below after the first is an item of it, and each can be set in the config file too: containers are configured with env vars, developers reach for flags. A flag beats its env var, which beats the file, which beats the default. `mcp-kb --help` lists them all.

| Env | Flag | Default | Notes |
|---|---|---|---|
| `CONFIG_FILE` | `--config-file` | none (the image: `/etc/mcp-kb/config.yaml`) | The YAML config file; none is read unless named |
| `KB_SOURCES` | `--sources` | `[]` | The config's `sources`, as JSON |
| `KB_PLUGINS` | `--plugins` | `[]` | The config's `plugins`, as JSON |
| `KB_LIBRARIES` | `--libraries` | `[]` | The config's `libraries`, as JSON |
| `CACHE_DIR` | `--cache-dir` | `/var/cache/mcp-kb` | Where a non-`file://` source materialises, and where `index.json` lives |
| `TRANSPORT` | `--transport` | `stdio` (the image: `http`) | `stdio` or `http` |
| `HOST` | `--host` | `0.0.0.0` | Bind address, http only |
| `PORT` | `--port` | `8000` | Port, http only |
| `LOG_LEVEL` | `--log-level` | `INFO` | The level for every logger in the process |
| `GRACEFUL_TIMEOUT` | `--graceful-timeout` | 15 | Seconds in-flight calls get to finish on a stop |
| `TELEMETRY_*` | `--telemetry-*` | kubed-mcp's | The `telemetry` section: profiles, traces and metrics |
| `DELIVERY_*` | `--delivery-*` | none | The `delivery` section: the defaults for `resources`, `listed`, `via` and `max` |

Profiles to Pyroscope and OpenTelemetry traces and metrics are switched on in the `telemetry` section (`profiles: http://pyroscope.example.com:4040`, `otel: true`, or `TELEMETRY_PROFILES` and `TELEMETRY_OTEL=true`), with metrics pushed over OTLP or scraped from the exporter's own port with `OTEL_METRICS_EXPORTER=prometheus`. The image ships the packages, and a pip install needs `kubed-mcp-kb[telemetry]`.

Per request, on the MCP URL — each with a header form that beats it:

| Parameter | Header | Does |
|---|---|---|
| `?resources=off` | `X-MCP-Resources` | Reveals the resource tools |
| `?library=<name>` | `Kb-Library` | Restricts this client to one library, by name |
| `?category=<name>` | `Kb-Category` | Restricts it to the libraries listing that category and the plugins declaring it |
| `?tag=a,b` | `Kb-Tag` | Restricts it to what carries all of those tags; repeat for any-of |
| `?listed=` | `Kb-Listed` | What the listing holds: `skills` (the default), `prompts`, `agents`, `rules` or `none` |
| `?max=<n>` | `Kb-Max` | Lists at most n skills (100 by default); all for every one |
| `?prefix=kb+` | `Kb-Resource-Prefix` | Writes a gateway's form of every address in text: `skill://kb/x` for a skill, `kb+prompt://x` for the rest |

The old `X-Skill-*` and `X-MCP-Resource-Prefix` names (and `?categories=`, `?tags=`) still work, though a pin under an old header yields to a client-sent `Kb-` one.

`mcp-kb schema` prints the config JSON Schema, which is also committed as `config.schema.json` for an editor to validate against live.

📖 [Configuration](https://github.com/kubed-io/mcp-kb/wiki/Configuration)

---

## 🩺 Operations

`GET /health` is the liveness probe, and `GET /ready` and `GET /started` are the others. kb's part of `/health` is `components.catalogue`, which reports the generation being served, the skill and prompt counts, and three maps: the **libraries** and what each serves, the **plugins** and what each yielded, and the **fetches** — one per materialised tree — each `ok`, `stale` or `failed`. It needs no credentials and answers 200 whenever the process is serving, *including* when a fetch failed to load: one unreachable remote must not take a working catalogue down.

`POST /reindex` rebuilds every fetch now and answers with the same report plus what it rebuilt. `GET /openapi.yaml` is the machine-readable contract.

📖 [Operations](https://github.com/kubed-io/mcp-kb/wiki/Operations) · [Endpoints](https://github.com/kubed-io/mcp-kb/wiki/Endpoints)

---

## 🛠 Contributing

Setup, the layout, what is generated and what is not, and what CI will say about
it: [CONTRIBUTING.md](CONTRIBUTING.md). The rules worth reading before changing
behaviour are [AGENTS.md](AGENTS.md). What the server does, requirement by
requirement, is [the spec](docs/superpowers/specs/).

---

## 🔗 References

- [Model Context Protocol](https://modelcontextprotocol.io/) · [FastMCP](https://gofastmcp.com/)
- [Agent Skills](https://code.claude.com/docs/en/skills) · [the skill format](https://code.claude.com/docs/en/skills#skill-structure)
- [The wiki](https://github.com/kubed-io/mcp-kb/wiki) · [Docker Hub](https://hub.docker.com/r/kubed/mcp-kb)

---

## 📜 Licence

MIT. See [LICENSE](LICENSE).
