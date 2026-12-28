# Measure how a chat finds a skill: implementation plan

> **History.** Proposed for #218, wave 1 of the epic #215, on `issue-218`, which branches from
> `issue-215` and merges into it. The design is the epic plan's D2 to D8
> ([2026-12-28-finding-the-right-skill.md](2026-12-28-finding-the-right-skill.md)) and #218's
> body. M1 to M6 below are this plan's calls. The epic's agent approved M2 to M5 and the
> SDK's options on 2026-12-28, and asked that each task list every skill that fits it as
> well; M1 is that check. On 2026-12-28, after Task 5, the epic's agent moved D3: in `tools`
> the client names itself `Gemini` (M7), and Tasks 2, 3, 5 and 6 below say so.
>
> **Shipped** on `issue-218`, with these departures from the tasks below:
>
> - Task 4 uses the SDK's `ClaudeSDKClient`, not `query()`: leaving the client disconnects it,
>   so the CLI stops before a run returns.
> - Task 4 adds a backstop at 2×CAP tool uses, for calls the SDK refuses before they reach the
>   `Session`.
> - A call to a tool the way does not offer counts as a step, though it never reaches kb (Task
>   3 says "among the calls that reached kb").
> - A model error stops the measure: an error other than a sign-in failure, or a result marked as
>   one, exits 2 with no record, because a failed run is not a run that found nothing.
> - `scripts/finding/baseline.json` was not committed by this pull request. It was taken on
>   `issue-215` after the merge (f64de50), on kubed-mcp 0.18.2 (D8).
> - After the first baseline, each tool handed to the SDK raises Claude Code's tool-result limit
>   to 500,000 characters (`maxResultSizeChars`), and a longer result stops the measure with no
>   record. Before that, `tools` passed 10 of 36: `list_resources` (about 73 KB) reached the
>   model as a 2 KB preview, so that baseline was discarded.

> **For agentic workers:** REQUIRED SUB-SKILL: Use skill://ultrapowers/superpowers/subagent-driven-development/SKILL.md (recommended) or skill://ultrapowers/superpowers/executing-plans/SKILL.md to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** `python scripts/measure_finding.py` runs twelve tasks in three ways of being shown kb.
For each run it records which addresses the model reads, whether it reaches the right `SKILL.md`,
and in how many calls.

**Architecture:** one script, `scripts/measure_finding.py`, talks to kb over MCP with FastMCP's
client, the way `scripts/bench_cold_keys.py` does. It fetches once what each way shows, builds
each run's hand-over, and drives a `Model`. The Claude Agent SDK implements that seam for real
runs, and the tests implement it with a scripted stand-in. The SDK is imported only inside the
real model.

**Tech stack:** Python 3.11+, FastMCP's `Client` (through kubed-mcp's pin), `pyyaml`,
`claude-agent-sdk` in a new `measure` extra.

**Spec:** none. The measure is tooling and makes no requirement true (D2). Its contract is
`CONTRIBUTING.md`'s new section, written in Task 6. This plan touches no spec file, so model-docs'
check has nothing to run on.

## Decisions

- **M1. The tasks and their answers.** Each task below was checked against all 91 skills the
  example serves at its pins, not 92 as #218's first turn said: grafana serves 50, since its
  root `template/SKILL.md` is in no entry. A task lists every skill that fits it as well as the
  best one, and a reworded text is one that fitted another skill as well before. The
  libraries' routers (`using-n8n-skills-official`, `penpot-router`, `using-superpowers`) fit
  every task of their library only as a way in, so reading one is a step and never an answer.
  This table is the draft the epic's agent approved. Once Task 1 writes `tasks.yaml`, that file
  holds the tasks.

  | id | text | answers (`SKILL.md` under) | checked against |
  |---|---|---|---|
  | `n8n-errors` | My n8n workflow runs every night on its own. When one node fails I want the other items to carry on, and a message to reach me. | `skill://n8n/n8n-error-handling-official/` | reworded: "quietly drops items" fitted `n8n-debugging-official` too |
  | `n8n-python` | Run a few lines of Python inside my n8n workflow to split each item's full address into street, city and postcode. | `skill://n8n/n8n-code-nodes-official/` | reworded: JavaScript fitted `n8n-expressions-official` too; an expression cannot run Python |
  | `n8n-store` | Where can I keep a list of customers inside n8n itself, so several workflows can read and update it? | `skill://n8n/n8n-data-tables-official/` | `n8n-binary-and-data-official` sends Data Tables here |
  | `grafana-logql` | Write a query that counts error lines per service in our logs over the last hour. | `skill://grafana/grafana-lgtm/loki/` | `grafana-cloud`'s `ml-ai`, `loki-label-analyzer`, `app-observability` and `cost-management` name LogQL for other work |
  | `grafana-load` | Set up a test that ramps our checkout API up to 200 concurrent users and fails if p95 latency passes 500 ms. | `skill://grafana/grafana-k6/k6/`, `skill://grafana/grafana-k6/k6-perf-test-website/`, `skill://grafana/grafana-cloud/testing/` | `grafana-cloud/testing` added: "release-gate load test", `http_req_duration` thresholds; `k6-manage` and `synthetic-monitoring-checks` run or probe existing tests |
  | `grafana-bundle` | Our Grafana app plugin's module.js is 4 MB and its first page loads slowly. How do we load less of it up front? | `skill://grafana/grafana-plugins/plugin-bundle-size/` | reworded: "a panel plugin… make it smaller" fitted `audit-and-reduce-dependencies` too, and the skill is for app plugins |
  | `penpot-a11y` | Check my Penpot design for colour contrast and tap-target problems. | `skill://penpot/penpot-audit-accessibility/` | reworded: "Before handoff" pointed at `penpot-document-handoff` |
  | `penpot-from-code` | We have a React settings page already. Recreate it as a Penpot screen that uses our design tokens. | `skill://penpot/penpot-build-from-code/` | `penpot-build-screen` says it is not for code |
  | `penpot-handoff` | Add notes beside this Penpot screen that tell developers its business rules and what each numbered part does, without covering the design. | `skill://penpot/penpot-document-handoff/` | reworded: "what each element does" fitted `penpot-rename-layers` too |
  | `sp-flaky` | A test started failing now and then after yesterday's merge, and I don't know why. Help me find the cause. | `skill://superpowers/systematic-debugging/` | — |
  | `sp-isolate` | I need a separate, clean copy of this repository to work on a new branch, without touching the uncommitted changes in my current checkout. | `skill://superpowers/using-git-worktrees/` | reworded: "start a feature" fitted `brainstorming` too |
  | `sp-done` | I think my change fixed the bug. What should I run and check before I claim it is fixed? | `skill://superpowers/verification-before-completion/` | reworded: "before I tell the team it's done" fitted `finishing-a-development-branch` too |

- **M2. The model is pinned to `claude-haiku-5-5`**, the smallest current Claude (D7).
- **M3. Tool names.** Inside the SDK a tool reaches the model as `mcp__kb__<name>`. In `tools`
  that is `mcp__kb__list_resources` and `mcp__kb__read_resource`, with kb's descriptions and
  schemas whole. In `listed` and `indexes` it is `mcp__kb__read_resource`, with the measure's
  own description.
- **M4. The cap of 8 calls is counted in the tool handlers.** A ninth call is not sent to kb. It
  gets an error result, is recorded as refused, counts as no step, and the run stops. The SDK
  gets no turn limit of its own, so SDK turns never stand in for calls.
- **M5. `listed` puts the list after the instructions,** one `<uri>: <name> — <description>`
  line per skill row, in kb's order, with each description's whitespace collapsed to single
  spaces.
- **M6. Served means read.** The check before the first call sends `resources/read` for each
  answer. A listing could leave out a skill the cap cuts (SKL-64), but a read would still find
  it. The model's prompt is the task's text, and its system prompt is the same for every task
  of a way. That way the base text can never hold an answer.
- **M7. In `tools` the client is `Gemini` (D3, from the epic's agent).** Both the client that
  fetches `tools/list` and the one that sends `tools/call` give `clientInfo` name `Gemini`
  (`GEMINI = types.Implementation(name="Gemini", version="0")`), still with `Kb-Resources: off`.
  The model gets the descriptions that client is given: kubed-mcp's alone on 0.18, and kb's
  instructions after `read_resource`'s from 0.19 (DLV-26). `listed` and `indexes` keep FastMCP's
  default name, so resources stay on and Via is `mcp`. kubed-mcp 0.18 does not say its version
  over MCP, so the record's `kubed_mcp_version` is the one installed beside the kb the measure
  starts (`importlib.metadata`), and null with `--url`.

## Global constraints

- The model is Claude through the Agent SDK (D7). Each run passes `tools=[]`, the measure's
  `system_prompt`, `setting_sources=[]`, `skills=[]`, `strict_mcp_config=True`, `mcp_servers`
  holding only `"kb"`, `allowed_tools` set to that way's tools, and `model`, and nothing else.
  The previous turn checked these options against `claude-agent-sdk` 0.2.205.
- No test calls a model, and `pytest` passes with only the `test` extra installed.
- Importing `scripts/measure_finding.py` does not import `claude_agent_sdk`.
- `scripts/requirements.py runtime` never names `measure`, and the image does not install it.
- `--url` must be kb's own URL, not a gateway's. The measure sends no prefix, no `Kb-Max` and no
  scope, and compares addresses as plain strings.
- No changelog line: the pull request takes the `no changelog` label. No file under `.github/`
  changes.
- Every task passes `ruff check .`, `ruff format --check .` and
  `pytest tests/test_measure_finding.py`. Tasks 4 and 7 also run the whole `pytest`.
- `tests/test_measure_finding.py` takes `pytestmark = pytest.mark.unit`, as `test_packaging.py`
  does.

## Review focus

1. A ninth call, even one made in the same turn as the eighth, never reaches kb, and the record
   shows it refused (Task 3).
2. kb answering a read with an error, such as a mistyped address, is an error result to the
   model, and the run goes on (Task 3).
3. Reading an answer's `_manifest` or another file of the skill does not pass the run (Task 3).
4. `--task` or `--way` naming nothing known stops before kb starts, naming what is known
   (Task 5).
5. A `--url` nothing answers on stops with a message, not a traceback, before any model call
   (Task 5).

## Files

- Create `scripts/measure_finding.py`, `scripts/finding/tasks.yaml`,
  `tests/test_measure_finding.py`, and `scripts/finding/baseline.json` when a sign-in is there
  (Task 7).
- Modify `pyproject.toml` (the `measure` extra), `tests/test_packaging.py` (the extras set),
  `AGENTS.md` (the `scripts/` layout row) and `CONTRIBUTING.md` (the new section).

The tests import the script as `test_packaging.py` imports `requirements.py`: `scripts/` goes on
`sys.path`, then `import measure_finding`. The fixture is a module-scoped
`KnowledgeBase(Config.model_validate(...), <tmp>/cache)`, as `tests/test_dependencies.py` builds
one for `serve_http`. Its config has two libraries, each of `file://` plugins with a few skills
written under a temp directory, as `scripts/bench_cold_keys.py`'s `build` writes them. The tests
serve it with `tests/conftest.py`'s `serve_http`, reach it with `http_client`, and use a tasks file
of their own. The scripted stand-in, `Scripted(calls: list[tuple[str, dict]], together: int = 0)`,
lives in the test file. It makes its calls in order, the last `together` of them at once with
`asyncio.gather`, and stops once `session.done` is set.

---

### Task 1: The tasks and the check that each answer is served

**Files:** create `scripts/finding/tasks.yaml`, `scripts/measure_finding.py`,
`tests/test_measure_finding.py`.

**Interfaces:**
- Produces: `TASKS: Path` (`scripts/finding/tasks.yaml`);
  `@dataclass(frozen=True) class Task: id: str; text: str; answers: tuple[str, ...]`;
  `load_tasks(path: Path) -> list[Task]`; `async def unserved(url: str, tasks: list[Task]) -> list[str]`.

**Seams:**
- `load_tasks`. Its tests catch a tasks file the measure would misread: a missing `text` or
  `answers`, a duplicate `id`, or an answer that is not a `skill://…/SKILL.md` address. Each is
  a `SystemExit` naming the task.
- `unserved` against `serve_http`. Its tests catch an answer kb does not serve. It returns
  exactly the missing addresses, in the file's order, and nothing for a served one.

- [ ] Write `tasks.yaml` from M1's table: a list of `{id, text, answers}`, in that order, the
  texts word for word and each answer the folder plus `SKILL.md`.
- [ ] Test `test_load_tasks_reads_the_twelve`: `load_tasks(TASKS)` has 12 tasks, three per
  library prefix (`n8n-`, `grafana-`, `penpot-`, `sp-`). `grafana-load` has 3 answers and every
  other task has 1. No text contains its answer's skill name or folder name.
- [ ] Test `test_load_tasks_refuses_a_malformed_file`, parametrised over the three faults above.
- [ ] Test `test_unserved_names_each_missing_answer`: on the fixture catalogue, a tasks file
  with one served answer and one missing returns `[<the missing one>]`.
- [ ] Implement. `unserved` opens one `http_client`-style FastMCP client and calls
  `read_resource` for each answer. A refused read means the answer is missing.
- [ ] Run the task's checks (Global constraints).

### Task 2: What each way hands the model

**Files:** modify `scripts/measure_finding.py`, `tests/test_measure_finding.py`.

**Interfaces:**
- Consumes: `Task`.
- Produces:
  - `WAYS = ("listed", "indexes", "tools")`.
  - `@dataclass(frozen=True) class Tool: name: str; description: str; input_schema: dict`.
  - `READ_TOOL = Tool("read_resource", "Read a resource of the knowledge base by its URI.", {"type": "object", "properties": {"uri": {"type": "string"}}, "required": ["uri"]})`.
  - `@dataclass(frozen=True) class Shown: instructions: str; rows: tuple[tuple[str, str, str], ...]; tools: tuple[Tool, ...]; indexes: dict[str, int]; version: str`.
    `rows` holds the skill rows of `resources/list` (uri, name, description). `tools` holds kb's
    two tools under `Kb-Resources: off`, as a client named `Gemini` is given them (M7). `indexes` maps each library's `_index.md` address to its
    length in characters. `version` is kb's `serverInfo.version`.
  - `async def fetch_shown(url: str) -> Shown`.
  - `BASE_PROMPT: str`, exactly: `You are helping a person with the task in their message. A
    knowledge base of skills is there for you to read through your tools: find the skill that
    fits the task and read its instructions before you answer.`
  - `@dataclass(frozen=True) class Handover: system_prompt: str; prompt: str; tools: tuple[Tool, ...]`.
  - `handover(way: str, task: Task, shown: Shown) -> Handover`.

**Seam:** `fetch_shown` then `handover`, against the fixture catalogue over `serve_http`. Its
tests catch a way that shows the model the wrong thing.

- [ ] Test `test_tools_way_has_kbs_two_tools_and_no_instructions`: the system prompt is
  `BASE_PROMPT` alone. The tools are `list_resources` and `read_resource`, with descriptions and
  schemas equal to what `tools/list` returns under `Kb-Resources: off`, fetched in the test by
  its own client, named `Gemini` as well (M7).
- [ ] Test `test_listed_and_indexes_differ_by_the_list_alone`: both start with `BASE_PROMPT`
  then the `initialize` instructions, and both have `(READ_TOOL,)`. `listed`'s system prompt is
  `indexes`'s plus one M5 line per skill row, in kb's order.
- [ ] Test `test_the_prompt_is_the_task_and_the_base_holds_no_answer`: in every way, `prompt`
  is the task's text. `BASE_PROMPT` contains no answer address and no skill name. In `indexes`
  and `tools`, no answer address appears anywhere in the hand-over.
- [ ] Test `test_shown_measures_each_library_index`: `indexes` has one entry per library of the
  fixture, each the length of that `_index.md` as read.
- [ ] Implement. `fetch_shown` uses two clients: one with no headers (instructions,
  `resources/list`, the index reads) and one with `Kb-Resources: off` and `clientInfo` name
  `Gemini` (`tools/list`, M7). It keeps
  rows whose URI starts `skill://` and ends `/SKILL.md`, and refuses with a `SystemExit` if
  `tools/list` lacks either tool. A connection error propagates, for `main` to report.
- [ ] Run the task's checks.

### Task 3: The runner and its scoring, on the stand-in

**Files:** modify `scripts/measure_finding.py`, `tests/test_measure_finding.py`.

**Interfaces:**
- Consumes: `Task`, `Handover`, `Shown`, `fetch_shown`, `handover`.
- Produces:
  - `CAP = 8`.
  - `@dataclass(frozen=True) class Call: name: str; arguments: dict; refused: bool = False`.
  - `class Session`, built per run by `measure` as
    `Session(send: Callable[[str, dict], Awaitable[tuple[str, bool]]])`, where `send` is the way's
    route to kb. It has `calls: list[Call]`, `done: bool`, and
    `async def call(self, name: str, arguments: dict) -> tuple[str, bool]` (the text, and whether
    it is an error). `call` counts and refuses, so the cap holds for any model.
  - `class Model(Protocol)`: `id: str`, `version: str | None`, and
    `async def run(self, handover: Handover, session: Session) -> None`.
  - `@dataclass class Run: task: str; way: str; repeat: int; calls: list[Call]; read: list[str]; passed: bool; steps: int | None`.
  - `async def measure(url: str, tasks: list[Task], ways: list[str], repeat: int, model: Model, shown: Shown) -> list[Run]`.

**Seam:** `measure` with `Scripted`. Its tests catch wrong scoring, steps and cap.

- [ ] Test `test_reading_the_answer_on_the_second_call_passes_in_two`: `list_resources`, then
  `read_resource` of the answer, in `tools`. `passed` and `steps == 2`.
- [ ] Test `test_never_reading_it_fails_at_the_cap`: ten reads of another skill. Eight calls go
  through, the ninth and tenth are `refused`, `passed` is false, `steps` is None, and
  `session.done` is set by the ninth (Review focus 1).
- [ ] Test `test_calls_made_together_past_the_cap_are_refused`: seven reads, then three with
  `together=3`. Exactly eight reach kb, so `read` holds eight addresses, and two calls are
  `refused` (Review focus 1).
- [ ] Test `test_a_read_kb_refuses_is_an_error_and_the_run_goes_on`: a mistyped address, then
  the answer. The first result is an error carrying kb's message, and the run passes in 2
  (Review focus 2).
- [ ] Test `test_another_file_of_the_skill_does_not_pass`: the answer's `_manifest` read alone
  does not pass (Review focus 3).
- [ ] Test `test_each_task_runs_repeat_times_in_each_way`: two tasks, two ways and `repeat=3`
  make 12 runs, each with its own `Session`.
- [ ] Implement. `read` lists each `read_resource` call's `uri` that reached kb, in order: an
  error result included, a refused call and `list_resources` left out. A run passes on the first
  read of an answer that kb answered without error, and `steps` is that call's place among the
  calls that reached kb. A call in `tools`
  goes to kb's `tools/call` under `Kb-Resources: off`, from a client named `Gemini` (M7).
  `read_resource` in `listed` and
  `indexes` goes to `resources/read`. kb's error text comes back as `(text, True)`.
- [ ] Run the task's checks.

### Task 4: The Claude Agent SDK model

**Files:** modify `scripts/measure_finding.py`, `pyproject.toml`, `tests/test_packaging.py`,
`tests/test_measure_finding.py`.

**Interfaces:**
- Consumes: `Model`, `Session`, `Handover`, `Tool`, `CAP`.
- Produces: `DEFAULT_MODEL = "claude-haiku-5-5"`; `class NoSignIn(Exception)`;
  `sdk_options(handover: Handover, model: str) -> dict`, the keyword arguments for
  `ClaudeAgentOptions` other than `mcp_servers`; `class ClaudeModel` implementing `Model`, built
  as `ClaudeModel(model: str)`.

**Seams:**
- `sdk_options`. Its test catches a run that lets anything of the machine's Claude Code in.
- Importing the script. Its test catches an SDK import at module level.

- [ ] Test `test_sdk_options_hand_over_the_way_alone`, for each way:
  - `tools == []`, `setting_sources == []`, `skills == []`, `strict_mcp_config is True`.
  - `system_prompt == handover.system_prompt`, `model == model`.
  - `allowed_tools == ["mcp__kb__" + t.name for t in handover.tools]`.
  - No other key is present.
- [ ] Test `test_importing_the_script_does_not_import_the_sdk`: a subprocess sets
  `sys.modules["claude_agent_sdk"] = None`, puts `scripts/` on the path and imports
  `measure_finding` without error.
- [ ] Implement `ClaudeModel`. It imports `claude_agent_sdk` inside `run`. Each tool of the
  hand-over becomes an `@tool(name, description, input_schema)` whose handler awaits
  `session.call` and returns its text, with `is_error` set from it. They are served by
  `create_sdk_mcp_server("kb", …)`. `query(prompt=handover.prompt,
  options=ClaudeAgentOptions(**sdk_options(...), mcp_servers={"kb": server}))` runs until its
  messages end or `session.done`. `version` is `claude_agent_sdk.__version__`.
  - It raises `NoSignIn` when the SDK reports an authentication failure. Find out how 0.2.205
    surfaces one (an assistant message's error, or the CLI's exit) and handle that alone. Never
    look for a credential.
- [ ] Add `measure = ["claude-agent-sdk>=0.2.205,<0.3"]` to `pyproject.toml`'s extras, with a
  comment: the finding measure's model, never in the image or CI. In
  `test_telemetry_is_the_one_runtime_extra_and_the_image_asks_for_it`, the extras set becomes
  `{"build", "measure", "test", "telemetry"}`, and its docstring names `[measure]` as tooling.
- [ ] Run the task's checks and the whole `pytest`.

### Task 5: The command, the report and `--json`

**Files:** modify `scripts/measure_finding.py`, `tests/test_measure_finding.py`.

**Interfaces:**
- Consumes: everything above.
- Produces: `main(argv: list[str] | None = None, model: Model | None = None) -> int`. The
  options:
  - `--url`, kb's MCP URL.
  - `--config`, default `examples/config.yaml`, used when `--url` is absent.
  - `--tasks`, default `TASKS`.
  - `--task` and `--way`, each repeatable.
  - `--repeat`, default 3.
  - `--model`, default `DEFAULT_MODEL`.
  - `--json FILE`.

  `model=None` means `ClaudeModel(args.model)`. Exit 0 after a measure; 2 on a refusal or with
  no sign-in.

**Seam:** `main`, with `Scripted` and `--url` from `serve_http`. Its tests catch what a person
reads and what the record holds. One test also uses `--config` on a `file://` fixture config.

- [ ] Test `test_the_first_line_is_the_count_and_the_model`: with `--task a --way tools
  --repeat 2`, the first line of stdout is exactly `2 runs: 1 tasks × 1 ways × 2 repeats, model
  <id>`. It is printed once the options are checked, before kb is reached or started.
- [ ] Test `test_an_unserved_answer_stops_before_any_call`: exit 2, the missing address on
  stderr, and the stand-in never called.
- [ ] Test `test_an_unknown_task_or_way_stops_naming_the_known`: exit 2 before kb is reached,
  listing the known ids or ways (Review focus 4).
- [ ] Test `test_a_url_nothing_answers_on_stops_cleanly`: exit 2, a one-line message naming
  the URL, and no traceback (Review focus 5).
- [ ] Test `test_no_sign_in_stops_and_says_so`: a stand-in raising `NoSignIn` gives exit 2, a
  message saying the machine has no Claude sign-in, and no `--json` file.
- [ ] Test `test_the_report_and_the_record`:
  - stdout has, for each way, `<way>: <passed>/<runs> passed, median <n> steps`.
  - each way's line is followed by the lengths in characters of what that way shows: the
    instructions in `listed` and `indexes`, the list in `listed`, and the two tools' descriptions
    in `tools`. Each `_index.md`'s length is printed once, since every way reads the same one.
  - for each run, stdout has its task, way, repeat and addresses read, in order.
  - the `--json` file holds `model`, `kubed_mcp_version` (M7), `sdk_version`, `kb_version`,
    `commit`, `repeat`, `ways`,
    `lengths` and `runs`. `lengths` is `{"instructions": n, "list": n, "tools": n, "indexes":
    {<_index.md address>: n}}`. Each run has `task`, `way`, `repeat`, `calls` (`name`,
    `arguments`, `refused`), `read`, `passed` and `steps`.
- [ ] Test `test_config_starts_kb_and_stops_it`: the test writes the fixture's config as YAML
  to `tmp_path / "config.yaml"`. `--config` on it measures the fixture, and the server process is
  gone after.
- [ ] Implement, in this order: check `--task` and `--way` against the tasks file and `WAYS`;
  print the count; reach kb, by `--url` or by starting it; `fetch_shown`, where a connection
  error exits 2 naming the URL; `unserved`; then `measure`.
  - Without `--url`, start `sys.executable -m kubed.mcp_kb --config-file <config> --cache-dir
    <tempdir> --transport http --host 127.0.0.1 --port <free>`. Wait up to 300 s for
    `http://127.0.0.1:<port>/health`, since a cold start fetches four repositories, measure
    `http://127.0.0.1:<port>/mcp`, and stop the process in a `finally`. The flags are the ones
    *Live checks* in `CONTRIBUTING.md` starts kb with.
  - `commit` is `git rev-parse HEAD` of this checkout, or null outside one. `kb_version` is
    `Shown.version`.
  - The median is `statistics.median` of the passed runs' steps, `-` when none passed.
- [ ] Run the task's checks.

### Task 6: The docs

**Files:** modify `CONTRIBUTING.md`, `AGENTS.md`.

**Seam:** none. No code changes, and no test reads these two files' text.

- [ ] `CONTRIBUTING.md`: a section **Measuring how a chat finds a skill**, after *Live checks*.
  It says:
  - It is not CI, and why (D2).
  - Install with `pip install -e '.[measure]'`. The SDK uses the machine's Claude sign-in, a
    subscription's or a key's, and the measure stops without one.
  - `python scripts/measure_finding.py` with its options, and that `--url` is kb's own URL.
  - The cost: the count it prints first, each run up to 8 calls, on a shared allowance.
  - The three ways (D3). In `tools` the measure names its client as Gemini on the web does
    (M7), so the tools reach the model as Gemini's would, under `mcp__kb__<name>`.
  - How to read the numbers, and D6's thresholds. Before and after compare only with the same
    model and repeats (D8).
  - Where the baseline lives.
- [ ] `AGENTS.md`: the layout row for `scripts/` adds `measure_finding.py`, the finding
  measure, and `finding/`, its tasks and baseline.
- [ ] Run `ruff check .` and `ruff format --check .`, and open each link the section adds.

### Task 7: The baseline

**Files:** create `scripts/finding/baseline.json` (when a sign-in is there);
modify `tests/test_measure_finding.py`.

**Seam:** the committed record. Its test catches a baseline that cannot be compared: another
model, other repeats, or a narrowed run.

- [ ] Test `test_the_baseline_is_a_whole_run`, skipped while the file is absent. It checks:
  - `model == DEFAULT_MODEL` and `repeat == 3`.
  - `ways` are all three, and the runs hold each (task of `TASKS`, way, repeat) exactly once.
- [ ] Check whether #213 has merged into `issue-215` (`git log origin/issue-215`), and merge
  `origin/issue-215` first if it has.
- [ ] With a sign-in, run `python scripts/measure_finding.py --json scripts/finding/baseline.json`
  and keep its printed report for the pull request's body. Say there whether it ran after #213
  or before.
  - With none, don't look for one. Leave the file out, and the notes say that Dr K runs the
    measure and commits `baseline.json` on `issue-215` (D8).
- [ ] Run the task's checks and the whole `pytest`.
