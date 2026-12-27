# The operator decides: which marketplaces a dependency may use, and where a credential comes from: epic plan

> **History.** Proposed for the epic #203, on its branch `issue-203`, read against `main` after
> the epic #186 merged (PR #196), and against kubed-mcp 0.17.0. The design is the epic's and its
> two sub-issues' (#197, #202), as Dr K wrote them, with quick-mcp's references design
> (`docs/superpowers/plans/2026-12-26-config-references-design.md` in kubed-io/quick-mcp's wiki)
> under #202, and D13, which came out of #197's review. Each sub-issue writes its own step plan;
> this one holds the decisions and the order. Dr K took all seven recommendations put to him (D2
> to D5, D8, D9, D13) and let the calls in D6 and D12 stand. D9 changes what #202 says of the
> username, and needed kubed-io/quick-mcp#274 to let a plain-or-secret item say its reference may
> be missing; kubed-mcp 0.18.0rc1, which Dr K published for #202, has it (D15). D16 is the
> orchestrator's, for Dr K, and stands.
> **Shipped** on `issue-203`: #197 in PR #205 ([plan](2026-12-27-dependency-allowance.md)). Its
> review found the hole D13 is about, and Dr K had it filed as a third sub-issue, "A third party's
> marketplace entry can fetch a private repository with another source's credential" (#206).
> #206's plan review found D14's bug, and Dr K had it filed too: "A third party's entry for a
> private or missing repository stops the server at boot" (#208). **Shipped** on `issue-203` in
> wave 2: #206 in PR #207 ([plan](2026-12-27-source-allowance.md)) and #208 in PR #209
> ([plan](2026-12-27-anonymous-refusal-fails-alone.md)), side by side, #208 merging second.
> Every row of waves 1 and 2 is built. **Shipped** on `issue-203` in wave 3: #202 in PR #210
> ([plan](2026-12-27-auth-references.md)), on kubed-mcp 0.18.0rc1; its rows are built. The epic's
> pull request then moved the pin to kubed-mcp 0.18.0, which excuses a blank file, and took out
> D16's `xfail` and CFG-27's Mismatch line.

**Goal:** two things a config lets an operator control close together. A third party's plugin
can't bring in another marketplace's entry, or fetch through a source's credential, unless the
config allows it, and a source's credentials are written as references, `env://NAME` or
`file://PATH`, so that the config holds no secret and kb deletes its own code for them. All of it
changes what an existing config says, so it ships in one release with one list of the changes to
make.

**Spec:** the *(proposed)* rows, and the *(to go)* marks on the rows they replace:

- [plugins-and-libraries.md](../specs/plugins-and-libraries.md): LIB-45 to LIB-49, the new key in
  PLG-1's and LIB-39's tables, and LIB-36's new cause, all built; and #206's LIB-50 and LIB-51,
  with LIB-15 and LIB-44 reworded.
- [config-and-sources.md](../specs/config-and-sources.md): #206's SRC-58; #208's SRC-59, in
  place of the git refusal row it replaces; and CFG-25 to CFG-30, replacing the
  three rows of the `{env: NAME}` type, now gone, and CFG-18's last sentence.
- [http-and-tools.md](../specs/http-and-tools.md): HTTP-23's outbound credentials.

## Decisions

- **D1. The default is closed (Dr K, #197).** A dependency that crosses marketplaces resolves
  only when the config allows it (LIB-45), and one that isn't allowed is never fetched and is an
  `unresolved` row with its reason (LIB-47). `resolveDependencies: false` stays as the switch for
  every dependency (LIB-38).
- **D2. The asker's side holds the setting, checked at every step (Dr K).** A marketplace lists, under `allowCrossMarketplaceDependenciesOn`,
  the marketplaces its plugins may depend on, with Claude Code's name for it (LIB-45). A plugin
  pulled in is held to its own marketplace's list, never to the list of the marketplace the chain
  started in (LIB-46), so trust given to one marketplace never passes through it to a third.
  Claude Code checks the root marketplace's list instead; the per-step reading is the stricter of
  the two, and needs one more line in a config where a chain crosses twice. The key keeps Claude
  Code's name with this stricter meaning, so the wiki's Libraries page says where the two differ.
- **D3. A declared plugin takes the same key (Dr K).** A
  plugin under `plugins:` has no marketplace, and may be a third party's repository, so its
  dependency on a marketplace entry crosses, and its declaration allows it (PLG-1, LIB-45).
- **D4. Only the config allows (Dr K).** kb never reads
  `allowCrossMarketplaceDependenciesOn` from a marketplace's own `marketplace.json`, the third
  party's file (LIB-49).
- **D5. A plugin the library holds anyway is met (Dr K).** Claude Code
  lets a cross-marketplace dependency through when the plugin is installed already. Here that is
  a plugin the library picked itself or pulled in through an allowed dependency, in whatever
  order the two are found (LIB-48). It adds nothing to `dependencies`.
- **D6. An allowance names a declared marketplace (my call, which Dr K let stand).** Its items are configured names,
  and one that names no declared marketplace fails the load, as a library's `marketplace` does
  (LIB-3, LIB-49). A dependency named by the catalogue's `name` (LIB-41) is checked by the
  configured name of the marketplace it resolved to. Also my calls: a dependency that is not
  allowed gets LIB-47's reason whatever its marketplace lists, so the open `/health` never tells a
  third party whether a private marketplace lists an entry; a plugin pulled in asks as itself, a
  declared one with its own declaration (LIB-46); and LIB-48 is decided per library.
- **D7. Credentials are kubed-mcp's references (Dr K, #202).** `env://NAME` and `file://PATH`, as
  quick-mcp defines them; kb's `EnvRef`, its `resolve` and `{env: NAME}` go (CFG-25). `{env:
  NAME}` is refused at load with an error that says what to write and quotes nothing it was given
  (CFG-28, CFG-8). A source's `url` follows nothing (CFG-29). A password with a scheme no
  connection reads, such as `vault://…`, loads, and kubed-mcp refuses it when the server starts,
  before anything is served, with exit code 1, naming the item and never the text (Dr K, on
  0.18.1; CFG-25). kb does not translate that to 2: the refusal is kubed-mcp's, and #211 brings
  the connections that read such schemes.
- **D8. The password stays a reference (Dr K).** Today it MUST be
  `{env:}`, so the config holds no secret; CFG-25 keeps that, and refuses a password written in
  place. kubed-mcp would take one as a secret's text, so kb checks it itself.
- **D9. A username through a reference is a secret, read at each connect (Dr K).** This replaces
  what #202 says of it. #202 and quick-mcp's design made it a plain item that follows
  references, which quick-mcp reads once at load: a missing env var would then stop the load
  (it then failed only its fetch), and a rotated one would need a restart. A
  plain-or-secret item, kubed-mcp's third kind, keeps text as written and reads a reference at
  each connect like the password (CFG-25, CFG-26). For a missing one to fail only its source
  (D10), that item has to be able to say its reference may be missing; quick-mcp's CFG-28 first
  allowed it only on `SecretStr` and `SecretBytes`, and kubed-io/quick-mcp#274 is asked to allow it
  on `str | SecretStr` too. 0.18.0rc1 does, as #202 checked in its code (D15).
- **D10. A reference that finds nothing fails its source alone (Dr K, #202).** `auth`'s items
  say their reference may be missing, so the load goes on; the read fails at connect, and the
  fetch is `failed` or `stale` as today (CFG-27). SRC-41's exit 3 stays for a server that refuses
  the credentials, never for a reference that found none.
- **D11. One place in the changelog (Dr K).** Each sub-issue writes its change to an existing
  config as a `**BREAKING:**` line under `[Unreleased]`'s `### Changed`, the two side by side, as
  0.2.0 listed its own.
- **D12. The wiki pointer (my call, which Dr K let stand).** Each sub-issue commits its wiki edits
  on a wiki branch of its own and points `wiki` at it, branching from the wiki commit `issue-203`
  points at when it starts. Of two built side by side, the one that merges second merges
  `issue-203` and the other's wiki commit into its own branches, points `wiki` at that merge, and
  settles `CHANGELOG.md` the same way (#208 did, after #206).
- **D13. The operator decides which marketplace's entries may use a credential (Dr K).** A
  `github`, `url` or `git-subdir` entry is fetched through a declared git source (LIB-15, LIB-44):
  the marketplace's own when it fits, else the first that fits. Either way a third party's
  catalogue chooses the repository, and the source's `auth` goes with the fetch, so one `github`
  source with an organisation's token lets any marketplace read through it name that organisation's
  private repository and have it served in its library. It is #197's question asked of credentials,
  and has its answer's shape: the config allows, and the default is closed. A source with `auth`
  lists the marketplaces whose entries may fetch through it, and by default none may, its own
  marketplace's included; a source without `auth` stays open to every entry, and a marketplace's
  own address and a declared plugin's are the operator's and never checked. An entry refused so is
  skipped with a reason (LIB-19) that names the host, as LIB-20 allows, and never the repository or
  the source. This closes, by default, what LIB-44 was for: a private marketplace read through a
  source with `auth` fetching its entries on that host with the same credential. Such a config
  keeps it by listing that marketplace on its source, and the changelog says so. My calls under it,
  for Dr K to overrule: the key is `allowMarketplaces`, and only a git source with `auth` takes it,
  the load refusing it anywhere else, so it has one meaning; when a source that fits may not be
  used, the next one that fits and may be is tried, so a token-less `github` source beside a
  `github-private` one keeps the public marketplaces served; a source has `auth` when its `auth` is
  set at all, and the key's items name declared marketplaces, as D6 asks of the other key, or the
  load fails; when no declared source fits, the reason stays LIB-19's `no source for <host> is
  declared`, and only when sources fit and none may be used is it the new one; the rule is decided
  per entry before any fetch, so a refused entry never rides on a fetch another plugin is allowed;
  a WebDAV source is never reached through an entry; and the reason is `no source for <host> may be
  used by this marketplace`. That reason tells a reader of the open `/health` that a source for a
  host the third party itself wrote exists and holds a credential, never which repository or which
  source; the operator needs to tell a refusal from a missing source, and that is worth the little
  it says.
- **D14. Only a refused credential of the operator's stops the boot (Dr K).** libgit2 reports a
  remote that wants credentials it was not sent as it reports one refusing those it was sent, and
  kb counted both as a refusal, which at boot exits with code 3 (SRC-41). So a third
  party's entry for a private or missing repository, fetched through a source without `auth`, stops
  the server once a library holds it; and with #206, so does a private marketplace whose `auth`
  source does not list it, falling back to a token-less one. A refusal is now one only when the
  fetch's source has `auth`; through one without, it fails that fetch alone, with an error that
  does not say whether the repository is private or missing (SRC-59). My calls: the rule is by the
  fetch's source, so a declared plugin or a marketplace's own address on a private repository
  through a token-less source fails alone too, and is seen on `/health` rather than as an exit;
  WebDAV changes nothing, since a WebDAV source always has `auth` (SRC-3); and a refresh changes
  nothing, since a refusal there already only makes a fetch stale (SRC-45).
- **D15. No release of mcp-kb asks for a candidate (Dr K).** #202 pins kubed-mcp
  `>=0.18.0rc1,<0.19` to build on references before they are released. The pin moves to
  `>=0.18.0,<0.19` before the epic's pull request is merged to `main`, once kubed-mcp 0.18.0 is
  out: as a touch-up of the epic's own pull request after it is marked ready, or a Renovate pull
  request into `issue-203` that does it first. It moved to `>=0.18.0,<0.19` once 0.18.0 was out,
  as a touch-up of the epic's pull request.
- **D16. A file blank at load fails only its source too (the orchestrator, for Dr K).**
  On kubed-mcp 0.18.0rc1 an `optional` reference that finds nothing is excused at load, but one that finds blank text in a file stops the load; a blank env var counts as unset and is
  excused, and a file that goes blank after the load fails only its fetch. CFG-27 stays as written:
  one empty mount must not take the other sources down, the fault #208 fixed for a git refusal, and
  a restart must not turn a failed fetch into a stopped server. The orchestrator asked
  kubed-io/quick-mcp#274 to excuse a blank file. Until a kubed-mcp with that fix is pinned, #202
  carries a strict `xfail` test on a file blank at load, for the password and for the username,
  naming #274, and a "Mismatch:" line on CFG-27; the strict test fails the day a pinned kubed-mcp
  fixes it, and that change takes both out. If 0.18.0 comes without the fix, D15's move still
  happens, and the `xfail` and the Mismatch line stay, with a note to Dr K. kubed-mcp 0.18.0
  (kubed-io/quick-mcp#277) made a file blank at load count as missing, so the decision stands, and
  the `xfail` and the Mismatch line are gone. The edit to
  `.github/copilot-instructions.md`, which still describes `{env: NAME}`, is Dr K's, by hand after
  #202's Task 2.

## Waves

Each sub-issue leaves `issue-203` working, with its own tests, spec rows, wiki pages and changelog
line. They touch the same files (`config.py`, `config.schema.json`, the generated Configuration
page, the two spec files), so they go one after the other.

### Wave 1: #197, Say which marketplaces a plugin's dependencies may come from

Makes true: LIB-45 to LIB-49, the key in PLG-1's and LIB-39's tables, and LIB-36's new cause.
Needs nothing.

- `config.py`: the key on `MarketplaceConfig` and `PluginConfig`, and LIB-49's check beside
  LIB-3's; `config.schema.json` and the generated wiki page regenerated.
- `catalogue/dependencies.py`: the crossing check in `_resolve` and LIB-48's second look once the
  allowed closure is known, so the answer does not depend on the order found. The reason strings
  are LIB-47's. `catalogue/` still imports no FastMCP.
- Tests: an entry depending on another marketplace with and without the allowance; a chain where
  the second step crosses and only the first is allowed; a disallowed dependency on a plugin the
  library picked, and on one an allowed dependency pulled in, found before and after; a declared
  plugin crossing; a dependency naming the marketplace by its catalogue's `name`; a disallowed
  dependency on a marketplace whose catalogue could not be read, or that does not list the entry,
  giving LIB-47's reason all the same; an allowance naming its own marketplace changing nothing; an
  allowance naming no marketplace failing the load.
- Docs: the wiki's Libraries page (its "Dependencies" section, which says any declared
  marketplace may be named, and where the key's meaning differs from Claude Code's, D2),
  Operations' `unresolved` row, and a `**BREAKING:**` line saying what to add to keep a dependency
  that crosses.
- Overtakes no other open issue.

### Wave 2: #206, A third party's marketplace entry can fetch a private repository with another source's credential

Makes true: SRC-58 (the key, its default and the load's refusals), SRC-1 with the key in its
list, LIB-50 (only the
config allows, and what is never checked), LIB-51 (the skip and its reason, with its row in
LIB-19's table), and LIB-44 and LIB-15 as reworded. #206 writes the rows on its own branch.
Nothing holds it: #197 has merged, and nothing here waits for kubed-mcp.

- `plugins/marketplace.py`: `_where`, `_declared`, `_under` and `_candidates`; `config.py`: the
  key on `SourceConfig`, and a load check beside LIB-49's; `config.schema.json` and the generated
  wiki page regenerated.
- Tests in `tests/test_marketplace.py` and `tests/test_assembly.py`; the wiki's Sources and
  Libraries pages; `examples/config.yaml`'s comment on adding a token, which says to add
  `allowMarketplaces` with it; `AGENTS.md`'s "A new marketplace entry source form" and `_where`'s docstring,
  which both say a private marketplace's entries fetch with its credential; a `**BREAKING:**`
  line beside #197's that says what to add to keep that working.
- Overtakes no other open issue.

### Wave 2, beside #206: A third party's entry for a private or missing repository stops the server at boot

Makes true: SRC-59, and takes out the git refusal row it replaces. Needs nothing #206 builds,
and changes other files: `sources/git.py` against #206's `plugins/marketplace.py` and
`config.py`, and that row's lines, well apart from SRC-1, SRC-3 and SRC-58. The second of the two to merge settles the changelog.

- `sources/git.py`: `_failed` gives `AccessRefused` only for a fetch with `auth`, and otherwise a
  `SourceError` whose text is SRC-59's in place of libgit2's; `REFUSED_BY_LIBGIT2`'s comment and
  `_failed`'s docstring say so, and the comments in `server.py`'s `_cold_start` and
  `snapshot.py`'s `refusal_is_fatal` say the credentials refused are the operator's. A third
  party's entry reaches a source with `auth` only once #206's SRC-58 is built, so this one makes
  no claim about that case.
- Tests in `tests/test_git_source.py`: a token-less clone the remote refuses is a `SourceError`
  and not an `AccessRefused`, with SRC-59's words; a refused credential is still an
  `AccessRefused`; and a boot through `KnowledgeBase` with a held entry on such a repository
  serves the rest, the fetch `failed` on `/health`.
- Docs: the wiki's Deployment page ("What stops the server") and Operations; a changelog line
  under `### Fixed`.
- Overtakes no other open issue.

### Wave 3: #202, A source's `auth` takes references, and the `{env:}` type goes

Makes true: CFG-25 to CFG-30, CFG-27 with a Mismatch line for a file blank at load (D16), and
HTTP-23 as reworded; takes out the three rows of the
`{env: NAME}` type and CFG-18's last sentence. Starts once both of wave 2 have merged into `issue-203` (#206 changes
`SourceConfig` and its schema, and the other `sources/git.py`) and a kubed-mcp release or
release candidate has kubed-io/quick-mcp#272, with a `str | SecretStr` item able to say its
reference may be missing (D9). That is kubed-mcp 0.18.0rc1, which Dr K published for it, and #202
builds on the candidate with the pin `>=0.18.0rc1,<0.19`. A fault found in the candidate goes to
kubed-io/quick-mcp#274, the quick-mcp epic that made references, with a test that shows it.

- `pyproject.toml`: the kubed-mcp pin moved to `>=0.18.0rc1,<0.19` (D15).
- `config.py`: `BasicAuth` on kubed-mcp's references, `EnvRef` and its `resolve` gone, CFG-28's
  refusal, and `Config.secrets()` reading the secrets for CFG-12's masking; `sources/git.py` and
  `sources/webdav.py` read the pair at each connect and fail only their fetch. `fetch.auth is
  None` keeps meaning that the operator configured no credential, since `git.py`'s `_failed`
  (SRC-59) and `SourceConfig.may_be_used_by` (SRC-58) both read it. `config.schema.json`
  and the generated wiki page regenerated.
- Tests: every test that builds an `EnvRef` or writes `{env:}` moves to `env://`; a `file://`
  password and a `file://` username each rotated between two connects; a missing password and a
  missing username each failing their fetch alone, at boot and at a refresh, and a blank env var,
  or a file that goes blank after the load, the same; a file blank at load as a strict `xfail`
  naming kubed-io/quick-mcp#274 (D16); a password written in place refused at load, and one with another scheme refusing the start with exit code 1 (D7); a
  `file://` source `url` served as a folder, not read as a reference; `{env: NAME}` refused with
  CFG-28's words; no credential in a log line, an error or `/health`.
- Docs: `AGENTS.md` (the `config.py` layout row, "A new config item" and the credential house
  rule) and `CONTRIBUTING.md` no longer name `EnvRef`; the wiki's Config-File, Sources,
  Quick-Start and Deployment pages, `notes/Configuration.notes.md`, `README.md`'s example and
  `examples/config.yaml`, whose token comment already carries `allowMarketplaces` from wave 2; a
  `**BREAKING:**` line saying to write `env://NAME`.
- Overtakes no other open issue. A Renovate pull request that moves the kubed-mcp pin first only
  saves #202 a line.

## When it is done

The epic's pull request is marked ready once all four have ended. No pin names a candidate: the
kubed-mcp pin is `>=0.18.0,<0.19` (D15), and with 0.18.0's fix the `xfail` and the Mismatch line on
CFG-27 are gone (D16). Then it is checked
against D1 to D16 and the epic's done-when: a dependency across marketplaces is fetched only when allowed; an
entry fetches through a source with `auth` only when the config allows it; no third party's entry
stops the boot; a
username and a password each come from an env var or a file, a password rotated on disk is used at
the next connect; `{env: NAME}` is refused with what to write; a reference that finds nothing fails
its source alone; no credential in a log, an error or `/health`; one list of config changes in the
changelog.

Out of this epic: a source as one of quick-mcp's connections (filed once kubed-io/quick-mcp#273
has settled its interface), and bundles (#88).
