"""Measure how a model finds a skill in kb.

Each task in ``scripts/finding/tasks.yaml`` is a plain request and the ``SKILL.md``
files that answer it. The script checks that kb serves every answer, runs a model
on each task in each way, and scores each run: passed when it reads an answer, and
in how many calls. It prints a report and, with ``--json``, writes the record. It
talks to kb's own MCP URL (never a gateway's):

    python scripts/measure_finding.py --url http://127.0.0.1:8000/mcp

Without ``--url`` it starts kb on ``--config`` (``examples/config.yaml``) and stops
it after. ``--task`` and ``--way`` (each repeatable) pick what runs, ``--repeat``
how often, ``--model`` the Claude, and ``--json FILE`` keeps the record.

The ways are ``listed``, ``indexes`` and ``tools``. In ``tools`` the client names
itself ``Gemini`` (``GEMINI``) under ``Kb-Resources: off``; the other two keep
FastMCP's default name.
"""

from __future__ import annotations

import argparse
import asyncio
import contextlib
import importlib.metadata
import json
import os
import re
import socket
import statistics
import subprocess
import sys
import tempfile
import time
import urllib.request
from collections.abc import Awaitable, Callable, Iterator, Sequence
from dataclasses import asdict, dataclass
from functools import partial
from pathlib import Path
from typing import Protocol

import yaml
from fastmcp import Client
from fastmcp.client.transports import StreamableHttpTransport
from kubed.mcp.protocol import MCPError, types

_HERE = Path(__file__).resolve().parent
TASKS = _HERE / "finding" / "tasks.yaml"
ANSWER = re.compile(r"skill://.+/SKILL\.md")

WAYS = ("listed", "indexes", "tools")
# In ``tools`` the client names itself as Gemini on the web does (M7).
GEMINI = types.Implementation(name="Gemini", version="0")
BASE_PROMPT = (
    "You are helping a person with the task in their message. A knowledge base of "
    "skills is there for you to read through your tools: find the skill that fits "
    "the task and read its instructions before you answer."
)
KB_TOOLS = ("list_resources", "read_resource")
PART_SEPARATOR = "\n\n"


@dataclass(frozen=True)
class Task:
    id: str
    text: str
    answers: tuple[str, ...]


def load_tasks(path: Path) -> list[Task]:
    """The tasks in ``path``, in order; ``SystemExit`` naming a task that is misread."""
    tasks: list[Task] = []
    rows = yaml.safe_load(path.read_text())
    if not isinstance(rows, list):
        raise SystemExit(f"{path.name}: expected a list of tasks")
    for n, row in enumerate(rows, 1):
        if not isinstance(row, dict):
            raise SystemExit(f"{path.name}: task #{n} is not a mapping")
        name = row.get("id") or f"#{n}"
        if any(t.id == name for t in tasks):
            raise SystemExit(f"{path.name}: task {name} is listed twice")
        for key in ("text", "answers"):
            if not row.get(key):
                raise SystemExit(f"{path.name}: task {name} has no {key}")
        if not isinstance(row["answers"], list):
            raise SystemExit(f"{path.name}: task {name}: answers is not a list")
        for answer in row["answers"]:
            if not ANSWER.fullmatch(answer):
                raise SystemExit(
                    f"{path.name}: task {name}: {answer} is not a skill://…/SKILL.md"
                )
        tasks.append(Task(name, row["text"], tuple(row["answers"])))
    return tasks


async def unserved(url: str, tasks: list[Task]) -> list[str]:
    """The answers kb at ``url`` refuses to read, in the tasks' order."""
    missing: list[str] = []
    async with Client(StreamableHttpTransport(url)) as client:
        for task in tasks:
            for answer in task.answers:
                try:
                    await client.read_resource(answer)
                except MCPError:
                    missing.append(answer)
    return missing


@dataclass(frozen=True)
class Tool:
    name: str
    description: str
    input_schema: dict


READ_TOOL = Tool(
    "read_resource",
    "Read a resource of the knowledge base by its URI.",
    {"type": "object", "properties": {"uri": {"type": "string"}}, "required": ["uri"]},
)


@dataclass(frozen=True)
class Shown:
    instructions: str
    rows: tuple[tuple[str, str, str], ...]
    tools: tuple[Tool, ...]
    indexes: dict[str, int]
    version: str


def _libraries(rows: Sequence[tuple[str, str, str]]) -> list[str]:
    """The first segment of each skill row's address, in order of first appearance."""
    seen: dict[str, None] = {}
    for uri, _, _ in rows:
        seen.setdefault(uri.removeprefix("skill://").split("/", 1)[0])
    return list(seen)


async def fetch_shown(url: str) -> Shown:
    """What kb at ``url`` shows a client: instructions, skill rows, tools, indexes."""
    async with Client(StreamableHttpTransport(url)) as client:
        instructions = client.instructions or ""
        version = client.server_info.version
        rows = tuple(
            (str(r.uri), r.name, r.description or "")
            for r in await client.list_resources()
            if str(r.uri).startswith("skill://") and str(r.uri).endswith("/SKILL.md")
        )
        indexes: dict[str, int] = {}
        for library in _libraries(rows):
            address = f"skill://{library}/_index.md"
            indexes[address] = len((await client.read_resource(address))[0].text)
    async with Client(
        StreamableHttpTransport(url, headers={"Kb-Resources": "off"}),
        client_info=GEMINI,
    ) as client:
        listed = {t.name: t for t in await client.list_tools()}
    for name in KB_TOOLS:
        if name not in listed:
            raise SystemExit(
                f"kb at {url} lists no {name} tool under Kb-Resources: off"
            )
    tools = tuple(
        Tool(name, listed[name].description or "", listed[name].input_schema)
        for name in KB_TOOLS
    )
    return Shown(instructions, rows, tools, indexes, version)


@dataclass(frozen=True)
class Handover:
    system_prompt: str
    prompt: str
    tools: tuple[Tool, ...]


def _line(uri: str, name: str, description: str) -> str:
    return f"{uri}: {name} — {' '.join(description.split())}"


def _listing(shown: Shown) -> str:
    """The list ``listed`` puts after the instructions: one line per skill row."""
    return "\n".join(_line(*row) for row in shown.rows)


def handover(way: str, task: Task, shown: Shown) -> Handover:
    """What the model is given in ``way``: a system prompt, the task's text, tools."""
    if way == "tools":
        return Handover(BASE_PROMPT, task.text, shown.tools)
    parts = [BASE_PROMPT, shown.instructions]
    if way == "listed":
        parts.append(_listing(shown))
    elif way != "indexes":
        raise ValueError(f"unknown way {way!r}")
    return Handover(PART_SEPARATOR.join(parts), task.text, (READ_TOOL,))


CAP = 8
# Past its limit, Claude Code shows a tool result as a file and a 2 KB preview, and no
# way has a tool that opens the file: each tool raises the limit to this, and a longer
# result stops the measure (CONTRIBUTING.md says why).
RESULT_CAP = 500_000
Send = Callable[[str, dict], Awaitable[tuple[str, bool]]]


@dataclass(frozen=True)
class Call:
    name: str
    arguments: dict
    refused: bool = False


class Session:
    """One run's route to kb, and the record of its calls. The cap is kept here."""

    def __init__(self, send: Send):
        self._send = send
        self.calls: list[Call] = []
        self._errors: list[bool] = []
        self.done = False
        self.too_long: str | None = None

    async def call(self, name: str, arguments: dict) -> tuple[str, bool]:
        # Decided and recorded before any await: calls made together cannot pass it.
        if sum(not c.refused for c in self.calls) >= CAP:
            self.done = True
            self.calls.append(Call(name, arguments, refused=True))
            self._errors.append(True)
            return f"The cap of {CAP} calls is reached; no more calls are made.", True
        index = len(self.calls)
        self.calls.append(Call(name, arguments))
        self._errors.append(True)  # an error until send returns
        text, is_error = await self._send(name, arguments)
        self._errors[index] = is_error
        if len(text) > RESULT_CAP and self.too_long is None:
            uri = arguments.get("uri")
            what = f"{name} {uri}" if isinstance(uri, str) else name
            self.too_long = (
                f"{what} returned {len(text)} chars, past the {RESULT_CAP} a model is "
                "shown whole"
            )
            self.done = True
        return text, is_error


class Model(Protocol):
    id: str
    version: str | None

    async def run(self, handover: Handover, session: Session) -> None: ...


DEFAULT_MODEL = "claude-haiku-5-5"
SERVER = "kb"


class NoSignIn(Exception):
    """The Agent SDK reported an authentication failure: there is no sign-in."""


class ModelFailed(Exception):
    """The model answered with an error, so the run says nothing about finding."""


class ResultTooLong(Exception):
    """kb sent a result past ``RESULT_CAP``: the model was shown a preview of it."""


def sdk_tools(sdk, tools: Sequence[Tool], session: Session) -> list:
    """The way's tools as the SDK's, each sending through ``session``."""
    annotations = sdk.ToolAnnotations(maxResultSizeChars=RESULT_CAP)

    def serve(t: Tool):
        async def handler(arguments: dict) -> dict:
            text, is_error = await session.call(t.name, arguments)
            return {
                "content": [{"type": "text", "text": text}],
                "is_error": is_error,
            }

        return sdk.tool(t.name, t.description, t.input_schema, annotations)(handler)

    return [serve(t) for t in tools]


def sdk_options(handover: Handover, model: str) -> dict:
    """``ClaudeAgentOptions``' arguments but ``mcp_servers``: the way's hand-over alone.

    No built-in tool, setting, skill or MCP server of the machine's Claude Code
    reaches the model, and it may call only the tools of the hand-over.
    """
    return {
        "tools": [],
        "setting_sources": [],
        "skills": [],
        "strict_mcp_config": True,
        "system_prompt": handover.system_prompt,
        "model": model,
        "allowed_tools": [f"mcp__{SERVER}__{t.name}" for t in handover.tools],
    }


class ClaudeModel:
    """Claude through the Agent SDK, which is imported by ``run`` alone."""

    def __init__(self, model: str):
        self.id = model
        self.version: str | None = None

    async def run(self, handover: Handover, session: Session) -> None:
        import claude_agent_sdk as sdk

        self.version = sdk.__version__
        server = sdk.create_sdk_mcp_server(
            SERVER, tools=sdk_tools(sdk, handover.tools, session)
        )
        options = sdk.ClaudeAgentOptions(
            **sdk_options(handover, self.id), mcp_servers={SERVER: server}
        )
        tool_uses = 0
        # Leaving the client disconnects it, which stops the CLI before run returns.
        async with sdk.ClaudeSDKClient(options=options) as client:
            await client.query(handover.prompt)
            messages = client.receive_response()
            async with contextlib.aclosing(messages):
                async for message in messages:
                    if isinstance(message, sdk.AssistantMessage):
                        error = getattr(message, "error", None)
                        if error == "authentication_failed":
                            raise NoSignIn("Claude Code is not signed in")
                        if error is not None:
                            raise ModelFailed(error)
                        tool_uses += sum(
                            isinstance(b, sdk.ToolUseBlock) for b in message.content
                        )
                    elif isinstance(message, sdk.ResultMessage) and getattr(
                        message, "is_error", False
                    ):
                        raise ModelFailed(
                            getattr(message, "result", None)
                            or getattr(message, "subtype", None)
                            or "the result is an error"
                        )
                    # A backstop: calls the SDK refuses before the handler never
                    # reach Session.
                    if session.done or tool_uses >= 2 * CAP:
                        break


@dataclass
class Run:
    task: str
    way: str
    repeat: int
    calls: list[Call]
    read: list[str]
    passed: bool
    steps: int | None


def _score(task: Task, session: Session) -> tuple[list[str], bool, int | None]:
    read: list[str] = []
    passed, steps = False, None
    made = [
        (c, e)
        for c, e in zip(session.calls, session._errors, strict=True)
        if not c.refused
    ]
    for place, (call, is_error) in enumerate(made, 1):
        if call.name != "read_resource":
            continue
        uri = call.arguments.get("uri")
        # A model may send no uri, or not a string: kept, as JSON, so read stays text.
        read.append(uri if isinstance(uri, str) else json.dumps(uri))
        if steps is None and not is_error and uri in task.answers:
            passed, steps = True, place
    return read, passed, steps


def _text(result) -> str:
    return "\n".join(getattr(item, "text", "") for item in result.content)


async def _tools_send(client: Client, offered: set[str], name: str, arguments: dict):
    if name not in offered:
        return f"Unknown tool {name!r}.", True
    try:
        result = await client.call_tool(name, arguments, raise_on_error=False)
    except MCPError as error:
        return str(error), True
    return _text(result), bool(result.is_error)


async def _resources_send(client: Client, name: str, arguments: dict):
    if name != "read_resource":
        return f"Unknown tool {name!r}.", True
    try:
        contents = await client.read_resource(arguments.get("uri", ""))
    except (MCPError, ValueError) as error:
        return str(error), True
    return "\n".join(getattr(c, "text", "") for c in contents), False


async def measure(
    url: str,
    tasks: list[Task],
    ways: list[str],
    repeat: int,
    model: Model,
    shown: Shown,
) -> list[Run]:
    """Run ``model`` ``repeat`` times on each task in each way, and score each run."""
    runs: list[Run] = []
    async with (
        Client(StreamableHttpTransport(url)) as plain,
        Client(
            StreamableHttpTransport(url, headers={"Kb-Resources": "off"}),
            client_info=GEMINI,
        ) as off,
    ):
        sends: dict[str, Send] = {}
        for way in ways:
            if way == "tools":
                offered = {t.name for t in shown.tools}
                sends[way] = partial(_tools_send, off, offered)
            else:
                sends[way] = partial(_resources_send, plain)
        for task in tasks:
            for way in ways:
                for repeat_number in range(1, repeat + 1):
                    session = Session(sends[way])
                    await model.run(handover(way, task, shown), session)
                    if session.too_long:
                        raise ResultTooLong(session.too_long)
                    read, passed, steps = _score(task, session)
                    runs.append(
                        Run(
                            task.id,
                            way,
                            repeat_number,
                            session.calls,
                            read,
                            passed,
                            steps,
                        )
                    )
    return runs


class _Refused(Exception):
    """A reason to stop before or during the measure: printed, then exit 2."""


_SHOWS = {
    "listed": ("instructions", "list"),
    "indexes": ("instructions",),
    "tools": ("tools",),
}
_COUNT = "{} runs: {} tasks × {} ways × {} repeats, model {}"  # noqa: RUF001 - a product
_STARTUP_SECONDS = 300
_POLL_SECONDS = 0.2
_LOG_LINES = 20


def _options() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n", 1)[0])
    parser.add_argument("--url", help="kb's own MCP URL; without it, kb is started")
    parser.add_argument(
        "--config",
        type=Path,
        default=_HERE.parent / "examples" / "config.yaml",
        help="the config kb is started on when there is no --url",
    )
    parser.add_argument("--tasks", type=Path, default=TASKS)
    parser.add_argument("--task", action="append", help="a task's id; repeatable")
    parser.add_argument("--way", action="append", help=f"one of {', '.join(WAYS)}")
    parser.add_argument("--repeat", type=int, default=3)
    parser.add_argument("--model", default=DEFAULT_MODEL)
    parser.add_argument("--json", type=Path, metavar="FILE", help="write the record")
    return parser


def _chosen(args: argparse.Namespace) -> tuple[list[Task], list[str]]:
    """The tasks and ways ``--task`` and ``--way`` pick, or every one of each."""
    try:
        tasks = load_tasks(args.tasks)
    except SystemExit as error:
        raise _Refused(str(error)) from None
    except OSError as error:
        raise _Refused(
            f"cannot read the tasks file {args.tasks}: {error.strerror}"
        ) from None
    by_id = {t.id: t for t in tasks}
    for asked, known, kind in (
        (args.task or [], list(by_id), "task"),
        (args.way or [], list(WAYS), "way"),
    ):
        for name in asked:
            if name not in known:
                raise _Refused(
                    f"unknown {kind} {name}; the {kind}s are {', '.join(known)}"
                )
    if args.task:
        tasks = [by_id[name] for name in dict.fromkeys(args.task)]
    return tasks, list(dict.fromkeys(args.way or WAYS))


def _writable(record: Path) -> None:
    """Refuse a ``--json`` path whose folder is missing or cannot be written."""
    folder = record.parent
    if not folder.is_dir() or not os.access(folder, os.W_OK):
        raise _Refused(f"cannot write --json {record}: {folder} is no writable folder")


def _free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def _tail(log: Path) -> str:
    return "\n".join(log.read_text(errors="replace").splitlines()[-_LOG_LINES:])


@contextlib.contextmanager
def _started(config: Path) -> Iterator[str]:
    """kb started on ``config`` in a temporary cache; yields its MCP URL."""
    with tempfile.TemporaryDirectory(prefix="measure-finding-") as tmp:
        port = _free_port()
        log = Path(tmp) / "kb.log"
        with log.open("wb") as out:
            process = subprocess.Popen(
                [
                    sys.executable,
                    "-m",
                    "kubed.mcp_kb",
                    "--config-file",
                    str(config),
                    "--cache-dir",
                    str(Path(tmp) / "cache"),
                    "--transport",
                    "http",
                    "--host",
                    "127.0.0.1",
                    "--port",
                    str(port),
                ],
                stdout=out,
                stderr=subprocess.STDOUT,
            )
            try:
                out.close()  # kb holds its own copy
                base = f"http://127.0.0.1:{port}"
                print(f"started kb at {base}/mcp", file=sys.stderr)
                deadline = time.monotonic() + _STARTUP_SECONDS
                while True:
                    if process.poll() is not None:
                        raise _Refused(
                            f"kb exited ({process.returncode}) before it answered; "
                            f"its log ends:\n{_tail(log)}"
                        )
                    try:
                        with urllib.request.urlopen(f"{base}/health", timeout=2):
                            break
                    except OSError:
                        pass
                    if time.monotonic() > deadline:
                        raise _Refused(
                            f"kb did not answer in {_STARTUP_SECONDS} s; "
                            f"its log ends:\n{_tail(log)}"
                        )
                    time.sleep(_POLL_SECONDS)
                yield f"{base}/mcp"
            finally:
                process.terminate()
                try:
                    process.wait(timeout=10)
                except subprocess.TimeoutExpired:
                    process.kill()
                    process.wait()


def _lengths(shown: Shown) -> dict:
    return {
        "instructions": len(shown.instructions),
        "list": len(_listing(shown)),
        "tools": sum(len(t.description) for t in shown.tools),
        "indexes": shown.indexes,
    }


def _report(ways: list[str], runs: list[Run], lengths: dict) -> None:
    for way in ways:
        mine = [r for r in runs if r.way == way]
        steps = [r.steps for r in mine if r.passed]
        median = f"{statistics.median(steps):g}" if steps else "-"
        print(f"{way}: {len(steps)}/{len(mine)} passed, median {median} steps")
        for part in _SHOWS[way]:
            print(f"  {part} {lengths[part]} chars")
    print("library indexes:")
    for address, length in lengths["indexes"].items():
        print(f"  {address} {length} chars")
    print("runs:")
    for run in runs:
        outcome = f"passed in {run.steps}" if run.passed else "failed"
        read = f": {' '.join(run.read)}" if run.read else ""
        print(f"  {run.task} {run.way} #{run.repeat}: {outcome}{read}")


def _commit() -> str | None:
    """This checkout's commit, or None outside one or without git."""
    try:
        done = subprocess.run(
            ["git", "rev-parse", "HEAD"],
            cwd=_HERE,
            capture_output=True,
            text=True,
            check=False,
        )
    except OSError:
        return None
    return done.stdout.strip() if done.returncode == 0 else None


async def _measure_at(
    url: str, tasks: list[Task], ways: list[str], repeat: int, model: Model
) -> tuple[Shown, list[Run]]:
    try:
        shown = await fetch_shown(url)
    except SystemExit as error:
        raise _Refused(str(error)) from None
    except RuntimeError as error:
        # fastmcp's Client raises this for a connection that never came up.
        raise _Refused(f"nothing answers at {url}: {error}") from None
    except MCPError as error:
        # fastmcp 4.2.11 raises this for an HTTP error status: a 404 on a path that
        # is not kb's /mcp, a 401 from a kb with sign-in on.
        raise _Refused(
            f"kb at {url} did not answer as an MCP server ({error}); --url is "
            "kb's own /mcp URL, with sign-in off"
        ) from None
    missing = await unserved(url, tasks)
    if missing:
        raise _Refused(f"kb at {url} does not serve {' '.join(missing)}")
    try:
        runs = await measure(url, tasks, ways, repeat, model, shown)
    except NoSignIn:
        raise _Refused(
            "this machine has no Claude sign-in: sign in to Claude Code, then run "
            "the measure again"
        ) from None
    except ModelFailed as error:
        # A failed run is not a run that found nothing: nothing is scored.
        raise _Refused(
            f"the model failed: {error}; no record written, run the measure again"
        ) from None
    except ResultTooLong as error:
        raise _Refused(
            f"{error}; the run says nothing about finding, so no record is written"
        ) from None
    return shown, runs


def main(argv: list[str] | None = None, model: Model | None = None) -> int:
    """Measure the tasks in the ways; write ``--json``, and print the report."""
    parser = _options()
    args = parser.parse_args(argv)
    try:
        if args.repeat < 1:
            raise _Refused(f"--repeat is {args.repeat}; it must be at least 1")
        tasks, ways = _chosen(args)
        if args.json:
            _writable(args.json)
        if model is None:
            model = ClaudeModel(args.model)
        sizes = (len(tasks), len(ways), args.repeat)
        print(
            _COUNT.format(sizes[0] * sizes[1] * sizes[2], *sizes, model.id), flush=True
        )
        with (
            contextlib.nullcontext(args.url) if args.url else _started(args.config)
        ) as url:
            shown, runs = asyncio.run(_measure_at(url, tasks, ways, args.repeat, model))
    except _Refused as refusal:
        print(refusal, file=sys.stderr)
        return 2
    lengths = _lengths(shown)
    # The record first, so a fault in the report cannot cost it.
    if args.json:
        record = {
            "model": model.id,
            # Not reported over MCP by kubed-mcp 0.18: the one installed beside the
            # kb this run started, which uses this interpreter.
            "kubed_mcp_version": None
            if args.url
            else importlib.metadata.version("kubed-mcp"),
            "sdk_version": model.version,
            "kb_version": shown.version,
            "commit": _commit(),
            "repeat": args.repeat,
            "ways": ways,
            "lengths": lengths,
            "runs": [asdict(run) for run in runs],
        }
        args.json.write_text(json.dumps(record, indent=2, ensure_ascii=False) + "\n")
    _report(ways, runs, lengths)
    return 0


if __name__ == "__main__":
    sys.exit(main())
