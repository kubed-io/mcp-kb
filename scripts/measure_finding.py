"""Measure how a model finds a skill in kb.

Each task in ``scripts/finding/tasks.yaml`` is a plain request and the ``SKILL.md``
files that answer it. This module loads the tasks and checks that kb serves every
answer, over kb's own MCP URL (never a gateway's):

    python scripts/measure_finding.py --url http://127.0.0.1:8000/mcp
"""

from __future__ import annotations

import re
from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path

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
