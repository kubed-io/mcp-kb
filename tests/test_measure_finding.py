"""scripts/measure_finding.py: the tasks, what each way shows, the runs and the command."""

import asyncio
import json
import re
import socket
import subprocess
import sys
from pathlib import Path

import pytest
import yaml
from fastmcp import Client
from fastmcp.client.transports import StreamableHttpTransport
from kubed.mcp.protocol import types

from kubed.mcp_kb import KnowledgeBase
from kubed.mcp_kb.config import Config
from tests.conftest import http_client, serve_http

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "scripts"))
import measure_finding

pytestmark = pytest.mark.unit


def _skill(root: Path, name: str) -> None:
    folder = root / "skills" / name
    folder.mkdir(parents=True)
    (folder / "SKILL.md").write_text(
        f"---\nname: {name}\ndescription: The {name} skill.\n---\n\n# {name}\n"
    )


def _plugin(base: Path, name: str, skills: list[str]) -> dict:
    root = base / name
    (root / ".claude-plugin").mkdir(parents=True)
    (root / ".claude-plugin" / "plugin.json").write_text(f'{{"name": "{name}"}}')
    for skill in skills:
        _skill(root, skill)
    return {"name": name, "source": f"file://{root}"}


@pytest.fixture(scope="module")
def kb_config(tmp_path_factory):
    """Two libraries: ``fruit`` of two plugins and ``tools`` of one.

    The apple ships ``references/big.txt``, one char longer than Claude Code is told to
    show a tool result whole.
    """
    base = tmp_path_factory.mktemp("plugins")
    orchard = _plugin(base, "orchard", ["apple", "pear"])
    references = base / "orchard" / "skills" / "apple" / "references"
    references.mkdir()
    (references / "big.txt").write_text("x" * 500_001)
    return {
        "plugins": [
            orchard,
            _plugin(base, "grove", ["fig"]),
            _plugin(base, "shed", ["spade", "rake"]),
        ],
        "libraries": [
            {"name": "fruit", "plugins": ["orchard", "grove"]},
            {"name": "tools", "plugins": ["shed"]},
        ],
    }


@pytest.fixture(scope="module")
def kb_url(tmp_path_factory, kb_config):
    config = Config.model_validate(kb_config)
    kb = KnowledgeBase(config, tmp_path_factory.mktemp("cache"))
    with serve_http(kb) as url:
        yield url


def _tasks_file(tmp_path: Path, tasks: list[dict]) -> Path:
    path = tmp_path / "tasks.yaml"
    path.write_text(yaml.safe_dump(tasks))
    return path


def test_load_tasks_reads_the_twelve():
    tasks = measure_finding.load_tasks(measure_finding.TASKS)
    assert len(tasks) == 12
    for prefix in ("n8n-", "grafana-", "penpot-", "sp-"):
        assert len([t for t in tasks if t.id.startswith(prefix)]) == 3
    by_id = {t.id: t for t in tasks}
    assert len(by_id["grafana-load"].answers) == 3
    assert [t.id for t in tasks if len(t.answers) != 1] == ["grafana-load"]
    for task in tasks:
        for answer in task.answers:
            folder = answer.removesuffix("/SKILL.md").rstrip("/").rsplit("/", 1)[-1]
            assert folder not in task.text


_GOOD = {"id": "good", "text": "Find it.", "answers": ["skill://a/b/SKILL.md"]}


@pytest.mark.parametrize(
    ("tasks", "named"),
    [
        ([{"id": "no-text", "answers": ["skill://a/b/SKILL.md"]}], "no-text"),
        ([{"id": "no-answers", "text": "Find it."}], "no-answers"),
        ([{**_GOOD, "id": "bare", "answers": "skill://a/b/SKILL.md"}], "bare"),
        ([_GOOD, _GOOD], "good"),
        ([{**_GOOD, "id": "folder", "answers": ["skill://a/b/"]}], "folder"),
    ],
    ids=["no-text", "no-answers", "bare-answers", "duplicate-id", "not-a-skill"],
)
def test_load_tasks_refuses_a_malformed_file(tmp_path, tasks, named):
    with pytest.raises(SystemExit, match=named):
        measure_finding.load_tasks(_tasks_file(tmp_path, tasks))


async def test_unserved_names_each_missing_answer(tmp_path, kb_url):
    tasks = measure_finding.load_tasks(
        _tasks_file(
            tmp_path,
            [
                {
                    "id": "t1",
                    "text": "Find it.",
                    "answers": [
                        "skill://fruit/orchard/apple/SKILL.md",
                        "skill://fruit/orchard/ghost/SKILL.md",
                    ],
                },
                {
                    "id": "t2",
                    "text": "Find it.",
                    "answers": [
                        "skill://tools/grove/fig/SKILL.md",
                        "skill://fruit/grove/fig/SKILL.md",
                        "skill://tools/shed/rake/SKILL.md",
                    ],
                },
            ],
        )
    )
    assert await measure_finding.unserved(kb_url, tasks) == [
        "skill://fruit/orchard/ghost/SKILL.md",
        "skill://tools/grove/fig/SKILL.md",
    ]


_FIXTURE_LINES = [
    "skill://fruit/orchard/apple/SKILL.md: fruit/orchard/apple/SKILL.md — The apple skill.",
    "skill://fruit/orchard/pear/SKILL.md: fruit/orchard/pear/SKILL.md — The pear skill.",
    "skill://fruit/grove/fig/SKILL.md: fruit/grove/fig/SKILL.md — The fig skill.",
    "skill://tools/shed/rake/SKILL.md: tools/shed/rake/SKILL.md — The rake skill.",
    "skill://tools/shed/spade/SKILL.md: tools/shed/spade/SKILL.md — The spade skill.",
]


def _task(text: str = "Find the skill for pears.") -> "measure_finding.Task":
    return measure_finding.Task("t", text, ("skill://fruit/orchard/pear/SKILL.md",))


async def test_tools_way_has_kbs_two_tools_and_no_instructions(kb_url):
    shown = await measure_finding.fetch_shown(kb_url)
    handover = measure_finding.handover("tools", _task(), shown)
    async with Client(
        StreamableHttpTransport(kb_url, headers={"Kb-Resources": "off"}),
        client_info=types.Implementation(name="Gemini", version="0"),
    ) as client:
        listed = await client.list_tools()
    assert handover.system_prompt == measure_finding.BASE_PROMPT
    assert [t.name for t in handover.tools] == ["list_resources", "read_resource"]
    assert handover.tools == tuple(
        measure_finding.Tool(t.name, t.description, t.input_schema) for t in listed
    )


async def test_listed_and_indexes_differ_by_the_list_alone(kb_url):
    shown = await measure_finding.fetch_shown(kb_url)
    listed = measure_finding.handover("listed", _task(), shown)
    indexes = measure_finding.handover("indexes", _task(), shown)
    async with http_client(kb_url) as plain:
        assert shown.instructions == plain.instructions
    head = measure_finding.BASE_PROMPT + "\n\n" + shown.instructions
    assert indexes.system_prompt == head
    assert listed.system_prompt == head + "\n\n" + "\n".join(_FIXTURE_LINES)
    assert listed.tools == indexes.tools == (measure_finding.READ_TOOL,)


async def test_the_prompt_is_the_task_and_the_base_holds_no_answer(kb_url):
    shown = await measure_finding.fetch_shown(kb_url)
    pear = _task()
    fig = measure_finding.Task("f", "Find figs.", ("skill://fruit/grove/fig/SKILL.md",))
    assert "pear" not in measure_finding.BASE_PROMPT
    assert "skill://" not in measure_finding.BASE_PROMPT
    for way in measure_finding.WAYS:
        one = measure_finding.handover(way, pear, shown)
        other = measure_finding.handover(way, fig, shown)
        assert (one.prompt, other.prompt) == (pear.text, fig.text)
        assert (one.system_prompt, one.tools) == (other.system_prompt, other.tools)


class Scripted:
    """The plan's stand-in for a model: makes its calls, the last ``together`` at once."""

    id = "scripted"
    version = None

    def __init__(self, calls, together=0):
        self.calls = calls
        self.together = together
        self.sessions = []
        self.results = []

    async def _call(self, session, name, arguments):
        self.results.append(await session.call(name, arguments))

    async def run(self, handover, session):
        self.sessions.append(session)
        split = len(self.calls) - self.together
        for name, arguments in self.calls[:split]:
            if session.done:
                return
            await self._call(session, name, arguments)
        if not session.done:
            await asyncio.gather(
                *(self._call(session, n, a) for n, a in self.calls[split:])
            )


_APPLE = "skill://fruit/orchard/apple/SKILL.md"
_PEAR = "skill://fruit/orchard/pear/SKILL.md"


def _read(uri):
    return ("read_resource", {"uri": uri})


async def _measure(kb_url, model, ways=("tools",), repeat=1, tasks=None):
    shown = await measure_finding.fetch_shown(kb_url)
    tasks = tasks or [measure_finding.Task("t", "Find apples.", (_APPLE,))]
    return await measure_finding.measure(
        kb_url, tasks, list(ways), repeat, model, shown
    )


async def test_reading_the_answer_on_the_second_call_passes_in_two(kb_url):
    model = Scripted([("list_resources", {}), _read(_APPLE)])
    [run] = await _measure(kb_url, model)
    assert run.passed
    assert run.steps == 2
    assert run.read == [_APPLE]


async def test_never_reading_it_fails_at_the_cap(kb_url):
    model = Scripted([_read(_PEAR)] * 10)
    [run] = await _measure(kb_url, model, ways=("listed",))
    # The ninth is refused and ends the session, so the tenth is never made.
    assert [c.refused for c in run.calls] == [False] * 8 + [True]
    assert model.results[8] == (
        "The cap of 8 calls is reached; no more calls are made.",
        True,
    )
    assert run.read == [_PEAR] * 8
    assert not run.passed
    assert run.steps is None
    assert model.sessions[0].done


async def test_calls_made_together_past_the_cap_are_refused(kb_url):
    model = Scripted([_read(_PEAR)] * 10, together=3)
    [run] = await _measure(kb_url, model, ways=("indexes",))
    assert run.read == [_PEAR] * 8
    assert [c.refused for c in run.calls].count(True) == 2


@pytest.mark.parametrize("way", ["tools", "indexes"])
@pytest.mark.parametrize(
    "mistyped",
    ["skill://fruit/orchard/aple/SKILL.md", "fruit/orchard/apple/SKILL.md"],
    ids=["misspelt-skill", "no-scheme"],
)
async def test_a_read_kb_refuses_is_an_error_and_the_run_goes_on(kb_url, way, mistyped):
    model = Scripted([_read(mistyped), _read(_APPLE)])
    [run] = await _measure(kb_url, model, ways=(way,))
    assert run.read == [mistyped, _APPLE]
    assert run.passed
    assert run.steps == 2
    text, is_error = model.results[0]
    assert is_error
    assert mistyped in text
    assert model.results[1][1] is False


async def test_another_file_of_the_skill_does_not_pass(kb_url):
    manifest = "skill://fruit/orchard/apple/_manifest"
    model = Scripted([_read(manifest)])
    [run] = await _measure(kb_url, model)
    assert run.read == [manifest]
    assert model.results[0][1] is False
    assert not run.passed
    assert run.steps is None


async def test_each_task_runs_repeat_times_in_each_way(kb_url):
    tasks = [
        measure_finding.Task("a", "Find apples.", (_APPLE,)),
        measure_finding.Task("b", "Find pears.", (_PEAR,)),
    ]
    model = Scripted([_read(_APPLE)])
    runs = await _measure(
        kb_url, model, ways=("listed", "tools"), repeat=3, tasks=tasks
    )
    assert len(runs) == 12
    assert len({id(s) for s in model.sessions}) == 12
    assert [(r.task, r.way, r.repeat) for r in runs][:4] == [
        ("a", "listed", 1),
        ("a", "listed", 2),
        ("a", "listed", 3),
        ("a", "tools", 1),
    ]
    assert [r.passed for r in runs] == [True] * 3 + [True] * 3 + [False] * 6


_SHOWN = measure_finding.Shown(
    instructions="[fruit]\nSkills: skill://fruit/_index.md",
    rows=(("skill://fruit/orchard/apple/SKILL.md", "apple", "The apple skill."),),
    tools=(
        measure_finding.Tool("list_resources", "List them.", {"type": "object"}),
        measure_finding.Tool("read_resource", "Read one.", {"type": "object"}),
    ),
    indexes={"skill://fruit/_index.md": 40},
    version="1.0.0",
)
_BASE = measure_finding.BASE_PROMPT + "\n\n[fruit]\nSkills: skill://fruit/_index.md"


@pytest.mark.parametrize(
    ("way", "system_prompt", "allowed_tools"),
    [
        (
            "listed",
            _BASE
            + "\n\nskill://fruit/orchard/apple/SKILL.md: apple — The apple skill.",
            ["mcp__kb__read_resource"],
        ),
        ("indexes", _BASE, ["mcp__kb__read_resource"]),
        (
            "tools",
            measure_finding.BASE_PROMPT,
            ["mcp__kb__list_resources", "mcp__kb__read_resource"],
        ),
    ],
    ids=["listed", "indexes", "tools"],
)
def test_sdk_options_hand_over_the_way_alone(way, system_prompt, allowed_tools):
    handover = measure_finding.handover(way, _task(), _SHOWN)
    assert measure_finding.sdk_options(handover, "claude-haiku-5-5") == {
        "tools": [],
        "setting_sources": [],
        "skills": [],
        "strict_mcp_config": True,
        "system_prompt": system_prompt,
        "model": "claude-haiku-5-5",
        "allowed_tools": allowed_tools,
    }


def test_each_tool_handed_to_the_sdk_keeps_its_result_whole():
    # CI has no SDK: the stand-in takes what 0.2.205's tool() and ToolAnnotations take.
    handed = []

    class Sdk:
        @staticmethod
        def ToolAnnotations(**hints):
            return hints

        @staticmethod
        def tool(name, description, input_schema, annotations=None):
            handed.append((name, annotations))
            return lambda handler: handler

    measure_finding.sdk_tools(Sdk, _SHOWN.tools, measure_finding.Session(None))
    assert handed == [
        ("list_resources", {"maxResultSizeChars": 500_000}),
        ("read_resource", {"maxResultSizeChars": 500_000}),
    ]


def test_importing_the_script_does_not_import_the_sdk():
    scripts = Path(__file__).resolve().parent.parent / "scripts"
    code = (
        "import sys\n"
        "sys.modules['claude_agent_sdk'] = None\n"
        f"sys.path.insert(0, {str(scripts)!r})\n"
        "import measure_finding\n"
    )
    done = subprocess.run(
        [sys.executable, "-c", code], capture_output=True, text=True, check=False
    )
    assert done.returncode == 0, done.stderr


_AB = [
    {"id": "a", "text": "Find apples.", "answers": [_APPLE]},
    {"id": "b", "text": "Find pears.", "answers": [_PEAR]},
]


def _closed_url() -> str:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        port = s.getsockname()[1]
    return f"http://127.0.0.1:{port}/mcp"


def _main(tmp_path, *argv, model=None, tasks=_AB):
    """``main`` on a tasks file of ``tasks``, with a stand-in that reads the apple."""
    return measure_finding.main(
        ["--tasks", str(_tasks_file(tmp_path, tasks)), *argv],
        model=model or Scripted([_read(_APPLE)]),
    )


def test_the_first_line_is_the_count_and_the_model(tmp_path, capsys):
    argv = ["--url", _closed_url(), "--task", "a", "--way", "tools", "--repeat", "2"]
    assert _main(tmp_path, *argv) == 2
    assert capsys.readouterr().out == (
        "2 runs: 1 tasks × 1 ways × 2 repeats, model scripted\n"  # noqa: RUF001
    )


def test_an_unserved_answer_stops_before_any_call(tmp_path, kb_url, capsys):
    ghost = "skill://fruit/orchard/ghost/SKILL.md"
    model = Scripted([_read(_APPLE)])
    tasks = [{"id": "a", "text": "Find it.", "answers": [_APPLE, ghost]}]
    assert _main(tmp_path, "--url", kb_url, model=model, tasks=tasks) == 2
    assert capsys.readouterr().err == f"kb at {kb_url} does not serve {ghost}\n"
    assert model.sessions == []


@pytest.mark.parametrize(
    ("option", "refusal"),
    [
        ("--task", "unknown task zz; the tasks are a, b\n"),
        ("--way", "unknown way zz; the ways are listed, indexes, tools\n"),
    ],
    ids=["task", "way"],
)
def test_an_unknown_task_or_way_stops_naming_the_known(
    tmp_path, capsys, option, refusal
):
    assert _main(tmp_path, "--url", _closed_url(), option, "zz") == 2
    assert capsys.readouterr() == ("", refusal)


@pytest.mark.parametrize(
    ("where", "said"),
    [("closed", "nothing answers at {}: "), ("wrong-path", "kb at {} did not answer")],
    ids=["closed-port", "wrong-path"],
)
def test_a_url_nothing_answers_on_stops_cleanly(tmp_path, kb_url, capsys, where, said):
    url = _closed_url() if where == "closed" else kb_url.removesuffix("/mcp") + "/nope"
    assert _main(tmp_path, "--url", url) == 2
    [line] = capsys.readouterr().err.splitlines()
    assert line.startswith(said.format(url))


def test_no_sign_in_stops_and_says_so(tmp_path, kb_url, capsys):
    class SignedOut(Scripted):
        async def run(self, handover, session):
            raise measure_finding.NoSignIn("Claude Code is not signed in")

    record = tmp_path / "record.json"
    argv = ["--url", kb_url, "--json", str(record)]
    assert _main(tmp_path, *argv, model=SignedOut([])) == 2
    assert "this machine has no Claude sign-in" in capsys.readouterr().err
    assert not record.exists()


def test_a_result_too_long_to_show_whole_stops_the_measure(tmp_path, kb_url, capsys):
    big = "skill://fruit/orchard/apple/references/big.txt"
    model = Scripted([_read(big), _read(_APPLE)])
    record = tmp_path / "record.json"
    argv = ["--url", kb_url, "--way", "listed", "--json", str(record)]
    assert _main(tmp_path, *argv, model=model) == 2
    assert capsys.readouterr().err.splitlines()[-1] == (
        f"read_resource {big} returned 500001 chars, past the 500000 a model is shown "
        "whole; the run says nothing about finding, so no record is written"
    )
    assert len(model.sessions[0].calls) == 1
    assert not record.exists()


async def _served(url):
    """kb's text the measure does not own, read by a client of the test's own."""
    async with http_client(url) as plain:
        instructions = len(plain.instructions)
        indexes = {
            a: len((await plain.read_resource(a))[0].text)
            for a in ("skill://fruit/_index.md", "skill://tools/_index.md")
        }
    async with Client(
        StreamableHttpTransport(url, headers={"Kb-Resources": "off"}),
        client_info=types.Implementation(name="Gemini", version="0"),
    ) as off:
        tools = sum(
            len(t.description)
            for t in await off.list_tools()
            if t.name in ("list_resources", "read_resource")
        )
    return instructions, tools, indexes


def test_the_report_and_the_record(tmp_path, kb_url, capsys):
    instructions, tools, indexes = asyncio.run(_served(kb_url))
    listing = len("\n".join(_FIXTURE_LINES))
    fruit, shed = indexes.values()
    record = tmp_path / "record.json"
    model = Scripted([("list_resources", {}), _read(_APPLE)])
    argv = ["--url", kb_url, "--repeat", "1", "--json", str(record)]
    assert _main(tmp_path, *argv, model=model) == 0
    assert capsys.readouterr().out.splitlines() == [
        "6 runs: 2 tasks × 3 ways × 1 repeats, model scripted",  # noqa: RUF001
        "listed: 1/2 passed, median 2 steps",
        f"  instructions {instructions} chars",
        f"  list {listing} chars",
        "indexes: 1/2 passed, median 2 steps",
        f"  instructions {instructions} chars",
        "tools: 1/2 passed, median 2 steps",
        f"  tools {tools} chars",
        "library indexes:",
        f"  skill://fruit/_index.md {fruit} chars",
        f"  skill://tools/_index.md {shed} chars",
        "runs:",
        f"  a listed #1: passed in 2: {_APPLE}",
        f"  a indexes #1: passed in 2: {_APPLE}",
        f"  a tools #1: passed in 2: {_APPLE}",
        f"  b listed #1: failed: {_APPLE}",
        f"  b indexes #1: failed: {_APPLE}",
        f"  b tools #1: failed: {_APPLE}",
    ]
    data = json.loads(record.read_text())
    assert isinstance(data.pop("kb_version"), str)
    assert isinstance(data.pop("commit"), str | None)
    runs = data.pop("runs")
    assert data == {
        "model": "scripted",
        "kubed_mcp_version": None,
        "sdk_version": None,
        "repeat": 1,
        "ways": ["listed", "indexes", "tools"],
        "lengths": {
            "instructions": instructions,
            "list": listing,
            "tools": tools,
            "indexes": indexes,
        },
    }
    assert runs[0] == {
        "task": "a",
        "way": "listed",
        "repeat": 1,
        "calls": [
            {"name": "list_resources", "arguments": {}, "refused": False},
            {"name": "read_resource", "arguments": {"uri": _APPLE}, "refused": False},
        ],
        "read": [_APPLE],
        "passed": True,
        "steps": 2,
    }
    assert [(r["task"], r["way"], r["passed"]) for r in runs[1:]] == [
        ("a", "indexes", True),
        ("a", "tools", True),
        ("b", "listed", False),
        ("b", "indexes", False),
        ("b", "tools", False),
    ]


def test_config_starts_kb_and_stops_it(tmp_path, kb_config, capsys):
    config = tmp_path / "config.yaml"
    config.write_text(yaml.safe_dump(kb_config))
    record = tmp_path / "record.json"
    argv = ["--config", str(config), "--task", "b", "--way", "tools", "--repeat", "1"]
    argv += ["--json", str(record)]
    code = _main(tmp_path, *argv)
    out, err = capsys.readouterr()
    assert code == 0, err
    assert "tools: 0/1 passed, median - steps" in out.splitlines()
    assert isinstance(json.loads(record.read_text())["kubed_mcp_version"], str)
    port = int(re.search(r"started kb at http://127\.0\.0\.1:(\d+)/mcp", err)[1])
    with pytest.raises(ConnectionRefusedError):
        socket.create_connection(("127.0.0.1", port), timeout=1)


def test_the_baseline_is_a_whole_run():
    baseline = measure_finding.TASKS.parent / "baseline.json"
    if not baseline.exists():
        pytest.skip("baseline.json is committed by whoever runs the measure")
    record = json.loads(baseline.read_text())
    assert record["model"] == measure_finding.DEFAULT_MODEL
    assert record["repeat"] == 3
    assert sorted(record["ways"]) == sorted(measure_finding.WAYS)
    expected = sorted(
        (task.id, way, n)
        for task in measure_finding.load_tasks(measure_finding.TASKS)
        for way in measure_finding.WAYS
        for n in range(1, 4)
    )
    got = sorted((r["task"], r["way"], r["repeat"]) for r in record["runs"])
    assert got == expected
