# A skill a prefix takes past 1024 is named nowhere under it (#184) Implementation Plan

> **History.** Proposed for #184, a Bug in wave 1 of the epic #186, on the branch `issue-184`
> made from `issue-186` (92e66e1). The design is the epic's
> [plan](2026-12-26-sign-in-and-cleanup.md) (D7) and the rows SKL-45 and SKL-69 already on this
> branch, settled with the epic's agent: a live edit reaches the check at the next rebuild; the
> per-prefix results live on the generation's own `Catalogue`; the skill is absent to
> `resources/directory/read` too; a test measures the description as written; and the
> instructions' skill names (INS-12) leave the skill out as well, which the epic's agent wrote into
> SKL-45, SKL-69 and INS-12 on `issue-186` (merged here at d662691). This plan finishes nothing of a
> draft: it is the issue's brief, checked against the code and cut into two tasks. **Shipped** in
> PR #199, merged into `issue-186`; at its review the test Task 1 step 4 names,
> `test_a_prefix_that_reaches_the_limit_exactly_keeps_the_skill`, was dropped as a duplicate.

> **For agentic workers:** REQUIRED SUB-SKILL: Use
> skill://ultrapowers/superpowers/subagent-driven-development/SKILL.md (recommended) or
> skill://ultrapowers/superpowers/executing-plans/SKILL.md to implement this plan task by task.
> Steps use checkbox (`- [ ]`) syntax for tracking. The change is small enough to build without
> subagents.

**Goal:** under a gateway prefix, kb's indexes, hints and instructions leave out a skill whose
prefixed description is longer than 1024 characters, so they name nothing that does not read there.

**Architecture:** a pure method on the generation's `Catalogue` answers "this catalogue as
`prefix` leaves it", given the function that writes the prefix (Task 1). `mcp/resources.py` and
`ScopedInstructions` read their catalogue through it whenever the request has a prefix, and the
docs say what is left (Task 2).

**Tech Stack:** Python ≥3.11, kubed-mcp 0.16 (`kubed.mcp.gateway.prefix`, `prefixed`), FastMCP
through it, pytest, ruff.

**Spec:** [skills.md](../specs/skills.md): SKL-69, and SKL-45 as the epic reworded it;
INS-12's *(proposed)* sentence in [scoping-and-instructions.md](../specs/scoping-and-instructions.md).

## Decisions

- **D1. The description measured is the frontmatter's value as parsed** (SKL-69, SKL-60).
  `Skill.description` has its whitespace collapsed (`catalogue/skills.py:116`), and the plugin
  layer measures the parsed value of the text it built with the prefix written in. So `Skill`
  gains `written_description`; `conform` never touches a description, so an export and the plugin
  layer agree on it.
- **D2. `Catalogue.under(prefix, write)` is `without()` of the skills past the limit.**
  `without()` already drops a skill from `_index.md`, every count, `directory()` (so
  `_index.json` and `resources/directory/read`) and `hint()`, and `LibraryFiles.read_any` still
  excludes every skill folder, so the plugin-root fallback serves none of its files. `catalogue/`
  imports no kubed-mcp (`tests/test_boundaries.py`), so the writer is a parameter.
- **D3. Results are memoised per prefix on the `Catalogue`,** dropped whole past `MEMO_LIMIT` as
  `entries` does, so they go with the generation and a client cannot grow them one bogus header at
  a time. A memo keyed by prefix alone assumes one writer per prefix, which `mcp/resources.py`'s
  one helper guarantees.
- **D4. No prefix, no check** (SKL-69): the helper returns the catalogue as it is, and `under` is
  never called.
- **D5. The instructions read through the same helper (the epic's agent).** With one library,
  Via `mcp` and `listSkills` (INS-11), `ScopedInstructions` names each skill's path from the plain
  catalogue. It hands `build_instructions` the catalogue under the request's prefix instead, which
  the hook is handed as `Resolved.prefix`. INS-24's count needs nothing: it is kubed-mcp's for the
  prefixed build, where the skill already failed.

## Global Constraints

- The limit and the measure are SKL-45's and SKL-69's.
- `catalogue/` imports no FastMCP and no kubed-mcp.
- Absent and out of scope stay indistinguishable (AGENTS.md): a dropped skill's miss is the bare
  miss an absent skill's is.
- Every check is `ruff check .` and `pytest` as CI runs them, and model-docs' check on
  `docs/superpowers/specs` prints `ok`.

## Review Focus

- A prefix that adds exactly enough to reach 1024 keeps the skill: Task 1, test 4.
- A spaced or multi-line description that is under 1024 collapsed and over it as written: Task 1,
  test 5, and Task 2, test 3.
- A skill with no description (`written_description == ""`) is never past the limit: Task 1,
  test 6.
- A plain request is answered from the plain catalogue: `as_prefixed`, held by the existing
  plain-request tests and Task 2, tests 1 and 2.
- A dropped skill's directory fails as an absent skill's does, with no hint: Task 2, test 2.

---

### Task 1: The catalogue as a prefix leaves it

Makes true nothing on its own; Task 2 makes SKL-69 true.

**Files:**
- Modify: `kubed/mcp_kb/catalogue/skills.py` (`Skill`, line 40; `load_skills`, line 112)
- Modify: `kubed/mcp_kb/catalogue/uris.py` (constants near line 86; `Catalogue.__init__` at 291;
  a method after `without` at 360)
- Test: `tests/test_skills.py`, `tests/test_uris.py`

**Interfaces:**
- Produces: `Skill.written_description: str = ""`, the frontmatter's `description` as parsed,
  `str(meta.get("description", ""))`. `DESCRIPTION_LIMIT = 1024` in `catalogue/uris.py`, citing
  SKL-45 and SKL-69. `Catalogue.under(self, prefix: str, write: Callable[[str], str]) ->
  Catalogue`.

**Seams:**
- `load_skills` (through `tests/conftest.py`'s `load_all_skills`): the `Skill` a `SKILL.md`
  becomes. Catches a written description that is collapsed or lost.
- `Catalogue.under(...)`, observed through the narrowed catalogue's `read` of an `_index.md`,
  `directory()` and `hint()`. Catches a skill named past the limit, one dropped at or under it, and
  a check that measures the collapsed text. It misses the request wiring, which is Task 2's.

The tests' `write` is the gateway form `prefixed` writes for `kb+`: `lambda t:
t.replace("skill://", "skill://kb/")`, 3 characters per address (AGENTS.md, `NameTheFileToRead`);
for `a+`, `"skill://a/"`, 2 characters. Each test writes its own `SKILL.md` into the fixture's
`skills_dir`, as `test_a_skill_one_prefix_cannot_build_is_named_nowhere_under_it` does.

- [ ] **Step 1: Write the failing tests**
  1. `test_skills.py::test_a_skill_keeps_its_description_as_written`: a `SKILL.md` with
     `description: "a   b"` gives `description == "a b"` and `written_description == "a   b"`.
  2. `test_uris.py::test_under_a_prefix_a_skill_past_the_limit_is_in_no_index`: `flatsource/alpha`
     with the description `"skill://flatsource " + "x" * 1003` (1022 characters). Under `kb+`,
     `read("skill://flatsource/_index.md")` has no `skill://flatsource/alpha/SKILL.md`,
     `directory("skill://flatsource")` has no row for it, and `hint("skill://flatsource/alpha")`
     is None. The plain catalogue has all three. The same skill under `a+` is in all three.
  3. Same file, `test_a_folder_index_counts_no_skill_a_prefix_leaves_out`: `deepsource`'s
     `plugin-a` gains a second skill (`skills/plugin-a/epsilon`), and `gamma` that description; the
     row for `plugin-a` in `skill://deepsource/_index.md` counts 2 skills in the plain catalogue
     and 1 under `kb+`.
  4. Same file, `test_a_prefix_that_reaches_the_limit_exactly_keeps_the_skill`: 1021 characters
     with one address, under `kb+` (1024), is still in the index.
  5. Same file, `test_the_limit_measures_the_description_as_written`: the double-quoted YAML
     description `"skill://flatsource" + "  " + "x" * 1002` (1022 written, 1021 collapsed) is in no
     index under `kb+`.
  6. Same file, `test_under_with_nothing_past_the_limit_is_the_catalogue_itself`: the fixture
     catalogue, with `beta`'s `SKILL.md` given no `description`, gives `under("kb+", write) is
     catalogue`.
- [ ] **Step 2: Run them and see each fail**
  `pytest tests/test_skills.py tests/test_uris.py -k "as_written or under or prefix" -v`: FAIL
  (no `written_description`, no `under`).
- [ ] **Step 3: Implement** `Skill.written_description` (a docstring line: the value as parsed,
  what the plugin layer measures, SKL-69) and `Catalogue.under`: `self.without(...)` of the
  addresses of `self._index.visible(EVERYTHING)` whose `len(write(written_description))` is above
  `DESCRIPTION_LIMIT`, memoised in a `self._under: dict[str, Catalogue]` that is cleared whole when
  it holds `MEMO_LIMIT` entries (D3). Its docstring says the writer is the caller's and one per
  prefix.
- [ ] **Step 4: Run the checks**
  `pytest tests/test_skills.py tests/test_uris.py tests/test_boundaries.py -v`: PASS.
  `ruff check .`: no findings. `pytest`: no new failure.

### Task 2: The indexes, hints and instructions read under the request's prefix

Makes true SKL-69, INS-12's last sentence and SKL-45 as reworded: this task takes *(proposed)* off
SKL-69 and off INS-12's sentence, and deletes SKL-45's Mismatch paragraph.

**Files:**
- Modify: `kubed/mcp_kb/mcp/resources.py` (`_get_resource` at 176, `children` at 215,
  `NameTheFileToRead.on_read_resource` at 290, its `hint` call at 312)
- Modify: `kubed/mcp_kb/mcp/instructions.py` (the module docstring, line 7;
  `ScopedInstructions`' docstring, line 49; `ScopedInstructions.__call__`, line 61)
- Modify: `docs/superpowers/specs/skills.md` (SKL-45, SKL-69),
  `docs/superpowers/specs/scoping-and-instructions.md` (INS-12), `AGENTS.md` (the N15 sentence,
  lines 315-319), `CHANGELOG.md` (`[Unreleased]`)
- Test: `tests/test_skills_extension.py` (the `xfail` at 453, its helpers `_serve` at 392 and
  `_named` at 423)

**Interfaces:**
- Consumes: `Catalogue.under(prefix, write)` (Task 1); `prefix()` and `prefixed(text, prefix)`
  from `kubed.mcp.gateway`, already imported at `resources.py:57`.
- Produces: `as_prefixed(catalogue: Catalogue, p: str | None) -> Catalogue` in
  `mcp/resources.py`: `catalogue` when `p` is None, else `catalogue.under(p, lambda text:
  prefixed(text, p))`. It imports kubed-mcp, so it cannot live in `catalogue/`, and `mcp/scope.py`
  is imported by `catalogue/uris.py`, so it cannot live there either.

**Seams:**
- MCP over HTTP with `Kb-Resource-Prefix` (`_serve` and `_named`, which walk `resources/list`,
  `skills/list`, every `_index.md` and `resources/directory/read`): catches an index, a directory
  listing or a hint naming the skill under the prefix that breaks it, and one dropped where it
  reads. It misses kb's rewritten names, which SKL-45 leaves named.
- The `initialize` result's `instructions` over HTTP (`_serve`) with `Kb-Library: flatsource`,
  Via `mcp` and the prefix: catches the skill named in INS-12's list.

- [ ] **Step 1: Remove the `xfail` mark** from
  `test_a_skill_one_prefix_cannot_build_is_named_nowhere_under_it`, and run it: FAIL.
- [ ] **Step 2: Write the failing tests**
  1. `test_a_skill_a_short_prefix_keeps_is_named_and_reads_under_it`: the same 1022-character
     description; with no prefix and under `a+`, `_named` holds `flatsource/alpha`'s `SKILL.md`
     and every URI it names reads. Passes before the change; it holds the other half.
  2. `test_a_skill_a_prefix_leaves_out_fails_as_an_absent_one_under_it`: under `kb+`,
     `resources/read` of `skill://flatsource/alpha` fails with the code and message of
     `skill://flatsource/nope`'s miss, the address swapped (SKL-35), so no "skill's directory"
     hint; with no prefix its miss has the hint.
  3. `test_the_check_measures_the_description_as_written_over_http`: Task 1 test 5's description
     in `flatsource/alpha`; under `kb+`, `_named` holds nothing of `flatsource/alpha`.
  4. `test_instructions_name_no_skill_a_prefix_leaves_out`: under `kb+` and
     `Kb-Library: flatsource`, the instructions' `Skills (...)` line does not name `alpha`; with
     no prefix it does.
- [ ] **Step 3: Implement `as_prefixed`** and read the catalogue through it, on every request, from
  the getter: `_get_resource`'s `catalogue.read`, `catalogue.mime` and the `children` it calls,
  `children`'s `directory`, and `NameTheFileToRead`'s `hint`. Store no catalogue anywhere.
  `_list_resources` lists `_files.md` alone and is left as it is.
- [ ] **Step 4: Run the tests**
  `pytest tests/test_skills_extension.py tests/test_addressing_http.py -v`: PASS, with 0 xfailed.
- [ ] **Step 5: The instructions.** `ScopedInstructions.__call__` hands `build_instructions`
  `as_prefixed(snapshot.catalogue, delivery.prefix)`, the helper imported from
  `mcp/resources.py`. The module docstring ("The prefix is kubed-mcp's to write over the text
  returned.") and `ScopedInstructions`' ("the text for one resolved request, unprefixed") then say
  that the hook reads `Resolved.prefix` only to choose which skills it names (SKL-69), and still
  returns its text unprefixed for kubed-mcp to write the prefix over (the epic's agent).
  `pytest tests/test_skills_extension.py tests/test_instructions.py -v`: PASS.
- [ ] **Step 6: The docs.**
  - `skills.md`: SKL-69 loses *(proposed)*; SKL-45's paragraph "Mismatch: the code names one that
    fails for its description …" goes.
  - `scoping-and-instructions.md`: INS-12's "*(proposed)* Under a prefix …" sentence loses its
    mark.
  - `AGENTS.md`: the sentence "What it cannot cover is a skill that fails one view's build alone
    (N15): that one is still named in kb's indexes under that view." says what is left. Under a
    prefix kb leaves out of its indexes, hints and the instructions' skill names a skill whose
    prefixed description passes 1024
    characters (SKL-69). A skill a prefix breaks any other way is still named there, and so is a
    skill named by kb's rewritten names.
  - `CHANGELOG.md`: `[Unreleased]` is empty, so add `### Fixed` under it, with "An index read
    through a gateway prefix no longer names a skill that can't be read under that prefix."
- [ ] **Step 7: Run every check**
  `ruff check .`: no findings. `pytest`: passes, with no test marked `xfail` left for N15
  (`grep -rn "N15" tests` prints nothing). `python3 -I
  "$CLAUDE_KUBED_RUNNER/../ultrapowers/skills/model-docs/scripts/check.py" docs/superpowers/specs`:
  `ok`.
