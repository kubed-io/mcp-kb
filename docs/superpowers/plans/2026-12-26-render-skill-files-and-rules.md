# Render Every Skill Markdown File and Every Rule Implementation Plan

> **History.** Proposed for #172, on top of #176 (kubed-mcp 0.16 and its `@` includes, merged).
> #172 is parts 1, 2 and 4 of its issue. Part 3, the `@` inlining, shipped with #176. The design
> below is the one settled with Dr K on the issue (2026-12-23), checked against `main` and kubed-mcp
> 0.16.1. It replaces the issue's notes as the design of record. No draft spec was on the branch:
> this plan writes the spec rows itself, marked *(proposed)* with a Mismatch note until the task
> that builds each one lands.

> **For agentic workers:** REQUIRED SUB-SKILL: Use skill://ultrapowers/superpowers/subagent-driven-development/SKILL.md (recommended) or skill://ultrapowers/superpowers/executing-plans/SKILL.md to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** A `<plugin>:<skill>` name, its deep form `<plugin>:<skill>/<path>` and
`${CLAUDE_PLUGIN_ROOT}` read as `skill://` addresses in every Markdown file of a skill and in every
rule, resolved within the file's own library. A plugin's links then mean the same through kb as in
Claude Code.

**Architecture:** This extends kb's own rewriter. It does not adopt kubed-mcp's `to_mcp_form`.
- `catalogue/names.py` learns the deep form, and asks the `Catalogue` whether a path is a file of
  the skill it resolved to (Task 1).
- `SkillServing.rewrite` sends every `.md` file of a skill through `Catalogue.instructions`, and a
  rule's body through the renderer an agent's and a command's bodies use, renamed `render_body`
  (Task 2).
- Then the wiki, AGENTS.md and the changelog (Task 3).

**Tech Stack:** Python ≥3.11, kubed-mcp 0.16.x (its plugin layer and rewriter chain), pytest with
a real uvicorn server for scoped reads, and the GitHub wiki as the `wiki/` submodule.

**Spec:** the living spec rows below, written on this branch. Each task's text names the rows it
makes true.
- [skills.md](../specs/skills.md): SKL-25, SKL-52, SKL-54 (its deep-name bullet), SKL-55, SKL-60,
  SKL-63 and SKL-65 (its rendering bullet).
- [agents.md](../specs/agents.md): AGT-9's `io.kubed/agent` row and AGT-17's deep-name sentence.
  Both are true of the code already: kubed-mcp 0.16 resolves that key itself (its PLUG-33), and a
  deep name never matches kb's preload. So they carry no *(proposed)*. Task 1 and Task 2 pin them
  with tests.

## Design

- **D1. kb's rewriter, not `to_mcp_form` (Dr K).** `to_mcp_form` resolves `<plugin>:<skill>` in the
  first admitted plugin of that name in any library. So an unscoped read of a drawio file could
  point into the separate `modeling` library. SKL-55 resolves in the file's own library, its own
  plugin first, and that is what the issue's second acceptance check needs.
- **D2. Only Markdown is rendered (Dr K), as SKL-25 defines it.** The test is on the URI's
  extension, case-folded. `.markdown` is not added: kubed-mcp types only `.md` as
  `text/markdown`, after lowercasing the extension. Scripts stay as written because
  `${CLAUDE_PLUGIN_ROOT}` in one is a local path in Claude Code.
- **D3. A skill's Markdown file renders through the `SKILL.md` path** (SKL-25, SKL-52, SKL-55,
  SKL-60): `Catalogue.instructions`, with the owner's address.
  - The owner is the longest of the plugin's skill roots (`site.skills` values) that `site.uri`
    starts with, followed by `/`. That is the skill the file is read under, which SKL-25's
    `${CLAUDE_SKILL_DIR}` names.
  - A Markdown file of a skill kb's harvest did not find is returned as written. It is never
    served: that skill's root `SKILL.md` raises (PLUG-59), which fails the whole skill. So no row
    says it.
- **D4. A rule goes through the agent-body path** (SKL-65): `split_frontmatter`, then
  `render_body` with the rule's library and plugin id. A rule with no frontmatter block is
  rendered too, unlike the agent and command path, which returns a head-less text as written.
  Leaving the frontmatter alone is what keeps kubed-mcp's re-parse on the same `trigger` (its
  RUL-13).
- **D5. The deep form (Dr K): SKL-54's deep-name bullet and SKL-55's "Deep names".** The edges are
  kb's agent's calls, modelled on quick-mcp's PLUG-60. The file check uses SKL-21's files, which
  keeps SKL-63. It runs wherever `QualifiedNames.rewrite` runs, so agent, command and rule bodies
  get it with no code of their own. An agent's `skills:` gets nothing from it (AGT-17, AGT-9).
- **D6. `io.kubed/agent.skills` is kubed-mcp's (Dr K).** It resolves `<plugin>:<skill>` among every
  plugin the request admits, across libraries. AGT-9 records that difference from SKL-55, and kb
  changes nothing for it. Changing the rule is quick-mcp's question. kb's own
  `io.kubed.mcp-kb/agent.skills` stays own-plugin only (AGT-17, N9).
- **D7. `agent_instructions` becomes `render_body`.** It now renders three kinds of body, and its
  one caller is `SkillServing.rewrite`. No alias is kept. (`tests/test_agents.py`'s
  `test_agent_instructions_are_rendered_by_kb` is named for the `instructions` field, not the
  method, and keeps its name.)
- **D8. Out of scope:** library files (`files:`), the plugin-root fallback and `_files.md` are
  kb's own provider's reads, and they stay as written (SKL-22). A rule's line endings are as
  kubed-mcp serves them.

## Global Constraints

- **The rewrite happens when the build is made, never on read** (SKL-60). Nothing is added outside
  `SkillServing.rewrite` and the `Catalogue`/`names` functions it calls. No middleware changes.
- **Layering.** `catalogue/` imports no FastMCP (`tests/test_boundaries.py`). `names.py` stays
  stdlib-only. The file check reaches it as a callable, never as a `Catalogue` import.
- **Absent and out of scope read alike.** A name or a deep name whose skill the caller's scope
  does not admit is served exactly as written, as an absent one is.
- **Spec IDs stay stable.** No ID is added or renumbered. A task that builds a row removes that
  row's *(proposed)* and its `Mismatch:` line, and only that row's.
- **The served golden** (`tests/fixtures/served_golden.json`) changes in Task 2 only, and only
  where `skills/cite/references/more.md` is served: its reads, and its size and hash in an entry or
  `_manifest`. Regenerate it with `UPDATE_GOLDEN=1 pytest tests/test_served_golden.py`, then read
  the diff. Any other change in it is a finding.
- **Wiki edits** go on the wiki submodule's `issue-172` branch, never `master`, committed there
  before the superproject records the pointer. Generated pages come only from
  `python scripts/generate_wiki.py`.
- **`CHANGELOG.md`:** `[Unreleased]` only. Task 3 adds one `### Changed` line.
- **Checks.** Every task passes these from the repository root, with `wiki/` checked out
  (`git submodule update --init wiki`, so the wiki tests run instead of skipping). They are
  `test.yml`'s lint and suite, plus the wiki drift check:
  `ruff check . && pytest && python scripts/generate_wiki.py --check`.
  - A task that touches `docs/superpowers/specs/` also runs model-docs' check and gets `ok`. The
    base gets `ok` today. Run `python3 -I <model-docs skill>/scripts/check.py docs/superpowers/specs`;
    on the runner the script is at
    `/claude/plugins/marketplaces/talent-show/plugins/ultrapowers/skills/model-docs/scripts/check.py`.
- **Failures.** Do not weaken an assertion to make it pass. A failure the design does not explain
  is a finding: stop, and report it with its output. A test that pinned a reference file or a rule
  as written is changed only where this spec now says otherwise.

## Review Focus

1. **A reference file that opens with a `---` rule line.** `split_frontmatter` reads up to the next
   `---` line as frontmatter and serves it as written. That is SKL-25's rule; Task 2 pins the
   ordinary case, a reference file with no frontmatter, rendering whole.
2. **A deep name at the end of a sentence** (`…/class.md.`) must keep the `.` outside the address.
   Task 1, `test_a_deep_name_ends_before_a_closing_dot`.
3. **A deep name to a folder, an index or a missing file** must stay as written, never become an
   address that reads nothing. Task 1, `test_a_deep_name_to_no_file_stays_as_written`.
4. **A `.MD` file, a script and a `.json`** in one skill: only the first renders, and all three
   get LF. Task 2, `test_only_markdown_files_render`.
5. **A rule with no frontmatter** must render, and keep its trigger. Task 2,
   `test_a_rule_renders_its_body_and_keeps_its_frontmatter`.

---

### Task 1: The deep qualified name

Builds SKL-54's deep-name bullet, SKL-55's "Deep names" bullet and SKL-63's deep-name sentence,
and takes their marks off (Step 8). SKL-55's head stays *(proposed)* until Task 2. AGT-17's
deep-name sentence is pinned here.

**Files:**
- Modify: `kubed/mcp_kb/catalogue/names.py`: the module docstring, `QUALIFIED`, `QualifiedNames`.
- Modify: `kubed/mcp_kb/catalogue/uris.py`: `_qualified_names`, a new `Catalogue._is_file_of`.
- Modify: `docs/superpowers/specs/skills.md`: the two bullets above.
- Test: `tests/test_names.py`, `tests/test_qualified_names.py`.

**Seams:**
- `QualifiedNames.rewrite` and `.preload`, called directly with a hand-built table and a `has_file`
  stub. Catches the pattern's edges: the closing dot, a leading `/`, a `.` segment, a trailing `/`,
  a `:` in the path, and a deep entry in `skills:`. It misses whether the `Catalogue` answers
  `has_file` truthfully.
- A real server's `resources/read`, `agents/get` and `prompts/get`, through `test_qualified_names.py`'s
  module fixture, extended. Catches the `Catalogue`'s file check: a file, a missing file, an index
  and a folder, as the root `SKILL.md`, an agent body and a command body serve them.

**Interfaces:**
- Produces, in `names.py`:
  - `QUALIFIED` gains a named group `path` right after `skill`:
    `(?P<path>(?:/[\w~%+@-]+(?:\.[\w~%+@-]+)*)+)?`. The two lookaheads after it stay as they are.
  - `QualifiedNames` gains `has_file: Callable[[str, str], bool]`. Its arguments are a resolved
    `SKILL.md` URI and a path below that skill, with no leading `/`. It is declared with
    `field(default=_no_file, compare=False)`, where `_no_file` is a module function that returns
    `False`.
  - `QualifiedNames.address(plugin: str, skill: str, path: str = "") -> str | None`. With a
    `path`, it returns `uri.removesuffix("/SKILL.md") + "/" + path` when `has_file(uri, path)`,
    and otherwise None.
  - `rewrite` returns a match with both `slash` and `path` as written. `preload` resolves nothing
    for a fullmatch with a `path`.
- Produces, in `uris.py`: `Catalogue._is_file_of(skill: Skill, path: str) -> bool`, which is
  `_has(skill, path)` minus `_index.md` and `_index.json` at any depth and a root `_manifest`.
  `_qualified_names` maps each URI it lists to its `Skill`, and passes
  `has_file=lambda uri, path: self._is_file_of(skills[uri], path)`.

- [ ] **Step 1: Write the failing unit tests** in `tests/test_names.py`. The table is
  `QualifiedNames((("kit", {"writing": ("skill://kit/writing/SKILL.md",)}),), has_file=lambda uri, p: p == "references/a.md")`:
  - `test_a_deep_name_reads_as_the_file_address`: `"see kit:writing/references/a.md now"` →
    `"see skill://kit/writing/references/a.md now"`.
  - `test_a_deep_name_ends_before_a_closing_dot`: `"kit:writing/references/a.md."` →
    `"skill://kit/writing/references/a.md."`.
  - `test_a_deep_name_to_no_file_stays_as_written`: `kit:writing/references/b.md`,
    `kit:writing/references` and `kit:writing/references/` each come back unchanged.
  - `test_what_is_not_a_deep_name_stays_as_written`: `/kit:writing/references/a.md`,
    `kit:writing/.env`, `kit:writing/references/a.md:x` and `a/kit:writing/references/a.md` come
    back unchanged.
  - `test_preload_resolves_no_deep_name`:
    `preload(["kit:writing/references/a.md", "kit:writing"]) == {"kit:writing": "skill://kit/writing/SKILL.md"}`.
- [ ] **Step 2: Run them, expect FAIL:** `pytest tests/test_names.py -v`.
- [ ] **Step 3: Implement** `names.py` as the Interfaces block says, and update its docstring's
  "What a name is" and "How it resolves" for the deep form.
- [ ] **Step 4: Run them, expect PASS:** `pytest tests/test_names.py -v`.
- [ ] **Step 5: Extend the server fixture** in `tests/test_qualified_names.py`:
  - `_build` writes `kit/skills/writing/references/notes.md` (`"Notes.\n"`) and
    `kit/skills/writing/_index.md` (`"x\n"`). If kubed-mcp refuses the `writing` skill for holding
    an `_index.md`, drop that file and keep line L. Say so in the task's report.
  - `NAMES` gains `"I kit:writing/references/notes.md.\n"`, `"J kit:writing/references/gone.md\n"`,
    `"K kit:writing/references\n"` and `"L kit:writing/_index.md\n"`.
  - `RESOLVED` gains `"I skill://kit/writing/references/notes.md.\n"`, and J, K and L as written.
  - The tests that already compare against `RESOLVED` now cover the deep form in a `SKILL.md`, an
    agent body and a command body. `test_an_out_of_scope_skill_is_left_as_written` covers it out of
    scope, if it asserts on the whole body. If it does not, add I's as-written line to it.
- [ ] **Step 6: Implement** `Catalogue._is_file_of` and the `has_file` wiring in `uris.py`.
- [ ] **Step 7: Run, expect PASS:**
  `pytest tests/test_names.py tests/test_qualified_names.py tests/test_boundaries.py -v`.
- [ ] **Step 8: Mark the spec.** Take the *(proposed)* and the `Mismatch:` line off SKL-54's
  deep-name bullet. Take the *(proposed)* off SKL-55's "Deep names" bullet and off SKL-63's
  deep-name sentence.
- [ ] **Step 9: Checks:** the Global Constraints' commands, and model-docs' check gives `ok`.

---

### Task 2: Render every Markdown file of a skill, and every rule

Builds SKL-25, SKL-52, SKL-55 (its head and "Order"), SKL-60 and SKL-65's rendering bullet. Takes
each row's *(proposed)* and `Mismatch:` line off. Pins AGT-9's `io.kubed/agent` row with a test.

**Files:**
- Modify: `kubed/mcp_kb/catalogue/uris.py`. Rename `agent_instructions` to `render_body` (D7) and
  rewrite its docstring kind-neutrally. `instructions` and `_instructions` get docstrings that say
  "any Markdown file of the skill". Update the module docstring's mention.
- Modify: `kubed/mcp_kb/mcp/skills.py`. `SkillServing.rewrite`, by D2 to D4, and the module
  docstring's paragraph on what is rendered.
- Modify: `tests/fixtures/served_golden.json`, regenerated as the Global Constraints say.
- Modify: `docs/superpowers/specs/skills.md`, to take the marks off.
- Create: `tests/test_rendered_files.py`.

**Seams:**
- A real server over a two-library config, read through `resources/read` (plain and with
  `Kb-Resource-Prefix: kb+`), the skill's `_manifest`, `skills/get`, `rules/get` and `agents/get`,
  plain and under `Kb-Tag`. One module-scoped `serve_http` server. Catches:
  - the routing in `rewrite`: which kinds and extensions render;
  - the owner skill of a nested file;
  - the own-library resolution in two libraries;
  - scope;
  - the prefix written once;
  - the digest following the bytes;
  - the rule re-parse keeping its trigger.

  It misses nothing kb owns. The prefix and the re-parse are kubed-mcp's, and the test watches
  only that they still hold.
- `tests/test_served_golden.py`, regenerated: catches any change in served bytes outside D3.

**Interfaces:**
- Consumes: Task 1's `QualifiedNames` (deep names render here with no new code).
- Produces: `Catalogue.render_body(library: str, plugin: str, body: str, scope: Scope = EVERYTHING) -> str`.
  `Catalogue.instructions(address, text, scope)` keeps its signature and now serves any Markdown
  file of the skill.

**The fixture** (`tests/test_rendered_files.py`, written with `_write` as the other modules do):
- Plugin `drawio` (`.claude-plugin/plugin.json` name `drawio`, tags `["drawio", "shared"]`):
  - `skills/editor/SKILL.md`;
  - `skills/editor/references/links.md`, whose text is `LINKS` below;
  - `skills/editor/references/UPPER.MD`: `"drawio:editor\n"`;
  - `skills/editor/scripts/run.sh`: `"python ${CLAUDE_PLUGIN_ROOT}/scripts/x.py modeling:uml\r\n"`;
  - `skills/editor/data.json`: `"{\"a\": \"modeling:uml\"}\r\n"`;
  - `rules/house.md`: `"---\ntrigger: always_on\n---\nUse [editor](drawio:editor) from ${CLAUDE_PLUGIN_ROOT} in ${CLAUDE_SKILL_DIR}.\n"`;
  - `rules/bare.md`: `"See drawio:editor.\n"`;
  - `agents/designer.md`: name `designer`, description,
    `skills: [editor, modeling:bpmn, glossary:terms, modeling:uml/references/class.md]`.
- Plugin `modeling` (name `modeling`, tags `["modeling", "shared"]`):
  - `skills/uml/SKILL.md`;
  - `skills/uml/references/class.md`;
  - `skills/bpmn/SKILL.md`;
  - `skills/bpmn/references/notes.md`: `"See modeling:uml.\n"`.
- Plugin `glossary` (name `glossary`, tags `["glossary"]`): `skills/terms/SKILL.md`. It is in no
  library but its own, so only kubed-mcp's cross-library rule (AGT-9) can reach it from drawio.
- Libraries: `drawio` with `["drawio", "modeling"]`, then `modeling` with `["modeling"]`, then
  `glossary` with `["glossary"]`.
- `LINKS` is these seven lines:
  `"A modeling:uml\nB modeling:uml/references/class.md\nC modeling:uml/references/gone.md\nD ${CLAUDE_PLUGIN_ROOT}/skills/editor/SKILL.md\nE ${CLAUDE_SKILL_DIR}/references/links.md\nF drawio:editor\nG glossary:terms\n"`.

- [ ] **Step 1: Write the failing tests** in `tests/test_rendered_files.py`:
  - `test_a_reference_file_reads_names_as_addresses_in_its_own_library`: reading
    `skill://drawio/editor/references/links.md` gives
    `"A skill://drawio/modeling/uml/SKILL.md\nB skill://drawio/modeling/uml/references/class.md\nC modeling:uml/references/gone.md\nD skill://drawio/editor/SKILL.md\nE skill://drawio/editor/references/links.md\nF skill://drawio/editor/SKILL.md\nG glossary:terms\n"`.
    G stays as written: SKL-55 looks in the file's own library alone.
  - `test_the_same_name_reads_as_each_librarys_address`: `skill://modeling/bpmn/references/notes.md`
    reads `"See skill://modeling/uml/SKILL.md.\n"`, and
    `skill://drawio/modeling/bpmn/references/notes.md` reads
    `"See skill://drawio/modeling/uml/SKILL.md.\n"`.
  - `test_a_rewritten_name_takes_the_prefix_once`: under `Kb-Resource-Prefix: kb+`,
    `skill://kb/drawio/editor/references/links.md` holds `skill://kb/drawio/modeling/uml/SKILL.md`,
    and holds neither `kb+` nor `skill://kb/kb/`.
  - `test_an_out_of_scope_name_stays_as_written`: under `Kb-Tag: drawio`, line A of `links.md`
    reads `A modeling:uml`, and line B reads as written too.
  - `test_only_markdown_files_render`:
    - `UPPER.MD` reads `"skill://drawio/editor/SKILL.md\n"`;
    - `scripts/run.sh` reads `"python ${CLAUDE_PLUGIN_ROOT}/scripts/x.py modeling:uml\n"`, with LF
      and nothing rendered;
    - `data.json` reads `"{\"a\": \"modeling:uml\"}\n"`.
  - `test_the_manifest_describes_the_rendered_bytes`: the `links.md` row of
    `skill://drawio/editor/_manifest` has the `size` and `sha256:` `hash` of the bytes the read
    returned.
  - `test_a_rule_renders_its_body_and_keeps_its_frontmatter`:
    - `rules/get` for `rule://drawio/house.md` holds `[editor](skill://drawio/editor/SKILL.md)`,
      `from skill://drawio in ${CLAUDE_SKILL_DIR}.`, and the trigger `always_on`;
    - reading `rule://drawio/house.md` starts with `"---\ntrigger: always_on\n---\n"`;
    - `rule://drawio/bare.md` reads `"See skill://drawio/editor/SKILL.md.\n"`.
  - `test_an_agent_lists_another_plugins_skill`: `agents/get designer` gives
    `_meta["io.kubed/agent"]["skills"] == {"editor": "skill://drawio/editor/SKILL.md", "modeling:bpmn": "skill://drawio/modeling/bpmn/SKILL.md", "glossary:terms": "skill://glossary/terms/SKILL.md"}`
    and `_meta["io.kubed.mcp-kb/agent"]["skills"] == {"editor": "skill://drawio/editor/SKILL.md"}`
    (AGT-9, AGT-17, D6). Under `Kb-Tag: shared`, `glossary:terms` is absent from the first map. This test may pass before Step 3, because it is kubed-mcp's. If it fails, that is a
    finding against AGT-9's row: stop and report it.
- [ ] **Step 2: Run, expect FAIL** (all but the agent test): `pytest tests/test_rendered_files.py -v`.
- [ ] **Step 3: Implement** the rename and `SkillServing.rewrite`:
  - `kind == "skill"`: LF first, as now.
    - Return the text unless `site.uri.lower().endswith(".md")`.
    - The owner root is the longest `site.skills` value `v` with `site.uri.startswith(v + "/")`.
      Return the text when there is none.
    - When kb's index lacks the owner's address: a root `SKILL.md` raises as today; any other file
      is returned as is.
    - Otherwise return `catalogue.instructions(address, text, requested_scope())`.
  - `kind == "rule"`: `head + catalogue.render_body(row.library, row.plugin.id, body, requested_scope())`,
    with or without a head.
  - `agent` and `command` are unchanged but for the rename.
- [ ] **Step 4: Run, expect PASS:** `pytest tests/test_rendered_files.py -v`.
- [ ] **Step 5: Regenerate the golden** and check its diff against the Global Constraints:
  `UPDATE_GOLDEN=1 pytest tests/test_served_golden.py && git diff --stat tests/fixtures/served_golden.json`.
- [ ] **Step 6: Run the suite.** A test that asserted a skill's reference Markdown file or a rule
  as written is updated to the rendered text only where SKL-25 or SKL-65 now says so. Name each
  such test in the task's report.
- [ ] **Step 7: Mark the spec.** Take the *(proposed)* and the `Mismatch:` line off SKL-25,
  SKL-52, SKL-55's head, SKL-60 and SKL-65's rendering bullet.
- [ ] **Step 8: Checks:** the Global Constraints' commands, and model-docs' check gives `ok`.

---

### Task 3: Say so: wiki, AGENTS.md, changelog

**Seams:** none new. This task changes words only. `tests/test_wiki.py` (drift and shadowing) and
`tests/test_readme.py` cover it as they stand.

**Files:**
- Modify (wiki, on branch `issue-172`):
  - `wiki/Plugins.md`, "The plugin root": the table's `Where` column gains "any Markdown file of
    a skill" and "a rule" for `${CLAUDE_PLUGIN_ROOT}`, and "any Markdown file of a skill" for
    `${CLAUDE_SKILL_DIR}`. The qualified-name paragraph adds the deep form, with one example
    (`modeling:uml/references/class.md` → `skill://drawio/modeling/uml/references/class.md`). It
    also says that a file of a skill that is not Markdown is served as written.
  - `wiki/Plugins.md`, the `agents/get` table: the `io.kubed/agent` row says its `skills` takes
    `<plugin>:<skill>` from any library the caller sees, and kb's row stays own-plugin.
  - `wiki/Plugins.md`, "Rules": "kb renders nothing in a rule…" becomes what SKL-65 now says, in
    the page's own words.
  - `wiki/Skills.md`, "`${CLAUDE_PLUGIN_ROOT}` and `${CLAUDE_SKILL_DIR}` in a body": "A
    `SKILL.md` that writes…" covers every Markdown file of the skill, and says scripts and data
    files stay as written. The `@` paragraph stays `SKILL.md`-only.
  - `wiki/Prompts.md` ~l.157: add the deep form in one clause, if the paragraph lists the forms.
- Modify `AGENTS.md`:
  - The Layout row for `mcp/skills.py`: "`rewrite` its one rewriter (a command's body included)"
    becomes "(a skill's Markdown files, and an agent's, a command's and a rule's body)".
  - "Rewrite when the build is made": "it renders a root `SKILL.md` …" becomes "every Markdown
    file of a skill … and an agent's, a command's or a rule's body".
  - The `<plugin>:<skill>` bullet under "Where code goes" names the deep form.
  - "kb parses and rewrites no rule" becomes "kb parses no rule, and renders its body as an
    agent's (SKL-65)".
- Modify `CHANGELOG.md` `[Unreleased]` → `### Changed`, one line:
  "`<plugin>:<skill>` and `<plugin>:<skill>/<path>` names and `${CLAUDE_PLUGIN_ROOT}` now read as `skill://` addresses in every Markdown file of a skill and in rules."

- [ ] **Step 1:** In `wiki/`, check out a new `issue-172` branch from `master`, make the wiki
  edits, and commit them there.
- [ ] **Step 2:** Make the AGENTS.md and changelog edits.
- [ ] **Step 3:** `grep -rn "renders nothing in a rule\|rewrites no rule\|root \`SKILL.md\`" AGENTS.md wiki/*.md`
  prints nothing stale.
- [ ] **Step 4: Checks:** the Global Constraints' commands.
