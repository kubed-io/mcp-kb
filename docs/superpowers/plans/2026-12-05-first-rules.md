# The First Rules Implementation Plan

> **History.** Proposed for #128 (PR #136, into `main`), part 5 of the epic kubed-io/quick-mcp#105.
> The spec is [2026-12-05-first-rules-design.md](2026-12-05-first-rules-design.md), which finishes
> #128's approved notes and replaces them as the design of record. It was checked against `main`
> and against kubed-mcp 0.10.0. Its decisions are D1 to D14, and the requirement text it gives is
> what the tasks write into `specs/`. D9 and D10 were found in that check, after Dr K's approval:
> without them the two new rules-only plugins would never be served.

> **For agentic workers:** REQUIRED SUB-SKILL: Use skill://superpowers/subagent-driven-development/SKILL.md (recommended) or skill://superpowers/executing-plans/SKILL.md to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Every rule a plugin ships is served by kb, a plugin with only rules included, and a
client's instructions point at each library's rules with a `Rules:` line.

**Architecture:**
- kb's harvest records each plugin's rule files. `publish` adds a plugin that has any, and a live
  plugin's watch stamps them (Task 1).
- `_narrowed` records the layer's `Served.rules` as `ServedRule`s. `Snapshot.folders` fills
  `Folders.rules` from them, and `_section` writes the `Rules:` line through `kind_pointer`
  (Task 2).
- The rest is spec rows, the wiki, the README, `AGENTS.md` and the changelog (Task 3).

**Tech Stack:** Python ≥3.11, kubed-mcp 0.10.0's plugin layer (`kubed.mcp.plugins.Plugin.rules`),
pytest, the GitHub wiki as the `wiki/` submodule.

**Spec:** [2026-12-05-first-rules-design.md](2026-12-05-first-rules-design.md). It changes these
living spec rows:
- [skills.md](../specs/skills.md): SKL-14, SKL-61, and new SKL-65;
- [plugins-and-libraries.md](../specs/plugins-and-libraries.md): LIB-33 and the `[]` row of its
  globs table;
- [scoping-and-instructions.md](../specs/scoping-and-instructions.md): INS-10, INS-16, INS-19 and
  INS-20.

## Global Constraints

- The rule glob is exactly `rules/**/*.md`, below the plugin root. Hidden paths are left out as for
  every kind (`harvest.matching` already does it).
- The line label is `Rules`, the scheme `rule`. A line reads `Rules: rule://<namespace>/_index.md`,
  several joined by `, `, through the existing `kind_pointer`.
- kb parses no rule file and rewrites none: `SkillServing.rewrite`'s pass-through for
  `Site.kind == "rule"` stays exactly as it is (D13).
- `catalogue/` and `plugins/` import no FastMCP. `tests/test_boundaries.py` holds it.
- `/health` gains no rule count, and no `skipped` rows for rules (D8).
- `examples/config.yaml`, `.github/` and `pyproject.toml` are not touched.
- Spec IDs stay stable. SKL-65 is the one new ID. Spec files hold statements only: no dates, no
  issue numbers, no "used to". The row text is the design's "Requirement text", word for word.
- Wiki edits go on the wiki submodule's `issue-128` branch, never `master`. Generated pages
  (`Configuration.md`, `Tools.md`, `Endpoints.md`) come only from `python scripts/generate_wiki.py`.
- `CHANGELOG.md`: edit `[Unreleased]` only, with exactly the lines the design's "Changelog" gives.
- Every commit message names `#128`.
- Every task passes these, run from the repository root with `wiki/` checked out:
  `ruff check . && pytest && python scripts/generate_wiki.py --check`. That is `test.yml`'s lint
  and suite plus the wiki drift check.
- Do not weaken an assertion to make it pass. A failure the design does not explain is a finding:
  stop, and report it with its output. In particular, if kubed-mcp refuses a plugin with rules and
  nothing else, stop: D9 assumes it adds one.

## Review Focus

1. **A plugin declared `skills: []` that ships rules.** It must stay unadded (LIB-33), and the log
   line must name `rules` among what is lost. Task 1
   (`test_a_skills_empty_plugin_serves_no_rule_and_says_so`).
2. **A client whose scope excludes a rules-only plugin.** `rule://…`, the folder index and
   `rules/get` must all fail exactly as an address that never existed does, and its instructions
   must have no `Rules:` line. Tasks 1 (`test_an_out_of_scope_rule_reads_as_absent`) and 2
   (`test_every_pointed_rule_index_reads`).
3. **A client under Via `local`.** It gets no `Rules:` line (INS-20), but `rules/list` still lists
   the rules it may see (DLV-19). Tasks 1 (`test_rules_list_lists_under_every_via`) and 2
   (`test_local_has_no_rules_line`).
4. **A deployment with more skills than the max.** A rule is never counted or cut by `Kb-Max`.
   Task 1 (`test_the_max_never_cuts_a_rule`).
5. **A plugin in two libraries.** Each library's section names its own namespace's rules folder,
   and both folders read. Task 2 (`test_a_plugin_in_two_libraries_points_at_each_namespace`).

---

### Task 1: A plugin with rules is served, and a live rule edit re-reads it (D9, D10)

**Files:**
- Modify: `kubed/mcp_kb/catalogue/harvest.py` (after `agent_paths`, `:230-241`)
- Modify: `kubed/mcp_kb/catalogue/snapshot.py` (`Harvest` `:95-131`, `build_plugin` `:473-523`,
  `Snapshot` `:162-205`, `build_snapshot`'s `Snapshot(...)` `:724-758`)
- Modify: `kubed/mcp_kb/mcp/skills.py` (`_Watch` `:201-213`, `publish` `:419-444`, `_watch`
  `:660-685`, the re-read's stamp `:1138`)
- Modify: `docs/superpowers/specs/skills.md` (SKL-14, SKL-61, new SKL-65 after SKL-61),
  `docs/superpowers/specs/plugins-and-libraries.md` (LIB-33, globs table line 63)
- Create: `tests/test_rules.py`
- Test: `tests/test_harvest.py`, `tests/test_live.py`

**Interfaces:**
- Produces:
  - `harvest.RULES_DIR = "rules"`;
  - `harvest.rule_files(root: Path) -> list[Path]`: every regular file matching
    `rules/**/*.md` inside `root`, sorted, through `matching`;
  - `Harvest.rules: tuple[str, ...] = ()`, root-relative, in path order;
  - `Snapshot.rule_files: Mapping[str, tuple[str, ...]]`, by plugin id, filled by `build_snapshot`
    as `{pid: harvests[pid].rules for pid in admitted}`, beside `agent_files`;
  - `_Watch.rules: tuple[Path, ...] = ()`, the plugin's rule files under its root.
- `tests/test_rules.py` defines `RULE` and `_ruled(tmp_path)`, which Task 2 imports.

- [ ] **Step 1: Write the harvest test** in `tests/test_harvest.py`

```python
@pytest.mark.unit
def test_rule_files_are_every_md_below_rules(tmp_path):
    for rel in ("rules/a.md", "rules/sub/b.md", "rules/c.txt", "rules/.drafts/d.md", "x.md"):
        (tmp_path / rel).parent.mkdir(parents=True, exist_ok=True)
        (tmp_path / rel).write_text("---\ntrigger: always_on\n---\n# R\n")
    root = tmp_path.resolve()
    assert harvest.rule_files(tmp_path) == [root / "rules/a.md", root / "rules/sub/b.md"]
```

- [ ] **Step 2: Write the serving tests** in a new `tests/test_rules.py`, in the style of
  `tests/test_kinds_as_resources.py` (`serve_http`, `http_client`, `ext_request`,
  `market` from `tests.test_plugin_serving`, `_skill` from `tests.test_instructions`).

The fixture, which Task 2 also uses:

```python
RULE = "---\ntrigger: always_on\ndescription: {d}\n---\n# R\n\nBody.\n"

def _ruled(tmp_path):
    """``lib``: its main plugin a skill and a rule, ``a`` (tag t) a rule alone,
    ``b`` a skill alone."""
    return market(
        tmp_path,
        [
            {"name": "lib", "source": "./main"},
            {"name": "a", "source": "./a", "tags": ["t"]},
            {"name": "b", "source": "./b"},
        ],
        {
            "main/skills/m/SKILL.md": _skill("m"),
            "main/rules/house.md": RULE.format(d="House."),
            "a/rules/style.md": RULE.format(d="Style."),
            "b/skills/sb/SKILL.md": _skill("sb"),
        },
    )
```

The tests, each `@pytest.mark.integration` unless marked unit:

- `test_a_rules_only_plugin_is_served`: with no scope, `rule://lib/a/style.md` and
  `rule://lib/house.md` read, and each text contains `trigger: always_on` (frontmatter kept).
- `test_an_out_of_scope_rule_reads_as_absent`: under `?tag=t`, the read outcome (the
  `_outcome` shape of `test_kinds_as_resources.py`, address written `<uri>`) of
  `rule://lib/house.md` equals that of `rule://lib/nope.md`, and of `rule://lib/_index.md` equals
  that of `rule://nope/_index.md`; `rules/get` with `uri="rule://lib/house.md"` fails with the same
  error as `uri="rule://lib/nope.md"`, address replaced; `rule://lib/a/style.md` reads.
- `test_listed_rules_lists_the_rule_rows`: `resources/list` with `Kb-Listed: rules` holds rows
  whose URIs include `rule://lib/house.md` and `rule://lib/a/style.md`; with no `Kb-Listed`, no
  row's URI starts with `rule://`.
- `test_rules_list_lists_under_every_via`: for each `Kb-Via` of `mcp`, `extension`, `local`,
  `rules/list`'s `rules` hold both URIs; under `?tag=t`, only `rule://lib/a/style.md`.
- `test_the_max_never_cuts_a_rule`: with `Kb-Max: 1` and `Kb-Listed: skills,rules`, both rule rows
  are listed and exactly one skill row is.
- `test_a_skills_empty_plugin_serves_no_rule_and_says_so` (`caplog` at WARNING): a declared plugin
  (`Config` with `sources`, `plugins` and `libraries`, as `test_skipped.py`'s `_kb` builds one) with
  `skills: []` and only `rules/r.md`; `rule://<library>/r.md` fails, and the log has the line
  ending `(skills: []), so its rules are not served either` once.

- [ ] **Step 3: Write the live test** in `tests/test_live.py`, beside
  `test_a_live_agent_edit_reads_after_trust`:

`test_a_live_rule_edit_reads_after_the_pass(webdav, tmp_path, clock)`: write `rules/house.md`
(`RULE`, description `House.`) and no skill, build `_knowledge_base(webdav, tmp_path)`, read
`rule://notes/house.md` through `run_client` and assert `House.` is in it. Then write it again with
description `House, edited upstream.` (a longer file: wsgidav's ETag is `inode-mtime-size`),
`clock(2.5)`, `landed(knowledge_base)`, and assert the first read after that contains
`House, edited upstream.`.

- [ ] **Step 4: Run them to see them fail**

Run: `pytest tests/test_harvest.py::test_rule_files_are_every_md_below_rules tests/test_rules.py tests/test_live.py::test_a_live_rule_edit_reads_after_the_pass -v`
Expected: FAIL. `rule_files` is not defined; the rules-only plugin's reads fail with
`Unknown resource`; the skills-empty note has no `rules`.

- [ ] **Step 5: Implement the harvest**

`RULES_DIR` and `rule_files(root)` in `harvest.py`, from `matching(root, (f"{RULES_DIR}/**/*.md",))`.
`build_plugin` sets `rules=tuple(_relative(p, root) for p in harvest.rule_files(root))` inside its
`try`. `build_snapshot` passes `rule_files=` beside `agent_files=`. Add both to the docstrings
that list `agents`.

- [ ] **Step 6: Implement the gate and the note** in `publish`

`has_rules = bool(snapshot.rule_files.get(pid))`. The skip becomes
`if own not in skills and not has_agents and not has_prompts and not has_rules: continue`, and
`("rules", has_rules)` joins the LIB-33 note's kinds after prompts, so the note reads `its rules`,
`its prompts and rules`, or `its agents and prompts and rules` as the code joins them today.

- [ ] **Step 7: Implement the watch**

`_watch` sets `rules=tuple(root / rel for rel in snapshot.rule_files.get(plugin.id, ()))` when
`root` is not None, for every plugin (rules are not Claude-format only), and stamps
`(*agents, *prompts, *rules)`. The re-read at `:1138` stamps
`(*watch.agents, *watch.commands, *watch.rules)`. A watch's order must match between the two, or
every request re-reads.

- [ ] **Step 8: Write the spec rows**

SKL-61 reworded, SKL-65 added after it, SKL-14's sentence, LIB-33 and its table row, all exactly
as the design's "Requirement text" gives them.

- [ ] **Step 9: Run the task's tests, then the gate**

Run: `pytest tests/test_harvest.py tests/test_rules.py tests/test_live.py tests/test_skipped.py -v`
Expected: PASS.
Run: `ruff check . && pytest && python scripts/generate_wiki.py --check`
Expected: all pass, no drift.

- [ ] **Step 10: Commit**

```bash
git add kubed/mcp_kb/catalogue/harvest.py kubed/mcp_kb/catalogue/snapshot.py kubed/mcp_kb/mcp/skills.py \
  tests/test_harvest.py tests/test_rules.py tests/test_live.py docs/superpowers/specs/
git commit -m "feat: serve a plugin that ships only rules, and re-read a live rule edit (#128)"
```

---

### Task 2: The `Rules:` line (D11, D12)

**Files:**
- Create: `kubed/mcp_kb/catalogue/rules.py`
- Modify: `kubed/mcp_kb/catalogue/snapshot.py` (`Folders` `:151-159`, `Snapshot` fields and
  `folders` `:207-247`)
- Modify: `kubed/mcp_kb/mcp/skills.py` (`_narrowed` `:757-904`)
- Modify: `kubed/mcp_kb/catalogue/instructions.py` (`_section` `:76-82`, the module and
  `build_instructions` docstrings)
- Modify: `docs/superpowers/specs/scoping-and-instructions.md` (INS-10, INS-16, INS-19, INS-20)
- Test: `tests/test_instructions.py`

**Interfaces:**
- Consumes: Task 1's `_ruled(tmp_path)` and `RULE` from `tests.test_rules`.
- Produces:
  - `catalogue/rules.py`: `@dataclass(frozen=True) class ServedRule` with `uri: str`,
    `library: str`, `plugin: str`, `category: str | None`, `tags: frozenset[str]`,
    `library_categories: frozenset[str] = frozenset()`, and `admitted(self, scope: Scope) -> bool`
    exactly as `ServedAgent.admitted`. Its module docstring says the layer is the one reader of a
    rule and kb records only what it serves. No FastMCP.
  - `Snapshot.rules: tuple[ServedRule, ...] = ()`, sorted by `uri`, and
    `Snapshot.visible_rules(scope: Scope = EVERYTHING) -> list[ServedRule]`.
  - `Folders.rules: tuple[str, ...] = ()`.

- [ ] **Step 1: Write the unit tests** in `tests/test_instructions.py`, in the INS-19 block

```python
@pytest.mark.unit
def test_the_rules_line_follows_agents(tmp_path):
    text = LibraryText("lib", "L.", list_skills=False)
    cat = _catalogue(tmp_path, {text: ["x"]})
    folders = {"lib": Folders(agents=("lib",), rules=("lib/a", "lib/b"))}
    assert _build(cat, folders=folders) == (
        "L.\nSkills: skill://lib/_index.md\nAgents: agent://lib/_index.md\n"
        "Rules: rule://lib/a/_index.md, rule://lib/b/_index.md\n\n" + RES_FOOTER
    )
    one = {"lib": Folders(rules=("lib", "lib/a"))}
    assert "Rules: rule://lib/_index.md" in _build(cat, folders=one).splitlines()


@pytest.mark.unit
def test_local_has_no_rules_line(tmp_path):
    cat = _catalogue(tmp_path, {LibraryText("lib", "L.", list_skills=False): ["x"]})
    folders = {"lib": Folders(rules=("lib",))}
    assert "Rules:" not in _build(cat, folders=folders, via="local")
    assert "Rules: rule://lib/_index.md" in _build(cat, folders=folders, via="extension")


@pytest.mark.unit
def test_the_rules_line_is_prefixed_once(tmp_path):
    cat = _catalogue(tmp_path, {LibraryText("lib", list_skills=False): ["x"]})
    out = prefixed(_build(cat, folders={"lib": Folders(rules=("lib",))}), "kb+")
    assert "Rules: kb+rule://lib/_index.md" in out.splitlines()


@pytest.mark.unit
def test_folders_name_the_namespaces_serving_a_rule(tmp_path):
    kb = KnowledgeBase(_ruled(tmp_path), tmp_path / "cache")
    server_of(kb)
    assert kb.snapshot.folders() == {"lib": Folders(rules=("lib", "lib/a"))}
    assert kb.snapshot.folders(Scope.parse(tags="t")) == {"lib": Folders(rules=("lib/a",))}
    assert kb.snapshot.folders(Scope.parse(library="else")) == {}
```

- [ ] **Step 2: Write the served tests** in the same file, `@pytest.mark.integration`, `@ERAS`:

- `test_every_pointed_rule_index_reads(tmp_path, mode)`: over `served(kb)` with `_ruled`, the
  lines starting `Rules:` are `["Rules: rule://lib/_index.md"]` with no query and under
  `?library=lib`, and `["Rules: rule://lib/a/_index.md"]` under `?tag=t`. Every address on a line
  reads (`_read`), and under `?tag=t`
  `_miss(scoped, mode, "rule://lib/_index.md") == _miss(scoped, mode, "rule://nope/_index.md")`.
- `test_a_refresh_drops_the_rules_line(tmp_path, mode)`: unlink both rule files, `kb.refresh(force=True)`,
  and the text has no `Rules:` line.
- `test_a_plugin_in_two_libraries_points_at_each_namespace(tmp_path, mode)`: a config whose
  libraries `one` and `two` both list a declared plugin `kit` shipping `skills/k/SKILL.md` and
  `rules/r.md`. Neither library is named `kit`, so `kit` is no main plugin (SKL-59). The `[one]`
  section has `Rules: rule://one/kit/_index.md`, the `[two]` section
  `Rules: rule://two/kit/_index.md`, and both read.

- [ ] **Step 3: Run them to see them fail**

Run: `pytest tests/test_instructions.py -k "rule" -v`
Expected: FAIL with `TypeError: Folders.__init__() got an unexpected keyword argument 'rules'`.

- [ ] **Step 4: Implement `ServedRule`, `Snapshot.rules` and `Folders.rules`**

`folders()` builds a `rules` set of `(r.library, r.plugin)` from `visible_rules(scope)` and fills
`Folders.rules` as it fills `agents`. A library is kept when any of the three is non-empty.
Update `Folders`' docstring ("a prompt, an agent and a rule").

- [ ] **Step 5: Record the rules in `_narrowed`**

In the `for lib, plugin, served in added:` loop, one `ServedRule(uri=uri, library=lib.name,
plugin=plugin.id, category=plugin.category, tags=plugin.labels,
library_categories=frozenset(lib.categories))` for each `uri in served.rules`. The `replace(...)`
at the end sets `rules=tuple(sorted(served_rules, key=lambda r: r.uri))`. No `/health` change
(D8). A re-read goes through `_narrowed` too, so it needs nothing more.

- [ ] **Step 6: Write the line**

Add `("Rules", "rule", folders.rules)` after the agents tuple in `_section`, and say rules
wherever the docstrings say "prompts and agents".

- [ ] **Step 7: Write the spec rows**

INS-10, INS-16, INS-19 (its example's last line `Rules: rule://grafana/grafana-rules/_index.md`)
and INS-20's column heading, exactly as the design gives them.

- [ ] **Step 8: Run the task's tests, then the gate**

Run: `pytest tests/test_instructions.py tests/test_rules.py tests/test_boundaries.py -v`
Expected: PASS.
Run: `ruff check . && pytest && python scripts/generate_wiki.py --check`
Expected: all pass, no drift.

- [ ] **Step 9: Commit**

```bash
git add kubed/mcp_kb/catalogue/rules.py kubed/mcp_kb/catalogue/snapshot.py \
  kubed/mcp_kb/catalogue/instructions.py kubed/mcp_kb/mcp/skills.py \
  tests/test_instructions.py docs/superpowers/specs/scoping-and-instructions.md
git commit -m "feat: the instructions point at each library's rules (#128)"
```

---

### Task 3: The docs and the changelog

**Files:**
- Modify (wiki submodule, branch `issue-128`): `wiki/Plugins.md` (`:341`, `:345`, new
  `## Rules` before the closing `---`), `wiki/Scoping.md` (`:178-192`), `wiki/Installing.md`
  (`:28`, `:34`, `:83`), `wiki/Prompts.md` (`:268`), `wiki/Skills.md` (`:92-94`),
  `wiki/Deployment.md` (`:43`)
- Modify: `README.md` (`:191`), `AGENTS.md` (the `skills.py` layout row; the surface section's
  `prompt://`/`agent://` paragraph at `:297-302`), `CHANGELOG.md` (`:38`, `:43`, `:44`, the new
  line, `:52`)
- Test: `tests/test_wiki.py`

**Interfaces:**
- Consumes: the behaviour Tasks 1 and 2 ship. The docs describe it, and change no code.

- [ ] **Step 1: Correct the stale addresses**

`prompts://` becomes `prompt://` and `agents://` becomes `agent://` at every place the design lists,
in the wiki and the changelog's lines 38 and 43. History plans keep theirs.

- [ ] **Step 2: Add `rules` to `Listed`**

`README.md:191`, `wiki/Installing.md:28` and `:34`: "`skills` (the default), `prompts`,
`agents`, `rules` or `none`". `wiki/Skills.md:92-94`: "`agents` the agent files, `rules` the rule
files, and `none` …". `wiki/Deployment.md:43`: "a comma string of `skills`, `prompts`, `agents`
and `rules`". `CHANGELOG.md:44`: "`skills`, `prompts`, `agents`, `rules` or `none`".

- [ ] **Step 3: Write the wiki's rules**

`wiki/Scoping.md`: the paragraph's heading becomes **Prompts, agents and rules**, it adds "then a
`Rules:` line when a rule is", and the example gains `Rules: rule://grafana/grafana-rules/_index.md`.
`wiki/Plugins.md`: a `## Rules` section with exactly the design's "Docs" bullets, in the page's
prose style, with a three-line example rule (`trigger: glob`, a quoted `globs:` list,
`description:`) and the link to quick-mcp's `rules` page. Commit these on the submodule's
`issue-128` branch and push it; then stage the submodule pointer in this repo.

- [ ] **Step 4: Write `AGENTS.md` and the changelog**

`AGENTS.md`: the `skills.py` row says `publish` adds a plugin with a skill, an agent, a prompt or a
rule file; the surface paragraph reads "A served prompt's file reads … an agent's at
`agent://<namespace>/<path>`, and a rule's at `rule://<namespace>/<path below rules/>` (SKL-65)",
and "kb serves none of the three schemes", and names the `Rules:` line beside INS-19's others. No
new section. `CHANGELOG.md`: the design's Added line after line 44, and line 52 deleted.

- [ ] **Step 5: Run the gate**

Run: `python scripts/generate_wiki.py --check && pytest tests/test_wiki.py -v`
Expected: no drift, PASS.
Run: `ruff check . && pytest`
Expected: PASS.
Run: `python scripts/generate_openapi.py` and check `openapi.yaml` changed no path or schema
(`lint.yml` lints it; no endpoint moved).
Run: `grep -rn "prompts://\|agents://" README.md AGENTS.md CHANGELOG.md wiki/ docs/superpowers/specs/`
Expected: no match.

- [ ] **Step 6: Commit**

```bash
git add wiki README.md AGENTS.md CHANGELOG.md
git commit -m "docs: rules at rule://, and prompt:// and agent:// where the docs said otherwise (#128)"
```
