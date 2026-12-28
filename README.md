# 📚 mcp-kb

<!-- mcp-name: io.kubed/mcp-kb -->

**Every skill, one address.** mcp-kb is a self-hosted [MCP][] server for [Agent Skills][] and
prompts. Name your git repositories, [Nextcloud][] folders and plugin marketplaces once, and every
agent you run reads from them, each one limited to the shelf you give it. 🗂️

[![🧪 Test](https://github.com/kubed-io/mcp-kb/actions/workflows/test.yml/badge.svg)](https://github.com/kubed-io/mcp-kb/actions/workflows/test.yml)
[![🛡️ Quality](https://github.com/kubed-io/mcp-kb/actions/workflows/quality.yml/badge.svg)](https://github.com/kubed-io/mcp-kb/actions/workflows/quality.yml)
[![📸 Image Builder](https://github.com/kubed-io/mcp-kb/actions/workflows/image.yml/badge.svg)](https://github.com/kubed-io/mcp-kb/actions/workflows/image.yml)
[![📖 Wiki](https://github.com/kubed-io/mcp-kb/actions/workflows/wiki.yml/badge.svg)](https://github.com/kubed-io/mcp-kb/wiki)
[![License: MIT](https://img.shields.io/badge/License-MIT-blue.svg)](https://github.com/kubed-io/mcp-kb/blob/main/LICENSE)
[![Release](https://img.shields.io/github/v/release/kubed-io/mcp-kb?logo=github)](https://github.com/kubed-io/mcp-kb/releases)
[![PyPI](https://img.shields.io/pypi/v/kubed-mcp-kb?logo=pypi&logoColor=white)](https://pypi.org/project/kubed-mcp-kb/)
[![Docker](https://img.shields.io/docker/v/kubed/mcp-kb?sort=semver&logo=docker&logoColor=white&label=docker)](https://hub.docker.com/r/kubed/mcp-kb)
[![MCP Registry](https://img.shields.io/badge/dynamic/json?url=https%3A%2F%2Fregistry.modelcontextprotocol.io%2Fv0.1%2Fservers%2Fio.kubed%252Fmcp-kb%2Fversions%2Flatest&query=%24.server.version&label=MCP%20Registry)](https://registry.modelcontextprotocol.io/v0.1/servers/io.kubed%2Fmcp-kb/versions/latest)
[![FastMCP](https://img.shields.io/badge/FastMCP-4-8a2be2)](https://gofastmcp.com/)

---

## 🗂️ Skills from where they already live

Your skills don't have to move. mcp-kb reads them from git, from a [WebDAV][] server such as
[Nextcloud][], and from local folders, [Kubernetes][] ConfigMap mounts included. The image bakes
nothing in: the server fetches what your config names when it starts.

Pin a git library to a commit and it serves the same bytes a year from now. Put `cache: live` on a
Nextcloud source and a file you save there reaches your agents on their next reads, with no restart
and no rebuild. To try this config, replace `cloud.example.com/remote.php/dav/files/kb` with your
Nextcloud's files address, keep your skills in a `runbooks/skills/` folder there, and set
`NEXTCLOUD_USER` and `NEXTCLOUD_PASSWORD` (an app password):

```yaml
sources:
- name: github
  url: git+https://github.com
- name: nextcloud
  url: webdav+https://cloud.example.com/remote.php/dav/files/kb
  auth:
    username: env://NEXTCLOUD_USER
    password: env://NEXTCLOUD_PASSWORD
  cache: live

marketplaces:
- name: superpowers
  source: github://obra/superpowers?ref=b36e0829c6d0140e93cfef2ca599b1b07d4a7797
  library: true

plugins:
- name: runbooks
  source: nextcloud://runbooks

libraries:
- name: ops
  plugins: [runbooks]
```

📖 [Sources][wiki-sources] · [The config file][wiki-config-file]

---

## 🛍️ Plugin marketplaces, as published

List a repository that publishes a plugin `marketplace.json`, the catalogue format [Claude Code][]
reads, under `marketplaces:`, and its plugins arrive split, with the descriptions, categories and
tags their authors gave them. That is why the `superpowers` marketplace above needs nothing but its
address, and `library: true` serves it whole as a library.

To add something a marketplace doesn't ship, declare your own plugin against the same repository.
It is served beside theirs from the same clone, and theirs stays as published.

📖 [Libraries][wiki-libraries] · [Plugins][wiki-plugins]

---

## 🎯 Each agent gets its own shelf

One server can feed many narrow agents. Put a library, a category or a tag on the MCP URL and that
client sees that part of the catalogue and nothing else, in listings, reads and prompts alike. With
the bundled example running:

```text
http://localhost:8000/mcp?library=grafana
http://localhost:8000/mcp?category=design
http://localhost:8000/mcp?tag=penpot
```

The model can't reach past its shelf. No tool takes a scope as an argument, and a skill outside it
reads as not found. Send the same setting as a header, such as `Kb-Library`, and the header wins
over the URL, so a scope pinned in a credential or a gateway route can't be edited away. A typo
fails at once and names the libraries that do exist.

📖 [Scoping][wiki-scoping] · [Parameters and headers][wiki-parameters]

---

## 💬 Prompts from Claude commands and Copilot prompt files

A skill is for the model to pick up when it decides to. A prompt is for a person, who picks it and
fills in a few arguments: Claude Code lists them as slash commands. mcp-kb reads Claude Code
commands, [Copilot][] `.prompt.md` files and a format of its own, and serves each as an MCP prompt,
scoped like everything else:

```markdown
---
description: Debug a workload's recent logs in Loki.
arguments:
- name: app
  required: true
- name: since
  default: 1h
---
Investigate the logs of {{ app }} over the last {{ since }}.
```

A Claude command's `$ARGUMENTS` and a Copilot file's `${input:name}` become arguments the same
way. Nothing in a prompt file is ever run.

📖 [Prompts][wiki-prompts]

---

## 🪞 Resources for agents that read them, tools for the rest

A skill is something an agent reads, so mcp-kb serves skills as MCP resources, and a client that
reads resources sees no tools at all. Plenty of clients only call tools, [n8n][]'s MCP Client Tool
among them. Add `?resources=off` and they get two tools that mirror the resource calls,
`list_resources` and `read_resource`. [VS Code][], [claude.ai][] and [Gemini][] on the web get
them without asking.

```text
http://localhost:8000/mcp?resources=off
```

📖 [Tools][wiki-tools] · [Connecting n8n][wiki-installing-n8n]

---

## 🔤 One address for every skill

Every file is a `skill://` address in the shape of the [MCP Skills extension][Skills extension],
such as `skill://grafana/grafana-core/dashboarding/SKILL.md`. An agent starts at a library's
`_index.md` and reads down, so it loads only the skills it needs.

Clients that speak the extension can call `skills/list` and `skills/get` instead. They return each
skill's frontmatter and every file it ships, with a SHA-256 digest of each.

📖 [Skills][wiki-skills]

---

## 📦 Install

PyPI

```sh
pip install kubed-mcp-kb
mcp-kb
```

uvx

```sh
uvx kubed-mcp-kb
```

Docker Hub

```sh
docker run -i --rm kubed/mcp-kb --transport stdio
```

MCP Registry · [io.kubed/mcp-kb][registry entry]

The image serves a bundled example. pip and [uvx][] start with an empty catalogue until you set two
variables: `CONFIG_FILE`, your config, and `CACHE_DIR`, a folder they can write. In a POSIX shell,
this writes a config that serves one library from GitHub and starts the server with it (after a pip
install, run `mcp-kb` in place of `uvx kubed-mcp-kb`):

```sh
cat > config.yaml <<'EOF'
sources:
- name: github
  url: git+https://github.com
marketplaces:
- name: superpowers
  source: github://obra/superpowers?ref=b36e0829c6d0140e93cfef2ca599b1b07d4a7797
  library: true
EOF
CONFIG_FILE=config.yaml CACHE_DIR=.cache uvx kubed-mcp-kb
```

📖 [Installing][wiki-installing] has the client entries for a server your client starts.

---

## 🚀 Quick start

With [Docker][] running, this starts the bundled example from any folder, in PowerShell, Command
Prompt or a POSIX shell:

```text
docker run --name mcp-kb -d -p 127.0.0.1:8000:8000 --mount type=volume,source=mcp-kb-cache,target=/var/cache/mcp-kb kubed/mcp-kb:latest
```

The first start fetches four marketplaces pinned on GitHub before it opens the port, about 15 seconds
once the image is pulled. Follow it with `docker logs -f mcp-kb`. When
`http://localhost:8000/ready` answers, ask how many skills loaded (this needs [jq][]):

```sh
curl -s http://localhost:8000/health | jq .components.catalogue.skills
```

Then point your MCP client at `http://localhost:8000/mcp`.

📖 [Quick start][wiki-quick-start] for your own config or Python without Docker ·
[Installing][wiki-installing] for Claude Code, n8n and VS Code · [Deployment][wiki-deployment] for
Kubernetes

---

## 🧭 Where next

- [The wiki][wiki] starts with [How it works][wiki-how-it-works], then a page per task.
- Look something up in [Configuration][wiki-configuration], [Parameters and headers][wiki-parameters]
  or [Endpoints][wiki-endpoints]. When something is missing, [Operations][wiki-operations] says
  where to look.
- mcp-kb is built on [kubed-mcp][], the [FastMCP][] layer it shares with its siblings
  [selenium-flow][], a browser on your [Selenium Grid][] for agents, and [Hotline][], which puts your
  agents in touch with each other.
- To change mcp-kb, start with [CONTRIBUTING.md][contributing], then [AGENTS.md][agents] and
  [the spec][spec].
- Questions and bugs go to [the issues][issues].

---

## 🔗 References

- [Model Context Protocol][MCP], the protocol mcp-kb serves
- [Agent Skills][], the skill format
- [MCP Skills extension][Skills extension], the `skill://` addresses and `skills/list`
- [FastMCP][], the Python framework underneath
- [WebDAV][] and [Nextcloud][], one of the places skills can live
- [Claude Code][] and [Copilot][], whose command and prompt files mcp-kb serves
- [n8n][] and [VS Code][], two clients with their own setup
- [Docker Hub][docker-hub-image], [PyPI][pypi-project] and the [MCP Registry][registry entry], where
  releases are published

---

## 📜 Licence

MIT. See [LICENSE][license].

[Agent Skills]: https://agentskills.io/
[agents]: https://github.com/kubed-io/mcp-kb/blob/main/AGENTS.md
[Claude Code]: https://code.claude.com/docs/en/overview
[claude.ai]: https://claude.ai/
[contributing]: https://github.com/kubed-io/mcp-kb/blob/main/CONTRIBUTING.md
[Copilot]: https://github.com/features/copilot
[Docker]: https://www.docker.com/
[docker-hub-image]: https://hub.docker.com/r/kubed/mcp-kb
[FastMCP]: https://gofastmcp.com/
[Gemini]: https://gemini.google.com/
[Hotline]: https://github.com/kubed-io/hotline
[issues]: https://github.com/kubed-io/mcp-kb/issues
[jq]: https://jqlang.org/
[kubed-mcp]: https://github.com/kubed-io/quick-mcp
[Kubernetes]: https://kubernetes.io/
[license]: https://github.com/kubed-io/mcp-kb/blob/main/LICENSE
[MCP]: https://modelcontextprotocol.io/
[n8n]: https://n8n.io/
[Nextcloud]: https://nextcloud.com/
[pypi-project]: https://pypi.org/project/kubed-mcp-kb/
[registry entry]: https://registry.modelcontextprotocol.io/v0.1/servers/io.kubed%2Fmcp-kb/versions/latest
[selenium-flow]: https://github.com/kubed-io/selenium-flow
[Selenium Grid]: https://www.selenium.dev/documentation/grid/
[Skills extension]: https://modelcontextprotocol.io/extensions/skills/overview
[spec]: https://github.com/kubed-io/mcp-kb/tree/main/docs/superpowers/specs
[uvx]: https://docs.astral.sh/uv/guides/tools/
[VS Code]: https://code.visualstudio.com/
[WebDAV]: https://datatracker.ietf.org/doc/html/rfc4918
[wiki]: https://github.com/kubed-io/mcp-kb/wiki
[wiki-config-file]: https://github.com/kubed-io/mcp-kb/wiki/Config-File
[wiki-configuration]: https://github.com/kubed-io/mcp-kb/wiki/Configuration
[wiki-deployment]: https://github.com/kubed-io/mcp-kb/wiki/Deployment
[wiki-endpoints]: https://github.com/kubed-io/mcp-kb/wiki/Endpoints
[wiki-how-it-works]: https://github.com/kubed-io/mcp-kb/wiki/How-It-Works
[wiki-installing]: https://github.com/kubed-io/mcp-kb/wiki/Installing
[wiki-installing-n8n]: https://github.com/kubed-io/mcp-kb/wiki/Installing#n8n
[wiki-libraries]: https://github.com/kubed-io/mcp-kb/wiki/Libraries
[wiki-operations]: https://github.com/kubed-io/mcp-kb/wiki/Operations
[wiki-parameters]: https://github.com/kubed-io/mcp-kb/wiki/Parameters-and-Headers
[wiki-plugins]: https://github.com/kubed-io/mcp-kb/wiki/Plugins
[wiki-prompts]: https://github.com/kubed-io/mcp-kb/wiki/Prompts
[wiki-quick-start]: https://github.com/kubed-io/mcp-kb/wiki/Quick-Start
[wiki-scoping]: https://github.com/kubed-io/mcp-kb/wiki/Scoping
[wiki-skills]: https://github.com/kubed-io/mcp-kb/wiki/Skills
[wiki-sources]: https://github.com/kubed-io/mcp-kb/wiki/Sources
[wiki-tools]: https://github.com/kubed-io/mcp-kb/wiki/Tools
