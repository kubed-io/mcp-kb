# Every chat finds the right skill, whatever its harness shows it: epic plan

> **History.** Proposed for the epic #215, on its branch `issue-215`, read against `main` at
> kubed-mcp 0.18 (`>=0.18.0,<0.19`), after v0.4.0. The design is the epic's, as Dr K wrote it,
> with its two filed sub-issues #213 and #214; the calls marked *my call* are this plan's. Each
> sub-issue writes its own step plan; this one holds the decisions and the order. Nothing has
> shipped yet.

**Goal:** a chat in Claude Code, claude.ai, Antigravity or Gemini on the web gets from a task to
the right skill in a few reads, and a measure says how many. The image reports its own version.

**Spec:** the *(proposed)* rows in [http-and-tools.md](../specs/http-and-tools.md) (HTTP-60,
HTTP-61, and the Unsettled note under TOOL-8) and [skills.md](../specs/skills.md) (SKL-70, which
replaces SKL-34 for every address with an `_index.md`). The mend's rows are written by its sub-issue once the measure has numbers, since
the epic leaves what to change to them.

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

- **D1. The order is the epic's (Dr K).** The version fix and the measure first, side by side;
  then the mend, which needs the measure's numbers; then #214, which waits for quick-mcp.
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
  repeats match. The mend's pull request and #214's each give their before and
  after, run with the same model and repeats. The epic's pull request sums them.
- **D9. What the mend may change (Dr K).** kb's instructions (INS-8 to INS-24), the lines and the
  text of kb's indexes and `_files.md` (SKL-17 to SKL-20, and the fixed texts in `uris.py`), and
  descriptions of kb's own: the libraries' in `examples/config.yaml`, and the instructions'
  footers. An upstream skill's text, a marketplace's and a plugin's descriptions stay as they
  are; kb may show a plugin's description where it shows none today. The instructions and the
  indexes get no longer than today unless the numbers show what the added words buy, and the
  mend's pull request gives the lengths beside the scores.
- **D10. Done means (Dr K):** no way of being shown scores lower than the baseline, and, with
  #214, `tools` scores clearly higher, as D6 counts them. `tools` need not rise before #214, which alone lets kb
  word the two tools: it is measured after #214, and that criterion leaves the epic with #214 if
  #214 leaves (Dr K).
- **D11. #214 waits (Dr K).** It starts when a quick-mcp release holds kubed-io/quick-mcp#283
  (a server's own words on the two tools) and kubed-io/quick-mcp#284 (a folder reads as its
  index); both are open, and v0.18.2 is the latest release. If only #214 is left and that release
  is not out, the epic's pull request goes to review without it, and #214 leaves the epic.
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

## Waves

Each sub-issue leaves `issue-215` working, with its own tests, spec rows, docs and changelog line
(or the `no changelog` label).

### Wave 1, side by side: #213, and the measure

They share no file. #213 changes the image build; the measure adds files under `scripts/`, an
extra in `pyproject.toml` and a section of `CONTRIBUTING.md`.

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

### Wave 2: Mend what the finding measure shows

Starts once the measure has merged into `issue-215` and `scripts/finding/baseline.json` is there,
from the measure's own pull request or from Dr K's commit (D8). Makes true the INS and SKL
rows it rewords, which it writes first and sends here for approval with the numbers that call for
them.

- Likely files: `catalogue/instructions.py`, `catalogue/uris.py` (`_index_body`,
  `_library_files_body`, `hint`), `examples/config.yaml`'s library descriptions, and the tests that
  pin their text: `tests/test_instructions.py`, `tests/test_uris.py`, `tests/test_address_space.py`,
  `tests/test_served_golden.py` with its fixture, and the others that quote an index line.
- The wiki pages that quote the instructions or an index; a changelog line for what a person sees
  differently.
- Its pull request: before and after for each way, and the lengths (D8, D9).
- Overtakes no other open issue.

### Wave 3: #214, Take the next quick-mcp

Starts when the quick-mcp release D11 names is out; until then it waits, and the epic's pull
request does not wait for it. Makes true: SKL-70, and settles TOOL-8's Unsettled note.

- `pyproject.toml`: the kubed-mcp range of that release. `mcp/resources.py`: `FolderNotFound` and
  `NameTheIndex` as quick-mcp renames or removes them, and the middleware kb now adds itself.
- The two tools' descriptions, if kb sets its own: from the measure's `tools` numbers, before and
  after (D10).
- SKL-34 and TOOL-12 reworded to what still fails, and `Catalogue.hint` cut to those cases
  (a library or a folder of library files alone); `AGENTS.md`'s "serves nothing" sentence in
  *The surface*, `catalogue/uris.py`'s module docstring and `NameTheFileToRead`'s, and
  `wiki/How-It-Works.md`'s line on a skill's own directory.
- Renovate's dependency dashboard (#101) may open the same kubed-mcp bump; that pull request is
  closed in favour of this one, by Dr K.
- Overtakes no other open issue.

## When it is done

The epic's pull request is marked ready once every filed sub-issue has ended; #214 may still be
waiting then (D11). It is checked against the epic's done-when: an image built from a release tag
reports that tag's version; the measure runs by one command and its numbers before and after are
in the pull request; no way scores lower, and with #214 `tools` clearly higher (D10); the instructions and
the indexes no longer than today unless the numbers say why; and, with #214, a folder's own
address reads as its index.

## Questions for Dr K

None open.

## Log

- 2026-12-28: proposed, with HTTP-60, HTTP-61 and SKL-70.
- 2026-12-28: Dr K kept D1 to D13; D7 is Claude through the Agent SDK, on whatever sign-in is
  there; `tools` rises with #214, not before (D10). #213 started; the measure offered.
