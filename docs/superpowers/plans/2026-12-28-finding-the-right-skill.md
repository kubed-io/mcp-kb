# Every chat finds the right skill, whatever its harness shows it: epic plan

> **History.** Proposed for the epic #215, on its branch `issue-215`, read against `main` at
> kubed-mcp 0.18 (`>=0.18.0,<0.19`), after v0.4.0. The design is the epic's, as Dr K wrote it,
> with its two filed sub-issues #213 and #214; the calls marked *my call* are this plan's. Each
> sub-issue writes its own step plan; this one holds the decisions and the order. **Shipped** on
> `issue-215` in two waves: #213 in PR #217 ([plan](2026-12-28-released-image-version.md)) and the
> measure, #218, in PR #219 ([plan](2026-12-28-measure-finding.md)); then #214 in PR #220
> ([plan](2026-12-28-kubed-mcp-0.19.md)), on kubed-mcp 0.19.0, moved ahead of the mend once it came
> out (D1, D14). The epic's pull request then moved the pin to 0.19.1. The third wave, the mend, was
> dropped, because the measure showed nothing to mend (D15). Every row this epic built is true of the
> code, and the spec carries no *(proposed)* mark.

**Goal:** a chat in Claude Code, claude.ai, Antigravity or Gemini on the web gets from a task to
the right skill in a few reads, and a measure says how many. The image reports its own version.

**Spec:** [http-and-tools.md](../specs/http-and-tools.md) (HTTP-60 and HTTP-61, built by #213, and
TOOL-2, TOOL-8 and TOOL-12, reworded by #214), [skills.md](../specs/skills.md) (SKL-70, which
replaces SKL-34 for every address with an `_index.md`) and
[scoping-and-instructions.md](../specs/scoping-and-instructions.md) (INS-1 and INS-15, reworded by
#214).

## What is known

From three chats that tested Hotline on 2026-12-28 (the epic's context):

- claude.ai and Claude Code show a model the server's instructions and its list of skills.
- Antigravity reads the instructions from a copy it refreshes only when it reconnects.
- Gemini on the web shows its model the tools' descriptions, whole, and nothing else, and cuts a
  call at 60 seconds. With better words on two tools, Hotline's checks there went from 48 of 88
  passed to 81.

From kb as it serves today: a library's `_index.md` gives a folder one line, `<its _index.md>: N
skills` (SKL-17). In the example's `grafana` index, seven folders (`grafana-cloud`,
`grafana-core`, `grafana-lgtm` …) are told apart by their names alone, though each is a plugin
with a description of its own. That is the likeliest first finding, for the measure to confirm or
not; it decides nothing here.

## Decisions

- **D1. The order (Dr K's, changed by D14).** The version fix and the measure first, side by
  side; then #214, built while the measure is, merged once the baseline is in; then the mend,
  which needs the baseline, and kubed-mcp 0.19 for the tools' words.
- **D2. The measure is a tool for people, not a check (Dr K).** It calls a model, so it spends a
  shared allowance and its numbers move, and CI runs no model. *My call:* it is `scripts/measure_finding.py`,
  run by one command, and its dependencies are an extra of their own (`measure`) that the image
  never installs. CI tests what needs no model: the scoring and the three ways of being shown,
  driven by a scripted stand-in for the model. The script imports the model's SDK only when it
  calls a real model, so CI installs the `test` extra alone.
- **D3. Three ways of being shown kb (Dr K).** *My call* on what each holds, from what each
  harness shows:
  - `listed`: the instructions an unscoped HTTP client with resources on gets (Via `mcp`), and the
    skill rows of `resources/list` (URI, name, description), as Claude Code and claude.ai show
    them. One tool reads a URI through `resources/read`.
  - `indexes`: the same instructions and the same read tool, and no list.
  - `tools`: no instructions. The model's tools are `list_resources` and `read_resource` as
    `tools/list` gives them with `Kb-Resources: off`, descriptions whole, called through
    `tools/call`, as Gemini on the web has them.

  In `tools` the client's `clientInfo` name is `Gemini`, as Gemini on the web's is, and the model
  is handed the descriptions `tools/list` gives that client: kubed-mcp's alone on 0.18, with kb's
  instructions after `read_resource`'s from 0.19 (DLV-26). `listed` and `indexes` keep the
  client's default name, which kubed-mcp knows as no client, so resources stay on and Via is
  `mcp`.
- **D4. The catalogue is the example's (my call).** `examples/config.yaml` pins every
  marketplace to a commit, so a task's answer stays true while the pins do. The script starts kb
  itself on that config, on a free port with a cache of its own, or measures a running server
  given `--url`. Before a run it checks that each task's answer is a skill the server serves, and
  refuses to start when one is not, so a moved pin fails loudly instead of scoring zero.
- **D5. A dozen real tasks (Dr K).** `scripts/finding/tasks.yaml`: twelve tasks a person would
  ask, three for each of the example's libraries (`n8n`, `grafana`, `penpot`, `superpowers`), each
  with the address or addresses that answer it. The model sees the task's text and nothing else
  of the file.
- **D6. What counts (my call).** A run passes when the model reads an answer's `SKILL.md`; its
  steps are the calls it made up to that read, a `list_resources` included. A run ends when the
  model stops calling tools or after 8 calls. Each task runs 3 times in each way by default
  (`--repeat`). `--task` (a task's id, repeatable) and `--way` (repeatable) narrow a run, and
  before the first call the script prints how many runs it is about to make (Dr K). A narrowed run
  is for looking closer, and the thresholds below compare whole runs alone. It prints,
  for each way, the runs passed of all runs and the median steps
  of those passed, and the length in characters of the instructions and of each library's
  `_index.md`; for each task, the addresses read in order. `--json` writes the whole record.
  With 36 runs a way, a way scores lower when it passes fewer runs than its baseline, and a gap of
  2 runs or less is run again at `--repeat 5` before it counts; clearly higher is at least 9 runs
  more, a quarter of them.
- **D7. The model: Claude, through the Claude Agent SDK (Dr K).** A small Claude model by default,
  `--model` for another. The default is a pinned model id in the script, so it moves only by a
  commit, and the record holds the model id and the SDK's version. The SDK takes whatever sign-in
  the machine has, a subscription's or a key's, so the measure needs no new secret and no paid key
  of its own. It never looks for a sign-in the machine does not have: with none it stops and says
  so. Each run gets an empty set of built-in tools, a system
  prompt of the measure's own (holding a way's instructions and list where D3 gives them), and
  only that way's tools, served in process; no settings, plugins, `CLAUDE.md` or MCP servers of
  the machine's are loaded, so nothing of Claude Code reaches the numbers. A test on the scripted
  stand-in holds what is handed over: the system prompt, the tools' names and descriptions, and
  nothing else. The SDK is the `measure` extra (D2).
- **D8. Where the numbers go (Dr K: before and after in the pull request).** The measure's own
  pull request records the baseline on `issue-215` as it stands after #213, in its body and as
  `scripts/finding/baseline.json`. A turn with no sign-in to run it leaves both out and says so in
  the pull request; Dr K runs it and commits `baseline.json` on `issue-215` (Dr K), and that
  commit's numbers are the baseline. Before and after are compared only when the model id and the
  repeats match; the record's kubed-mcp version may differ, and for #214 it is meant to. The
  mend's pull request and #214's each give their before and after, run with the same model and
  repeats. The epic's pull request sums them.
- **D9. What the mend may change (Dr K).** kb's instructions (INS-8 to INS-24), the lines and the
  text of kb's indexes and `_files.md` (SKL-17 to SKL-20, and the fixed texts in `uris.py`), and
  descriptions of kb's own: the libraries' in `examples/config.yaml`, the instructions'
  footers, and kb's own words on the two tools (D14). An upstream skill's text, a marketplace's and a plugin's descriptions stay as they
  are; kb may show a plugin's description where it shows none today. The instructions and the
  indexes get no longer than today unless the numbers show what the added words buy, and the
  mend's pull request gives the lengths beside the scores.
- **D10. Done means (Dr K; its second half replaced by D15):** no way of being shown scores lower
  than the baseline, and, with #214, `tools` scores clearly higher, as D6 counts them. `tools` need not rise before #214, whose
  kubed-mcp 0.19 is what lets the two tools carry kb's words at all: it is measured after #214 and
  again after the mend, against the baseline taken before #214 merged.
- **D11. #214 waited for quick-mcp (Dr K).** It could start once a quick-mcp release held
  kubed-io/quick-mcp#283 (a server's own words on the two tools, DLV-25, and its instructions in
  `read_resource`'s description for a client known to show none, DLV-26) and kubed-io/quick-mcp#284
  (a folder reads as its index, `ReadTheIndex`). v0.19.0 holds both.
- **D12. The version comes from the commit (my call, #213's to settle).** The likeliest fix needs
  no workflow change: `.dockerignore` stops leaving out `.github/`, so git in the builder stage
  sees a clean tree (only `/opt/venv` reaches the runner, so the final image still has no
  `.github/`), and the build compares the installed version with the tag
  `git describe --exact-match --tags --match 'v*'` finds, failing on a difference and checking
  nothing on an untagged commit. Hotline has the same fault, open as kubed-io/hotline#192, and is
  not part of this epic.
- **D13. The wiki pointer (my call, as in the epic #186).** Each sub-issue commits its wiki edits
  on a wiki branch of its own and points `wiki` at it. A pull request that finds the pointer moved
  by a sibling merges the commit `issue-215` points at into its own wiki branch, inside `wiki/`,
  and points `wiki` at that merge.
- **D14. #214 takes kubed-mcp's words on the two tools; the mend writes kb's (my call, on #214's
  question).** #214 pins `kubed-mcp>=0.19.0,<0.20` and sets no words of kb's, so the tools keep
  kubed-mcp's descriptions and Gemini on the web gets kb's instructions in `read_resource`'s
  (DLV-26). Whether kb sets its own through `mcp.describe_resource_tools` (DLV-25), and what they
  say, is the mend's, from the numbers, which settles TOOL-8's Unsettled note. #214 is built now,
  beside the measure, and merged only once `baseline.json` is on `issue-215`, so the baseline
  is kubed-mcp 0.18's. 0.19 also knows claude.ai (`clientInfo` name `Anthropic/ClaudeAI`, client
  `claude-ai`) and Gemini on the web (`Gemini`, client `gemini-web`), each with resources off by
  default, as VS Code is; #214 writes TOOL-2, the tool table's "Listed when" column, INS-1 and
  INS-15's row for them, with the exact names kubed-mcp matches.
- **D15. The epic ends at two waves (Dr K).** The measure found no chat failing: every way passed
  36 of 36 runs before #214 and after it, so there is nothing for the mend to fix. It also makes
  D10's "clearly higher" impossible, since that is 9 runs more and `tools` started at the most it
  can score. What was measured stands in its place (*When it is done*). D9, and D14's half about
  kb's own words on the two tools, are not acted on: kb sets none, as TOOL-8 says. Two things the
  numbers do not settle: `tools` takes more steps since #214, and none of the three ways is what
  claude.ai gets on 0.19, the instructions and the two tools together.

## Waves

Each sub-issue leaves `issue-215` working, with its own tests, spec rows, docs and changelog line
(or the `no changelog` label).

### Wave 1, side by side: #213, and the measure

They share no file. #213 changes the image build; the measure adds files under `scripts/`, an
extra in `pyproject.toml` and a section of `CONTRIBUTING.md`.

**Done.** #213 in PR #217. The measure in PR #219; its baseline, on kubed-mcp 0.18.2 with
`claude-haiku-5-5`, passed 36 of 36 runs in each way, in 1 step (`listed`), 2.5 (`indexes`) and 2
(`tools`) at the median.

**#213, The released image reports a development version.** Makes true: HTTP-60, HTTP-61.

- `Dockerfile` and `.dockerignore` as D12 says, or another way that holds HTTP-60 and HTTP-61.
  Should it need a build argument from the workflow, that edit is a step for Dr K: no agent can
  commit under `.github/`.
- `tests/test_packaging.py`: the version check is in the builder, `.github/` and `.git` are not
  copied into the runner, and `COPY . .` stays after the dependency install.
- `AGENTS.md`'s afternoon note on the venv hand-off names the new rule; a changelog line under
  Fixed.
- Overtakes no other open issue.

**Measure how a chat finds a skill, in each way a harness shows kb.** Makes true no spec row (D2):
its contract is `CONTRIBUTING.md`'s new section, how to run it and read its numbers.

- `scripts/measure_finding.py` and `scripts/finding/tasks.yaml` (D3 to D7); the `measure` extra
  in `pyproject.toml`, kept out of `scripts/requirements.py`'s runtime set; `AGENTS.md`'s layout
  row for `scripts/` names the script.
- `tests/test_measure_finding.py`: a scripted model that reads the right address in two calls
  passes in two steps; one that never does fails at the cap; `tools` gives the model the two
  tools' descriptions and no instructions; `listed` and `indexes` differ only by the list; a task
  whose answer the server does not serve stops the run; the model's prompt never holds a task's
  answer. No test calls a model.
- `tests/test_measure_finding.py` also holds D7's hand-over: no built-in tool, the measure's own
  system prompt, only the way's tools; and `--task`, `--way` and the printed count of runs.
- `scripts/finding/baseline.json` and the numbers in the pull request's body (D8), taken after
  #213 has merged into `issue-215` if it has, and otherwise said to be from before it. With no
  sign-in in the turn, the file is left out and the pull request says so (D8).
- The `no changelog` label.
- Overtakes no other open issue.

### Wave 2: #214, Take the next quick-mcp

**Done** in PR #220. On kubed-mcp 0.19.0 each way again passed 36 of 36, with the same medians. In
`tools` the mean rose from 2.03 steps to 2.47.

Built now, beside the measure (D14); approved and merged only once `scripts/finding/baseline.json`
is on `issue-215`. Makes true: SKL-70, and the rows below.

- `pyproject.toml`: `kubed-mcp>=0.19.0,<0.20`. `mcp/resources.py`: kb's own
  `mcp.add_middleware(NameTheIndex())` goes, since the plugin layer adds `ReadTheIndex` itself,
  and so does every use of `FolderNotFound`.
- `NameTheFileToRead` stays outermost and sees only what is still a miss, so `Catalogue.hint`
  keeps only the `_files.md` cases (a library or a folder of library files with no index), and
  the skill-directory, library-with-skills and folder-of-skills hints go. SKL-34 and TOOL-12 are
  reworded to those cases.
- TOOL-2, the tool table's "Listed when" column, INS-1 and INS-15's row for `claude-ai` and
  `gemini-web`; TOOL-8 for DLV-26, with its Unsettled note left for the mend (D14).
- `AGENTS.md`'s "serves nothing" sentence in *The surface*, `catalogue/uris.py`'s module docstring
  and `NameTheFileToRead`'s; the wiki's `How-It-Works.md` line on a skill's own directory, and the
  VS Code lines of `Installing.md` and the generated `Tools.md`.
- Tests: each kind of folder read, plain and behind a prefix, through `resources/read` and
  `read_resource`; an out-of-scope folder still a plain miss; `resources/directory/read`
  unchanged; a `Gemini` and an `Anthropic/ClaudeAI` handshake.
- Its pull request: the measure's `tools` way after, against the baseline (D8, D10), or, with no
  sign-in in the turn, a line saying Dr K runs it.
- Renovate's dependency dashboard (#101) may open the same kubed-mcp bump; that pull request is
  closed in favour of this one, by Dr K.
- Overtakes no other open issue.

### Wave 3, dropped: Mend what the finding measure shows

Not filed and not built (D15). It was to reword kb's instructions, its indexes and its words on the
two tools where the measure showed chats failing, and no run failed. A later change to that text
can be measured against `scripts/finding/baseline.json`. On these twelve tasks that shows a drop, or a
change in steps, but no gain in runs passed.

## When it is done

The epic's done-when, and what was found:

- **An image built from a release tag reports that tag's version.** Yes: HTTP-60, and the build
  fails otherwise (HTTP-61).
- **The measure runs by one command, with its numbers before and after in the pull request.** Yes.
- **No way of being shown kb scores lower.** Yes: 36 of 36 in each way, before and after.
- **The two resource tools alone score clearly higher.** Not shown, and it could not be: they
  passed 36 of 36 before #214 too (D15). They find the skill as often as before and in more steps,
  2.47 on average against 2.03, because the model now often reads a library's index first.
- **The instructions and the indexes are no longer than before.** Yes: the same length to the
  character. The two tools' descriptions grew from 130 characters to 548, since for Gemini on the
  web they now hold kb's instructions.
- **A folder's own address reads as its index.** Yes: SKL-70.

## Questions for Dr K

None open.

## Log

- 2026-12-28: proposed, with HTTP-60, HTTP-61 and SKL-70.
- 2026-12-28: Dr K kept D1 to D13; D7 is Claude through the Agent SDK, on whatever sign-in is
  there; `tools` rises with #214, not before (D10). #213 started; the measure offered.
- 2026-12-28: #213 shipped in PR #217. kubed-mcp 0.19.0 came out; D14 put #214 before the mend.
  SKL-70 no longer says a dotted address reads as nothing: it reads as its resolved one does
  (SKL-13).
- 2026-12-28: the measure shipped in PR #219 and its baseline was committed; #214 shipped in PR
  #220. Every way passed 36 of 36 before and after, so Dr K ended the epic at two waves (D15).
