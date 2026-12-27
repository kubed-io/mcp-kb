# Say which marketplaces' entries may fetch through a source with `auth` (#206) Implementation Plan

> **History.** Proposed for #206, wave 2 of the epic #203, on the branch `issue-206` made from
> `issue-203` (c28cd01). The design is the epic's [plan](2026-12-26-dependency-allowance-and-references.md),
> decision D13 as Dr K answered it, with the epic's agent's calls under it, and D11 and D12. The
> rows this plan builds were written on this branch with it, and the epic's agent approved them
> as this issue's spec: SRC-58 and LIB-50 and LIB-51 are new, SRC-1, SRC-3's table, LIB-15's
> table, LIB-19's table and LIB-44 are reworded. No other row changes. **Shipped** in PR #207,
> merged into `issue-203`.

> **For agentic workers:** REQUIRED SUB-SKILL: Use
> skill://ultrapowers/superpowers/subagent-driven-development/SKILL.md (recommended) or
> skill://ultrapowers/superpowers/executing-plans/SKILL.md to implement this plan task by task.
> Steps use checkbox (`- [ ]`) syntax for tracking. The change is small enough to build without
> subagents.

**Goal:** a third party's marketplace entry that names a repository fetches through a source with
`auth` only when that source lists the marketplace under `allowMarketplaces` (SRC-58, LIB-44,
LIB-50, LIB-51).

**Architecture:** the key lives on `SourceConfig`, refused at load where it means nothing and
checked against the declared marketplaces beside LIB-49. Whether a marketplace may use a source is
one method on `SourceConfig`. `plugins/marketplace.py` finds every git source that fits an entry,
in LIB-44's order, and keeps the first the entry's marketplace may use, so the choice is made per
entry before any `Fetch` exists. Nothing above `read_marketplace` changes: a refused entry is a
`skipped` row as any skip is, and is never held or fetched.

**Decisions:**

- **`SourceConfig.allow_marketplaces: list[str]`**, alias `allowMarketplaces`, `Field(default_factory=list,
  alias=..., description=...)` as `ALLOWANCE` is written. Its refusal (SRC-3's first new row) is a
  `model_validator(mode="after")` on `SourceConfig` beside `_live_is_webdavs_alone`, and fires
  whenever the key is written (`"allow_marketplaces" in self.model_fields_set`), `[]` included, so
  the key has one meaning.
- **`SourceConfig.may_be_used_by(marketplace: str) -> bool`**: `self.auth is None or marketplace
  in self.allow_marketplaces`, the configured name. The one home of SRC-58's "may use" in code.
- **The item check** (SRC-3's second new row) joins `Config._allowances_name_marketplaces`, with
  `source <name>: …` in LIB-49's shape. The loop there reads a different attribute per kind; keep
  the message and `names` shared.
- **`_declared` and `_under` return every git source that fits**, in LIB-44's order (own first,
  then config order, `_candidates` as today), as `list[SourceConfig]` and
  `list[tuple[SourceConfig, str]]`. `_where` takes the marketplace's configured name
  (`market: str`), keeps the first that `may_be_used_by(market)`, and raises `_Skip` with LIB-19's
  reason when the list is empty and LIB-51's when none may be used. The host in both reasons comes
  from `_host` (or `github.com`), never from the entry's path.
- **Nothing else is checked.** A string `source` keeps the marketplace's own fetch;
  `read_marketplace`'s own address and `plugin_from_config` are untouched (LIB-50).
- **`config_hash` does not move.** The new field is left out of a dump while it is empty
  (`exclude_if`), so a dumped config reloads and an index written before it is still this config's.
  Nothing in it can serve a refused entry: a marketplace's plugins are re-read from its
  `marketplace.json` at every assemble, and a fetch record nothing needs is dropped.

**Tech Stack:** Python ≥3.11, pydantic, pygit2, pytest, ruff.

**Spec:** [`config-and-sources.md`](../specs/config-and-sources.md): SRC-1, SRC-3's two new rows,
SRC-58. [`plugins-and-libraries.md`](../specs/plugins-and-libraries.md): LIB-15's two rows, LIB-19's
new row, LIB-44, LIB-50, LIB-51.

## Global Constraints

- **The key** is `allowMarketplaces` in the config and `allow_marketplaces` in Python, a
  `list[str]` defaulting to `[]`.
- **The messages, word for word:** `allowMarketplaces needs a git source with auth`; `source
  <name>: no marketplace named '<x>' is declared; declared marketplaces: <names>`; `no source for
  <host> may be used by this marketplace`; and LIB-19's `no source for <host> is declared`, as now.
- **No credential, repository path or source name** in a skip reason (LIB-20, LIB-51).
- **`config.schema.json`** comes only from `python -m kubed.mcp_kb schema > config.schema.json`;
  `wiki/Configuration.md` only from `python scripts/generate_wiki.py`.
- **Wiki edits** go on the wiki submodule's `issue-206` branch, made from 9795009, the commit
  `issue-203` points `wiki/` at, committed there before the superproject records the pointer
  (D12). Task 1 makes the branch.
- **`CHANGELOG.md`:** `[Unreleased]` only, beside #197's line (D11).
- **Spec marks.** A task takes *(proposed)* off the rows it builds, and only those, with LIB-44's
  "Mismatch:" sentence. No ID is added or renumbered, and no row of #202's (CFG-25 to CFG-30,
  HTTP-23) or CFG-9 is touched.
- **No file under `.github/`** is changed.
- **Checks.** Every task passes these from the repository root, with the wiki checked out
  (`git submodule update --init wiki`, so the wiki tests run instead of skipping):
  - `ruff check . && ruff format --check .`
  - `pytest`
  - `python scripts/generate_wiki.py --check`
  - `python3 -I "$CLAUDE_KUBED_RUNNER/../ultrapowers/skills/model-docs/scripts/check.py"
    docs/superpowers/specs --cite docs/superpowers/plans/2026-12-26-dependency-allowance-and-references.md
    docs/superpowers/plans/2026-12-27-dependency-allowance.md docs/superpowers/plans/2026-12-27-source-allowance.md`,
    which prints `ok`, as it does with this plan's rows.
- **Failures.** Do not weaken an assertion to pass it. A failure this design does not explain is a
  finding: stop and report it with its output.

## Review Focus

1. **A private marketplace on a refusing `auth` source, beside a token-less source that fits.**
   Its entries fall back to the token-less source (the epic's call), so a private repository then
   fails to fetch rather than being skipped, and at boot GitHub's anonymous refusal is SRC-41's
   exit 3, as it is today for any held entry on a repository GitHub refuses anonymously. Task 2,
   `test_a_refused_own_source_falls_back_to_one_the_marketplace_may_use`, pins the fallback; the
   exit is unchanged by this plan, and the changelog line says what to add to avoid it.
2. **A refused entry whose repository a declared plugin fetches through that source.** Skipped all
   the same, and the declared plugin still serves. Task 2,
   `test_a_refused_entry_does_not_ride_a_declared_plugins_fetch`.
3. **A refresh after the catalogue gains a refused entry.** Never fetched then either. Task 2,
   `test_a_refused_entry_is_never_fetched`.
4. **A third party guessing a private repository's name.** LIB-51's reason names the host alone,
   never the repository or the source it was refused. Task 2,
   `test_lib51s_reason_names_the_host_alone`.
5. **`allowMarketplaces: []` written on a token-less source.** Refused, not ignored. Task 1,
   `test_allow_marketplaces_needs_a_git_source_with_auth`.

---

### Task 1: The key and its load checks

Makes true SRC-1's key and SRC-3's two new rows, and takes their *(proposed)* off: the load
refuses what they say once this task is built. SRC-58 keeps its mark until Task 2, which builds
what "may use" does to an entry.

**Files:**
- Modify: `kubed/mcp_kb/config.py` (`SourceConfig`, `Config._allowances_name_marketplaces`)
- Regenerate: `config.schema.json`, `wiki/Configuration.md` (on the wiki's `issue-206` branch)
- Modify: `docs/superpowers/specs/config-and-sources.md` (SRC-1, SRC-3's rows)
- Test: `tests/test_config.py`

**Interfaces:**
- Produces: `SourceConfig.allow_marketplaces: list[str]` and
  `SourceConfig.may_be_used_by(marketplace: str) -> bool`, which Task 2 reads.

**Seams:**
- `Config.model_validate`: the key's default, alias and both refusals. Catches the key let through
  on a webdav, file or token-less source, an unknown marketplace let through, the alias not read.
- `SourceConfig.may_be_used_by`: the rule SRC-58 defines, on a loaded source. Catches a token-less
  source closed, or an `auth` source open to a marketplace it does not list.

- [ ] **Step 1: Tests.** In `tests/test_config.py`:
  - `test_allow_marketplaces_defaults_to_none`: a git source with `auth` and no key has `[]`.
  - `test_allow_marketplaces_names_declared_marketplaces`: a git source with `auth` listing `m`
    beside a marketplace `m` loads, and `allow_marketplaces == ["m"]`.
  - `test_allow_marketplaces_needs_a_git_source_with_auth`: parametrised over a token-less git
    source, a `webdav+https://` source with `auth`, and a `file:///…` source named `local` (a
    source named `file` is refused earlier), each with
    `allowMarketplaces: ["m"]`, and the token-less git one with `[]`: `ValueError` holding
    `allowMarketplaces needs a git source with auth`.
  - `test_an_allow_marketplaces_item_naming_no_marketplace_is_refused`: listing `ghost` beside `m`
    and `n`: `ValueError` holding `source <name>: no marketplace named 'ghost' is declared;
    declared marketplaces: m, n`.
  - `test_who_may_use_a_source`: a token-less source may be used by `m`; one with `auth` listing
    `m` by `m` and not by `n`; one with `auth` and no key by neither.
  Set the env var the `auth` names with `monkeypatch.setenv` only where a test resolves it; these
  load without resolving.
- [ ] **Step 2: Run them, see them fail:** `pytest tests/test_config.py -k "allow_marketplaces or
  who_may_use"` fails on the unknown key.
- [ ] **Step 3: Build it** as the Decisions say. Regenerate `config.schema.json`. Inside `wiki/`,
  `git checkout -b issue-206 9795009`, then `python scripts/generate_wiki.py` from the root, and
  commit `Configuration.md` there, so the superproject records the pointer.
- [ ] **Step 4: Take *(proposed)* off** SRC-1's key and SRC-3's two rows.
- [ ] **Step 5: Run the checks** in Global Constraints; all pass, `tests/test_schema.py` and
  `tests/test_wiki.py` included.

### Task 2: An entry fetches only through a source its marketplace may use

Makes true LIB-44, LIB-50, LIB-51, LIB-15's two rows, LIB-19's new row and SRC-58, and takes their
*(proposed)* off, with LIB-44's "Mismatch:" sentence.

**Files:**
- Modify: `kubed/mcp_kb/plugins/marketplace.py` (`_plugin`, `_where` and its docstring,
  `_declared`, `_under`, `_candidates`' docstring)
- Modify: `AGENTS.md` ("A new marketplace entry source form": of the declared sources that fit and
  that the marketplace may use (SRC-58), its own is tried first (LIB-44), so a private
  marketplace's entries on its host fetch with its credential once that source lists it under
  `allowMarketplaces`)
- Modify: `docs/superpowers/specs/config-and-sources.md` (SRC-58),
  `docs/superpowers/specs/plugins-and-libraries.md` (LIB-15, LIB-19, LIB-44, LIB-50, LIB-51)
- Test: `tests/test_marketplace.py`, `tests/test_assembly.py`

**Interfaces:**
- Consumes: `SourceConfig.may_be_used_by` (Task 1).
- Produces: nothing new; `read_marketplace(root, *, marketplace, fetch, address, config) ->
  Marketplace` keeps its signature.

**Seams:**
- `read_marketplace`, through `tests/test_marketplace.py::read_at`: which source an entry is
  given, and why one is skipped. Catches a refused source chosen, a wrong fallback order, the
  wrong reason, a reason that names the repository or a source, and an allowance read from the
  catalogue.
- `KnowledgeBase(config, cache)` with `_recording` and `_health` (`tests/test_assembly.py`), on
  the `market` fixture whose source `lab` (`git+file://`) is given `auth`: what is fetched and
  what `/health` says. Catches a refused entry cloned at boot or at a refresh, a refused entry
  served off a fetch a declared plugin built, and the marketplace's own address or its relative
  entries wrongly checked. `lab`'s `auth` needs its env var set (`monkeypatch.setenv`); libgit2's
  local transport never asks for it.

- [ ] **Step 1: Tests at `read_marketplace`.** In `tests/test_marketplace.py`, beside the LIB-44
  tests; `read_at` takes `sources=` already, through `**extra`, and a test whose source lists
  `talent` also passes `marketplaces=[{"name": "talent", "source": <its address>}]`, or the load
  refuses the item (SRC-3). `ENTRIES` are the three forms:
  - `test_a_source_with_auth_serves_no_entry_by_default`: one `github` source with `auth`,
    a marketplace `talent` at `file://…`: every entry of `ENTRIES` skipped, reasons all `no
    source for github.com may be used by this marketplace`.
  - `test_a_source_with_auth_serves_the_marketplaces_it_lists`: the same source listing `talent`:
    all three fetch through it (`<source>://org/x`).
  - `test_a_private_marketplace_keeps_its_entries_once_allowed`: the marketplace at
    `priv://org/market`, `priv` with `auth`; not listed: skipped with LIB-51's reason (its own
    source included); listed: all three through `priv`.
  - `test_a_refused_own_source_falls_back_to_one_the_marketplace_may_use`: `priv` (with `auth`,
    listing nothing) and `pub` (token-less), the marketplace at `priv://org/market`: all three
    through `pub`.
  - `test_the_fallback_passes_a_refusing_source_to_an_allowed_one`: `a` (with `auth`, listing
    `other`) before `b` (with `auth`, listing `talent`), the marketplace at `file://…`: all three
    through `b`.
  - `test_a_source_without_auth_serves_every_marketplace`: `TWO_HOSTS` as written, two
    marketplaces: both fetch through `pub`, as today.
  - `test_no_fitting_source_keeps_lib19s_reason`: only a `gitlab` source with `auth` and the
    marketplace not listed: `no source for github.com is declared`, not LIB-51's.
  - `test_lib51s_reason_names_the_host_alone`: a `url` entry
    `https://github.com/org/private-repo.git` and a `github` entry `org/private-repo` under one
    refusing source named `github-org`: each reason is exactly `no source for github.com may be
    used by this marketplace`, and neither `private-repo` nor `github-org` is in
    `catalog.skipped`. (A `url` carrying userinfo fits no source, LIB-17, so it keeps LIB-19's
    reason; `test_a_credential_in_an_entry_never_reaches_health` already covers it.)
  - `test_a_catalogue_cannot_allow_itself`: a catalogue and an entry each carrying
    `allowMarketplaces: ["talent"]` change nothing: still skipped (LIB-50).
  - `test_a_relative_entry_is_never_checked`: a marketplace at `priv://org/market` with `auth`
    listing nothing: its `"./"` entry shares the marketplace's fetch (LIB-50).
- [ ] **Step 2: Tests through `KnowledgeBase`.** In `tests/test_assembly.py`, with `lab` given
  `auth` (and its env var set) and the `obs` marketplace's catalogue holding `lgtm` (relative) and
  `_elsewhere("other", tmp_path)`, served whole by `OBS`'s library (a pick by id of a skipped
  entry would be a missing plugin, not this rule):
  - `test_a_refused_entry_is_never_fetched`: without `allowMarketplaces`, `_recording` holds
    `lab://market` alone, `lgtm@obs` serves, `/health`'s `marketplaces.obs.skipped` is
    `[{"plugin": "other", "reason": "no source for that url may be used by this marketplace"}]`
    (`_host` of a `file://` URL is `that url`, as LIB-19's reason already reads for one); after
    `kb.refresh(force=True)` still no `lab://other`.
  - `test_an_allowed_entry_fetches_as_before`: with `allowMarketplaces: [obs]` on `lab`,
    `lab://other` is built and `other@obs` serves.
  - `test_a_refused_entry_does_not_ride_a_declared_plugins_fetch`: a declared plugin `mine` at
    `lab://other` (LIB-50: never checked) beside the refused entry: `mine` serves, `lab://other` is
    built once for it, and `other@obs` is still the same skipped row.
- [ ] **Step 3: Run them, see them fail:** `pytest tests/test_marketplace.py
  tests/test_assembly.py -k "auth or refused or allowed or lib51 or catalogue_cannot or
  relative_entry or fallback or no_fitting"` fails where the new rule is missing.
- [ ] **Step 4: Build it** as the Decisions say. Rewrite `_where`'s docstring: the marketplace's
  own source is tried first among those it may use (LIB-44), and a source with `auth` serves an
  entry only when it lists the marketplace (SRC-58). Rewrite `AGENTS.md`'s sentence as Files says.
  An existing test that reads an entry through a source with `auth` and expects it served is a
  finding: report it rather than change its assertion (none is known).
- [ ] **Step 5: Take *(proposed)* off** SRC-58, LIB-15's two rows, LIB-19's new row, LIB-44 (and
  its "Mismatch:" sentence), LIB-50 and LIB-51.
- [ ] **Step 6: Run the checks** in Global Constraints; all pass, `tests/test_boundaries.py`
  included.

### Task 3: The wiki, the example and the changelog

Says what Tasks 1 and 2 built, and what an existing config adds to keep a private marketplace's
entries (D11, D13).

**Files:**
- Modify: `wiki/Sources.md` ("A private remote"), `wiki/Libraries.md` ("Marketplaces", the
  paragraph under the entry-source table), `wiki/Operations.md` (the marketplace `skipped`
  bullet), `wiki/Config-File.md` ("Secrets"), on the wiki's `issue-206` branch
- Modify: `examples/config.yaml` (the token comment on the `github` source)
- Modify: `CHANGELOG.md`, `[Unreleased]`

**Seams:** none. Docs only; `tests/test_wiki.py` and `generate_wiki.py --check` cover the
generated pages and shadowing, and the suite covers the behaviour.

- [ ] **Step 1: `Sources.md`.** Under "A private remote", after the credential paragraph: a source
  with `auth` serves a marketplace's entries that name a repository only for the marketplaces it
  lists under `allowMarketplaces`, by the names you gave them, its own marketplace's included; a
  source without `auth` serves every marketplace; the key is refused on any other source. Show the
  two-source shape of SRC-58's example (a token-less `github` beside a `github-org` with `auth`)
  and say why: the public marketplaces keep their entries. Link SRC-58, never copy it.
- [ ] **Step 2: `Libraries.md`.** Replace the paragraph under the entry-source table ("For the
  last three, … with the same credential."): the marketplace's own source serves the entry when
  it fits and the marketplace may use it, otherwise the first declared source that does; a source
  with `auth` lets only the marketplaces it lists through (link [Sources](Sources#a-private-remote));
  a catalogue can't allow itself. In the "A catalogue can't introduce a host" paragraph, add that
  an entry under sources this marketplace may not use is skipped too, its reason naming only the
  host.
- [ ] **Step 3: `Operations.md`.** The marketplace `skipped` bullet: "…, a repository under no
  declared source, or under sources this marketplace may not use (list it under
  `allowMarketplaces`)."
- [ ] **Step 3b: `Config-File.md`.** Under the `auth` block in "Secrets", one sentence: on a git
  source, `auth` serves a marketplace's entries only for the marketplaces it lists under
  `allowMarketplaces`, linking [Sources](Sources#a-private-remote).
- [ ] **Step 4: `examples/config.yaml`.** End the token comment with a sentence saying a
  marketplace's entries that name a repository fetch with that credential only when the
  marketplace is listed under `allowMarketplaces`, and add `# allowMarketplaces: [grafana]` under
  the commented `auth:` block, at the source's indentation.
- [ ] **Step 5: `CHANGELOG.md`.** Under `[Unreleased]`'s `### Changed`, after #197's line:
  `- **BREAKING:** a marketplace entry that names a repository fetches through a source with
  \`auth\` only when that source lists the marketplace under \`allowMarketplaces\`; add it there to
  keep a private marketplace's entries.`
- [ ] **Step 6: Commit the wiki edits** on the wiki's `issue-206` branch, inside `wiki/`, so the
  superproject records the pointer.
- [ ] **Step 7: Run the checks** in Global Constraints; all pass.
