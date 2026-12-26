# Count the rules on /health (#185) Implementation Plan

> **History.** Proposed for #185, wave 1 of the epic #186, on the branch `issue-185` made from
> `issue-186` (92e66e1). The design is the epic's [plan](2026-12-26-sign-in-and-cleanup.md) (D8)
> and its rows HTTP-8 and HTTP-57, already on this branch and settled with the epic's agent,
> whose answer to `rules-in-log` added HTTP-57's last sentence: the `library <name> is serving …`
> line names rules as it names agents. This plan adds no spec row and no ID. Rules were left out of
> `/health` on purpose in [the first rules design](2026-12-05-first-rules-design.md). **Shipped**
> in PR #200, merged into `issue-186`; at its review three rule-count tests that another test
> already proves were dropped.

> **For agentic workers:** REQUIRED SUB-SKILL: Use
> skill://ultrapowers/superpowers/subagent-driven-development/SKILL.md (recommended) or
> skill://ultrapowers/superpowers/executing-plans/SKILL.md to implement this plan task by task.
> Steps use checkbox (`- [ ]`) syntax for tracking. The change is small enough to build without
> subagents.

**Goal:** `/health` counts the rules served, at the top level, per library and per plugin, and the
`library <name> is serving …` log line names them (HTTP-8, HTTP-57).

**Architecture:** rules are counted exactly where agents are. The parity guard,
`SkillServing._narrowed` in `kubed/mcp_kb/mcp/skills.py`, already records one `ServedRule` per
library and `rule://` address in `served_rules`; it now counts them into each library's and each
`ok` plugin's entry beside `agents`, and `report()` counts `snapshot.rules`. The build in
`catalogue/snapshot.py` seeds the same keys from the harvest (`harvests[pid].rules`), as it does
for agents, until the plugin layer says what it served. `log_changes` watches and names `rules`
as it does `agents`.

**Decisions:**

- **The seed is the harvest's count.** Before the plugin layer reports, a plugin's `rules` is
  `len(harvested.rules)` and a library's the sum over its plugins, as `agents` is seeded from
  `harvested.agents`. So the boot line logged before narrowing can count a rule the layer then
  skips, and the line logged after narrowing corrects it, exactly as an agent the layer skips
  does today. kb keeps that pattern rather than give rules a path of its own.
- **A skipped rule needs no code.** A rule kubed-mcp skips (`trigger: manual`, `alwaysApply:
  false`) is never in `served.rules`, so counting `served.rules` counts it out (HTTP-57). kb adds
  no `skipped` row for it: a rule kubed-mcp skips is in its log alone (AGENTS.md), and HTTP-57
  asks for no row.
- **The log line's seam is `log_changes` itself.** It is a pure function of two status dicts, and
  `tests/test_assembly.py` already drives it that way. The counts reaching those dicts are Task
  1's, held through `/health`.

**Tech Stack:** Python ≥3.11, kubed-mcp's plugin layer, jsonschema, pytest, ruff.

**Spec:** [`docs/superpowers/specs/http-and-tools.md`](../specs/http-and-tools.md), HTTP-8 and
HTTP-57.

## Global Constraints

- **Every field HTTP-8 and HTTP-9 already name keeps its name, type and meaning** (HTTP-57). No
  test that asserts an existing field changes its expected value; tests that compare a whole
  entry gain `"rules"` and nothing else.
- **Key order:** `rules` comes right after `agents`, in `report()`, in each entry and in each
  schema's `required` and `properties`, as in HTTP-8's table.
- **A `listed` or `failed` plugin has no `rules`** (HTTP-52), as it has no other count.
- **`catalogue/` imports no FastMCP** (`tests/test_boundaries.py`).
- **The wiki** is edited in place under `wiki/`, with no git run there. `wiki/Endpoints.md` comes
  only from `python scripts/generate_wiki.py`.
- **No file under `.github/`** is changed.
- **Checks.** Every task passes these from the repository root, with `wiki/` checked out
  (`git submodule update --init wiki`):
  - `ruff check .`
  - `pytest`
  - `python scripts/generate_wiki.py --check`
  - `python3 -I "$CLAUDE_KUBED_RUNNER/../ultrapowers/skills/model-docs/scripts/check.py"
    docs/superpowers/specs --cite docs/superpowers/plans/2026-12-26-sign-in-and-cleanup.md
    docs/superpowers/plans/2026-12-26-count-rules-on-health.md`, which prints `ok`.

  Task 1 also runs `lint.yml`'s OpenAPI job, where `npx` is available:
  `python scripts/generate_openapi.py && npx --yes @redocly/cli@2 lint openapi.yaml`.
- **Failures.** Do not weaken an assertion to make it pass. Stop and report, with the output, if
  a test fails that compares no whole `/health` entry and names no rule.

## Review Focus

1. **A plugin two libraries serve.** The top level counts its rules once per library, each library
   its own, the plugin once (from the first library). Task 1, `test_a_plugin_in_two_libraries…`.
2. **A rule the plugin layer skips.** Counted nowhere, though the harvest found it and the boot
   seed counted it. Task 1, `test_a_rule_the_layer_skips_is_counted_nowhere`.
3. **A plugin added in no library** (`skills: []`, LIB-33) with a rule file: `rules: 0`, not the
   harvest's 1. Task 1, `test_a_plugin_no_library_adds_counts_no_rules`.
4. **A `listed` plugin** grows no `rules` key. Task 1, in `tests/test_assembly.py`'s `absent` set.
5. **A library with no rules** keeps today's log line word for word. Task 2,
   `test_a_library_without_rules_does_not_name_them`, and the existing boot line in
   `tests/test_refresh.py:1072`.

---

### Task 1: The rule counts on `/health` and in its schema

Makes true HTTP-8's `rules` row and HTTP-57 but for its last sentence.

**Files:**
- Modify: `kubed/mcp_kb/health.py` (`report()`)
- Modify: `kubed/mcp_kb/mcp/skills.py` (`SkillServing._narrowed`, and its comment on
  `served_rules`, which says no count reaches `/health`)
- Modify: `kubed/mcp_kb/catalogue/snapshot.py` (the library entry seed and the two `counts`
  dicts, beside `"agents"`)
- Modify: `kubed/mcp_kb/spec/builder.py` (`PLUGIN_STATUS`, `LIBRARY_STATUS`, `HEALTH`)
- Modify: `wiki/Endpoints.md` (regenerated), `wiki/Operations.md` (the sample body),
  `wiki/Plugins.md` (the Rules section), `AGENTS.md`
  (the `/health` paragraph), `CHANGELOG.md`, `docs/superpowers/specs/http-and-tools.md`
- Test: `tests/test_rules.py`, `tests/test_openapi.py`, `tests/test_assembly.py`

**Seams:**
- **`GET /health`'s `components.catalogue`**, over `server_of(kb).http_app()` as
  `tests/test_assembly.py::_health` reads it. Catches a count taken from the harvest rather than
  from what the layer serves, a plugin counted per library, a skipped rule counted, and a key on a
  `listed` plugin. Misses the boot seed, which no request reads once the layer has narrowed.
- **`build_spec()`'s schemas**, through `tests/test_openapi.py::validate` and its field-set tests.
  Catches a field the code reports and the document does not describe, or the reverse.

**Interfaces:**
- Produces: `snapshot.status["libraries"][name]["rules"]: int` and, for an `ok` plugin,
  `snapshot.status["plugins"][pid]["rules"]: int`, both before and after narrowing. Task 2 reads
  the library one.

- [ ] **Step 1: Write the failing tests** in `tests/test_rules.py`. A module constant `MANUAL =
  "---\ntrigger: manual\n---\n# M\n"`, a rule kubed-mcp skips. A helper `_shared(tmp_path)` builds
  a `Config` of one `file://` plugin `shared` (`skills/s/SKILL.md` from `_skill("s")`,
  `rules/house.md` as `RULE.format(d="House.")`, `rules/manual.md` as `MANUAL`) held by two
  libraries, `one` and `two`, each `{"plugins": ["shared"]}`. Read `/health` with `_health`,
  imported from `tests.test_assembly`, and validate with `validate`, imported from
  `tests.test_openapi`.
  - `test_a_plugin_in_two_libraries_counts_its_rules_in_each`: `health["rules"] == 2`,
    `health["libraries"]["one"]["rules"] == 1`, `health["libraries"]["two"]["rules"] == 1`,
    `health["plugins"]["shared"]["rules"] == 1`, and `validate("Health", health)` passes.
  - `test_a_rule_the_layer_skips_is_counted_nowhere`: over `market(tmp_path, [{"name": "lib",
    "source": "./"}], {"rules/manual.md": MANUAL})`, the plugin a marketplace entry whose id is
    `lib@lib`: `health["rules"] == 0`, `health["libraries"]["lib"]["rules"] == 0`,
    `health["plugins"]["lib@lib"]["rules"] == 0`.
  - `test_a_plugin_no_library_adds_counts_no_rules`: the config of
    `test_a_skills_empty_plugin_serves_no_rule_and_says_so` (`skills: []`, one `rules/r.md`);
    `health["plugins"]["solo"]["rules"] == 0` and `health["libraries"]["solo"]["rules"] == 0`.

  And in the tests that hold today's shapes:
  - `tests/test_openapi.py`: `"rules"` joins the expected `PluginStatus` and `LibraryStatus`
    property sets and the `Health` field set (which is also its `required`);
    `test_health_counts_the_agents_and_validates` also asserts `health["rules"] == 0` and
    `reindex["rules"] == 0`; `test_an_unserved_agent_validates_against_the_library_schema`'s
    `library` gains `"rules": 0`, and a `LibraryStatus` without `rules` fails to validate.
  - `tests/test_assembly.py`: the two whole `libraries` entries (about lines 225 and 665) gain
    `"rules": 0` after `"agents": 0`; the `absent` set for the `listed` plugin (about line 880)
    gains `"rules"`.
- [ ] **Step 2: Run them to see them fail.** `pytest tests/test_rules.py tests/test_openapi.py
  tests/test_assembly.py`: the new tests fail with `KeyError: 'rules'`, the shape tests on the
  missing key.
- [ ] **Step 3: Count the rules.**
  - `report()`: `"rules": len(snapshot.rules)` right after `"agents"`.
  - `_narrowed`: a `library_rules: dict[str, int]` (or a sum over `served_rules` by `library`, as
    `agents` is summed over `served_agents`) gives each library entry `rules`, set after
    `agents`. A `plugin_rules: dict[str, int]`, filled with `setdefault(plugin.id,
    len(served.rules))` per add, gives each `ok` plugin `entry["rules"] = plugin_rules.get(pid,
    0)`; it has no skipped rows, so it stays out of the `(kind, by_plugin)` loop or joins it as
    `(count, [])`.
  - The prose in `mcp/skills.py` that says rules are not counted, or names only skills, prompts
    and agents as counted, names the rules: the module docstring's "Rules are not counted (D8)"
    (about line 49) becomes that each `ok` plugin's rules are counted as its agents are
    (HTTP-57); the `_narrowed` docstring's first sentence; the comment above `plugin_skills`; and
    the comment on `served_rules`, which says they are counted on `/health` as well as recorded
    for SCP-31.
  - `snapshot.py`: the library entry seed gains `"rules": 0`, and both `counts` dicts gain
    `"rules": len(harvested.rules)` after `"agents"`. The `_assemble_library` docstring (about
    line 1041) and the comment above the second dict name the rule files beside the agent files.
  - `builder.py`: `rules` is required in `HEALTH` (`"Rules currently served, across
    libraries."`) and in `LIBRARY_STATUS` (`"Rules served in this library."`), and optional in
    `PLUGIN_STATUS` (`"Rules the plugin layer serves for this plugin, from the first library
    that adds it; 0 when no library adds it."`), whose description lists ``skills`, `prompts`,
    `agents`, `rules`, `files` and `built``.
- [ ] **Step 4: Run them to see them pass**, the same command.
- [ ] **Step 5: The docs.**
  - `python scripts/generate_wiki.py` rewrites `wiki/Endpoints.md`.
  - `wiki/Operations.md`: `"rules": 0,` after `"agents": 0,` in the sample body.
  - `wiki/Plugins.md`, the Rules section, after the paragraph on reading a rule: "`/health` counts
    `rules` as it counts `agents`: at the top, under each plugin and under each library, as what
    the plugin layer serves. A rule it does not serve is counted nowhere."
  - `AGENTS.md`: "It reports the skill, prompt and agent counts" becomes "It reports the skill,
    prompt, agent and rule counts".
  - `CHANGELOG.md`, `[Unreleased]`, a new `### Added`: `- \`/health\` counts the rules served, in
    total, for each library and for each plugin.`
  - `http-and-tools.md`: HTTP-8 loses its `Mismatch: the code reports no \`rules\` (HTTP-57).`
    line. HTTP-57 keeps its *(proposed)* mark until Task 2.
- [ ] **Step 6: Run the checks** of Global Constraints, and the OpenAPI lint.

### Task 2: The log line names the rules

Makes true HTTP-57's last sentence, and with it the whole row.

**Files:**
- Modify: `kubed/mcp_kb/catalogue/snapshot.py` (`log_changes`)
- Modify: `docs/superpowers/specs/http-and-tools.md`
- Test: `tests/test_assembly.py`

**Seams:**
- **`log_changes(before, after)`**, called with library entries as Task 1 shapes them, its lines
  read off the `kubed.mcp_kb.catalogue.snapshot` logger as
  `test_a_marketplace_error_is_logged_once` reads them. Catches a rule change that logs nothing,
  and a library with no rules that names them. Misses which status a caller passes, which
  Task 1's `/health` tests and the existing boot line hold.

**Interfaces:**
- Consumes: Task 1's library entry `rules: int`.

- [ ] **Step 1: Write the failing tests** in `tests/test_assembly.py`, beside
  `test_a_marketplace_error_is_logged_once`. A library entry `lib = {"skills": 1, "prompts": 0,
  "files": 0, "agents": 0, "rules": 1}`.
  - `test_a_change_in_rules_alone_logs_the_library_line`: `log_changes({"libraries": {"x":
    lib}}, {"libraries": {"x": {**lib, "rules": 2}}})` logs exactly `("INFO", "library x is
    serving 1 skill, 0 prompts, 0 files and 2 rules")`; with `"agents": 1` in both it is `"…, 0
    files, 1 agent and 2 rules"`, the agents before the rules.
  - `test_a_library_without_rules_does_not_name_them`: `log_changes({}, {"libraries": {"x":
    {**lib, "rules": 0}}})` logs exactly `("INFO", "library x is serving 1 skill, 0 prompts and 0
    files")`.
- [ ] **Step 2: Run them to see them fail.** `pytest tests/test_assembly.py -k "rules"`: the
  first logs nothing, as `rules` is not watched.
- [ ] **Step 3:** in `log_changes`, `"rules"` joins `watched` after `"agents"`, and `kinds`
  appends `("rules", "rule")` when `now_.get("rules")`, after the agents' kind.
- [ ] **Step 4: Run them to see them pass**, then `pytest tests/test_refresh.py`: the boot line at
  line 1072 is unchanged.
- [ ] **Step 5:** `http-and-tools.md`: HTTP-57 loses its *(proposed)* mark. Its text stays.
- [ ] **Step 6: Run the checks** of Global Constraints.
