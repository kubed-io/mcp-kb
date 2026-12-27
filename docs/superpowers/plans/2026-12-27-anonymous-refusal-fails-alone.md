# A third party's entry for a private or missing repository stops the server at boot (#208) Implementation Plan

> **History.** Proposed for #208, wave 2 of the epic #203 beside #206, on the branch `issue-208`
> made from `issue-203` (3c55337). The design is the epic's
> [plan](2026-12-26-dependency-allowance-and-references.md), decision D14, and its row SRC-59,
> already on this branch and approved by the epic's agent as this issue's spec, together with the
> *(to go)* mark on the row it replaces. This plan adds no row and no ID. It builds SRC-59 and
> deletes the row SRC-59 replaces, whose number stays unused. The epic's agent agreed that the ref
> listing's `cannot reach <url>` stays in the error: a source URL carries no credential (SRC-3),
> and SRC-59's text never says whether the repository is private or missing.

> **For agentic workers:** REQUIRED SUB-SKILL: Use
> skill://ultrapowers/superpowers/subagent-driven-development/SKILL.md (recommended) or
> skill://ultrapowers/superpowers/executing-plans/SKILL.md to implement this plan task by task.
> Steps use checkbox (`- [ ]`) syntax for tracking. The change is small enough to build without
> subagents.

**Goal:** a git fetch that libgit2 reports as needing credentials stops the boot only when its
source has `auth`. Through a source without `auth`, that fetch fails alone and the rest is served
(SRC-59).

**Architecture:** one condition in `sources/git.py::_failed`, the one place that classifies a
libgit2 error for all three callers (the clone, `_fetch` and `_tip`'s ref listing). The `Fetch`
it is handed already carries its source's `auth`. Everything above it keys on `AccessRefused`
and needs no change: `build_fetch`'s `refusal_is_fatal`, `KnowledgeBase._cold_start` and
`main`'s exit 3 (SRC-41). A plain `SourceError` at boot is already a `failed` fetch (SRC-39), and
on a refresh it already makes the fetch `stale` (SRC-45).

**Decisions:**

- **The test is `fetch.auth is not None`,** made inside `_failed` after the phrase match. With
  `auth`, the error stays `AccessRefused` with today's text. Without, it is a `SourceError` reading
  `f"{fetch.key}: {doing}: the repository needs credentials the source does not have"`, with no
  `exc` text in it. The libgit2 error stays on `__cause__` (each caller's `from exc`), which no
  message or `/health` row prints.
- **The words are a module constant,** `NEEDS_CREDENTIALS` in `sources/git.py`, beside
  `REFUSED_BY_LIBGIT2`. Tests write SRC-59's words out as a literal and never import the
  constant, so the spec, not the code, is what they check against.
- **`_callbacks` and `BasicAuth` are not touched.** #202 changes them.
- **WebDAV is not touched.** A WebDAV source always has `auth` (SRC-3), so its refusals stay as
  SRC-18 has them. `tests/test_webdav_source.py::test_main_exits_naming_the_source_whose_credentials_were_refused`
  is the check that holds this.

**Tech Stack:** Python ≥3.11, pygit2, pytest, ruff.

**Spec:** [`docs/superpowers/specs/config-and-sources.md`](../specs/config-and-sources.md):
SRC-59, with SRC-39, SRC-41 and SRC-45 as they stand.

## Global Constraints

- **SRC-59's error, word for word:** `<fetch key>: <doing>: the repository needs credentials the
  source does not have`. `<doing>` is `clone failed`, `fetch failed` or `cannot reach <url>`, as
  each caller passes it today.
- **No credential in any message** (CFG-12, CFG-13). The existing tests that hold this stay, and
  keep passing unchanged.
- **Spec marks.** Task 1 takes *(proposed)* off SRC-59 and deletes the whole paragraph above it,
  the row marked *(to go: SRC-59 replaces it)*, leaving its number as a gap. No other row changes.
  The exit-code table under SRC-55 stays as it is. No row of #206's or #202's is touched.
- **Wiki edits** go on the wiki submodule's `issue-208` branch, made from the commit `wiki/` is
  pinned at (9795009), and are committed there before the superproject records the pointer (D12).
  #206 builds beside this issue from the same commit. If it edits the wiki too, whichever of the
  two merges into `issue-203` second merges the other's wiki branch into its own and points `wiki`
  at the result, as it settles the changelog.
- **`CHANGELOG.md`:** `[Unreleased]` only.
- **No file under `.github/`** is changed.
- **Checks.** Every task passes these from the repository root, with the wiki checked out
  (`git submodule update --init wiki`, so the wiki tests run instead of skipping):
  - `ruff check . && ruff format --check .`
  - `pytest`
  - `python scripts/generate_wiki.py --check`
  - `python3 -I "$CLAUDE_KUBED_RUNNER/../ultrapowers/skills/model-docs/scripts/check.py"
    docs/superpowers/specs --cite docs/superpowers/plans/2026-12-27-anonymous-refusal-fails-alone.md`,
    which prints `ok`, as it does on the base. Do not `--cite` the epic's plan: on this branch it
    already fails for #206's rows, which are on #206's branch alone, and once Task 1 deletes the
    replaced row its history citations of that row fail too, by design.
- **Failures.** Do not weaken an assertion to make it pass. A failure this design does not
  explain is a finding: stop and report it with its output. In particular, if libgit2 words an
  anonymous 401 from the `private` fixture as something other than `authentication required`,
  report the wording; do not widen `REFUSED_BY_LIBGIT2` to fit it.

## Review Focus

1. **A marketplace whose own address is a private repository, through a source without `auth`.**
   It fails alone: its `error` carries SRC-59's words, and the server boots (D14's call). Task 1,
   `test_an_anonymous_refusal_fails_its_fetch_alone_at_boot[marketplace]`.
2. **A declared plugin on such a repository.** It fails alone too, since the rule goes by the
   fetch's source and not by who named the repository. Task 1, `…[plugin]`.
3. **A refusal after the clone exists:** the fetch of a ref, and the ref listing. Same words, its
   own `<doing>`. Task 1,
   `test_an_anonymous_refusal_after_the_clone_says_what_it_was_doing`.
4. **A credential the operator configured, refused at boot.** It still stops the boot. Task 1,
   `test_a_refused_credential_still_stops_the_boot`; and for WebDAV the existing
   `test_main_exits_naming_the_source_whose_credentials_were_refused`.
5. **A refusal on a refresh.** Unchanged: `refresh` never passes `refusal_is_fatal`, and a
   `SourceError` makes a serving fetch `stale` exactly as an `AccessRefused` does (SRC-45). The
   suite's existing refresh tests cover it. There is no new test, because the fixture cannot serve
   anonymously first and then refuse.

---

### Task 1: Only a credential the operator configured counts as refused

Makes SRC-59 true, takes off its *(proposed)* and deletes the row it replaces.

**Files:**
- Modify: `kubed/mcp_kb/sources/git.py:178-191` (`REFUSED_BY_LIBGIT2`'s comment, a new
  `NEEDS_CREDENTIALS`, `_failed` and its docstring)
- Modify: `kubed/mcp_kb/sources/errors.py:34-40` (`AccessRefused`'s docstring: the server refused
  credentials the operator configured on this source)
- Modify: `kubed/mcp_kb/catalogue/snapshot.py:355-357` (`build_fetch`'s `refusal_is_fatal`
  paragraph: "refuses the credentials its source was configured with")
- Modify: `kubed/mcp_kb/server.py:188-198` (`_cold_start`'s docstring: a fetch whose server
  refuses the credentials the operator configured stops the process; a fetch through a source
  without `auth` that the remote asks credentials of is a failed fetch like any other)
- Modify: `docs/superpowers/specs/config-and-sources.md:326-334` (the deleted row, and SRC-59's
  mark)
- Test: `tests/test_git_source.py`

**Interfaces:**
- Consumes: `Fetch.auth: BasicAuth | None` (set from the source by `fetch_for`).
- Produces: `NEEDS_CREDENTIALS: str` in `kubed/mcp_kb/sources/git.py`. `_failed(fetch: Fetch,
  doing: str, exc: pygit2.GitError) -> SourceError` keeps its signature.

**Seams:**
- `materialise_git`, `resolve` and `fingerprint_git`, the git source's public functions, over the
  `private` fixture: which error a refusal becomes, and its words. They catch a token-less refusal
  that is still `AccessRefused`, libgit2's text leaking into the message, a caller that bypasses
  `_failed`, and a configured credential that is no longer `AccessRefused`.
- `KnowledgeBase(config, cache)` and `tests.test_skipped._health`: the boot. They catch a
  refusal escaping the cold start, the rest left unserved, a fetch not reported `failed`, and a
  configured credential's refusal no longer stopping the boot.

- [ ] **Step 1: A fetch through the same remote without `auth`.** Beside `_private`, add
  `_anonymous(private, ref=None) -> Fetch`. It builds the same config as `_private`, with the
  source still named `private` but without `auth`, so its key, and its clone's slug, are
  `_private`'s.
- [ ] **Step 2: Unit tests at the git source**, `@pytest.mark.unit`, in the credential block
  after `test_the_loader_carries_its_sources_credential`:
  - `test_an_anonymous_refusal_is_a_failed_fetch_not_a_refusal`: `materialise_git(_anonymous(private),
    tmp_path)` raises `SourceError`; `not isinstance(raised.value, AccessRefused)`; `str(raised.value)
    == f"{fetch.key}: clone failed: the repository needs credentials the source does not have"`.
    The exact match is what keeps libgit2's text out.
  - `test_an_anonymous_refusal_after_the_clone_says_what_it_was_doing`: with `GIT_TOKEN` set to
    `PASSWORD`, `root = materialise_git(_private(private, ref="main"), tmp_path)` makes the clone.
    Then, through `anon = _anonymous(private, ref="main")`, parametrised over two calls:
    `resolve(anon, tmp_path)` gives `f"{anon.key}: fetch failed: the repository needs credentials
    the source does not have"`, and `fingerprint_git(anon, tmp_path, root)` gives
    `f"{anon.key}: cannot reach {anon.url}: the repository needs credentials the source does not
    have"`. Each is a `SourceError` and not an `AccessRefused`, and `PASSWORD` is in neither.
  - `test_a_wrong_credential_fails_without_naming_the_secret` and
    `test_the_loader_carries_its_sources_credential` stay as they are. They are the configured
    case and still expect `AccessRefused`.
- [ ] **Step 3: Boot tests through `KnowledgeBase`**, `@pytest.mark.integration`:
  - `test_an_anonymous_refusal_fails_its_fetch_alone_at_boot`, an `async` test parametrised over
    `plugin`, `entry` and `marketplace`. Its config has:
    - the `origin` fixture through `lab` (`git+file://{origin.path.parent}`), served as library
      `good`, plugin `lab://{origin.path.name}`;
    - the `private` fixture through a source `anon` (`git+http://127.0.0.1:<port>`, no `auth`);
    - per case:
      - `plugin`: a declared plugin `secret` at `anon://priv`, in library `shelf`;
      - `entry`: a `file://` marketplace `market` in `tmp_path`, whose `.claude-plugin/marketplace.json`
        lists `{"name": "secret", "source": {"source": "url", "url": "http://127.0.0.1:<port>/priv.git"}}`,
        picked by library `shelf` as `secret@market`;
      - `marketplace`: a marketplace `market` at `anon://priv` itself, with no library over it.

    All three fetch `anon://priv`, which is `/priv` on the fixture's server: `_under` drops the
    entry's `.git`, and no repository lives at that path. The fixture answers 401 to any request
    without the password, before it looks at the path. So this is the missing repository, as
    GitHub answers it, and the unit tests in Step 2, at `priv.git`, are the private one.

    `KnowledgeBase(config, tmp_path / "cache")` returns without raising. `await _health(kb)`
    has `fetches["anon://priv"]["status"] == "failed"`, and that row's `error` ends with
    `: the repository needs credentials the source does not have`. For `marketplace`,
    `marketplaces["market"]["error"]` carries the same words. `libraries["good"]["skills"] == 1`,
    and `"authentication" not in json.dumps(health)`.
  - `test_a_refused_credential_still_stops_the_boot`: the `plugin` case's config with `anon`
    given `auth: CREDENTIAL` and `GIT_TOKEN` set to `"wrong-" + PASSWORD`. `KnowledgeBase(...)`
    raises `AccessRefused`, whose text has `the credentials were refused` and has no `wrong-`.
- [ ] **Step 4: Run them, see them fail.** `pytest tests/test_git_source.py -k "anonymous or
  still_stops"`: the anonymous tests fail on `AccessRefused`, and
  `test_a_refused_credential_still_stops_the_boot` passes already.
- [ ] **Step 5: Build it.** `_failed` as the Decisions say, and `REFUSED_BY_LIBGIT2`'s comment and
  `_failed`'s docstring updated: these phrases are a refusal only of credentials the fetch's
  source was configured with (SRC-59). Without `auth`, the remote is asking for credentials kb
  never had, which a private repository and a missing one both do. Then the three docstrings in
  Files.
- [ ] **Step 6: The spec.** In `config-and-sources.md`, delete the paragraph marked *(to go:
  SRC-59 replaces it)* and take *(proposed)* off SRC-59.
- [ ] **Step 7: Run the checks** in Global Constraints; all pass.

### Task 2: The wiki and the changelog

Says what Task 1 changed for an operator.

**Files:**
- Modify: `wiki/Deployment.md`, "What stops the server" (on the wiki's `issue-208` branch)
- Modify: `wiki/Operations.md`, "Something is missing"
- Modify: `CHANGELOG.md`, `[Unreleased]`

**Seams:** none. These are docs only. `tests/test_wiki.py` and `generate_wiki.py --check` already
cover the generated pages and shadowing, and Task 1's tests cover the behaviour.

- [ ] **Step 1: `Deployment.md`.** In the first paragraph, exit 3 is for credentials you
  configured that the server refuses: a 401 or 403 from WebDAV, or an authentication failure from
  git through a source with `auth`. Its third paragraph gains a sentence on the other case: a git
  source without `auth` whose repository asks for credentials is not fatal. That fetch fails with
  `the repository needs credentials the source does not have`, whether the repository is private
  or does not exist, and the rest is served. Link to [Operations](Operations).
- [ ] **Step 2: `Operations.md`.** In the `failed` plugin bullet and the marketplace `error`
  bullet, add that an `error` ending `the repository needs credentials the source does not have`
  means the repository is private or does not exist. The fix is `auth` on its source, if you mean
  to fetch it, or dropping the plugin or entry from the library.
- [ ] **Step 3: Commit the wiki edits** inside `wiki/`, on a new `issue-208` branch made from
  9795009, so the superproject records the pointer.
- [ ] **Step 4: `CHANGELOG.md`.** Under `[Unreleased]`, after `### Changed`, add a `### Fixed`
  heading and one line: `- An entry for a private or missing repository no longer stops the server
  from starting: its fetch fails and the rest is served.`
- [ ] **Step 5: Run the checks** in Global Constraints; all pass.
