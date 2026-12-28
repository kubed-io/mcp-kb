"""Measure how a model finds a skill in kb.

Each task in ``scripts/finding/tasks.yaml`` is a plain request and the ``SKILL.md``
files that answer it. This module loads the tasks and checks that kb serves every
answer, over kb's own MCP URL (never a gateway's):

    python scripts/measure_finding.py --url http://127.0.0.1:8000/mcp
"""

from __future__ import annotations

import contextlib
import re
from collections.abc import Awaitable, Callable, Sequence
from dataclasses import dataclass
from functools import partial
from pathlib import Path
from typing import Protocol

import yaml
from fastmcp import Client
from fastmcp.client.transports import StreamableHttpTransport
from kubed.mcp.protocol import MCPError

TASKS = Path(__file__).resolve().parent / "finding" / "tasks.yaml"
ANSWER = re.compile(r"skill://.+/SKILL\.md")

WAYS = ("listed", "indexes", "tools")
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
        StreamableHttpTransport(url, headers={"Kb-Resources": "off"})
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


def handover(way: str, task: Task, shown: Shown) -> Handover:
    """What the model is given in ``way``: a system prompt, the task's text, tools."""
    if way == "tools":
        return Handover(BASE_PROMPT, task.text, shown.tools)
    parts = [BASE_PROMPT, shown.instructions]
    if way == "listed":
        parts.append("\n".join(_line(*row) for row in shown.rows))
    elif way != "indexes":
        raise ValueError(f"unknown way {way!r}")
    return Handover(PART_SEPARATOR.join(parts), task.text, (READ_TOOL,))


CAP = 8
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
        return text, is_error


class Model(Protocol):
    id: str
    version: str | None

    async def run(self, handover: Handover, session: Session) -> None: ...


DEFAULT_MODEL = "claude-haiku-5-5"
SERVER = "kb"


class NoSignIn(Exception):
    """The Agent SDK reported an authentication failure: there is no sign-in."""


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

        def serve(t: Tool):
            async def handler(arguments: dict) -> dict:
                text, is_error = await session.call(t.name, arguments)
                return {
                    "content": [{"type": "text", "text": text}],
                    "is_error": is_error,
                }

            return sdk.tool(t.name, t.description, t.input_schema)(handler)

        server = sdk.create_sdk_mcp_server(
            SERVER, tools=[serve(t) for t in handover.tools]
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
                        if message.error == "authentication_failed":
                            raise NoSignIn("Claude Code is not signed in")
                        tool_uses += sum(
                            isinstance(b, sdk.ToolUseBlock) for b in message.content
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
        read.append(uri)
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
        Client(StreamableHttpTransport(url, headers={"Kb-Resources": "off"})) as off,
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
