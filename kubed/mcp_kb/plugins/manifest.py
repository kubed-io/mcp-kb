"""A plugin's own ``plugin.json``: what it says it ships.

Claude's plugin manifest is the publisher's description of the plugin, so it
is read before the conventions are: a plugin that lists its ``skills`` and
``commands`` is telling us exactly which directories are which, and guessing
from the tree instead is how a repository's ``template/`` skill ends up served.

What it says is *not* trusted as a path. A published manifest is fetched
content, and a component path that escapes the plugin root is dropped rather
than raised: one bad entry must not cost the whole plugin, and nothing outside
the root may be served whatever a manifest asks for.

``dependencies`` is the eighth field read: the plugins this one needs, each a
``Dependency`` (PLG-28). An item that is no plugin name is dropped with a note
that quotes nothing.
"""

from __future__ import annotations

import glob
import json
import re
from dataclasses import dataclass
from pathlib import Path, PurePosixPath

from ..catalogue.harvest import readable
from ..config import NAME

MANIFEST_FILES = (".claude-plugin/plugin.json", "plugin.json")


COMPONENT_KEYS = ("skills", "commands", "agents", "hooks", "outputStyles", "themes")


@dataclass(frozen=True)
class Dependency:
    """A plugin another plugin needs: its name, and the marketplace it is in."""

    name: str
    marketplace: str | None = None

    def __str__(self) -> str:
        if self.marketplace is None:
            return self.name
        return f"{self.name}@{self.marketplace}"


@dataclass(frozen=True)
class Components:
    """What a manifest, or a marketplace entry, says the plugin ships."""

    skills: tuple[str, ...] | None = None  # "." is the plugin root
    # The listed folders' patterns: None when the key is not set, and () when it
    # names only files or a map, which still replaces the conventions (PLG-21).
    commands: tuple[str, ...] | None = None
    command_files: tuple[str, ...] = ()  # listed .md files: paths, not globs
    command_dirs: tuple[str, ...] = ()  # the listed folders, as written
    agents: tuple[str, ...] | None = None  # .md files only
    mcp_servers: tuple[str, ...] = ()  # names from an inline object
    mcp_files: tuple[str, ...] = ()  # paths a string mcpServers names
    named: frozenset[str] = frozenset()  # which of COMPONENT_KEYS are present
    dependencies: tuple[Dependency, ...] = ()
    notes: tuple[str, ...] = ()


@dataclass(frozen=True)
class Manifest:
    name: str | None
    description: str | None
    version: str | None
    keywords: tuple[str, ...]
    components: Components


def manifest_file(root: Path) -> str | None:
    """Which of ``MANIFEST_FILES`` the plugin ships, root-relative: the one read.
    """
    return next((name for name in MANIFEST_FILES if readable(root, name)), None)


def read_manifest(root: Path) -> Manifest | None:
    """The plugin's manifest, or None when it ships none.

    Found through ``readable``, the guard every read shares: a ``plugin.json``
    that is a symlink out of the root is not this plugin's manifest, and
    ``is_file()`` alone would follow it and let a foreign file's description
    and version into the catalogue. A link inside the root still resolves,
    which is the ConfigMap case.
    """
    name = manifest_file(root)
    if name is None:
        return None
    path = readable(root, name)
    if path is None:
        return None

    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise ValueError(f"{name} is not readable JSON: {exc}") from exc
    except RecursionError:
        # Fetched content nested past the parser's stack: the plugin's failure,
        # not the server's, and nothing of the file is quoted back.
        raise ValueError(f"{name} is nested too deeply to read") from None
    if not isinstance(data, dict):
        raise ValueError(f"{name} must be a JSON object")

    return Manifest(
        name=_text(data.get("name")),
        description=_text(data.get("description")),
        version=_text(data.get("version")),
        keywords=_strings(data.get("keywords"), "keywords") or (),
        components=read_components(data),
    )


def read_components(data: dict) -> Components:
    """Every component key of a manifest or a marketplace entry, read.

    A wrong-typed field raises ``ValueError`` naming it; any other defect in
    what a publisher wrote is a note, so one bad item costs only itself.
    """
    notes: list[str] = []
    skills = _paths(data.get("skills"), "skills", notes)
    commands, command_files, command_dirs = _commands(data.get("commands"), notes)
    agents = _agents(data.get("agents"), notes)
    servers, files = _mcp(data.get("mcpServers"), notes)
    dependencies = _dependencies(data.get("dependencies"), notes)
    return Components(
        skills=skills,
        commands=commands,
        command_files=command_files,
        command_dirs=command_dirs,
        agents=agents,
        mcp_servers=servers,
        mcp_files=files,
        named=frozenset(key for key in COMPONENT_KEYS if key in data),
        dependencies=dependencies,
        notes=tuple(notes),
    )


def _dependencies(value: object, notes: list[str]) -> tuple[Dependency, ...]:
    """The ``dependencies`` list (PLG-28): names, never trusted as anything else.

    An item is ``<name>``, ``<name>@<marketplace>`` split at its first ``@``, or
    an object with a string ``name`` and, when the key is there, a string
    ``marketplace``. A ``version`` is never read. Each kept part is a plugin
    name, and a dropped item is noted by its position alone.
    """
    if value is None:
        return ()
    if not isinstance(value, list):
        raise ValueError("dependencies must be a list")
    kept: list[Dependency] = []
    for position, item in enumerate(value, 1):
        found = _dependency(item)
        if found is None:
            notes.append(f"dependencies item {position} is not a plugin name")
        else:
            kept.append(found)
    return tuple(dict.fromkeys(kept))


def _dependency(item: object) -> Dependency | None:
    if isinstance(item, str):
        name, at, market = item.partition("@")
        parts = (name, market) if at else (name,)
    elif isinstance(item, dict):
        parts = (item.get("name"),)
        if "marketplace" in item:
            parts = (*parts, item["marketplace"])
    else:
        return None
    if not all(isinstance(part, str) and re.fullmatch(NAME, part) for part in parts):
        return None
    return Dependency(*parts)


def _paths(value: object, field: str, notes: list[str]) -> tuple[str, ...] | None:
    found = _strings(value, field)
    if found is None:
        return None
    kept = (_inside(item, field, notes) for item in found)
    return tuple(dict.fromkeys(cleaned for cleaned in kept if cleaned))


def _commands(
    value: object, notes: list[str]
) -> tuple[
    tuple[str, ...] | None, tuple[str, ...], tuple[str, ...]
]:
    """A ``commands`` key: folder patterns, listed files and the folders.

    An object map serves nothing, and says so; like any declared ``commands``
    it still replaces the conventions (PLG-21).

    Every listed path is a path, as Claude Code reads it: a ``.md`` path names
    that one file (``cmds/[draft].md`` is that file, not a character class),
    and a folder is escaped before it becomes the pattern that reads it
    recursively, so ``v[1]`` is that folder and not ``v1/``.
    """
    if isinstance(value, dict):
        notes.append("commands object map is not served")
        return (), (), ()
    found = _paths(value, "commands", notes)
    if found is None:
        return None, (), ()
    patterns: list[str] = []
    files: list[str] = []
    dirs: list[str] = []
    for path in found:
        if path.endswith(".md"):
            files.append(path)
            continue
        dirs.append(path)
        patterns.append("**/*.md" if path == "." else f"{glob.escape(path)}/**/*.md")
    return tuple(patterns), tuple(files), tuple(dirs)


def _agents(value: object, notes: list[str]) -> tuple[str, ...] | None:
    found = _paths(value, "agents", notes)
    if found is None:
        return None
    kept = []
    for path in found:
        if path.endswith(".md"):
            kept.append(path)
        else:
            notes.append(f"agents entry '{path}' is not a .md file")
    return tuple(kept)


def _mcp(value: object, notes: list[str]) -> tuple[tuple[str, ...], tuple[str, ...]]:
    if value is None:
        return (), ()
    if isinstance(value, dict):
        return tuple(str(name) for name in value), ()
    if isinstance(value, str):
        path = _inside(value, "mcpServers", notes)
        return (), ((path,) if path else ())
    notes.append("mcpServers must be an object or a path")
    return (), ()


def _text(value: object) -> str | None:
    return value if isinstance(value, str) else None


def _strings(value: object, field: str) -> tuple[str, ...] | None:
    """A field that may be written as one string or as a list of them."""
    if value is None:
        return None
    if isinstance(value, str):
        return (value,)
    if isinstance(value, list) and all(isinstance(item, str) for item in value):
        return tuple(value)
    raise ValueError(f"{field} must be a string or a list of strings")


def _inside(text: str, field: str, notes: list[str]) -> str:
    """``text`` as a root-relative path, or ``""`` when it leaves the root.

    ``"."`` names the plugin root itself. A path that does not start ``./`` is
    kept, and noted: Claude requires the prefix, and a publisher who left it
    off should hear that.
    """
    path = text.strip()
    if path in (".", "./"):
        return "."
    relative = path.removeprefix("./")
    if not relative or path.startswith("/") or ".." in PurePosixPath(relative).parts:
        notes.append(f"{field} path '{path}' leaves the plugin root")
        return ""
    if relative == path:
        notes.append(f"{field} path '{path}' does not start with ./")
    return relative
