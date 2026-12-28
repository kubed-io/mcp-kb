# The released image reports a development version (#213) Implementation Plan

> **History.** Proposed for #213, wave 1 of the epic #215, on the branch `issue-213` made from
> `issue-215` (7686906). The design is the epic's
> [plan](2026-12-28-finding-the-right-skill.md), decision D12, and its rows HTTP-60 and HTTP-61,
> already on this branch and approved by the epic's agent as this issue's spec. This plan adds no
> row and no ID: it builds those two and takes off their *(proposed)*. The cause was reproduced on
> a checkout of `v0.4.0`: the tree as cloned reads `0.4.0`, and with `.github/` removed, as
> `.dockerignore` removes it from the build context, `0.4.1.dev0+g1766e9450.d20261228`. **Shipped**
> in PR #217, merged into `issue-215`.

> **For agentic workers:** REQUIRED SUB-SKILL: Use
> skill://ultrapowers/superpowers/subagent-driven-development/SKILL.md (recommended) or
> skill://ultrapowers/superpowers/executing-plans/SKILL.md to implement this plan task by task.
> Steps use checkbox (`- [ ]`) syntax for tracking. The change is small enough to build without
> subagents.

**Goal:** an image built from a release tag reports that tag's version (HTTP-60), and the build
fails when it would not (HTTP-61).

**Architecture:** git in the builder must see the tree the tag names, so the build context keeps
every tracked file; only `/opt/venv` and `examples/config.yaml` reach the runner, so `.github/`
and `.git` still stay out of the final image. A script the builder runs between `pip install .`
and `pip uninstall pip` compares the installed version with the commit's release tag.

**Decisions:**

- **D12 as the epic wrote it.** `.dockerignore` stops listing `.github/`, the only tracked path it
  leaves out (`git ls-files -ci --exclude-from=.dockerignore` lists the 23 files under `.github/`
  and nothing else). An edit under `.github/` then rebuilds the `COPY . .` layer, which installs
  in seconds; the dependency layer is keyed on `pyproject.toml` and `scripts/requirements.py`
  alone and is untouched. No workflow edit is needed.
- **The check is a script, `scripts/check_version.py`,** not lines in the `RUN`, so the suite can
  run it against temporary git repositories. The tag is the one
  `git describe --exact-match --tags --match 'v*'` names. setuptools_scm also finds its tag with
  `git describe --tags`, under a match pattern of its own; every tag here starts with `v`, so two
  release tags on one commit should resolve alike, though no test pins it.
- **A `v*` tag that is no PEP 440 version is no release tag,** and the check passes it with a
  line naming the tag: HTTP-61 is about a release tag `v<version>`, and any other commit checks
  nothing.
- **Versions compare as `packaging.version.Version`,** so `v1.0.0-rc.1` is `1.0.0rc1`, as
  setuptools_scm reads it. `packaging` is not a dependency kb declares. The script imports it,
  and falls back to `pip._vendor.packaging` when no runtime dependency brings it. That fallback
  holds only because the builder runs the script before `pip uninstall pip`; a comment beside the
  import says so. The suite never relies on it: pytest depends on `packaging`, so every test
  runs the real one.
- **A local build of a tagged commit with uncommitted edits now fails,** as HTTP-61 means it to,
  since what it would ship is not the tag's version. `CONTRIBUTING.md` says so where it talks
  about the image, which is where somebody building locally looks; the changelog line stays a
  user's line.

**Tech Stack:** Python ≥3.11, git, pygit2 (the suite's repositories), pytest, ruff, Docker
(hadolint in CI).

**Spec:** [`docs/superpowers/specs/http-and-tools.md`](../specs/http-and-tools.md), "The
container": HTTP-60 and HTTP-61, with HTTP-20, HTTP-37 and HTTP-41 as they stand.

## Global Constraints

- **What keeps holding.** `COPY . .` stays after the dependency install; the runner's only
  `COPY` lines stay `COPY --from=builder /opt/venv /opt/venv` and
  `COPY examples/config.yaml /etc/mcp-kb/config.yaml` (HTTP-37); `pip uninstall --yes pip` stays
  the builder's last step. Every existing assertion in `tests/test_packaging.py` stays as it is.
- **Spec marks.** Task 2 takes *(proposed)* off HTTP-60 and HTTP-61. No other row changes, and no
  row of the epic's other sub-issues is touched.
- **`CHANGELOG.md`:** `[Unreleased]` only, one line under `### Fixed`.
- **No file under `.github/`** is changed.
- **Checks.** Every task passes these from the repository root:
  - `ruff check . && ruff format --check .`
  - `pytest`
  - `python3 -I /claude/plugins/marketplaces/talent-show/plugins/ultrapowers/skills/model-docs/scripts/check.py docs/superpowers/specs --cite docs/superpowers/plans/2026-12-28-released-image-version.md`,
    which prints `ok`, as it does on the base (the path is where the `ultrapowers` plugin keeps
    the model-docs skill; use the same `scripts/check.py` wherever your session has it).
  - Task 2 also: `hadolint --failure-threshold warning Dockerfile` when hadolint is installed,
    otherwise CI's `Lint / Dockerfile Lint`.
- **Failures.** Do not weaken an assertion to make it pass. A failure this design does not
  explain is a finding: stop and report it with its output.

## Review Focus

1. **A clean, tagged release build.** It reports the tag's version and the check passes. Task 1,
   `test_a_tagged_tree_that_installed_its_version_passes`, and Task 2's context test, which is
   what keeps the tree clean in the builder.
2. **A tagged commit whose tree git sees as changed** (a tracked file left out of the context, or
   a local edit). setuptools_scm installs `X.Y.(Z+1).dev0+…`, and the build fails naming the tag's
   version and the installed one. Task 1,
   `test_a_tagged_tree_that_installed_another_version_fails_naming_both`, and
   `test_the_script_fails_a_tagged_checkout_whose_version_differs`.
3. **Any untagged commit, `main`'s merge builds among them.** Nothing is checked. Task 1,
   `test_an_untagged_tree_checks_nothing` and `test_the_script_passes_an_untagged_checkout`.
4. **A pre-release tag** such as `v1.0.0-rc.1`. It compares as `1.0.0rc1`. Task 1,
   `test_a_tag_reads_as_setuptools_scm_reads_it`.
5. **A later `.dockerignore` pattern that catches a tracked file.** git reads `.dockerignore` a
   little more broadly than Docker does (`*.log` matches at any depth for git, at the root for
   Docker), so the test errs on the side of flagging. Task 2,
   `test_no_tracked_path_is_left_out_of_the_build_context`.

---

### Task 1: The version check

The script and its tests. Nothing runs it yet; Task 2 wires it into the image.

**Files:**
- Create: `scripts/check_version.py`
- Test: `tests/test_check_version.py`

**Interfaces:**
- Produces, in `scripts/check_version.py`:
  - `DIST = "kubed-mcp-kb"`.
  - `tag_version(tag: str) -> str | None`: the tag without its leading `v`, normalised as
    `str(Version(...))`; `None` when what follows the `v` is no PEP 440 version.
  - `release_tag(repo: Path) -> str | None`: the tag
    `git describe --exact-match --tags --match 'v*'` prints, run in `repo`; `None` when git exits
    non-zero (no tag on the commit).
  - `check(installed: str, tag: str) -> str | None`: `None` when the tag is no release tag or
    `Version(installed) == Version(tag_version(tag))`; otherwise the failure message.
  - `verify(repo: Path, installed: str) -> str | None`: `check` against `release_tag(repo)`, `None`
    when there is no tag.
  - `main() -> int`: `verify(Path.cwd(), importlib.metadata.version(DIST))`. Prints one line to
    stderr and returns 1 on a failure; prints one line to stdout saying what it checked, or that
    the commit has no release tag, and returns 0. `if __name__ == "__main__": sys.exit(main())`.
- The failure message names the tag, its version and the installed version, and the likely
  cause: `<tag> is version <expected>, but this build installed <installed>. setuptools_scm adds
  .devN and a date when git sees a tracked file changed or missing: check .dockerignore and any
  uncommitted edit.`

**Seams:**
- `tag_version` and `check`, pure: how a tag reads and when two versions agree. They catch a tag
  read otherwise than setuptools_scm reads it and a comparison as strings.
- `verify`, over a real git repository made with `tests.conftest.commit_all` and tagged through
  pygit2 (`repo.references.create("refs/tags/<tag>", oid)`): which commit counts as a release.
  It catches a tag that is found when it is not on the commit, an untagged commit that fails,
  and a tag that is not found.
- The script run as a subprocess (`sys.executable scripts/check_version.py`, the repository as
  its working directory): its exit code and its words. It catches `main` wired to the wrong
  directory or distribution, and an exit code that does not fail a `RUN`.

- [ ] **Step 1: Unit tests**, `@pytest.mark.unit`, in `tests/test_check_version.py`, importing the
  script as `tests/test_packaging.py` imports `requirements` (`scripts/` on `sys.path`):
  - `test_a_tag_reads_as_setuptools_scm_reads_it`: `tag_version("v0.4.0") == "0.4.0"`,
    `tag_version("v1.0.0-rc.1") == "1.0.0rc1"`, `tag_version("v-next") is None`.
  - `test_a_version_equal_to_the_tag_passes`: `check("0.4.0", "v0.4.0") is None`,
    `check("1.0.0rc1", "v1.0.0-rc.1") is None`.
  - `test_a_tag_that_is_no_version_checks_nothing`: `check("0.4.1.dev0", "v-next") is None`.
- [ ] **Step 2: Tests at `verify`**, `@pytest.mark.unit`, each on a repository in `tmp_path`:
  - `test_a_tagged_tree_that_installed_its_version_passes`: one commit tagged `v0.4.0`;
    `verify(repo, "0.4.0") is None`.
  - `test_a_tagged_tree_that_installed_another_version_fails_naming_both`: the same repository;
    `verify(repo, "0.4.1.dev0+g1766e9450.d20261228")` holds `v0.4.0`, `0.4.0` and
    `0.4.1.dev0+g1766e9450.d20261228`.
  - `test_an_untagged_tree_checks_nothing`: a second commit after the tagged one;
    `verify(repo, "0.4.1.dev0") is None`.
- [ ] **Step 3: Tests of the script**, `@pytest.mark.integration`, run as a subprocess:
  - `test_the_script_passes_an_untagged_checkout`: an untagged repository; exit 0.
  - `test_the_script_fails_a_tagged_checkout_whose_version_differs`: a repository tagged
    `v0.0.1`, which kb's installed version never is; exit 1, and stderr holds `0.0.1` and
    `importlib.metadata.version("kubed-mcp-kb")`. kb is installed in every environment the suite
    runs in (`pip install -e ".[test]"`, CI's `pip install .[test]`), so the test needs no skip.
- [ ] **Step 4: Run them and see them fail:** `pytest tests/test_check_version.py -v`. Expected:
  an import error, as the script does not exist yet.
- [ ] **Step 5: Write `scripts/check_version.py`** to the interfaces above, with a module
  docstring saying what it guards (HTTP-61) and where it runs. The import:
  `try: from packaging.version import InvalidVersion, Version` /
  `except ImportError: from pip._vendor.packaging.version import InvalidVersion, Version`, and
  beside it the comment that no runtime dependency need bring `packaging`, and that pip's copy is
  there only because the Dockerfile runs this before `pip uninstall pip`.
- [ ] **Step 6: Run the checks** in Global Constraints. Expected: the new tests pass, the rest
  pass unchanged, and the spec check prints `ok`.

### Task 2: The image checks its version, and the context keeps every tracked file

Makes HTTP-60 and HTTP-61 true and takes off their *(proposed)*.

**Files:**
- Modify: `.dockerignore` (drop `.github/`; the header comment)
- Modify: `Dockerfile:20-23` (the header's note on the build context) and `Dockerfile:69-81`
  (the builder's second `RUN`)
- Modify: `tests/test_packaging.py` ("The shape of the build")
- Modify: `docs/superpowers/specs/http-and-tools.md:294-301` (the two marks)
- Modify: `AGENTS.md` (the Layout row for `scripts/`, and the venv hand-off note under "Things
  that already cost someone an afternoon")
- Modify: `CONTRIBUTING.md` ("What CI checks", after "The image isn't built on a pull request")
- Modify: `CHANGELOG.md` (`[Unreleased]`)

**Interfaces:**
- Consumes: `scripts/check_version.py`, run as `python scripts/check_version.py` from `/app`.

**Seams:**
- The `Dockerfile` and `.dockerignore` as text, through `dockerfile_stages()` and git: what the
  builder runs in what order, what the runner copies, and which tracked paths the context loses.
  They catch the check moved after `pip uninstall pip` (where its fallback import has no pip),
  or before `pip install .`, a runner that starts copying from the context, and a
  `.dockerignore` line that drops a tracked file again. The script's own behaviour is Task 1's.

- [ ] **Step 1: Tests in `tests/test_packaging.py`**, beside the existing build-shape tests:
  - `test_no_tracked_path_is_left_out_of_the_build_context`: `git ls-files -ci
    --exclude-from=.dockerignore`, run in `REPO`, prints nothing. It calls `pytest.skip` when
    `REPO / ".git"` is absent or `shutil.which("git")` is None. The docstring says why: setuptools_scm reads a tracked
    file missing from the context as an edit (HTTP-60).
  - `test_the_release_version_is_checked_between_the_install_and_the_pip_removal`: in the
    builder's lines, the index of `pip install --no-cache-dir .` is below that of
    `python scripts/check_version.py`, which is below that of `pip uninstall --yes pip`.
  - `test_the_runner_copies_nothing_from_the_context_but_the_example_config`: the runner's `COPY`
    lines are exactly `COPY --from=builder /opt/venv /opt/venv` and
    `COPY examples/config.yaml /etc/mcp-kb/config.yaml`, so neither `.git` nor `.github/` reaches
    the final image.
- [ ] **Step 2: Run them and see the first two fail:** `pytest tests/test_packaging.py -v -k
  "build_context or pip_removal or example_config"`. Expected: the context test lists the files
  under `.github/`, the order test finds no check, and the runner test passes already.
- [ ] **Step 3: `.dockerignore`.** Remove the `.github/` line. Extend the header: the context
  must keep every tracked file, because setuptools_scm versions a build whose tracked files are
  changed or missing as `.devN` with a date; `.github/` is in the builder's context and never
  reaches the image, since the runner copies only `/opt/venv` and the example config.
- [ ] **Step 4: `Dockerfile`.** In the builder's second `RUN`, run
  `python scripts/check_version.py` right after `pip install --no-cache-dir .`, with a comment:
  on a commit a release tag points at, the build fails unless it installed that tag's version;
  it runs before pip is removed, because it may borrow pip's `packaging`. In the header's
  paragraph on the build context (lines 20-23), one sentence: the context also keeps every
  tracked file, or setuptools_scm reads the tree as edited (`.dockerignore` says why). Hadolint
  stays clean.
- [ ] **Step 5: The spec.** Take *(proposed)* off HTTP-60 and HTTP-61, and change nothing else in
  either row.
- [ ] **Step 6: `AGENTS.md`.** The Layout row for `scripts/` adds `check_version.py`, the image
  build's release-version check. The venv hand-off note's heading says "three rules", and the
  third is one sentence pair: `.dockerignore` never leaves out a tracked path, since
  setuptools_scm reads one as an edit and a release would report `.devN`; and the builder
  checks the installed version against the commit's release tag between `pip install .` and
  `pip uninstall pip`, which is where the check must stay. "Both are asserted" becomes "All
  three are asserted".
- [ ] **Step 7: `CONTRIBUTING.md`.** After "The image isn't built on a pull request; the merge
  build makes it.", one short paragraph: a build of a commit a `v*` release tag points at fails
  unless it installs that tag's version, so a local `docker buildx bake` of a tagged commit with
  uncommitted edits fails; commit or stash them, or build another commit.
- [ ] **Step 8: `CHANGELOG.md`.** Under `[Unreleased]`, a `### Fixed` heading and the line: "An
  image built from a release reports that release's version at `/health` and to MCP clients."
- [ ] **Step 9: Run the checks** in Global Constraints, hadolint included. Expected: all pass,
  and the spec check prints `ok`.

### Optional, for Dr K after Task 2

`image.yml`'s `push` paths filter does not name `.dockerignore`, though it decides the builder's
context. To have an edit to it rebuild the image, add one line under `paths:`, after
`- Dockerfile`:

```yaml
    - .dockerignore
```

Nothing in this plan depends on it.
