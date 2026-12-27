# A source's `auth` takes references, and the `{env:}` type goes (#202) Implementation Plan

> **History.** Proposed for #202, wave 3 of the epic #203, on the branch `issue-202` made from
> `issue-203` (dd191f9), after #197, #206 and #208 merged there. The design is the epic's
> [plan](2026-12-26-dependency-allowance-and-references.md), decisions D7 to D12, D15 and D16, and
> its rows,
> already on this branch and approved by Dr K as this issue's spec: CFG-25 to CFG-30, the
> *(proposed)* sentence on CFG-8, HTTP-23's inline note, and the *(to go)* marks on the three rows
> CFG-25 to CFG-27 replace and on CFG-18's last sentence. This plan adds no row and no ID, and it
> names the rows it deletes by their marks, never by their numbers, so that it still passes the
> spec check once they are gone. The epic's agent approved
> two readings of mine: a `Config` built in code may hold a `SecretStr` password, and the
> changelog says the first start refetches once. It also asked for the check on `config_hash`
> that Task 2 makes. The pin is `kubed-mcp>=0.18.0rc1,<0.19`. Moving it to 0.18.0 is the epic's
> work (its D15), not this plan's. 0.18.0rc1 fails the load for a file that is blank at load,
> which CFG-27 does not allow. The epic's agent answered with its D16: CFG-27 stays, quick-mcp is
> asked to change, and until it does the case is a strict `xfail` with a Mismatch line on
> CFG-27. D16 is the orchestrator's decision for Dr K, and he has not seen it yet, so the Mismatch
> line Task 3 adds is not part of the spec he approved. **Shipped** in PR #210, merged into
> `issue-203`.

> **For agentic workers:** REQUIRED SUB-SKILL: Use
> skill://ultrapowers/superpowers/subagent-driven-development/SKILL.md (recommended) or
> skill://ultrapowers/superpowers/executing-plans/SKILL.md to implement this plan task by task.
> Steps use checkbox (`- [ ]`) syntax for tracking. Each task is small enough to build without
> subagents.

**Goal:** a source's `auth.username` and `auth.password` are kubed-mcp references, `env://NAME`
or `file://PATH`. Each is read at every connect, and a reference that finds nothing fails only
its own fetch. kb's `EnvRef` and `{env: NAME}` go, and a config that still writes them is refused
with what to write instead.

**Architecture:** kubed-mcp 0.18 resolves a reference before pydantic validates the item. A
reference arrives at `BasicAuth` as a `SecretStr` that reads its env var or file again on each
`get_secret_value()`. Text written in place arrives as a plain `str`, and the old form as a
mapping. So one `mode="before"` validator per field can tell the three apart (CFG-25, CFG-28).
`BasicAuth.pair()` stays the one place a backend reads the pair. It turns kubed-mcp's read error
into kb's `ConfigError`, so the guards already in `sources/git.py` and `sources/webdav.py` fail
the fetch alone, unchanged (CFG-27). `auth` stays `BasicAuth | None`, so `fetch.auth is None`
still means that the operator configured no credential, which `_failed` (SRC-59) and
`SourceConfig.may_be_used_by` (SRC-58) read.

**Decisions:**

- **Both items are `Item(references="optional")`:** `password: SecretStr` and `username: str |
  SecretStr`. Checked on 0.18.0rc1:
  - A `file://` or `env://` username becomes a secret that is read again at each connect.
  - Any other text in `username`, such as `vault://x`, stays a plain `str` (D9).
  - Any scheme in `password` is a reference, and a scheme with no connection behind it is refused
    by kubed-mcp itself, naming the item: `no connection answers this value's prefix`.
  - A reference that finds nothing at load is held for later rather than failing the load. A
    file that holds blank text at load is not, and it fails the load. CFG-27 does not allow that,
    so the case is the strict `xfail` in Task 3 (D16).
- **kb's two refusals are `PydanticCustomError`s, not `ValueError`s.** A `ValueError` reaches the
  load's line as `Value error, <text>`, and CFG-28 fixes the text that follows `<path>
  (<source>): `. Checked on 0.18.0rc1: a `PydanticCustomError` given no context prints its
  template as written, `{env: NAME}` included. The two texts are constants in `config.py`:
  - `ENV_FORM_REFUSAL = "{env: NAME} is no longer read: write env://NAME"`, for a `Mapping`
    holding the key `env`, on either item (CFG-28);
  - `PASSWORD_REFUSAL = "password must be a reference: write env://NAME or file://PATH"`, for a
    `password` that is a plain `str` (`type(value) is str`), which is a value written in place
    (CFG-25).

  Anything else passes through to pydantic. That includes a `SecretStr` given in code, which the
  epic's agent allows.
- **No validator reads a secret.** On an `"optional"` item, a read inside a validator fails the
  load even when the reference may be missing. Nothing reads until `pair()` or `secrets()`.
- **`pair()` translates; the backends don't change.** `config.py` imports kubed-mcp's error as
  `from kubed.mcp import ConfigError as ReadFailed`. `pair()` reads `password`, and `username`
  when it is a `SecretStr`, at the call, and re-raises a `ReadFailed` as kb's `ConfigError` with
  the same text, `from None`. `user()` goes, since nothing else calls it. `sources/` gets no
  `kubed.mcp` import.
- **`Config.secrets()`** reads every `SecretStr` in each source's `auth`: the password, and the
  username when it is one. It skips a read that raises `ReadFailed`, and drops empty values. A
  plain username is not a secret, as today.
- **`config_hash` needs no code.** kubed-mcp's referenced secret answers pydantic's JSON
  serializer with a mask and no read, so `model_dump(mode="json")` writes `"**********"` for each
  secret. Checked on 0.18.0rc1: a rotated file and a deleted file both give the same hash.
  Task 2's test holds it (CFG-13, SRC-36). So does a password moved from `env://A` to `file://B`:
  that changes no tree served, so it costs no refetch.
- **Each test that builds a `Config` in code** passes `SecretStr(PASSWORD)` in place of `{"env":
  ENV}`. A test about reading a reference, at load, at a connect or when it is missing, goes
  through `load(["--config-file", path], environ)`. To rotate an `env://` value, the test changes
  the `environ` mapping it handed to the load.

**Tech Stack:** Python ≥3.11, pydantic 2, kubed-mcp 0.18.0rc1, pygit2, webdav4, pytest, ruff.

**Spec:** [`docs/superpowers/specs/config-and-sources.md`](../specs/config-and-sources.md):
CFG-25 to CFG-30, CFG-8's *(proposed)* sentence, and what they replace: the three rows marked *(to
go)* and CFG-18's last sentence. CFG-12, CFG-13, SRC-36, SRC-39, SRC-41 and SRC-45 as they stand.
[`http-and-tools.md`](../specs/http-and-tools.md): HTTP-23.

## Global Constraints

- **The pin:** `kubed-mcp>=0.18.0rc1,<0.19` in `pyproject.toml`'s dependencies.
- **CFG-28's error, word for word:** `<path> (<source>): {env: NAME} is no longer read: write
  env://NAME`, for `auth.username` and `auth.password` alike. Tests write it out as a literal and
  never import the constant.
- **No value is quoted:**
  - in a load error (CFG-8);
  - in a fetch's error, a log line or `/health` (CFG-12, CFG-27);
  - under the cache directory, `index.json` included (CFG-13).

  Tests check this with a distinctive secret text, such as `s3cret-202`.
- **Spec marks.** Each task takes *(proposed)* off the rows it builds, and deletes the rows they
  replace, whose numbers stay unused. No row of #197's, #206's or #208's changes, except
  SRC-58's YAML example in Task 4.
- **Wiki edits** go on the wiki submodule's branch `issue-202`, made from the commit `wiki/` is
  pinned at (198c02c), and are committed there before the superproject records the pointer (D12).
- **`CHANGELOG.md`:** `[Unreleased]` only.
- **No file under `.github/`** is changed.
- **Checks.** Every task passes these from the repository root, with the wiki checked out
  (`git submodule update --init wiki`):
  - `ruff check . && ruff format --check .`
  - `pytest`
  - `python scripts/generate_wiki.py --check`
  - `python3 -I "$CLAUDE_KUBED_RUNNER/../ultrapowers/skills/model-docs/scripts/check.py"
    docs/superpowers/specs --cite docs/superpowers/plans/2026-12-27-auth-references.md`, which
    prints `ok`. Do not `--cite` the epic's plan: once Task 2 deletes the first row marked *(to
    go)*, the epic's history citations of it fail, by design.
- **Failures.** Do not weaken an assertion to make it pass. A failure in kubed-mcp 0.18.0rc1 that
  this design does not explain is a finding for kubed-io/quick-mcp#274. Stop, write the smallest
  test that shows it, and report it with its output.

## Review Focus

1. **A file that is blank at load.** On 0.18.0rc1 the load fails: kubed-mcp's `"optional"`
   excuses a reference that finds nothing, but not one that finds blank text. CFG-27 says it fails
   only its fetch, and a blank env var already does. The epic's D16 keeps CFG-27, and the
   orchestrator has asked kubed-io/quick-mcp#274 to excuse a blank file. Until a pinned kubed-mcp
   does, the case is a strict `xfail` for each item, and CFG-27 carries a Mismatch line. A blank
   env var, and a file that goes blank after the load, fail their fetch alone and pass. All of
   these are in Task 3, `test_a_missing_reference_fails_its_fetch_alone_at_boot`.
2. **A config given through `KB_SOURCES`, not a file.** Its `env://` password is followed as one
   from the file is, which 0.18.0rc1 does. Task 2, `test_a_reference_in_kb_sources_is_followed`.
3. **A username with another scheme,** such as `vault://svc` or `https://x`. It stays the text as
   written, and the load doesn't fail. Task 2,
   `test_a_username_with_another_scheme_is_its_text`.
4. **A password read with a trailing newline,** as `echo` and Kubernetes write one. It is trimmed,
   so the connect sends the token alone. Task 3's rotation tests write the file with `\n` and
   connect.
5. **A WebDAV source whose password is missing at boot.** WebDAV always has `auth` (SRC-3), but a
   missing reference is no refusal of credentials, so the process does not exit 3 (SRC-41). Task 3,
   `test_a_missing_reference_fails_its_fetch_alone_at_boot[webdav-password]`.

---

### Task 1: The pin moves to kubed-mcp 0.18.0rc1

Makes nothing new true. Everything after this builds on 0.18.0rc1, so the suite must pass on it
first.

**Files:**
- Modify: `pyproject.toml:69`
- Regenerate, only if the suite says it is stale: `config.schema.json` (`python -m kubed.mcp_kb
  schema > config.schema.json`) and `wiki/Configuration.md` (`python scripts/generate_wiki.py`)

**Seams:** none new. The whole existing suite is this task's test. A test that fails on 0.18.0rc1
because kubed-mcp changed is fixed only by what 0.18's own changelog calls for. Any other failure
is a finding (Global Constraints).

- [ ] **Step 1:** Set `"kubed-mcp>=0.18.0rc1,<0.19"`. Then run `pip install -e ".[test]"`, so
  the candidate is installed. pip takes a pre-release when the specifier names one.
- [ ] **Step 2:** Run the checks in Global Constraints. If the schema test or the wiki test
  reports drift, regenerate the two files and run the checks again. A wiki page that changes is
  committed on the wiki's `issue-202` branch (Global Constraints).

### Task 2: `BasicAuth` on references, and `EnvRef` gone

Makes CFG-25, CFG-28, CFG-29, CFG-8's sentence and HTTP-23's note true. It takes *(proposed)* off
each, and folds HTTP-23's note into the row's text. It deletes the row marked *(to go: CFG-25
replaces it)*, and CFG-18's last sentence, which cites that row.

**Files:**
- Modify: `kubed/mcp_kb/config.py`:
  - the module docstring's paragraph on `{env: NAME}`, at about lines 62-67;
  - `EnvRef`, deleted (lines 164-174);
  - `BasicAuth` (lines 177-206);
  - `Config.secrets()` (lines 744-761).
- Modify: `kubed/mcp_kb/main.py:10` (the comment that names `EnvRef.resolve`: no kb code outside
  `main.py` reads the environment, and a credential is a kubed-mcp reference)
- Modify: `scripts/generate_wiki.py:79` (`"EnvRef"` out of `MODELS`)
- Modify: `docs/superpowers/specs/config-and-sources.md` (CFG-8, CFG-18, CFG-25, CFG-28, CFG-29,
  and the row CFG-25 replaces), `docs/superpowers/specs/http-and-tools.md` (HTTP-23)
- Regenerate: `config.schema.json`, `wiki/Configuration.md`
- Test: `tests/test_config.py`, `tests/test_index.py`
- Migrate: every `EnvRef`, `{"env": …}` and `{env: …}` in `tests/test_config.py`,
  `tests/test_git_source.py`, `tests/test_plugins.py`, `tests/test_refresh.py`,
  `tests/test_app.py`, `tests/test_live.py`, `tests/test_webdav_source.py`,
  `tests/test_marketplace.py`, `tests/test_assembly.py` and `tests/fixtures/live/config.yaml`
  (`grep -rn 'EnvRef\|{env:\|"env":' tests` lists them)

**Interfaces:**
- Produces:
  - `BasicAuth.username: str | SecretStr` and `BasicAuth.password: SecretStr`;
  - `BasicAuth.pair() -> tuple[str, str]`, which raises kb's `ConfigError` with kubed-mcp's text
    when a read fails;
  - `Config.secrets() -> list[str]`, signature unchanged;
  - the constants `ENV_FORM_REFUSAL` and `PASSWORD_REFUSAL` in `config.py`.
- Gone: `EnvRef` and `BasicAuth.user()`.

**Seams:**
- **`config.load(argv, environ) -> LoadedConfig`, over a YAML file** (`load_file` in
  `test_config.py`, with an `environ` parameter added). It catches:
  - a literal password that loads;
  - `{env:}` that loads, or is refused in other words;
  - a refusal that quotes its text;
  - a `file://` `url` read as a reference.
- **`BasicAuth.pair()` on a loaded config.** It catches a value read once and kept, a username
  reference left unread, and kubed-mcp's error escaping as something other than kb's
  `ConfigError`.
- **`Config.secrets()`.** It catches a referenced secret that is not redacted, and a missing one
  that raises.
- **`catalogue.index.config_hash(config)` on two loads.** It catches a hash that reads the
  reference, which a missing file breaks, or that carries its value, which a rotation moves.
- **`BasicAuth(...)` in code.** It catches a `SecretStr` password that is refused, and a plain
  `str` that is let in.

- [ ] **Step 1: Tests at the load**, in `test_config.py`'s credential block. Each replaces the
  `EnvRef` test it overtakes (`test_an_env_ref_resolves_to_a_secret`,
  `test_an_unset_env_ref_is_a_config_error`,
  `test_a_username_can_be_a_literal_or_an_env_reference`,
  `test_a_username_env_reference_that_is_unset_is_an_error`):
  - `test_auth_reads_env_and_file_references`, parametrised over `env://` and `file://`, for each
    item. `pair()` returns the text, trimmed for a file.
  - `test_a_password_written_in_place_is_refused`. The error is `sources[0].auth.password (file
    <path>): password must be a reference: write env://NAME or file://PATH`, and `hunter2` is not
    in it.
  - `test_the_env_form_is_refused_with_what_to_write`, parametrised over `username` and
    `password`. The error line is `sources[0].auth.<item> (file <path>): {env: NAME} is no
    longer read: write env://NAME`, and the variable's name is not in it.
  - `test_a_password_with_another_scheme_is_refused`: `vault://x` fails the load. The error names
    `sources[0].auth.password`, and `vault://x` is not in it.
  - `test_a_username_with_another_scheme_is_its_text`: `vault://svc` loads.
    `isinstance(auth.username, str)`, and `pair()[0] == "vault://svc"`.
  - `test_a_file_url_is_a_file_source_not_a_reference`. A source `url: file:///<tmp>/tree` and an
    `env://` url each load as written: `config.sources[0].url` is the text. The first is a `file`
    source (SRC-4), and nothing is read from the path.
  - `test_a_reference_in_kb_sources_is_followed`: `load([], environ={"KB_SOURCES": <json with
    password env://TOKEN>, "TOKEN": "s3cret-202"})`, and `pair()[1] == "s3cret-202"`.
  - `test_a_config_in_code_takes_a_secret_password`. `BasicAuth(username="u",
    password=SecretStr("x")).pair() == ("u", "x")`, and `BasicAuth(username="u", password="x")`
    raises `ValidationError`.
  - `test_secrets_reads_references_and_skips_a_missing_one`. A config with a `file://` password,
    an `env://` username and a second source whose password is `env://ABSENT`. `secrets()` is the
    two values read, and it raises nothing.
- [ ] **Step 2: The hash**, in `tests/test_index.py`:
  `test_the_config_hash_reads_no_reference`. Load one config file whose password is `file://<f>`
  and whose username is `file://<u>`, three times:
  - with `<f>` holding `one`;
  - with `<f>` holding `two-longer`;
  - with `<f>` deleted.

  Each `config_hash(loaded.config)` is the same. The epic's agent asked for this check (CFG-13,
  SRC-36).
- [ ] **Step 3: Run them, see them fail.** `pytest tests/test_config.py tests/test_index.py`.
  The new tests fail on `EnvRef`'s model.
- [ ] **Step 4: Build it**, as the Decisions say. The module docstring says a credential is one of
  kubed-mcp's references (`env://NAME`, `file://PATH`), so the file is safe to commit.
  `BasicAuth`'s docstring keeps its reason why the username may be a reference.
- [ ] **Step 5: Migrate the tests** listed in Files, as the last Decision says. Three of them read
  a missing reference and need `load`:
  - `test_webdav_source.py::test_a_missing_username_variable_fails_only_its_own_source`, whose
    username becomes `env://WEBDAV_USER` and is unset;
  - `test_refresh.py`'s redaction tests (around 942 and 1064);
  - `test_app.py::test_the_boot_line_names_a_reference_never_its_value`, which writes `env://` and
    asserts as Task 3 says.

  Every other test passes `SecretStr`.
- [ ] **Step 6:** Take `"EnvRef"` out of `generate_wiki.py`'s `MODELS`. Regenerate
  `config.schema.json` and `wiki/Configuration.md`, and commit the wiki page on the wiki's
  `issue-202` branch.
- [ ] **Step 7: The spec.**
  - `config-and-sources.md`:
    - delete the row marked *(to go: CFG-25 replaces it)*, with its example;
    - delete CFG-18's last two sentences, "A credential is an `{env: NAME}` reference (…), so the
      line names its variable, never its value." and its *(to go)* mark, since they cite that row;
    - take *(proposed)* off CFG-25, CFG-28 and CFG-29, and off CFG-8's sentence.
  - `http-and-tools.md`: HTTP-23 reads "the server's only credentials are the sources' outbound
    `auth` (CFG-25)", without the inline note.
- [ ] **Step 8:** Run the checks in Global Constraints. All pass.

### Task 3: A reference is read at each connect, and one that finds nothing fails alone

Makes CFG-26, CFG-27 and CFG-30 true, and takes *(proposed)* off each. Deletes the two rows they
replace, marked *(to go: CFG-26 replaces it)* and *(to go: CFG-27 replaces it)*. The code is Task
2's. This task holds it at the backends and at boot, and
fixes whatever its tests find.

**Files:**
- Test: `tests/test_webdav_source.py`, `tests/test_git_source.py`, `tests/test_refresh.py`,
  `tests/test_app.py`
- Modify, if a test finds it needed: `kubed/mcp_kb/sources/git.py:217-227`,
  `kubed/mcp_kb/sources/webdav.py:116-127` (each comment now says "a reference that found
  nothing", not "the variable was never set")
- Modify: `docs/superpowers/specs/config-and-sources.md` (CFG-26, CFG-27, CFG-30, and the two rows
  they replace)

**Interfaces:**
- Consumes: Task 2's `BasicAuth` and `pair()`, and `load` as Task 2 uses it.

**Seams:**
- **`materialise_webdav(fetch, cache)` against `tests/webdav_server.py`, and
  `materialise_git(fetch, cache)` against the `private` fixture.** They catch a value read once
  and kept, and a username read once.
- **`KnowledgeBase(config, cache)`, `knowledge_base.refresh(force=True)` and `_health`.** They
  catch:
  - a missing reference that exits the process, or fails the load;
  - one that takes other sources down;
  - one not reported `failed` or `stale`;
  - a value in `/health`.
- **`create_app(...)` under `Client`, with `caplog` on `kubed.mcp.config`.** It catches a boot
  line that shows a credential (CFG-30).

- [ ] **Step 1: Rotation (CFG-26)**, `@pytest.mark.integration`:
  - `test_webdav_reads_a_rotated_reference_at_the_next_connect`, parametrised over `password` and
    `username`, each `file://`, the other item right. With the right value in the file, plus
    `\n`, `materialise_webdav` succeeds. With a wrong value written to the file, it raises `AccessRefused`. With the right
    value written back, it succeeds. No reload between the three. The username case puts the
    server's user name in the file.
  - `test_git_reads_a_rotated_reference_at_the_next_connect`, parametrised the same way, against
    the `private` fixture. The first step is `materialise_git`. The next two are
    `fingerprint_git(fetch, cache, root)`, which reaches the remote on each call, and which raises
    `AccessRefused` with the wrong value.

  Both build their `Fetch` from a config loaded through `load`, since a `Config` built in code
  holds no reference. The test may add a helper for that beside `_private` and `_fetch`.
- [ ] **Step 2: Missing at boot (CFG-27)**, `@pytest.mark.integration`:
  `test_a_missing_reference_fails_its_fetch_alone_at_boot`, an `async` test. Its config, loaded
  through `load`, has a good library on the `origin` fixture and a second source, which carries
  the case's reference. It is parametrised over these cases:

  | Case | Second source | Its item |
  |---|---|---|
  | `webdav-password` | WebDAV | password `env://ABSENT` |
  | `git-password` | git, `private` | password `env://ABSENT` |
  | `git-username` | git, `private` | username `env://ABSENT` |
  | `blank-env` | git, `private` | password `env://BLANK`, with `BLANK` set to `"  "` |
  | `blank-file-later-password` | git, `private` | password `file://<f>`; `<f>` is right at load, then blank before `KnowledgeBase` is built |
  | `blank-file-later-username` | git, `private` | the same, for the username |
  | `blank-file-at-load-password` | git, `private` | password `file://<f>`, `<f>` already blank at load |
  | `blank-file-at-load-username` | git, `private` | the same, for the username |

  In each case:
  - `KnowledgeBase(config, cache)` returns without raising;
  - that fetch's row on `_health` is `failed`, and its `error` names `sources[1].auth.<item>`;
  - the good library serves its skill.

  The two `blank-file-at-load-*` cases are `pytest.param(..., marks=pytest.mark.xfail(strict=True,
  raises=ConfigError, reason="kubed-mcp 0.18.0rc1 fails the load for a file blank at load:
  kubed-io/quick-mcp#274"))`, where `ConfigError` is kb's, since `load` raises it (D16). Every
  other case passes.
- [ ] **Step 3: Missing on a refresh**, `@pytest.mark.integration`:
  `test_a_reference_gone_by_a_refresh_makes_its_fetch_stale`, parametrised over `password` and
  `username`. A git source on the `private` fixture, with that item a `file://` reference, serves
  at boot. Then the file is deleted, and `refresh(force=True)` makes that fetch `stale`. Its tree
  is still served, and its `error` names `sources[0].auth.<item>` (SRC-45).
- [ ] **Step 4: Nothing shows a value.** In Steps 1 to 3, the secret's text is in no `caplog`
  record, no raised error and no `json.dumps(health)`. Steps 2 and 3 assert this, and Step 1
  checks the errors it raises.
- [ ] **Step 5: The boot line (CFG-30)**, in Task 2's migrated
  `test_the_boot_line_names_a_reference_never_its_value`. With the config written as
  `password: env://KB_TEST_TOKEN`, the `config:` record on `kubed.mcp.config` shows `sources`
  masked, and the `references:` record holds `sources[0].auth.password=env://KB_TEST_TOKEN`.
  `s3cret-boot` is in neither.
- [ ] **Step 6: Run them.** `pytest tests/test_webdav_source.py tests/test_git_source.py
  tests/test_refresh.py tests/test_app.py`. Any failure here that Task 2's code does not explain is
  fixed in the backends' guards, or reported (Global Constraints).
- [ ] **Step 7: The spec.** In `config-and-sources.md`:
  - delete the rows marked *(to go: CFG-26 replaces it)* and *(to go: CFG-27 replaces it)*;
  - take *(proposed)* off CFG-26, CFG-27 and CFG-30.

  CFG-27 ends with "Mismatch: the code fails the load for a file that is blank at load." (D16).
  The spec holds statements only, so the issue number stays out of it, and the `xfail`'s reason
  carries it.
- [ ] **Step 8:** Run the checks in Global Constraints. All pass.

### Task 4: The docs and the changelog

Says what Tasks 2 and 3 changed for an operator and for a contributor.

**Files:**
- Modify, on the wiki's `issue-202` branch:
  - `wiki/Config-File.md` (around 61);
  - `wiki/Sources.md` (the four `password:` examples at 17, 92, 121 and 141, and the text at 96-98
    and 148);
  - `wiki/Quick-Start.md:73`;
  - `wiki/Deployment.md` (74, 126 and 241);
  - `wiki/notes/Configuration.notes.md`.
- Modify: `README.md:32-44`, `examples/config.yaml:23`, `AGENTS.md`, `CONTRIBUTING.md:61`,
  `docs/superpowers/specs/config-and-sources.md` (SRC-58's YAML example only), `CHANGELOG.md`

**Seams:** none. These are docs only.
- `tests/test_example_config.py` loads `examples/config.yaml`.
- `tests/test_wiki.py` and `generate_wiki.py --check` cover the generated page and shadowing.
- Tasks 2 and 3 cover the behaviour.

- [ ] **Step 1: The wiki pages.** Every example writes `password: env://NAME`, or `file:///run/…`
  for a mounted secret, and a username as text or `env://…`.
  - **Sources:** a reference is read at each connect, so a rotated secret needs no restart. One
    that finds nothing fails that source's fetch alone, as `failed` on `/health`.
  - **Deployment:** a Kubernetes or Docker secret can be mounted as a file and named with
    `file://`. Always write the path absolute, since a relative one resolves against the working
    directory. Its line 241 says the file holds references and never a value.
  - **`Configuration.notes.md`:** `{env: NAME}` is refused, and says what to write.
- [ ] **Step 2: The examples.**
  - `README.md`'s Nextcloud example (32-44) writes `username: env://NEXTCLOUD_USER` and `password:
    env://NEXTCLOUD_PASSWORD`, and its prose still says to set the two variables.
  - The commented token in `examples/config.yaml` keeps its `allowMarketplaces` and writes
    `env://GITHUB_TOKEN`. So does SRC-58's example.
- [ ] **Step 3: `AGENTS.md`:**
  - the `config.py` layout row drops `EnvRef`;
  - "A new config item": the `EnvRef.resolve` sentence goes. kb reads the environment in
    `main.py` alone, and a credential is one of kubed-mcp's references, read through
    `BasicAuth.pair()` at each connect and never in a validator;
  - the credential house rule says "the references a source reads", for "the `{env:}`
    references".

  `CONTRIBUTING.md:61` says the same as the second point, in its own words.
- [ ] **Step 4: Commit the wiki edits** inside `wiki/` on `issue-202`, so the superproject records
  the pointer.
- [ ] **Step 5: `CHANGELOG.md`.** Under `[Unreleased]` `### Changed`, after the two existing lines:
  `- **BREAKING:** a source's `auth` takes `env://NAME` or `file://PATH`; `{env: NAME}` is refused,
  and a password must be a reference. The first start after upgrading refetches every source
  once.`
- [ ] **Step 6:** Run the checks in Global Constraints. All pass.

## For Dr K, after Task 2

`.github/copilot-instructions.md:126-128` says that nothing outside `main.py` reads `os.environ`
"except `{env: NAME}` resolution in `config.py`". After Task 2 that is no longer so. No task may
change a file under `.github/`, and no check depends on this one. Replace these lines:

```
  reads `os.environ`, except `{env: NAME}` resolution in `config.py`, which
  resolves a credential where it is declared so it never travels as a plain
  `str`. Per-request configuration goes in `mcp/request.py`.
```

with:

```
  reads `os.environ`. A source's credential is one of kubed-mcp's references
  (`env://NAME`, `file://PATH`), read through `BasicAuth.pair()` at each
  connect. Per-request configuration goes in `mcp/request.py`.
```

## After the build

The epic's agent moves the pin to `kubed-mcp>=0.18.0,<0.19` before the epic's pull request goes
to `main` (D15). Once a pinned kubed-mcp excuses a file blank at load, the two
`blank-file-at-load-*` cases pass, and `strict=True` fails the suite until their `xfail` comes
off. The same change drops CFG-27's Mismatch line (D16).
