"""Measure how a model finds a skill in kb.

Each task in ``scripts/finding/tasks.yaml`` is a plain request and the ``SKILL.md``
files that answer it. This module loads the tasks and checks that kb serves every
answer, over kb's own MCP URL (never a gateway's):

    python scripts/measure_finding.py --url http://127.0.0.1:8000/mcp
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from pathlib import Path

import yaml
from fastmcp import Client
from fastmcp.client.transports import StreamableHttpTransport
from kubed.mcp.protocol import MCPError

TASKS = Path(__file__).resolve().parent / "finding" / "tasks.yaml"
ANSWER = re.compile(r"skill://.+/SKILL\.md")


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
