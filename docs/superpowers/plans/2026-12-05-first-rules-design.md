# The First Rules: `rule://` in kb, and a `Rules:` Line — Design

> **History.** Proposed for #128 (PR #136, into `main`), part 5 of the epic kubed-io/quick-mcp#105.
> The draft was #128's notes in `.issue/issues.md`, which Dr K approved on 2026-12-05 (18:52) with
> both open calls settled: D7 drops the `**BREAKING:**` line, and D8 leaves `/health` without a rule
> count, to be its own issue. The branch had no draft spec file, so this file finishes those notes
> and replaces them as the design of record. It was checked against `main`'s head and against
> kubed-mcp 0.10.0 (`kubed/mcp/plugins.py`, its changelog, and quick-mcp's wiki pages `rules` and
> `delivery`). The check found one gap the notes missed, G1 below: a plugin that ships rules and
> nothing else is never added to the plugin set. D9 and D10 close it. Its plan is
> [2026-12-05-first-rules.md](2026-12-05-first-rules.md). What it proposes goes into `specs/` in this
> pull request, and each row becomes true once the plan's tasks land.

## What changes

kubed-mcp serves every `rules/**/*.md` a plugin ships (quick-mcp's RUL-1 to RUL-18, since 0.9.0;
kb pins `>=0.10.0,<0.11`). kb already hands each plugin to the plugin layer, so most of rules
already works. This change does four things:

1. A plugin that ships rules and nothing else is added to the plugin set. Today kb skips it (G1).
2. A live plugin's rule files are watched, so an edit re-reads the plugin as an agent edit does.
3. The instructions get a `Rules:` line, after `Agents:`, built the way INS-19 builds the others.
4. The spec rows, the wiki, the README, `AGENTS.md` and the changelog name `rule://`, and the stale
   `prompts://` and `agents://` addresses are corrected.

The rule files themselves live in kubed-io/talent-show, and the config lines in the cluster repo.
Both are Dr K's commits. They are written out in full under "The rule files" below.

## Checked against the code and upstream

- **The served plugin's rules.** In kubed-mcp 0.10.0, `kubed.mcp.plugins.Plugin` (imported in
  `mcp/skills.py:99` as `Served`) has `rules: tuple[str, ...] = ()`: "the `rule://` URI of each rule
  served in its set, in name order (RUL-12)". There is no rule-file record like `AgentFile`. The
  0.10.0 and `[Unreleased]` sections of quick-mcp's changelog mention no rule change, so `main`'s
  `plugins.py` is 0.10.0's.
- **G1: a rules-only plugin is never added.** `SkillServing.publish` (`mcp/skills.py:419-426`)
  skips a plugin with no skill, no agent file and no selected prompt file. `n8n-rules` and
  `grafana-rules` ship only `rules/`, so they would never reach the plugin layer, and their rules
  would never be served. kb's harvest does not look at `rules/` at all, so `publish` cannot tell.
- **The LIB-33 note.** The same block logs `plugin <id> in library <lib> serves no skills (skills:
  []), so its <kinds> are not served either`, with the kinds built from agents and prompts alone.
- **The live watch.** `_Watch` (`mcp/skills.py:201-213`) stamps a live plugin's skills, agent files
  and prompt files. `_watch` (`:660-685`) builds it, and the re-read compares
  `_stamp(source, watch.skills, (*watch.agents, *watch.commands))` (`:1138`). A rule edit on a
  `cache: live` source moves none of those, so it is never re-read before a refresh.
- **The rewriter.** `SkillServing.rewrite` passes `Site.kind == "rule"` through unchanged
  (`mcp/skills.py:1201-1235`). That stays as it is.
- **The instructions.** `catalogue/instructions.py:76-82` loops over `("Prompts", "prompt",
  folders.prompts)` and `("Agents", "agent", folders.agents)` through `kind_pointer`. `Folders`
  (`catalogue/snapshot.py:151-159`) holds prompts and agents. `Snapshot.folders` (`:221-247`) fills
  them from `visible_prompts` and `visible_agents`. `ScopedInstructions` already reads the pinned
  generation, or else the one served now (INS-19).
- **Recording what is served.** `SkillServing._narrowed` (`mcp/skills.py:757-904`) records each
  added plugin's agents as `ServedAgent` (`catalogue/agents.py`) and replaces them into the
  snapshot. Rules get the same treatment.
- **Upstream behaviour kb relies on, not restates.** `rules/list` lists the plugins' rules under
  every Via, `local` included (DLV-19). `rules/get` takes a `uri`, and an unknown or out-of-view
  one fails `-32602` `Unknown rule URI: <uri>`. `Listed` takes `rules` (DLV-18), no Via preset lists
  them, and the cap never counts or cuts a rule. `rule://<namespace>` is a folder only when a plugin
  at that namespace serves a rule (RUL-10).
- **Stale addresses.** `prompts://` or `agents://` appear at `wiki/Installing.md:83`,
  `wiki/Plugins.md:341,345`, `wiki/Prompts.md:268`, `wiki/Scoping.md:180,190,191` and
  `CHANGELOG.md:38,43`. History plans stay as written.
- **`Listed` values.** `skills`, `prompts`, `agents`, `none` are written at `README.md:191`,
  `wiki/Installing.md:28,34`, `wiki/Skills.md:92-94`, `wiki/Deployment.md:43` and SKL-14.
  `wiki/Configuration.md:164` is generated from kubed-mcp's own description and is left to its
  generator.

## Decisions

Settled with Dr K (the issue's D1 to D8):

- **D1.** The general library is superpowers, through talent-show's `tidy` plugin.
- **D2.** Two new talent-show plugins, `n8n-rules` and `grafana-rules`, join kb's `n8n` and
  `grafana` libraries. Neither name is a main-plugin skill of its library, so there is no LIB-28
  conflict.
- **D3.** The Grafana rule is `manual`, so the live check has one rule of each trigger.
- **D4.** Every rule file sets `trigger:` and `description:`, and a glob rule adds `globs:` as a
  quoted list. No `paths:`, because RUL-5 takes the first key it finds.
- **D5.** `kustomization.yaml` matches both glob rules. That is intended.
- **D6.** "Lowercase keys" means keys the author chooses. A schema's keys keep the schema's spelling.
- **D7.** The changelog's lines 38 and 43 say `agent://` and `prompt://`, and the
  `**BREAKING:**` line about `prompts://` is dropped: `prompts://` was added under `[Unreleased]`
  after 0.1.0, so no release ever had it.
- **D8.** `/health` counts no rules in this change. A rule count can be its own issue.

Found in the check:

- **D9. A plugin with a rule file is added.** kb's harvest records each plugin's rule files,
  `rules/**/*.md` below the plugin root, hidden paths left out as for every kind (SKL-3). `publish`
  counts them beside skills, agent files and prompt files when it decides whether to add a plugin.
  kb's harvest only says whether there are rules. The plugin layer reads them, and decides which it
  serves. A plugin declared `skills: []` is still never added (LIB-33), and the note names `rules`
  among what is lost.
- **D10. A live plugin's rule files are watched.** `_Watch` gains `rules`, the plugin's harvested
  rule files under its root, stamped with the agents and prompts. A rule edit then re-reads the
  plugin from the first request after the background pass that finds it, as an agent edit does.
- **D11. kb records what the layer serves as `ServedRule`.** It holds the rule's `uri`, its
  `library`, kb's `plugin` id, and that plugin's `category`, `tags` and `library_categories`, with
  `admitted(scope)`. It lives in a new `catalogue/rules.py`, the twin of `catalogue/agents.py`,
  with no FastMCP. `_narrowed` records one for each URI in each added plugin's `Served.rules`.
  `Snapshot.rules` holds them sorted by `uri`. A plugin in two libraries is recorded once per
  library, since its URIs differ by namespace.
- **D12. `Folders.rules`, and the `Rules:` line.** `Snapshot.folders` fills `rules` from the rules
  a scope admits, in the library's plugin order, as it fills the others. `_section` adds `("Rules",
  "rule", folders.rules)` after agents. `kind_pointer` is unchanged.
- **D13. kb renders nothing in a rule.** A `<plugin>:<skill>` name or `${CLAUDE_PLUGIN_ROOT}` in a
  rule is served as written. The plugin layer writes the prefix.
- **D14. The plugin-root fallback is left as it is for rules.** Unlike agents (AGT-3), a rule file
  cited from a skill may read through the fallback at a `skill://` address. It is the same plugin,
  under the same scope, so nothing leaks. Refusing it would be a separate change, if one is wanted.

## Requirement text

These rows are what the plan writes into `docs/superpowers/specs/`. IDs stay stable. The next free
SKL ID is 65.

**SKL-61** (`skills.md`, reworded):

> **SKL-61.** `prompt://`, `agent://` and `rule://` are the plugin layer's address spaces beside
> `skill://`, by the same namespaces (SKL-59): PRM-63, AGT-18 to AGT-19, and SKL-65. kb's
> `Catalogue` answers none of them. The prefix is accepted and written on them as on `skill://`
> (GW-4, SKL-41).

**SKL-65** (`skills.md`, new, after SKL-61):

> **SKL-65.** A plugin's rules are kubed-mcp's (quick-mcp's RUL-1 to RUL-18): every
> `rules/**/*.md` below the root of a plugin kb adds to the plugin layer. A plugin with a rule file
> and nothing else is added like any other, unless it is declared `skills: []` (LIB-33).
> - Each rule reads at `rule://<namespace>/<path below rules/>`, frontmatter kept, and each folder
>   holding one has `_index.md` and `_index.json`. `rule://<library>` is a folder only when the
>   library's main plugin serves a rule.
> - `resources/list` lists a rule only when `Listed` names `rules` (SKL-14), and the max never
>   counts or cuts one. `rules/list` and `rules/get` (`io.kubed/rules`) serve them under every Via.
> - A rule is held to the request's scope by its plugin, as a prompt is (SCP-27). One out of scope
>   reads, lists and gets as an absent one does.
> - kb neither parses nor rewrites a rule: a `<plugin>:<skill>` name and `${CLAUDE_PLUGIN_ROOT}` are
>   served as written, and the prefix is the plugin layer's to write (SKL-41).
> - On a `cache: live` source, an edited rule file is served from the first request after the
>   background revalidation that finds it.

**SKL-14** (`skills.md`): the sentence "`skills` lists the skills, `prompts` the prompt files and
`agents` the agent files, and `none` lists none." becomes "`skills` lists the skills, `prompts`
the prompt files, `agents` the agent files and `rules` the rule files (SKL-65), and `none` lists
none."

**LIB-33** (`plugins-and-libraries.md`): "so none of its agents and none of its prompts is served
either" becomes "so none of its agents, prompts or rules is served either". The `[]` row of the
globs table (line 63) becomes "serve no skill, and no agent, prompt or rule either (LIB-33)".

**INS-10** (`scoping-and-instructions.md`): "INS-19 adds the prompt and agent pointers after it."
becomes "INS-19 adds the prompt, agent and rule pointers after it."

**INS-19** (`scoping-and-instructions.md`): its first sentence becomes "After the pointer, a
section has a `Prompts:` line when a prompt of the library is in the request's scope, then an
`Agents:` line when an agent is, then a `Rules:` line when a rule is." Its second becomes "A
prompt is in scope by SCP-27, an agent by AGT-15 and a rule by SKL-65, and only what the plugin
layer serves counts (SKL-58, LIB-29)." The example gains `Rules: rule://grafana/grafana-rules/_index.md`
as its last line. The closing line becomes "INS-17 and INS-18 stay as they are: their libraries are
shown without prompts, agents or rules."

**INS-20**: the table's column heading `` `Skills:` pointer, `Prompts:` and `Agents:` lines ``
becomes `` `Skills:` pointer, `Prompts:`, `Agents:` and `Rules:` lines ``.

**INS-16**: "the `Prompts:` and `Agents:` lines" becomes "the `Prompts:`, `Agents:` and `Rules:`
lines", and "for a prompt or an agent" becomes "for a prompt, an agent or a rule".

## Docs

- Every stale `prompts://` and `agents://` listed above becomes `prompt://` and `agent://`.
- `wiki/Scoping.md`: the prompts-and-agents paragraph names rules too, and its example gains
  `Rules: rule://grafana/grafana-rules/_index.md`.
- `wiki/Plugins.md`: a `## Rules` section before its closing links, short:
  - rules are `rules/**/*.md` in any plugin kb serves, and a plugin with only rules is served;
  - how each trigger is set: `trigger:` names it; otherwise `alwaysApply: true` is `always_on`, a
    glob list is `glob`, `alwaysApply: false` is `model_decision` with a description and `manual`
    without; quote a glob list (`globs: ["**/*.yaml"]`), because an unquoted `**` does not parse
    and the file is skipped;
  - where they read: `rule://<namespace>/<path below rules/>`, `Kb-Listed: rules`, `rules/list`
    and `rules/get`, the instructions' `Rules:` line;
  - kb renders nothing in a rule;
  - Claude Code loads no rules from a plugin;
  - a link to quick-mcp's [`rules`](https://github.com/kubed-io/quick-mcp/wiki/rules) page for the
    rest, rather than a restatement.
- `README.md:191`, `wiki/Installing.md:28,34`, `wiki/Skills.md:92-94` and `wiki/Deployment.md:43`:
  `Listed` gains `rules`.
- `AGENTS.md`'s surface section names `rule://` beside `prompt://` and `agent://`, and the
  `skills.py` layout row says `publish` adds a plugin with rules.
- `scripts/generate_wiki.py` is run, and must show no drift: nothing a generated page reads changes.

## Changelog

Under `[Unreleased]`, `### Added`, after line 44 (the `Kb-Listed` line):

```
- Rules your plugins ship in `rules/` read at `rule://`, list with `Kb-Listed: rules` and through `rules/list`, and the instructions point at them.
```

Then D7: line 38's `agents://<library>/…` becomes `agent://<library>/…`; line 43's
`` `prompts://` and `agents://` `` becomes `` `prompt://` and `agent://` ``; line 52 is deleted.
Line 44 gains `rules`: "`skills`, `prompts`, `agents`, `rules` or `none`".

## Not in this change

- A rule count on `/health` (D8).
- Rendering names or `${CLAUDE_PLUGIN_ROOT}` inside a rule (D13).
- Refusing a rule file through the plugin-root fallback (D14).
- `examples/config.yaml`.
- kubed-io/talent-show and the cluster repo: Dr K's.

## The rule files (Dr K's commit, kubed-io/talent-show)

Bump tidy's `plugin.json` version. Each new plugin gets `.claude-plugin/plugin.json` with `name`,
a generic `description`, `version` `0.1.0` and `keywords`. Add both new plugins to
`.claude-plugin/marketplace.json`. talent-show's AGENTS.md layout gains `rules/`.

### plugins/tidy/rules/house.md
```markdown
---
trigger: always_on
description: House rules for every change — comments, READMEs, and what never goes in a public repository.
---
# House rules

- A comment earns its line: it says why, or what the code cannot. It never restates the code, narrates a change or talks to a reviewer.
- A README advertises: what the project is, how to start, and links to the docs. The explaining lives in the docs.
- Never put a hostname, an internal address or a personal name in a public repository: not in code, config, docs, examples, comments or commit messages. Use a placeholder such as `example.com`.
```

### plugins/tidy/rules/yaml-style.md
```markdown
---
trigger: glob
globs: ["**/*.yaml", "**/*.yml"]
description: How YAML is written — indentation, keys, quotes, comments and long descriptions.
---
# YAML style

- Indent two spaces. A list's dashes align with its parent key:
  ```yaml
  containers:
  - name: app
    image: app:1.0
  ```
- Keys you choose are lowercase. Keys a schema defines (`apiVersion`) are spelled as the schema spells them.
- Quote a value only when it needs it: it holds a special character (`: `, ` #`, `*`, `{`, `[`, a leading `@`, `&` or `!`), or it starts with a digit (`"1.10"`). Otherwise leave it bare.
- Comment a section whose purpose its keys do not make plain.
- A `description` longer than 100 characters is a `|` block, wrapped at 100 columns.
```

### plugins/tidy/rules/kustomize-patches.md
````markdown
---
trigger: glob
globs: ["**/kustomization.yaml"]
description: Kustomize patches are JSON6902 only — never a strategic merge patch.
---
# Kustomize patches: JSON6902 only

- Patch with JSON6902 operations under `patches:`, each with a `target:`. Never a strategic merge patch, inline or in a file.
- Before changing a list element by index, guard it with `op: test` on a field that identifies it, so the patch fails when the order moves.
- Append to a list with `/-`, never a fixed index.
- To reach an element by its name rather than its position, use `replacements:` with a name selector.

```yaml
patches:
- target:
    kind: Deployment
    name: app
  patch: |-
    - op: test
      path: /spec/template/spec/containers/0/name
      value: app
    - op: replace
      path: /spec/template/spec/containers/0/image
      value: app:1.1
    - op: add
      path: /spec/template/spec/containers/0/env/-
      value:
        name: LOG_LEVEL
        value: info
```
````

### plugins/n8n-rules/rules/workflow-json.md
```markdown
---
trigger: model_decision
description: Apply when reading, writing or reviewing an n8n workflow's JSON export, a file with top-level nodes and connections.
---
# n8n workflow JSON

- Prefer the n8n API or MCP tools to editing an export by hand. A hand-edited export is imported and validated before it is trusted.
- `connections` is keyed by node name: renaming a node means renaming it in every connection, as source and as target.
- Keep each node's `id` stable. A new node gets a new UUID.
- Reference a credential by its `id` and `name`. Never put a secret, token or key in a parameter, a header or a Code node.
- Before committing an export, strip what belongs to one instance: `pinData`, `staticData` and `meta.instanceId`.
- An expression keeps its leading `=`: `"={{ $json.id }}"`.
```

### plugins/grafana-rules/rules/dashboard-json.md
```markdown
---
trigger: manual
description: Grafana dashboard JSON — portable datasources, stable uids, no instance details. Apply when asked to write or review a dashboard model.
---
# Grafana dashboard JSON

- Leave `id` null. Set `uid` yourself and keep it stable, so links and provisioning survive a re-import.
- Reference a datasource through a `datasource` template variable (`${datasource}`), never a fixed uid.
- Filter with template variables (namespace, job, instance), never a hardcoded host or address.
- Give every panel a unit and a short description.
- Lay panels out on the 24-column `gridPos` grid, related panels grouped in rows.
- Leave `schemaVersion` as Grafana last wrote it.
```

### Cluster config lines (`mcp/mcp-kb/config.yaml`)
```yaml
plugins:
- name: n8n-rules
  description: Rules for n8n workflow exports.
  category: workflows
  tags: [n8n]
  source: github://kubed-io/talent-show//plugins/n8n-rules?ref=main
- name: grafana-rules
  description: Rules for Grafana dashboard JSON.
  category: observability
  tags: [observability]
  source: github://kubed-io/talent-show//plugins/grafana-rules?ref=main
libraries:
- name: n8n            # existing: plugins: [n8n-house, n8n-rules]
- name: grafana        # existing: plugins: [grafana-prompts, grafana-rules]
```

Declare no `skills: []` on either plugin: a plugin declared that way is never added (LIB-33).
Both plugins ship only rules, so they are served once this pull request's D9 is deployed, and not
before.
