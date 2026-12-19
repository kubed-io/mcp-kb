"""Correcting a third-party ``SKILL.md`` before it is served.

kubed-mcp reads each ``SKILL.md`` off disk when kb adds the plugin, before kb's
rewriter runs, so a skill whose frontmatter it refuses is lost whole. A
correction therefore has to be made in the copy kb exports, not on the way out.
Only kb serves skills somebody else wrote, which is why quick-mcp and FastMCP
stay strict and the correction lives here.

Two things are corrected. A ``name`` that breaks the Agent Skills naming rule is
served under its folder's name, when the folder keeps the rule (``name_for``),
and a YAML date or timestamp, which FastMCP cannot serialise, becomes its ISO
string. Everything else is left exactly as upstream has it: a file with nothing
to correct is never re-encoded, and a corrected one keeps the bytes after its
closing delimiter line, CRLF included. Only the frontmatter block is written
again, as plain YAML.

``name_for`` is the one function the next step extends (#167: folders that
break the rule, and names derived from the folder), and that change bumps
``REVISION``, so an export made under the old rule is rebuilt.

Pure: nothing here imports FastMCP, ``sources/`` or ``mcp/``, so the export step
can call it without pulling in the server.
"""

from __future__ import annotations

import datetime
import re
from pathlib import Path, PurePosixPath
from typing import Any

import yaml

from . import harvest
from .names import split_frontmatter

# Bumped whenever the rule changes, so an export made under an older one is
# rebuilt rather than served as it stands.
REVISION = 1

# The Agent Skills naming rule: lowercase letters, digits and single hyphens,
# neither first nor last. It is also what keeps a name one URI segment.
NAME = re.compile(r"[a-z0-9]+(?:-[a-z0-9]+)*")
NAME_MAX = 64


def naming_problem(name: str) -> str | None:
    """Why ``name`` breaks the Agent Skills naming rule, or None when it keeps it."""
    if len(name) <= NAME_MAX and NAME.fullmatch(name):
        return None
    return (
        f"name {name!r} breaks the Agent Skills naming rule: 1-{NAME_MAX}"
        " lowercase letters, digits and single hyphens, not first or last"
    )


# One corrected file: ``{"name": {"from", "to"}}`` and/or
# ``{"values": [{"key", "from", "to"}, ...]}``, the name first when both.
Correction = dict[str, Any]


def name_for(name: object, folder: str) -> str | None:
    """The name a skill is served under, or None when its own stands.

    Only a string that breaks the naming rule is replaced, and only by a folder
    that keeps it. An absent name falls back to the folder anyway, a name that
    keeps the rule is the author's even when it differs from the folder, and a
    folder that breaks the rule is not this function's to fix.
    """
    if not isinstance(name, str) or naming_problem(name) is None:
        return None
    return folder if naming_problem(folder) is None else None


def _str_keys(node: object) -> bool:
    """Whether every mapping at any depth, lists included, has only ``str`` keys."""
    if isinstance(node, dict):
        return all(isinstance(k, str) and _str_keys(v) for k, v in node.items())
    if isinstance(node, list):
        return all(_str_keys(item) for item in node)
    return True


def _dates(node: object, path: str, found: list[dict[str, str]]) -> object:
    """``node`` with each date or datetime as its ISO string, noted in ``found``."""
    if isinstance(node, datetime.date):
        iso = node.isoformat()
        found.append({"key": path, "from": str(node), "to": iso})
        return iso
    join = f"{path}." if path else ""
    if isinstance(node, dict):
        return {k: _dates(v, f"{join}{k}", found) for k, v in node.items()}
    if isinstance(node, list):
        return [_dates(v, f"{join}{i}", found) for i, v in enumerate(node)]
    return node


def correct(raw: bytes, folder: str) -> tuple[bytes, Correction | None]:
    """``(bytes, row)`` for one ``SKILL.md`` in ``folder``, or ``(raw, None)``.

    A file that cannot be read as the frontmatter kb reads is left alone,
    whatever is wrong with it: it is skipped later for its own reason.
    """
    try:
        text = raw.decode("utf-8")
    except UnicodeDecodeError:
        return raw, None
    head, _ = split_frontmatter(text)
    if not head:
        return raw, None
    lines = head.split("\n")
    if lines[-1] == "":
        lines.pop()
    # ``ValueError`` is a date that does not exist (``2026-02-30``), and
    # ``RecursionError`` nesting that loads but overflows the walk or the dump:
    # either leaves this one file as it is, never the rest of its export.
    try:
        return _corrected(raw, head, "\n".join(lines[1:-1]), folder)
    except (yaml.YAMLError, ValueError, RecursionError):
        return raw, None


def _corrected(
    raw: bytes, head: str, block: str, folder: str
) -> tuple[bytes, Correction | None]:
    """``correct`` past the decode: ``block`` is the frontmatter, delimiters off."""
    meta = yaml.safe_load(block)
    if not isinstance(meta, dict) or not _str_keys(meta):
        return raw, None

    found: list[dict[str, str]] = []
    meta = _dates(meta, "", found)
    row: Correction = {}
    renamed = name_for(meta.get("name"), folder) if "name" in meta else None
    if renamed is not None:
        row["name"] = {"from": meta["name"], "to": renamed}
        meta["name"] = renamed
    if found:
        row["values"] = found
    if not row:
        return raw, None
    dumped = yaml.safe_dump(
        meta, sort_keys=False, allow_unicode=True, width=float("inf")
    )
    return f"---\n{dumped}---\n".encode() + raw[len(head.encode()) :], row


def applies(root: Path, rel: PurePosixPath) -> bool:
    """Whether the file at ``rel`` below ``root`` is a ``SKILL.md`` to correct.

    It is in a folder of its own: an export-root ``SKILL.md`` has no folder
    name to fall back on. A path already there must be a regular file, not a
    link; one not there yet applies, because a live download may land a
    ``SKILL.md`` the export lost, and it is corrected before it lands
    (SRC-56). A hidden path is left out
    as it is everywhere (SKL-3), and so is a ``SKILL.md`` inside another skill's
    folder, which is one of that skill's files (SKL-1) and which a correction
    would change for no skill's sake.
    """
    if rel.name != harvest.MAIN_FILE or rel.parent == PurePosixPath("."):
        return False
    if harvest.hidden(Path(*rel.parts)):
        return False
    path = root / rel
    if path.is_symlink() or (path.exists() and not path.is_file()):
        return False
    return not any(
        (root / parent / harvest.MAIN_FILE).is_file() for parent in rel.parents[1:-1]
    )


def tree(root: Path) -> dict[str, Correction]:
    """Correct every skill below ``root`` in place; its rows, by folder path.

    A file is written only when it changed. ``{}`` when ``root`` is no directory.
    """
    rows: dict[str, Correction] = {}
    if not root.is_dir():
        return rows
    for path in sorted(root.rglob(harvest.MAIN_FILE)):
        rel = PurePosixPath(path.relative_to(root).as_posix())
        if not applies(root, rel):
            continue
        raw = path.read_bytes()
        out, row = correct(raw, rel.parent.name)
        if row is None:
            continue
        if out != raw:
            path.write_bytes(out)
        rows[rel.parent.as_posix()] = row
    return rows
