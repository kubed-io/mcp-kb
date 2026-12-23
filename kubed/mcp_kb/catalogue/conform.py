"""Correcting a third-party ``SKILL.md`` before it is served.

kubed-mcp reads each ``SKILL.md`` off disk when kb adds the plugin, before kb's
rewriter runs, so a skill whose frontmatter it refuses is lost whole. A
correction therefore has to be made in the copy kb exports, not on the way out.
Only kb serves skills somebody else wrote, which is why quick-mcp and FastMCP
stay strict and the correction lives here.

Three things are corrected. A ``name`` that is a string and differs from its
folder's is served under the folder's name, when the folder keeps the Agent
Skills naming rule (``name_for``). A folder that breaks the rule is renamed in
the export, to a name derived from the skill's ``name`` or else from the folder,
and its files move with it (``served_folder``, ``tree``). A YAML date or
timestamp, which FastMCP cannot serialise, becomes its ISO string. Everything
else is left exactly as upstream has it: a file with nothing to correct is never
re-encoded, and a corrected one keeps the bytes after its closing delimiter
line, CRLF included. Only the frontmatter block is written again, as plain YAML.

A folder moves only when the ``SKILL.md`` it then serves names it. A change to
what is corrected or renamed bumps ``REVISION``, so an export made under the old
rule is rebuilt.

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
REVISION = 3

# The Agent Skills naming rule: lowercase letters, digits and single hyphens,
# neither first nor last. It is also what keeps a name one URI segment.
NAME = re.compile(r"[a-z0-9]+(?:-[a-z0-9]+)*")
NAME_MAX = 64

# The sibling a case-only rename passes through, so it holds on a filesystem that
# folds case. It is ``sources.export.RESERVED``, written out because this module
# imports nothing from ``sources/``.
RENAMING = ".mcp-kb-rename-"


def naming_problem(name: str) -> str | None:
    """Why ``name`` breaks the Agent Skills naming rule, or None when it keeps it."""
    if len(name) <= NAME_MAX and NAME.fullmatch(name):
        return None
    return (
        f"name {name!r} breaks the Agent Skills naming rule: 1-{NAME_MAX}"
        " lowercase letters, digits and single hyphens, not first or last"
    )


# One corrected file: ``{"folder": {"from", "to"}}``, ``{"name": {"from", "to"}}``
# and/or ``{"values": [{"key", "from", "to"}, ...]}``, in that order; or exactly
# ``{"skipped": reason}`` for a folder that could not be renamed.
Correction = dict[str, Any]


def name_for(name: object, folder: str) -> str | None:
    """The name a skill is served under, or None when its own stands.

    A string that differs from the folder becomes the folder, whether it keeps
    the rule or not, and only when the folder keeps it. An absent name is
    SKL-5's, a name that is not a string is left, and a folder that breaks the
    rule is ``served_folder``'s to fix, never this function's.
    """
    if not isinstance(name, str) or name == folder:
        return None
    return folder if naming_problem(folder) is None else None


def _derive(text: str) -> str:
    """``text`` as a name that keeps the rule, or "" when nothing is left of it."""
    lowered = re.sub(r"[^a-z0-9]+", "-", text.lower()).strip("-")
    return lowered[:NAME_MAX].rstrip("-")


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


def _frontmatter(raw: bytes) -> tuple[str, dict[str, Any]] | None:
    """``(head, mapping)`` of the frontmatter kb reads, or None for a file it cannot."""
    try:
        text = raw.decode("utf-8")
    except UnicodeDecodeError:
        return None
    head, _ = split_frontmatter(text)
    if not head:
        return None
    lines = head.split("\n")
    if lines[-1] == "":
        lines.pop()
    # Nesting deep enough to load on one interpreter overflows the load on
    # another, or the walk after it: both are under the one ``RecursionError``.
    try:
        meta = yaml.safe_load("\n".join(lines[1:-1]))
        if not isinstance(meta, dict) or not _str_keys(meta):
            return None
    except (yaml.YAMLError, ValueError, RecursionError):
        return None
    return head, meta


def correct(raw: bytes, folder: str) -> tuple[bytes, Correction | None]:
    """``(bytes, row)`` for one ``SKILL.md`` in ``folder``, or ``(raw, None)``.

    A file that cannot be read as the frontmatter kb reads is left alone,
    whatever is wrong with it: it is skipped later for its own reason.
    """
    read = _frontmatter(raw)
    if read is None:
        return raw, None
    # A date that does not exist (``2026-02-30``) fails the load, and
    # ``_frontmatter`` answers None for it. ``RecursionError`` is nesting that
    # loads but overflows the walk or the dump here; the others are kept for
    # safety. Any of them leaves this one file as it is, never the rest of its export.
    try:
        return _corrected(raw, *read, folder)
    except (yaml.YAMLError, ValueError, RecursionError):
        return raw, None


def _corrected(
    raw: bytes, head: str, meta: dict[str, Any], folder: str
) -> tuple[bytes, Correction | None]:
    """``correct`` past the read: ``meta`` is the frontmatter, ``head`` its text."""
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


def served_folder(raw: bytes, folder: str) -> str | None:
    """The folder name a skill is served from, or None to leave it where it is.

    ``folder`` itself when it keeps the rule. Otherwise the name derived from
    the frontmatter ``name`` (a string, or a date as the ISO string ``correct``
    makes it), or from ``folder`` when there is none, provided the ``SKILL.md``
    then served names it: a folder moves only when its file will say so.
    """
    if naming_problem(folder) is None:
        return folder
    read = _frontmatter(raw)
    if read is None:
        return None
    name = read[1].get("name", folder)
    if isinstance(name, datetime.date):
        name = name.isoformat()
    if not isinstance(name, str):
        return None
    derived = _derive(name)
    if not derived:
        return None
    out, _ = correct(raw, derived)
    after = _frontmatter(out)
    if after is None or after[1].get("name", derived) != derived:
        return None
    return derived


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

    A skill whose folder breaks the naming rule is renamed first (``served_folder``),
    its row keyed by the new path; one that cannot be is a ``skipped`` row keyed by
    its own. A file is written only when it changed. ``{}`` when ``root`` is no
    directory.
    """
    rows: dict[str, Correction] = {}
    if not root.is_dir():
        return rows
    skills = []
    for path in sorted(root.rglob(harvest.MAIN_FILE)):
        rel = PurePosixPath(path.relative_to(root).as_posix())
        if applies(root, rel):
            skills.append((rel, path.read_bytes()))
    taken: dict[PurePosixPath, set[str]] = {}
    claimed: dict[tuple[PurePosixPath, str], str] = {}
    for count, (rel, raw) in enumerate(skills):
        folder = rel.parent
        served = served_folder(raw, folder.name)
        if served is None or served == folder.name:
            path = root / rel
            out, row = correct(raw, folder.name)
            if row is not None:
                if out != raw:
                    path.write_bytes(out)
                rows[folder.as_posix()] = row
            continue
        parent = folder.parent
        if parent not in taken:
            taken[parent] = {p.name for p in (root / parent).iterdir()}
        if served in taken[parent]:
            reason = "which is already there"
        elif (parent, served) in claimed:
            reason = f"which folder '{claimed[parent, served]}' corrects to"
        else:
            reason = None
        if reason is not None:
            rows[folder.as_posix()] = {
                "skipped": f"folder '{folder.name}' corrects to '{served}', {reason}"
            }
            continue
        claimed[parent, served] = folder.name
        source, target = root / folder, root / parent / served
        if served == folder.name.lower():
            hop = root / parent / f"{RENAMING}{count}"
            source.rename(hop)
            source = hop
        source.rename(target)
        path = target / harvest.MAIN_FILE
        out, row = correct(raw, served)
        if out != raw:
            path.write_bytes(out)
        moved = (parent / served).as_posix()
        rows[moved] = {
            "folder": {"from": folder.as_posix(), "to": moved},
            **(row or {}),
        }
    return rows
