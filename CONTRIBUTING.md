# Contributing

Thanks for looking. This page gets you from a clone to a passing test run, then covers where
things live, what is generated, and what CI checks on a pull request.

## A passing test run

You need Python 3.11 or newer and git. From an empty folder:

```bash
git clone --recurse-submodules https://github.com/kubed-io/mcp-kb.git
cd mcp-kb
python -m venv .venv
. .venv/bin/activate
pip install -e ".[test]"
ruff check .
ruff format --check .
pytest
```

The suite takes about two minutes and needs no network: the tests build a synthetic skills tree in
[`tests/conftest.py`](tests/conftest.py), and [`tests/webdav_server.py`](tests/webdav_server.py)
runs a real [WebDAV][] server on loopback. `--recurse-submodules` checks out the wiki at `wiki/`.
In a clone without it, run `git submodule update --init`; nothing in the build needs the wiki, but
the wiki tests skip without it.

[Ruff][] checks the whole checkout, tests included. Its rules and the one documented exception are
under `[tool.ruff.lint]` in [`pyproject.toml`](pyproject.toml), and the line limit is 88 columns.
Ruff also formats the Python, but not the Markdown or the wiki (`[tool.ruff.format]`): `ruff format .`
fixes whatever `ruff format --check .` flags. The commit that first formatted everything is listed in
[`.git-blame-ignore-revs`](.git-blame-ignore-revs), and GitHub's blame skips it. To make a local
`git blame` skip it too, run `git config blame.ignoreRevsFile .git-blame-ignore-revs` once.

## Python versions

Python 3.11 is the floor. A pull request is tested on 3.11 and 3.15, and a merge to `main` and
every release test 3.11 through 3.15. A construct from 3.12 or later breaks the 3.11 leg: an
f-string can't carry a backslash in its expression, and a glob ending in `**` is written
`dir/**/*`, because a trailing `**` matches only directories before 3.13.

`kubed/` is a [PEP 420][] namespace package with no `__init__.py`, so `kubed.mcp_kb` installs beside
its siblings, such as `kubed.selenium_flow`. [`tests/test_packaging.py`](tests/test_packaging.py)
fails if one appears.

## Where things live

| Path | Holds |
|---|---|
| [`kubed/mcp_kb/`](kubed/mcp_kb/) | `app.py` composes the server, `server.py` owns which snapshot is current, `main.py` starts it, `routes.py` is the plain-HTTP surface, `config.py` is the config model and the published schema |
| [`kubed/mcp_kb/plugins/`](kubed/mcp_kb/plugins/) | what the config declares and a marketplace publishes: `address.py` is the address grammar, `marketplace.py` reads a marketplace's catalogue, `manifest.py` a plugin's own `plugin.json`, `select.py` the category and tag query |
| [`kubed/mcp_kb/catalogue/`](kubed/mcp_kb/catalogue/) | what is served and how it is found: `harvest.py` decides what counts, `skills.py` is the domain, `uris.py` the `skill://` address space, `prompts/` parses a prompt file in any of three dialects with no [FastMCP][] in it, `placeholders.py` resolves the two `${CLAUDE_*}` placeholders kb knows, `index.py` persists the catalogue, `snapshot.py` builds one immutable view, `refresh.py` decides when to look again |
| [`kubed/mcp_kb/sources/`](kubed/mcp_kb/sources/) | where bytes come from, one fetch at a time: a loader per source in `__init__.py`, over `file.py`, `git.py`, `webdav.py`, the shared `export.py`, and `live.py` for revalidation; `ServedTrees` there is the one loader kubed-mcp is handed |
| [`kubed/mcp_kb/mcp/`](kubed/mcp_kb/mcp/) | what an agent sees: `skills.py` hands every plugin to kubed-mcp's plugin layer with kb's scope as its view and kb's rewriting as its rewriter; `resources.py` is the rest of the interface, `prompts.py` the `Prompt` kb's command reader hands the layer, `tools.py` names kubed-mcp's resource tools, `request.py` and `scope.py` read the per-request scope, `pins.py` refuses a scope that names nothing, `announce.py` sends the list-changed notification |
| [`kubed/mcp_kb/spec/`](kubed/mcp_kb/spec/) | the [OpenAPI][] document for the HTTP surface |
| [`examples/config.yaml`](examples/config.yaml) | the config the image ships, validated by [`tests/test_example_config.py`](tests/test_example_config.py) |
| [`docs/superpowers/specs/`](docs/superpowers/specs/) | what the server does, requirement by requirement |
| `wiki/` | the [GitHub wiki][wiki], as a submodule |

Two rules the layout protects:

- No kb code outside `main.py` reads the environment. A source's credential is one of
  kubed-mcp's references, read by `BasicAuth.pair()` at each connect and never while the config
  loads, so a rotated secret is used with no restart.
- Every listing and every read takes a `Scope` and decides about it. No method in the catalogue
  can be called without one, so a second code path can't forget it.

A behaviour change updates its spec file in the same pull request; [the spec's
README](docs/superpowers/specs/README.md) has the rules. [`AGENTS.md`](AGENTS.md) carries the
design rules that are easy to break by accident: why the tools are a mirror and not a second
vocabulary, why a provider never stores a `Catalogue`, why an export is never rewritten in place.
Read it before changing any of those.

## Generated files

### Three wiki pages

[`scripts/generate_wiki.py`](scripts/generate_wiki.py) renders
[Configuration][wiki-configuration] from `config.schema()`, [Tools][wiki-tools] from a real
server's tool list and [Endpoints][wiki-endpoints] from `spec.build_spec()`, so they describe the
server as it is built. Never edit one by hand:

```bash
python scripts/generate_wiki.py            # write the pages
python scripts/generate_wiki.py --check    # fail if they are out of date
```

Prose a schema can't carry goes in `wiki/notes/<page>.notes.md`, and the generator includes it
near the bottom of that page, below the tables. Use it for what a field table can't say: why a
setting is usually the wrong one, what a failure normally means. The `.notes.md` suffix matters: a
GitHub wiki addresses a page by its file name in any folder, so `wiki/notes/Tools.md` would answer
to `/wiki/Tools` in place of the real page. [`tests/test_wiki.py`](tests/test_wiki.py) fails on
any page shadowed this way. Every other wiki page is written by hand.

[`tests/test_wiki.py`](tests/test_wiki.py) also fails when a generated page is stale, so a pull
request that forgot to regenerate fails where you are already looking.
[`.github/workflows/wiki.yml`](.github/workflows/wiki.yml) regenerates and publishes the wiki on
a merge to `main`; on a pull request it generates and never pushes.

### The OpenAPI document

`openapi.yaml` is a build artifact and is gitignored. The server builds the same document per
process at `GET /openapi.yaml`, and the tests and the wiki generator build it in process. To write
a copy to read, lint or publish:

```bash
python scripts/generate_openapi.py
```

Change it in `kubed/mcp_kb/spec/`. The response shapes there are kept by hand, since the routes
return plain dicts, and [`tests/test_openapi.py`](tests/test_openapi.py) catches them drifting
from what `routes.py` returns.

### The config schema

[`config.schema.json`](config.schema.json) is committed, for an editor to validate a config
against. A test fails when it and the models disagree. To regenerate it:

```bash
python -m kubed.mcp_kb schema > config.schema.json
```

## Changing what a client sees

A client caches tool and resource schemas and can't be relied on to read them again: caching
clients ignore `notifications/tools/list_changed`, and a sessionless connection never receives
it. So a tool argument never changes shape in one step. Accept both forms for a release and say
which one is going, or give the new shape a new name. Adding an optional argument is safe;
renaming, retyping or removing one is not. The same goes for the `skill://` grammar: an address
somebody's agent wrote down must go on resolving.

## Live checks

The checks in [`tests/live/`](tests/live/) need a running kb and aren't part of CI: plain `pytest`
skips them. To run them locally, free ports 8000 and 8090 (a server already on one would answer
the waits, and the run would test it), then run this block from the repository root:

```bash
LIVE=$(mktemp -d)
sed "s#@ROOT@#$PWD#g" tests/fixtures/live/config.yaml > "$LIVE/config.yaml"
cp -r tests/fixtures/live/dav "$LIVE/dav"
python -m tests.webdav_server --root "$LIVE/dav" --port 8090 & DAV=$!
for _ in $(seq 30); do curl -s -o /dev/null http://127.0.0.1:8090/kb/ && break; sleep 1; done
LIVE_DAV_PASSWORD=s3cret-app-password mcp-kb --config-file "$LIVE/config.yaml" --cache-dir "$LIVE/cache" --host 127.0.0.1 --transport http --port 8000 & KB=$!
for _ in $(seq 30); do curl -sf http://127.0.0.1:8000/health >/dev/null && break; sleep 1; done
pytest -m live --kb-url http://127.0.0.1:8000 --kb-dav-dir="$LIVE/dav"
kill "$KB" "$DAV"; rm -rf "$LIVE"
```

`--kb-dav-dir=` takes an `=`: with a space, pytest reads the folder as a test path and never loads
the option. Without it the re-read checks skip.

To run them against a deployment:

- Add the marketplaces `live` and `live-other` and the libraries `live`, `live-other`, `clash` and
  `clash-appended` to its config, with each marketplace's `file://@ROOT@/tests/fixtures/live...`
  source rewritten as `<its git source>://kubed-io/mcp-kb//tests/fixtures/live...?ref=<sha>`.
  Leave out the `dav` source, the `dav-kit` plugin and the `dav` library: a deployment has no
  share the checks can edit, and `dav` alone fails validation because `dav-kit` is declared in
  `plugins:`.
- Push the fixtures first, because a ref names a pushed commit.
- Run with `--kb-url` set to kb's own URL, never a gateway's: one check reads the `serverInfo` kb
  itself answers with.

## Measuring how a chat finds a skill

[`scripts/measure_finding.py`](scripts/measure_finding.py) hands a model each task in
[`scripts/finding/tasks.yaml`](scripts/finding/tasks.yaml) and counts how it finds the skill that
answers it. It isn't part of CI: it calls a model, so it spends a shared allowance and its numbers
move. CI tests everything around the model with a scripted stand-in, in
[`tests/test_measure_finding.py`](tests/test_measure_finding.py). Why it is built this way is in
[the plan](docs/superpowers/plans/2026-12-28-finding-the-right-skill.md).

The model is Claude, through the Claude Agent SDK: a small Claude model by default, with `--model`
for another. The SDK is the `measure` extra, which neither the image nor CI installs:

```bash
pip install -e '.[measure]'
python scripts/measure_finding.py
```

The SDK uses the machine's own Claude sign-in, a subscription's or an API key's. With none the
measure says so and exits 2; it never looks for a credential.

Without `--url` it starts kb on `--config` (`examples/config.yaml`) on a free port with a cache of
its own, waits up to 300 s for `/health` while a cold start fetches four repositories, and stops kb
after. `--url` measures a running kb instead, and takes kb's own MCP URL, never a gateway's: the
measure sends no prefix, scope or `Kb-Max`. `--tasks` reads another tasks file, `--task` and
`--way` (each repeatable) narrow a run, `--repeat` sets the runs per task and way (3), and
`--json FILE` writes the whole record.

It checks its options first: an unknown task or way, a `--repeat` below 1, an unreadable tasks
file or a `--json` folder it can't write stops it there. Then it prints what it will cost, such as
`108 runs: 12 tasks × 3 ways × 3 repeats, model claude-haiku-5-5`. Each run makes at most 8
calls, from the machine's own allowance. Then it reaches kb, or starts it: a URL nothing answers on
stops it, and so does one that is not kb's own `/mcp` with sign-in off, or a kb it started that
exits or never answers, with the end of kb's log. Last, it checks that kb serves every task's
answer, and stops before any model call if one is missing. A model that answers with an error
stops it too, and no `--json` record is written. Each stop exits 2 with a short message.

Each tool tells Claude Code to keep a result of up to 500,000 characters whole. Past its own
limit, Claude Code moves the result into a file and shows the model only a 2 KB preview, and no
way has a tool that opens that file. `list_resources` on `examples/config.yaml` is about 73 KB,
so without the raise `tools` measured that limit, not kb. A result longer than 500,000 characters
stops the measure in the same way, with no record.

Each run shows the model kb in one of three ways, its tools named `mcp__kb__<name>`:

- `listed`: kb's instructions and the list of skill rows in the system prompt, and one read tool.
- `indexes`: the instructions and the read tool, with no list.
- `tools`: no instructions in the system prompt. The model gets kb's own `list_resources` and
  `read_resource` as `tools/list` gives them with `Kb-Resources: off`, the client named `Gemini`
  as Gemini on the web names itself, so they reach the model as Gemini's would.

A run passes when the model reads an answer's `SKILL.md`, and its steps are the calls it made up
to that read, `list_resources` included. A library's router skill is a step, never an answer. A
run ends when the model stops calling tools, or after 8 calls. The report gives each way's
`<way>: <passed>/<runs> passed, median <n> steps` and the characters it shows the model, each
library's `_index.md` length, and one line per run with the addresses it read, in order. The
`--json` record holds `model`, `kubed_mcp_version` (null with `--url`), `sdk_version`,
`kb_version`, `commit`, `repeat`, `ways`, `lengths` and `runs`.

Only whole runs compare; a narrowed run is for looking closer. Before and after compare only with
the same model id and repeats, though the kubed-mcp version may differ. With 36 runs a way, a way
scores lower when it passes fewer runs than its baseline. A gap of 2 runs or less is run again at
`--repeat 5`, before and after alike, before it counts. Clearly higher is at least 9 runs more.
The baseline is kept in `scripts/finding/baseline.json`, a whole run with the defaults, committed
on its own; its `model`, `repeat`, `kubed_mcp_version` and `commit` say what it was taken on. It
passes all 36 runs in each way, so on these tasks a later run can show a drop, or a change in
steps, but not a clearly higher score.

Nothing of the machine's Claude Code settings, plugins, skills, `CLAUDE.md` or MCP servers is
loaded. But the SDK passes the machine's environment variables on to the CLI (such as
`ANTHROPIC_BASE_URL` or `MAX_THINKING_TOKENS`), managed policy settings still apply, and the CLI
runs in the current folder, so measure from a clean shell, outside any project folder.

## What CI checks

A pull request runs these, and they are required to merge. [`pr.yml`](.github/workflows/pr.yml)
runs PR Tasks, Test and Package in one run, so the `Checks` job after them sees every result. A
draft runs none of them.

| Check | What it is |
|---|---|
| `PR Tasks` | assigns you, and fails if `CHANGELOG.md` has no new `[Unreleased]` entry. The `no changelog` label skips it |
| `Test / Test results` | `ruff check .`, `ruff format --check .` and the full pytest suite on every leg (3.11 and 3.15 on a pull request), gathered into one check |
| `Package / Package` | builds the sdist and wheel, runs `twine check --strict`, then installs the wheel clean and imports it |
| `Checks` | never fails: collects what failed into a `checks-report` artifact |
| `Lint / Dependency Audit`, `Lint / Dockerfile Lint`, `Lint / OpenAPI Spec` | [`lint.yml`](.github/workflows/lint.yml): [pip-audit][], [hadolint][] and a [Redocly][] lint of the generated spec |
| `CodeQL`, `Workflow Audit` | [`quality.yml`](.github/workflows/quality.yml), on its own trigger: [CodeQL][] and [zizmor][] |
| [Copilot][] review | reviews against [`.github/copilot-instructions.md`](.github/copilot-instructions.md) |

The image isn't built on a pull request; the merge build makes it.

A build of a commit that a release tag `v<version>` points at fails unless it installs that tag's
version, so a local `docker build .` of a tagged commit with uncommitted edits fails. Commit or
stash them, or build another commit.

When a quality gate is wrong and you aren't, add a rule exclusion with its reason in
[`.github/zizmor.yml`](.github/zizmor.yml) or `.hadolint.yaml`, never a bare ignore. There is no
`Makefile`: everything is [`pyproject.toml`](pyproject.toml) plus the scripts in
[`scripts/`](scripts/).

## The changelog

[`CHANGELOG.md`](CHANGELOG.md) is the release notes, word for word.
[`publish.yml`](.github/workflows/publish.yml) hands the `[Unreleased]` section to
[duplocloud/version-bump][version-bump], which stamps a version heading on it and puts it in the
GitHub Release. Write for a stranger reading that release:

- One short line per entry, saying what someone can now do. If a line needs a "because", the
  reason goes in `AGENTS.md` or the pull request.
- Lead with the capability. Bold the lead on the entries someone would choose the release for, and
  only those.
- A version may open with a short preamble framing the release as a whole.
- Internal work (CI, refactors, dependency bumps, tests, docs) gets one terse line under `Changed`
  when a user would notice it. Otherwise the pull request takes the `no changelog` label and adds
  nothing.
- Use only `Added`, `Changed`, `Fixed` and `Removed`, in that order. Only a **BREAKING:** entry may
  run long.
- Edit only `[Unreleased]`. Every section below it shipped and stays as it is.
- Never add a version heading or bump a version: versions come from git tags through
  [setuptools-scm][], and the release flow owns them.

[CodeQL]: https://codeql.github.com/
[Copilot]: https://github.com/features/copilot
[FastMCP]: https://gofastmcp.com/
[hadolint]: https://github.com/hadolint/hadolint
[OpenAPI]: https://www.openapis.org/
[PEP 420]: https://peps.python.org/pep-0420/
[pip-audit]: https://github.com/pypa/pip-audit
[Redocly]: https://redocly.com/docs/cli
[Ruff]: https://docs.astral.sh/ruff/
[setuptools-scm]: https://setuptools-scm.readthedocs.io/
[version-bump]: https://github.com/duplocloud/version-bump
[WebDAV]: https://datatracker.ietf.org/doc/html/rfc4918
[wiki]: https://github.com/kubed-io/mcp-kb/wiki
[wiki-configuration]: https://github.com/kubed-io/mcp-kb/wiki/Configuration
[wiki-endpoints]: https://github.com/kubed-io/mcp-kb/wiki/Endpoints
[wiki-tools]: https://github.com/kubed-io/mcp-kb/wiki/Tools
[zizmor]: https://docs.zizmor.sh/
