# Format the code with ruff, and check it in CI (#182) Implementation Plan

> **History.** Proposed for #182, a Task in wave 2 of the epic #186, on the branch `issue-182`
> made from `issue-186` (fb8ed2b, after wave 1 merged; `main` had nothing `issue-186` lacked). The
> design is the epic's [plan](2026-12-26-sign-in-and-cleanup.md), "Wave 2", settled with the
> epic's agent. No draft spec was on the branch, and none is written: the spec owns what the
> server does, and this changes only how its source is laid out and what CI checks. **Shipped** in
> PR #201, merged into `issue-186`: the formatting is e057f61 alone, and Dr K added the `Format`
> step to `test.yml` (b2c9d14).

> **For agentic workers:** REQUIRED SUB-SKILL: Use
> skill://ultrapowers/superpowers/subagent-driven-development/SKILL.md (recommended) or
> skill://ultrapowers/superpowers/executing-plans/SKILL.md to implement this plan task by task.
> Steps use checkbox (`- [ ]`) syntax for tracking. The change is small enough to build without
> subagents.

**Goal:** `ruff format --check .` passes on the whole checkout, CI runs it on every pull request,
and `git blame` skips the one commit that formatted everything.

**Architecture:** three commits, in order. Task 1 pins ruff, keeps the formatter off Markdown and
moves the four `noqa` comments the formatter would strand. Task 2 is `ruff format .` and nothing
else. Task 3 records Task 2's hash in `.git-blame-ignore-revs` and says how to run the check in
`CONTRIBUTING.md`. Dr K adds the CI step, since no agent commits under `.github/`.

**Tech Stack:** ruff 0.17.8 (`ruff check`, `ruff format`), pytest, git.

**Spec:** none. No requirement changes, so model-docs' check is not part of done.

## Decisions

- **D1. Only Python is formatted.** ruff also formats Python code blocks inside Markdown, which
  would rewrite 21 plans and the saga's Chapter 1, all of them history. `[tool.ruff.format]` takes
  Hotline's block exactly: `exclude = ["*.md", "wiki/**"]`, with the comment "Python only: keep
  ruff from reformatting code blocks in Markdown and the wiki.", placed after `[tool.ruff]` and
  before `[tool.ruff.lint]`. Measured on fb8ed2b: 71 Python files change, about +1110/−482.
- **D2. ruff is pinned to a minor.** The `test` extra's bare `"ruff"` becomes
  `"ruff>=0.17.8,<0.18"`: a new minor can change the formatter's style, and then the check would
  fail on code nobody touched. Raising the pin is then a pull request of its own, whose CI runs
  the check against the new style.
- **D3. The formatting commit is pure.** Formatting fb8ed2b as it stands breaks `ruff check`: the
  formatter splits four signatures and their trailing `# noqa: F811` lands on a line that is not the
  redefinition, so ruff reports 4 F811 and 4 RUF100. Task 1 writes those four signatures the way
  the formatter will leave them, with the `noqa` on the parameter it covers, so Task 2 touches
  them no further and passes `ruff check` with no hand edit.
- **D4. The check runs in `test.yml`, beside `ruff check`.** The issue says "the Lint workflow",
  but here `ruff check` already runs in `test.yml`'s `Lint` step, from `pip install .[test]`, so
  the format check uses the same pinned ruff. A job in `lint.yml`, Hotline's shape, would need a
  second ruff install with its own pin that dependency updates would not move with the first.
  `test.yml` runs on every pull request through `pr.yml`.
- **D5. The hash recorded is Task 2's commit as it stands on `issue-182`:** the commit whose
  parent is Task 1's. Branches merge here with merge commits, never a rebase or a squash, so that
  hash carries into `issue-186` and then into `main`, and GitHub's blame reads
  `.git-blame-ignore-revs` at the root.
- **D6. No changelog line.** Nobody running kb can do anything new; the pull request takes the
  `no changelog` label.

## Global Constraints

- ruff `>=0.17.8,<0.18`; every check is run with the ruff `pip install -e ".[test]"` installs.
- No test is edited except the four signatures in Task 1, and none of those changes what it tests.
- No task changes a file under `.github/`.

## Review Focus

- **A formatted file whose meaning changed.** `ruff format` changes layout only, but a docstring
  or a string the wiki generator reads could still move. The full suite, `tests/test_wiki.py`
  included (it needs `wiki/` checked out), and `scripts/generate_wiki.py --check` catch it; Task 2
  runs both.
- **A commit in Task 2 that is not the formatter's alone.** Task 3 reformats Task 2's parent in a
  throwaway worktree and compares it with Task 2's tree.
- **Code that arrives unformatted after Task 2.** If `issue-186` moves before the pull request, the
  merge can bring in unformatted code; see "Before the review".

---

### Task 1: Pin ruff, keep it off Markdown, and move the four `noqa` comments

**Files:**
- Modify: `pyproject.toml` (the `test` extra's `"ruff"`, line ~106; a new `[tool.ruff.format]`
  table between `[tool.ruff]` and `[tool.ruff.lint]`, line ~181)
- Modify: `tests/test_instructions.py` (the signatures at lines 473, 487 and 1487)
- Modify: `tests/test_plugin_serving.py` (the signature at line 684)

**Seams:** none new. The change is configuration and the layout of four test signatures; the
tests that already run those four functions cover them, and must still pass unchanged.

- [ ] **Step 1:** In `pyproject.toml`, set the `test` extra's entry to `"ruff>=0.17.8,<0.18"`, and
  add `[tool.ruff.format]` as D1 gives it.
- [ ] **Step 2:** Run `ruff format --check .` and confirm it lists `.py` files only (71 on
  fb8ed2b) and no `.md` file.
- [ ] **Step 3:** Rewrite the four signatures one parameter per line, with a trailing comma, and
  the `noqa` on the line of the parameter ruff reports F811 for: `server_url` in
  `tests/test_instructions.py` (lines 473, 487, 1487) and `origin` in
  `tests/test_plugin_serving.py:684`, keeping its ` - a fixture` note. Line 1498 fits once
  formatted, so it stays as it is.
- [ ] **Step 4:** Check the moves on a throwaway copy, never the checkout:
  `mkdir /tmp/trial && tar --exclude=./.git --exclude=./wiki --exclude=./.issue -cf - . | tar -xf - -C /tmp/trial`,
  then in `/tmp/trial` run
  `ruff format .` and `ruff check .`. Expected: `All checks passed!` (on a trial of fb8ed2b: 71 files reformatted, then all
  checks pass). Remove `/tmp/trial`, and
  confirm `git diff --stat` in the checkout shows only this task's three files.
- [ ] **Step 5:** Run `ruff check .` (passes) and
  `pytest tests/test_instructions.py tests/test_plugin_serving.py` (passes, same count as before).

### Task 2: `ruff format .`

**Files:** whatever `ruff format .` rewrites (71 `.py` files on fb8ed2b), and nothing else.

**Seams:** none new. The whole existing suite covers it and must pass with no test edited.

- [ ] **Step 1:** Run `ruff format .`. Make no edit by hand: if a check below fails, the fix
  belongs in Task 1's shape, not here, so stop and say so.
- [ ] **Step 2:** `git diff --name-only | grep -v '\.py$'` prints nothing.
- [ ] **Step 3:** `ruff format --check .` reports every file already formatted; `ruff check .`
  passes.
- [ ] **Step 4:** With `git submodule update --init` done, `python scripts/generate_wiki.py
  --check` passes and `pytest` passes with no skip beyond the base's.

The commit this turn makes is the formatting commit. Its subject says only that, for instance
`Format the code with ruff format (#182)`.

### Task 3: Record the formatting commit, and say how to run the check

**Files:**
- Create: `.git-blame-ignore-revs`
- Modify: `CONTRIBUTING.md` (the setup block, line ~16; the Ruff paragraph, line ~26; the
  `Test / Test results` row, line ~167)

**Seams:** none: documentation and a git file. The check is the purity comparison below.

- [ ] **Step 1:** Find Task 2's commit: the commit on `issue-182` whose parent is Task 1's
  (`git log --format='%H %P %s' -3`). Confirm it is pure: `git worktree add /tmp/fmt <hash>^`,
  run `ruff format .` inside `/tmp/fmt`, and `git -C /tmp/fmt diff --quiet <hash>` must exit 0:
  the formatter alone, run on Task 1's tree, gives Task 2's. Then
  `git worktree remove --force /tmp/fmt`.
- [ ] **Step 2:** Write `.git-blame-ignore-revs`: one comment line naming #182 and what the
  commit did, then its full 40-character hash on a line of its own.
- [ ] **Step 3:** In `CONTRIBUTING.md`:
  - the setup block runs `ruff format --check .` after `ruff check .`;
  - the Ruff paragraph says ruff also formats the Python (not the Markdown or the wiki, per
    `[tool.ruff.format]`), that `ruff format .` fixes what the check flags, and that
    `git config blame.ignoreRevsFile .git-blame-ignore-revs` makes a local `git blame` skip the
    formatting commit, as GitHub's does;
  - the `Test / Test results` row reads `ruff check .`, `ruff format --check .` and the full
    pytest suite.
- [ ] **Step 4:** `git blame --ignore-revs-file .git-blame-ignore-revs kubed/mcp_kb/app.py` runs
  without error; `ruff format --check .` and `ruff check .` pass.

## Dr K's step: the CI check

No agent commits under `.github/`. After Task 2's commit and before the review, add to
`.github/workflows/test.yml`, right after the `Lint` step (`run: ruff check .`):

```yaml
    - name: Format
      run: ruff format --check .
```

In the same commit, optionally, the first clause of `.github/instructions/python.instructions.md`
line 63, "ruff is the linter and the gate, run as `ruff check .` over the whole checkout,", can
read "ruff is the linter, the formatter and the gate, run as `ruff check .` and
`ruff format --check .` over the whole checkout,", the rest of the sentence (tests included, the
`E501` exception) as it is, so Copilot's review rule names both. No task's check depends on either
edit.

## Before the review

If `issue-186` has moved since fb8ed2b, merge it into `issue-182` (never rebase) and run
`ruff format --check .` again. If it flags a file, that is two more build turns, as Tasks 2 and 3:
`ruff format .` in a commit of its own with Task 2's checks, then a commit that appends that
commit's full hash, found and checked for purity as Task 3's Step 1 says, to
`.git-blame-ignore-revs` under a comment line of its own.
