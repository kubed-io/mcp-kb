"""One immutable view of the whole catalogue, and how to build one.

Everything the request path touches -- the index, the library files, the
address space, each plugin's prompt files -- hangs off a single frozen
``Snapshot``. A rebuild
constructs a new one beside the old and the server swaps it in with one
assignment, so a listing in flight is served by a consistent catalogue and no
reader ever sees a half-rebuilt one. Nothing here mutates a snapshot; there is
no method that could.

Two units of work. ``build_fetch`` does the blocking part for a *tree*
(materialise, fingerprint) and hands back a ``FetchRecord``, which is what
``index.json`` holds. ``build_plugin`` does the harvest of one *plugin* out of
such a tree (find the skills, parse frontmatter, find the prompt, agent and
other files) and hands back a ``Harvest``. A harvest is in memory only, and is
redone for every held plugin (LIB-42) on every generation: it is a local walk,
and a harvest kept across generations is one the lists that chose it can move
out from under (SRC-48). ``build_snapshot`` then gives each library that holds
a plugin its copy of the plugin's skills, and lists every other plugin. That
split is what lets a refresh rebuild one fetch and keep the rest, and what lets
a cold start fetch *nothing* and still serve.

A failed fetch or plugin is a record, not an exception. One unreachable
repository must not empty the catalogue of everything else, so the failure
rides in ``status`` and ``/health`` reports it.

And a fetch that failed *after* it once succeeded is not a failed fetch at all:
``stale`` keeps the last good record, root intact, and hangs the error off it.
Only a fetch that has never been materialised has nothing better to serve than
its error.
"""

from __future__ import annotations

import json
import logging
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass, field, replace
from pathlib import Path, PurePosixPath
from typing import Literal

from ..config import Config, LibraryConfig, scrub
from ..mcp.scope import EVERYTHING, Scope
from ..plugins import Fetch, Globs, Plugin
from ..plugins.manifest import (
    Components,
    read_manifest,
)
from ..plugins.select import select
from ..sources import AccessRefused, SourceError, SourceLoader
from ..sources.export import corrections, served_path
from ..sources.live import Revalidator, is_live
from . import harvest
from .agents import ServedAgent
from .conform import naming_problem
from .index import FetchRecord, now
from .prompts import FilePrompt
from .rules import ServedRule
from .skills import LibraryFiles, Skill, SkillIndex, load_skills
from .uris import RESERVED_NAMES, SCHEME, Catalogue, LibraryText, _count, uri_for

log = logging.getLogger(__name__)

# The record states that still name a tree worth serving. A "stale" record is
# one of them: its tree is the last good one, which is the whole point.
SERVABLE = ("ok", "stale")


@dataclass(frozen=True)
class Library:
    """A resolved library: which plugins it serves, in config order.

    ``plugins`` is the union the config described -- the marketplace's
    entries, then the ``plugins:`` list, then the selector's matches --
    deduplicated in that order, then the plugins those depend on (LIB-34).
    ``error`` is why part of that could not be resolved (the marketplace
    could not be read, a named plugin does not exist); the library still
    serves the rest.

    ``dependencies`` maps each plugin pulled in to the ids that asked for it
    (LIB-37), and ``unresolved`` holds one ``{plugin, dependency, reason}`` row
    per dependency that named no plugin, or crossed marketplaces without being
    allowed and was not met (LIB-36, LIB-47): the pick's, as
    ``pull_dependencies`` left them.

    ``main`` is the id of the plugin whose skills sit at ``<library>/<name>``,
    or None: every other plugin's sit at ``<library>/<plugin name>/<name>``
    (see ``main_plugin``). Decided by ``pick_libraries``, from the config and
    what the marketplace publishes, so no request's scope, no fetch and no
    serving outcome can move an address.
    """

    name: str
    description: str
    plugins: tuple[str, ...]
    error: str | None = None
    main: str | None = None
    notes: str = ""
    list_skills: bool = True
    categories: tuple[str, ...] = ()
    dependencies: Mapping[str, tuple[str, ...]] = field(default_factory=dict)
    unresolved: tuple[Mapping[str, str], ...] = ()


@dataclass(frozen=True)
class MarketplaceState:
    """One configured marketplace as this generation read it (HTTP-51).

    ``name`` is the configured name, the one kb uses (LIB-41), and
    ``catalogue_name`` its ``marketplace.json``'s own, when it has one.
    ``plugins`` is the ids it lists, in catalogue order, and ``entries`` how
    many entries it publishes, skipped ones included. ``error`` is why its
    catalogue could not be read, already unrooted and scrubbed: a marketplace
    with one lists no plugin, and each library picking it says only LIB-12's
    line. ``skipped``'s values and ``catalogue_name`` arrive scrubbed too,
    because the builder of a state (``server._assemble``) scrubs them and
    ``/health`` publishes all three as they are.
    """

    name: str
    fetch: str
    plugins: tuple[str, ...] = ()
    skipped: tuple[dict[str, str], ...] = ()
    error: str | None = None
    catalogue_name: str | None = None
    description: str = ""
    entries: int = 0


def marketplace_named(
    name: str, marketplaces: Sequence[MarketplaceState]
) -> MarketplaceState | None:
    """The marketplace ``name`` answers to (LIB-41), or None.

    A configured name never resolves to another marketplace; else the first in
    ``marketplaces:`` order whose catalogue has that name answers to it.
    """
    configured = next((m for m in marketplaces if m.name == name), None)
    if configured is not None:
        return configured
    return next((m for m in marketplaces if m.catalogue_name == name), None)


@dataclass(frozen=True)
class Harvest:
    """One plugin's harvest out of its fetch's tree, held in memory.

    ``root`` is the plugin root -- the fetch root joined with the plugin's
    subdirectory -- or ``None`` for a plugin that has none. A plugin fails on
    its own when its root is not a directory, its manifest does not parse, its
    fetch failed or its tree could not be read; the error says which.

    ``skills`` carry no library and no folder: those are the library's, and
    each library takes its copy of a skill with ``dataclasses.replace``, so a
    plugin in two libraries is one harvest served twice. ``prompts``,
    ``claude_prompts``, ``command_dirs``, ``files``, ``agents``,
    ``agent_paths`` and ``rules`` are root-relative; ``root``, ``skill_dirs`` and each
    skill's paths are absolute. All are in the order the harvest found them.
    """

    id: str
    root: Path | None
    status: Literal["ok", "failed"]
    error: str | None
    built: str
    skills: tuple[Skill, ...] = ()
    # The prompt files the harvest selected, in path order. Nothing is parsed
    # here: the plugin layer reads them, through kb's command reader, when the
    # plugin is added (PRM-18).
    prompts: tuple[str, ...] = ()
    # Those of ``prompts`` a ``commands`` declaration selects, which are read
    # in Claude's dialect wherever they sit (PRM-14).
    claude_prompts: tuple[str, ...] = ()
    # The declared command folders, which name what is below them (PLG-25).
    command_dirs: tuple[str, ...] = ()
    files: tuple[str, ...] = ()
    skill_dirs: tuple[Path, ...] = ()
    # The agent files the harvest found, read by nothing here; and the paths
    # a fallback must refuse (AGT-3).
    agents: tuple[str, ...] = ()
    agent_paths: tuple[str, ...] = ()
    # The rule files the harvest found, read by nothing here: the plugin layer
    # is the one reader of a rule (SKL-65).
    rules: tuple[str, ...] = ()


@dataclass(frozen=True)
class PluginCommands:
    """One plugin's prompt files, as the plugin layer is handed them (D1).

    ``selected`` is what kb's harvest selected, root-relative and in path
    order, and ``claude`` those of them a ``commands`` declaration selects,
    which are Claude's wherever they sit (PRM-14, rule 5). ``command_dirs``
    are the declared command folders, which name what is below them (PLG-25),
    and ``entries`` the ``commands`` paths the layer reads ``selected`` through.
    """

    selected: tuple[str, ...]
    claude: frozenset[str]
    command_dirs: tuple[str, ...]
    entries: tuple[str, ...]


@dataclass(frozen=True)
class Folders:
    """The namespaces of one library serving a scope a prompt, an agent and a rule.

    Each in the library's plugin order: what the instructions point at (INS-19).
    """

    prompts: tuple[str, ...] = ()
    agents: tuple[str, ...] = ()
    rules: tuple[str, ...] = ()


@dataclass(frozen=True)
class Snapshot:
    """The catalogue as of one generation, complete and never edited again.

    ``generation`` counts rebuilds from 0 (the cold start). It is what
    ``AnnounceChanges`` compares a session against, so it must move on every
    swap and only on a swap.

    ``status`` is the ``/health`` body less its counters: ``libraries``,
    ``plugins`` and ``fetches``, each keyed by name, id and key.

    ``prompts`` is what the plugin layer serves, as kb's command reader read
    it: empty as ``build_snapshot`` returns it, and filled in when the plugin
    set is published. ``commands`` is each plugin's prompt files by plugin id,
    which is what the set is handed.

    ``agents`` is what the plugin layer serves, likewise, in name order (AGT-7),
    and ``agent_files`` each harvested plugin's agent files by plugin id: what
    kb found, which a live plugin's watch stamps and the parity guard holds
    the layer to (D4). ``skill_dirs`` is each harvested plugin's skill
    folders by plugin id, root-relative.

    ``rules`` is what the plugin layer serves of each plugin's rule files, by
    URI, filled in when the set is published, and ``rule_files`` each harvested
    plugin's rule files by plugin id: what kb found, which a live plugin's watch
    stamps (SKL-65).

    ``corrections`` is each harvested plugin's corrected skills by plugin id,
    one ``/health`` row each, for every skill kb admitted: the plugin layer's
    publisher keeps the rows of the skills it serves as the plugin's
    ``corrected`` (SKL-67). Kept out of ``status`` until then, so a skill
    corrected and then refused is never listed or logged.
    """

    generation: int
    built: str
    index: SkillIndex
    resources: LibraryFiles
    catalogue: Catalogue
    prompts: tuple[FilePrompt, ...]
    status: dict[str, dict] = field(default_factory=dict)
    # The live fetches of this generation, or None when none is live. Built
    # here and retired with the snapshot: a refresh exports a fetch to a new
    # directory, so a revalidator that outlived its snapshot would go on
    # writing into the tree nothing is serving. Its passes run on a thread of
    # their own, never on a request's.
    live: Revalidator | None = None
    # What the generation was built from: the libraries in config order and
    # every resolved plugin. What a publisher walks to serve it.
    libraries: tuple[Library, ...] = ()
    plugins: tuple[Plugin, ...] = ()
    commands: Mapping[str, PluginCommands] = field(default_factory=dict)
    agent_files: Mapping[str, tuple[str, ...]] = field(default_factory=dict)
    agents: tuple[ServedAgent, ...] = ()
    rules: tuple[ServedRule, ...] = ()
    rule_files: Mapping[str, tuple[str, ...]] = field(default_factory=dict)
    skill_dirs: Mapping[str, tuple[str, ...]] = field(default_factory=dict)
    corrections: Mapping[str, tuple[dict, ...]] = field(default_factory=dict)

    def visible_agents(self, scope: Scope = EVERYTHING) -> list[ServedAgent]:
        """The agents served that ``scope`` admits, in name order (AGT-15)."""
        return [a for a in self.agents if a.admitted(scope)]

    def visible_rules(self, scope: Scope = EVERYTHING) -> list[ServedRule]:
        """The rules served that ``scope`` admits, by URI (SKL-65)."""
        return [r for r in self.rules if r.admitted(scope)]

    def visible_prompts(self, scope: Scope = EVERYTHING) -> list[FilePrompt]:
        """The prompts served that ``scope`` admits, by their plugin's terms."""
        return [
            p
            for p in self.prompts
            if scope.admits(
                p.library, p.category, p.tags, library_categories=p.library_categories
            )
        ]

    def folders(self, scope: Scope = EVERYTHING) -> dict[str, Folders]:
        """Each library's namespaces serving ``scope`` a prompt, an agent and a rule.

        By library name, in each library's plugin order, and only the libraries
        with one: what the plugin layer serves counts, and nothing else.
        """
        prompts = {(p.library, p.plugin) for p in self.visible_prompts(scope)}
        agents = {(a.library, a.plugin) for a in self.visible_agents(scope)}
        rules = {(r.library, r.plugin) for r in self.visible_rules(scope)}
        plugins = {plugin.id: plugin for plugin in self.plugins}
        found: dict[str, Folders] = {}
        for library in self.libraries:
            mine = [plugins[i] for i in library.plugins if i in plugins]
            folders = Folders(
                prompts=tuple(
                    namespace_for(library, p)
                    for p in mine
                    if (library.name, p.id) in prompts
                ),
                agents=tuple(
                    namespace_for(library, p)
                    for p in mine
                    if (library.name, p.id) in agents
                ),
                rules=tuple(
                    namespace_for(library, p)
                    for p in mine
                    if (library.name, p.id) in rules
                ),
            )
            if folders.prompts or folders.agents or folders.rules:
                found[library.name] = folders
        return found

    def revalidate(self, path: Path) -> None:
        """Start a background revalidation of the live fetch owning ``path``, if
        one is due, and return at once: what is on disk now is what serves."""
        if self.live is not None:
            self.live.revalidate(path)

    def stats(self, key: str) -> dict:
        """What revalidations of the fetch ``key`` have done since this snapshot."""
        return {} if self.live is None else self.live.stats(key)


# -- the expensive half: one fetch, one plugin ----------------------------------


def build_fetch(
    fetch: Fetch, loader: SourceLoader, *, refusal_is_fatal: bool = False
) -> FetchRecord:
    """Materialise one fetch from scratch and fingerprint it: the blocking part.

    The fingerprint is taken here, *before* any plugin reads the tree, so a
    file written mid-harvest lands outside the recorded fingerprint and the
    next pass rebuilds. Taken after, that write would look already-accounted-for
    and the change would never be picked up.

    ``OSError`` is caught alongside ``SourceError``: a directory that vanishes
    between the materialise and the fingerprint is exactly as much "a failed
    fetch is a record, not an exception" as a bad URL is.

    With ``refusal_is_fatal``, a fetch whose server refuses the credentials its
    source was configured with is the one exception, and ``AccessRefused``
    escapes. The cold start asks for that: see ``KnowledgeBase._cold_start``.
    """
    try:
        root = loader.materialise(fetch.key)
        stamp = loader.fingerprint(fetch, root)
    except AccessRefused as exc:
        if refusal_is_fatal:
            raise
        return failed_fetch(fetch.key, str(exc))
    except (SourceError, OSError) as exc:
        return failed_fetch(fetch.key, str(exc))
    return FetchRecord(
        key=fetch.key,
        status="ok",
        root=str(root),
        fingerprint=stamp,
        built=now(),
        error=None,
    )


def with_manifest(
    plugin: Plugin, root: Path, moves: Mapping[str, str] | None = None
) -> tuple[Plugin, Globs]:
    """The plugin completed by its own manifest, and the globs it serves.

    A ``plugin.json`` is the publisher's word on the plugin, read once here.
    Its ``keywords`` are type-checked and otherwise ignored (PLG-17); its
    ``description`` fills in only what the entry or the config left empty.
    Its ``version`` beats a marketplace entry's, as in Claude Code, while a
    declared plugin's own ``version:`` beats it (PLG-17).

    The components merge as Claude Code merges them, per kind:

    - ``skills/`` is always scanned, and the folders a manifest (PLG-20), an
      entry (LIB-30) and a declared plugin's own ``skills:`` list add to it, in
      that order -- the lists kubed-mcp is handed -- except a declared
      ``skills: []``, which serves none;
    - a declared plugin's own ``prompts:`` is exactly what it serves (LIB-33);
    - ``commands`` and ``agents`` replace their conventions (PLG-21, PLG-22),
      the entry's appended to the manifest's, and a default folder they leave
      unread is noted (PLG-23);
    - only a Claude-format plugin -- one with a manifest, or a marketplace
      entry -- has agents at all;
    - ``dependencies`` are the manifest's, then the entry's, each once (PLG-28).

    ``None`` for a kind is ``harvest.DEFAULTS``, or for skills the scan alone.
    A manifest that does not parse raises, and so does a ``strict: false``
    entry that names components beside one (LIB-31): either is the plugin's
    failure, not a reason to guess.

    Every declared skill folder names upstream's tree, and ``moves`` is the
    folders the export renamed, ``{upstream: served}`` from the fetch's root
    (SRC-57). Each is translated (``_served_skill``), so the globs name the
    folder as the served tree holds it, and the completed plugin's
    ``moved_skills`` are those that changed, each as ``(upstream, served)``,
    for the plugin layer. ``None``
    translates nothing.
    """
    manifest = read_manifest(root)
    entry = plugin.entry
    if manifest is not None and entry is not None and not plugin.strict and entry.named:
        raise ValueError("conflicting manifests")
    found = manifest.components if manifest is not None else Components()
    listed = entry if entry is not None else Components()
    claude_format = manifest is not None or entry is not None
    config = plugin.globs
    notes = [*found.notes, *listed.notes]

    # The declared skill folders, as kubed-mcp merges them; `skills: []` in
    # the config is the one way to serve none (`()`), and no folder at all
    # leaves the scan of `skills/` (`None`).
    moved: tuple[tuple[str, str], ...] = ()
    if config.skills == ():
        skills: tuple[str, ...] | None = ()
    else:
        declared = _joined(found.skills, listed.skills, config.skills)
        served = [_served_skill(path, plugin.subdir, moves or {}) for path in declared]
        changed = zip(declared, served, strict=True)
        # The upstream side as the plugin layer quotes it in its note.
        moved = tuple(
            dict.fromkeys(
                (was.strip().removeprefix("./").rstrip("/"), f"./{now}")
                for was, now in changed
                if now != was
            )
        )
        skills = _joined(tuple(served)) or None

    prompts = config.prompts
    commands: tuple[str, ...] = ()
    command_files: tuple[str, ...] = ()
    command_dirs: tuple[str, ...] = ()
    if prompts is None and (found.commands is not None or listed.commands is not None):
        prompts = commands = _joined(found.commands, listed.commands)
        command_files = _joined(found.command_files, listed.command_files)
        command_dirs = _joined(found.command_dirs, listed.command_dirs)
        notes += _ignored(root, "commands", (*command_files, *command_dirs))
        notes += [
            f"commands entry '{rel}' is not in the plugin"
            for rel in command_files
            if harvest.readable(root, rel) is None
        ]

    if not claude_format:
        agents: tuple[str, ...] | None = ()
    elif found.agents is not None or listed.agents is not None:
        agents = _joined(found.agents, listed.agents)
        notes += _ignored(root, "agents", agents)
        notes += [
            f"agents entry '{rel}' is not in the plugin"
            for rel in agents
            if harvest.readable(root, rel) is None
        ]
    else:
        agents = None

    # Claude Code: beside a plugin.json, an entry's `mcpServers` don't apply.
    servers = _servers(root, (found,) if manifest is not None else (listed,), notes)
    completed = replace(
        plugin,
        claude_format=claude_format,
        servers=servers,
        # Fetched content, and /health publishes it: no cache path, no userinfo.
        notes=tuple(dict.fromkeys(scrub(unrooted(note, root)) for note in notes)),
    )
    if moved:
        completed = replace(completed, moved_skills=moved)
    if manifest is not None:
        completed = replace(
            completed,
            description=plugin.description or manifest.description or "",
            dependencies=tuple(
                dict.fromkeys((*found.dependencies, *listed.dependencies))
            ),
            # Claude Code's calculatePluginVersion: plugin.json beats an entry;
            # a declared plugin's own `version:` is the operator's override.
            version=(manifest.version or plugin.version)
            if plugin.marketplace
            else (plugin.version or manifest.version),
        )
    globs = Globs(
        skills=skills,
        prompts=prompts,
        files=config.files,
        commands=commands,
        agents=agents,
        command_dirs=command_dirs,
        command_files=command_files,
    )
    return completed, globs


def _served_skill(path: str, subdir: str, moves: Mapping[str, str]) -> str:
    """A declared skill folder, relative to the plugin root, as the served tree
    holds it (SRC-57).

    ``path`` is upstream's, ``./`` and a trailing ``/`` allowed, and relative to
    the plugin at ``subdir``, which is upstream's too. It is joined to the
    subdir, translated through ``moves`` and taken relative to the translated
    subdir again, so a folder the export renamed is found whether the subdir or
    the path names it. A path that holds ``..``, or that nothing renamed, comes
    back exactly as written.
    """
    rel = path.removeprefix("./").rstrip("/")
    rel = "" if rel == "." else rel
    if not moves or rel.startswith("/") or ".." in PurePosixPath(rel).parts:
        return path
    base = served_path(moves, subdir)
    full = served_path(moves, "/".join(part for part in (subdir, rel) if part))
    try:
        now = PurePosixPath(full).relative_to(base).as_posix() if base else full
    except ValueError:
        return path
    now = "" if now == "." else now
    return path if now == rel else now


def _joined(*parts: tuple[str, ...] | None) -> tuple[str, ...]:
    """The patterns of every part that has any, in order, each once."""
    return tuple(dict.fromkeys(item for part in parts if part for item in part))


def _ignored(root: Path, key: str, paths: Iterable[str]) -> list[str]:
    """PLG-23's note, when ``key`` replaced a default folder that is there.

    ``paths`` are the paths as listed, never the patterns made of them: an
    escaped folder name is not the folder's name. As in Claude Code, a key
    that names the folder or a path inside it (``"./agents/reviewer.md"``,
    ``"./commands/"``) reads it, and earns none; so does ``"./"`` as a
    commands directory, which reads the whole plugin.
    """
    if not (root / key).is_dir():
        return []
    if any(path == "." or PurePosixPath(path).parts[:1] == (key,) for path in paths):
        return []
    return [f'Default {key}/ folder is ignored because the manifest sets "{key}"']


def _servers(
    root: Path, components: Iterable[Components], notes: list[str]
) -> tuple[str, ...]:
    """The MCP server names a plugin declares, sorted (PLG-27).

    Its root ``.mcp.json``, then its manifest's inline object and the files it
    names -- or, with no manifest, its entry's (LIB-30). Only names are read:
    nothing here is ever started, connected to or forwarded. A file that does
    not parse costs one note.
    """
    names = _server_file(root, ".mcp.json", notes, named=False)
    for part in components:
        names += part.mcp_servers
        for rel in part.mcp_files:
            names += _server_file(root, rel, notes, named=True)
    return tuple(sorted(set(names)))


def _server_file(root: Path, rel: str, notes: list[str], *, named: bool) -> list[str]:
    """The server names in one JSON file: its ``mcpServers`` keys, else its own.

    A root ``.mcp.json`` that is not there is ordinary; a file a manifest
    names and does not ship is noted, as one that does not parse is.
    """
    path = harvest.readable(root, rel)
    if path is None:
        if named:
            notes.append(f"mcpServers file {rel} is not in the plugin")
        return []
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError, RecursionError):
        # ValueError covers a bad encoding, bad JSON and an integer too long
        # to convert; RecursionError a file nested past the parser's stack.
        data = None
    if not isinstance(data, dict):
        notes.append(f"{rel} is not a JSON object of MCP servers")
        return []
    servers = data.get("mcpServers")
    return [str(name) for name in (servers if isinstance(servers, dict) else data)]


def effective_globs(plugin: Plugin, root: Path) -> Globs:
    """What the plugin serves: its config, manifest and entry, merged."""
    return with_manifest(plugin, root)[1]


def build_plugin(plugin: Plugin, root: Path, *, globs: Globs) -> Harvest:
    """Harvest one plugin out of its tree: its skills and the files it serves.

    ``root`` is the plugin root -- the fetch root joined with the plugin's
    subdirectory -- and ``globs`` is already resolved by ``with_manifest``,
    which, given the fetch's ``moves``, also translates the declared skill
    paths to their served folders (``effective_globs`` is its untranslated form).
    Prompt files are recorded by path and never parsed here: the plugin layer
    reads them through kb's command reader as the plugin is added (PRM-18).
    Agent files are recorded by path too, and the plugin layer is the one
    reader of them (AGT-6), and so are rule files (SKL-65).

    Everything from ``skill_dirs`` through the rule files runs in one try: a
    file can vanish or turn unreadable between the fingerprint walk and the
    read that follows it (a plain TOCTOU, and the whole point of this module
    is serving trees that change underneath it), and that must fail *this
    plugin*, not the caller.
    """
    try:
        dirs = (
            [] if globs.skills == () else harvest.skill_dirs(root, globs.skills or ())
        )
        # No library and no folder: each library gives its copy its own.
        skills = load_skills(dirs, library="", plugin=plugin, root=root)
        files = harvest.library_files(root, globs, dirs)
        declared = harvest.command_files(root, globs)
        selected = harvest.prompt_files(root, globs)
        prompts = tuple(_relative(path, root) for path in selected)
        claude = tuple(_relative(path, root) for path in selected if path in declared)
        agents = tuple(
            _relative(path, root) for path, _ in harvest.agent_files(root, globs)
        )
        agent_paths = tuple(
            _relative(path, root) for path in harvest.agent_paths(root, globs)
        )
        rules = tuple(_relative(path, root) for path in harvest.rule_files(root))
    except OSError as exc:
        return failed_plugin(plugin, unrooted(str(exc), root))

    return Harvest(
        id=plugin.id,
        root=root,
        status="ok",
        error=None,
        built=now(),
        skills=tuple(skills),
        prompts=prompts,
        claude_prompts=claude,
        command_dirs=globs.command_dirs,
        files=tuple(files),
        skill_dirs=tuple(dirs),
        agents=agents,
        agent_paths=agent_paths,
        rules=rules,
    )


# -- the cheap half: libraries, then the snapshot -------------------------------


@dataclass(frozen=True)
class Pick:
    """One served library's picks, made off the index before anything is fetched.

    ``plugins`` is the ids it picks, in LIB-4's order, each once; ``missing``
    the names it picks that no plugin answers to (LIB-6); and ``main`` its main
    plugin's id, or None (SKL-59), decided here so that nothing a fetch brings
    can move an address.

    ``dependencies`` maps each plugin pulled in through a dependency to the ids
    that asked for it, in the order found; a pick's own plugin is never a key
    (LIB-37). ``unresolved`` holds one ``{plugin, dependency, reason}`` row for
    each dependency that named no plugin, or crossed marketplaces without being
    allowed and was not met, scrubbed (LIB-36, LIB-47). Both are empty until
    ``pull_dependencies`` fills them in.
    """

    library: LibraryConfig
    plugins: tuple[str, ...]
    missing: tuple[str, ...]
    main: str | None
    dependencies: Mapping[str, tuple[str, ...]] = field(default_factory=dict)
    unresolved: tuple[Mapping[str, str], ...] = ()


def pick_libraries(
    config: Config,
    plugins: Sequence[Plugin],
    *,
    marketplaces: Mapping[str, MarketplaceState] | None = None,
) -> list[Pick]:
    """Each served library's picks, in config order: marketplace, ``plugins:``,
    selector (LIB-4).

    The libraries are ``config.served_libraries``: the written-out ones, then
    one per ``library: true`` marketplace (LIB-40). ``plugins`` is the index --
    every declared plugin and every marketplace's entries, none of them fetched
    -- and only what it already knows is read: ids, names, marketplaces and
    labels (LIB-9).

    ``marketplaces`` is what reading each marketplace produced, keyed by its
    configured name. Its ``entries`` counts the skipped ones too; one that
    could not be read has none, and so its library has no main plugin by the
    lone-entry rule. A ``plugins:`` entry with an ``@`` in it names a
    marketplace plugin that may not exist -- the config could not check that
    -- so a missing one is recorded, for the library's error, and the rest is
    picked.
    """
    by_id = {plugin.id: plugin for plugin in plugins}
    picks: list[Pick] = []
    for lib in config.served_libraries:
        market = lib.marketplace
        state = (marketplaces or {}).get(market) if market else None
        ids: list[str] = []
        if market:
            ids += [p.id for p in plugins if p.marketplace == market]
        ids += [name for name in lib.plugins if name in by_id]
        if lib.plugin_selector is not None:
            ids += [p.id for p in select(plugins, lib.plugin_selector)]
        resolved = tuple(dict.fromkeys(ids))
        picks.append(
            Pick(
                library=lib,
                plugins=resolved,
                missing=tuple(name for name in lib.plugins if name not in by_id),
                main=main_plugin(
                    lib.name,
                    [by_id[i] for i in resolved],
                    None if state is None else state.entries,
                    market,
                ),
            )
        )
    return picks


def held(libraries: Iterable[Pick] | Iterable[Library]) -> tuple[str, ...]:
    """Every plugin id the libraries hold (LIB-42), in library order and then
    each library's, each once. What is fetched and harvested is this, and
    nothing else computes it."""
    return tuple(dict.fromkeys(pid for lib in libraries for pid in lib.plugins))


def assemble_libraries(
    picks: Sequence[Pick],
    plugins: Sequence[Plugin],
    *,
    marketplaces: Mapping[str, MarketplaceState] | None = None,
) -> list[Library]:
    """Each picked library, built: its words, its error, and its picks.

    ``plugins`` is every plugin, the held ones completed by their manifests:
    only a held plugin's description is read, for the third tier of a
    library's description, which is the first non-empty of: configured, its
    marketplace's, its plugins' joined by newlines (LIB-23). Its plugins are
    every one it holds, so the plugins pulled in follow its own picks there.

    A library picking a marketplace whose catalogue could not be read says
    only LIB-12's line, and the marketplace's own ``error`` and its skips are
    its own (HTTP-51). A name it picked that nothing answers to is its error
    too (LIB-6), and the rest of the library serves.
    """
    by_id = {plugin.id: plugin for plugin in plugins}
    libraries: list[Library] = []
    for pick in picks:
        lib = pick.library
        market = lib.marketplace
        state = (marketplaces or {}).get(market) if market else None
        problems = (
            [f"marketplace {market} could not be read"]
            if state is not None and state.error
            else []
        )
        if pick.missing:
            problems.append(_no_such_plugins(list(pick.missing), plugins))
        upstream = state.description if state is not None else ""
        own = [by_id[i].description for i in pick.plugins]
        libraries.append(
            Library(
                name=lib.name,
                description=_resolved(lib.description, upstream, own),
                notes=lib.notes,
                list_skills=lib.list_skills,
                categories=tuple(lib.categories),
                plugins=pick.plugins,
                main=pick.main,
                error=scrub("; ".join(problems)) or None,
                dependencies=pick.dependencies,
                unresolved=pick.unresolved,
            )
        )
    return libraries


def main_plugin(
    library: str,
    plugins: Sequence[Plugin],
    entries: int | None,
    marketplace: str | None = None,
) -> str | None:
    """The id of the library's main plugin, or None (design D1).

    The first of ``plugins`` named like the library; else, when the library's
    marketplace publishes exactly one entry (``entries``, skipped ones
    counted), that entry's plugin -- whatever its path -- unless that one
    entry was itself skipped; else none. ``marketplace`` is the configured
    name of the marketplace the library names, which need not be the
    library's. ``plugins`` is the library's resolved list, in its order, and
    nothing about a request enters into it.
    """
    named = next((p.id for p in plugins if p.name == library), None)
    if named is not None or entries != 1:
        return named
    return next((p.id for p in plugins if p.marketplace == marketplace), None)


def folder_for(library: Library, plugin: Plugin) -> str:
    """Where ``plugin``'s skills sit in ``library``: ``""`` for its main plugin."""
    return "" if plugin.id == library.main else plugin.name


def namespace_for(library: Library, plugin: Plugin) -> str:
    """The namespace ``plugin`` is served under in ``library``: its skills' base."""
    return "/".join(p for p in (library.name, folder_for(library, plugin)) if p)


def _resolved(configured: str, upstream: str, plugins: list[str]) -> str:
    """The first non-blank of the three tiers; blank text must not win."""
    joined = "\n".join(dict.fromkeys(d.strip() for d in plugins if d.strip()))
    if configured.strip():
        return configured.strip()
    return scrub(upstream.strip() or joined)


def _no_such_plugins(missing: list[str], plugins: Sequence[Plugin]) -> str:
    """Which named plugins do not exist, and what their marketplaces publish."""
    parts = []
    for name in missing:
        _, _, market = name.partition("@")
        published = sorted(p.name for p in plugins if p.marketplace == market)
        there = f"; {market} publishes: {', '.join(published)}" if published else ""
        parts.append(f"no plugin named {name!r}{there}")
    return "; ".join(parts)


def build_snapshot(
    config: Config,
    plugins: list[Plugin],
    libraries: list[Library],
    fetches: dict[str, FetchRecord],
    harvests: dict[str, Harvest],
    generation: int,
    marketplaces: Mapping[str, MarketplaceState] | None = None,
) -> Snapshot:
    """The catalogue out of this generation's harvests, run on every rebuild.

    ``marketplaces`` is each configured marketplace as this generation read
    it, in ``marketplaces:`` order; each is an entry under ``status``'s
    ``marketplaces`` (HTTP-51).

    Each library takes its copy of each plugin's skills without touching
    disk. Prompts are not
    loaded here at all: each plugin's prompt files become its
    ``PluginCommands``, and the plugin layer reads them through kb's command
    reader when the set is published, which is what fills ``prompts``.

    Within a plugin, what the address space has no room for is left out and
    listed under the plugin's ``skipped`` in ``/health`` (see ``_admit``);
    everything else of that plugin is served. Libraries are walked in config
    order and a library's plugins in its order, and a plugin that would serve
    an address an earlier plugin *of that library* already serves fails in
    that library only (see ``_Claims``): the earlier one keeps
    serving, ``/health`` names the conflict under the library, and the same
    plugin serves normally in any other library.

    Agent files are not read here either: each plugin's are its
    ``agent_files``, and the plugin layer reads, names and serves them when the
    set is published, which is what fills ``agents`` (``SkillServing._narrowed``).

    A plugin no library holds is a ``listed`` row (HTTP-52) and nothing else:
    it has no harvest, and its fetch is never revalidated.
    """
    del config  # the libraries are already resolved; kept for the call shape
    by_id = {plugin.id: plugin for plugin in plugins}
    holding = set(held(libraries))
    # A fetch a marketplace needs is in ``fetches`` whether or not a library
    # holds an entry on it, so the fetches to revalidate are read off the held
    # plugins alone (LIB-42).
    held_plugins = [plugin for plugin in plugins if plugin.id in holding]
    live_fetches = _live_fetches(held_plugins, fetches)
    revalidator = Revalidator(live_fetches) if live_fetches else None
    revalidate = None if revalidator is None else revalidator.revalidate

    skills: list[Skill] = []
    resources = LibraryFiles(revalidate)
    # Each servable tree's record, read once however many plugins share it: a
    # rebuild reads it again, so a live correction shows from the next one.
    # Never a file:// tree's: kb corrects none (SKL-66) and serves the folder in
    # place, so a record there is the operator's file and says nothing of kb.
    in_place = {p.fetch.key for p in plugins if p.fetch.backend == "file"}
    records = {
        key: corrections(Path(record.root))
        for key, record in fetches.items()
        if record.status in SERVABLE and record.root and key not in in_place
    }
    admitted = {}
    for pid, found in harvests.items():
        if found.status != "ok" or found.root is None:
            continue
        plugin = by_id.get(pid)
        record = None if plugin is None else records.get(plugin.fetch.key)
        refused = {}
        if record and plugin is not None:
            fetch_root = Path(fetches[plugin.fetch.key].root)
            refused = _refused(record, found.root, fetch_root)
        admitted[pid] = _admit(found, refused)
    # Filled by the first library that serves each plugin: its own counts.
    served: dict[str, dict[str, int]] = {}
    shadowed: dict[str, list[dict[str, str]]] = {}
    status_libraries: dict[str, dict] = {}

    for lib in libraries:
        entry, own = _serve_library(
            lib,
            by_id,
            harvests,
            admitted,
            resources,
            served,
            shadowed,
        )
        skills += own
        status_libraries[lib.name] = entry

    status_plugins = {
        plugin.id: _plugin_status(
            plugin,
            harvests.get(plugin.id),
            [lib.name for lib in libraries if plugin.id in lib.plugins],
            admitted.get(plugin.id),
            served.get(plugin.id),
            # What the libraries left out of it: files inside its own skills.
            shadowed.get(plugin.id, []),
        )
        if plugin.id in holding
        else _listed_status(plugin)
        for plugin in plugins
    }
    # Config, not revalidation: a live fetch says so whatever is held on it.
    live_keys = {p.fetch.key for p in plugins if is_live(p.fetch)}
    status_fetches = {
        key: _fetch_status(record, key in live_keys) for key, record in fetches.items()
    }

    commands = {pid: _commands(harvests[pid]) for pid in admitted}
    corrected: dict[str, tuple[dict, ...]] = {}
    for pid, kept in admitted.items():
        plugin, root = by_id.get(pid), harvests[pid].root
        record = None if plugin is None else records.get(plugin.fetch.key)
        if record and root is not None:
            fetch_root = Path(fetches[plugin.fetch.key].root)
            rows = _corrected(kept.skills, root, fetch_root, record)
            if rows:
                corrected[pid] = tuple(rows)
    index = SkillIndex(skills)
    return Snapshot(
        generation=generation,
        built=now(),
        index=index,
        resources=resources,
        catalogue=Catalogue(
            index,
            resources,
            revalidate,
            [
                LibraryText(
                    lib.name,
                    lib.description.strip(),
                    lib.notes.strip(),
                    lib.list_skills,
                    tuple(
                        (pid, by_id[pid].name) for pid in lib.plugins if pid in by_id
                    ),
                )
                for lib in libraries
            ],
        ),
        prompts=(),
        status={
            "marketplaces": {
                name: _marketplace_status(state)
                for name, state in (marketplaces or {}).items()
            },
            "libraries": status_libraries,
            "plugins": status_plugins,
            "fetches": status_fetches,
        },
        live=revalidator,
        libraries=tuple(libraries),
        plugins=tuple(plugins),
        commands=commands,
        agent_files={pid: harvests[pid].agents for pid in admitted},
        rule_files={pid: harvests[pid].rules for pid in admitted},
        skill_dirs={pid: _skill_folders(harvests[pid]) for pid in admitted},
        corrections=corrected,
    )


def _skill_folders(harvested: Harvest) -> tuple[str, ...]:
    """A harvested plugin's skill folders, as the plugin names them."""
    root = harvested.root or Path()
    return tuple(_relative(path, root) for path in harvested.skill_dirs)


def _commands(harvested: Harvest) -> PluginCommands:
    """A harvested plugin's prompt files, and the entries that read them."""
    dirs = harvested.command_dirs
    return PluginCommands(
        selected=harvested.prompts,
        claude=frozenset(harvested.claude_prompts),
        command_dirs=dirs,
        entries=harvest.command_entries(harvested.prompts, dirs),
    )


def _serve_library(
    lib: Library,
    by_id: dict[str, Plugin],
    harvests: dict[str, Harvest],
    admitted: dict[str, _Admitted],
    resources: LibraryFiles,
    served: dict[str, dict[str, int]],
    shadowed: dict[str, list[dict[str, str]]],
) -> tuple[dict, list[Skill]]:
    """One library's plugins in order: its ``/health`` entry and its skills.

    Each plugin's skills take their addresses here, in the library's folder for
    the plugin (``folder_for``): each library's is its own copy of the skill.
    Registers the library's files on ``resources`` as it goes. ``served`` is
    written for a plugin the first time any library serves it, since it is the
    plugin's own and the same in every library. Its ``prompts``, ``agents``
    and ``rules`` counts are the plugin's selected prompt files and the agent
    and rule files it found, until the plugin layer says what it served
    (``SkillServing._narrowed``), and so are the library's. ``shadowed`` -- its
    library files that lie inside its own skills -- depends on the folder each
    library gives it, so every library adds what it finds.
    """
    claims = _Claims()
    lib_categories = frozenset(lib.categories)
    entry: dict = {
        "description": lib.description,
        "categories": list(lib.categories),
        "plugins": list(lib.plugins),
        "skills": 0,
        "prompts": 0,
        "files": 0,
        "agents": 0,
        "rules": 0,
    }
    conflicts: dict[str, str] = {}
    skills: list[Skill] = []
    for pid in lib.plugins:
        plugin = by_id[pid]
        if pid not in admitted:
            continue
        harvested = harvests[pid]
        root = harvested.root or Path()
        own = [
            replace(
                skill,
                library=lib.name,
                folder=folder_for(lib, plugin),
                category=plugin.category,
                tags=plugin.labels,
                library_categories=lib_categories,
                live=is_live(plugin.fetch),
            )
            for skill in admitted[pid].skills
        ]
        files, inside = _outside_skills(lib.name, own, admitted[pid].files)
        rows = shadowed.setdefault(pid, [])
        rows += [row for row in inside if row not in rows]
        conflict = claims.conflict(lib.name, own, files)
        if conflict is not None:
            conflicts[pid] = conflict
            continue
        claims.claim(lib.name, pid, own, files)
        skills += own
        resources.add(
            lib.name,
            root,
            files,
            list(harvested.skill_dirs),
            plugin=plugin,
            library_categories=lib_categories,
            agent_paths=[root / a for a in harvested.agent_paths],
        )
        counts = {
            "skills": len(own),
            "prompts": len(harvested.prompts),
            "files": len(files),
            "agents": len(harvested.agents),
            "rules": len(harvested.rules),
        }
        served.setdefault(pid, counts)
        for key, count in counts.items():
            entry[key] += count
    if lib.error:
        entry["error"] = lib.error
    if conflicts:
        entry["conflicts"] = conflicts
        entry["plugins"] = [pid for pid in lib.plugins if pid not in conflicts]
    if lib.dependencies:
        entry["dependencies"] = {k: list(v) for k, v in lib.dependencies.items()}
    if lib.unresolved:
        entry["unresolved"] = [dict(row) for row in lib.unresolved]
    return entry, skills


def _marketplace_status(state: MarketplaceState) -> dict:
    """One marketplace's ``/health`` entry (HTTP-51).

    Its catalogue's own name only where it differs from the configured one,
    which is the name everything else here uses (LIB-41).
    """
    entry: dict = {"fetch": state.fetch, "plugins": list(state.plugins)}
    if state.skipped:
        entry["skipped"] = [dict(row) for row in state.skipped]
    if state.error:
        entry["error"] = state.error
    if state.catalogue_name and state.catalogue_name != state.name:
        entry["name"] = state.catalogue_name
    return entry


def _plugin_status(
    plugin: Plugin,
    harvested: Harvest | None,
    libraries: list[str],
    admitted: _Admitted | None,
    served: dict[str, int] | None,
    left_out: list[dict[str, str]],
) -> dict:
    """One plugin's entry in ``/health``: what it is, and what it yielded."""
    entry: dict = {
        "status": harvested.status if harvested is not None else "failed",
        "fetch": plugin.fetch.key,
        "root": plugin.subdir,
        "category": plugin.category,
        "tags": sorted(plugin.tags),
        "keywords": sorted(plugin.keywords),
        **({"version": plugin.version} if plugin.version else {}),
        "libraries": libraries,
        # Already scrubbed and unrooted by with_manifest, which had the root.
        **({"notes": list(plugin.notes)} if plugin.notes else {}),
    }
    if harvested is None or admitted is None:
        # A harvest that is not ok carries why; one that never got a root has
        # nothing to say, and the key is typed as a string.
        entry["error"] = (harvested.error if harvested is not None else None) or (
            "not harvested"
        )
        return entry
    # The plugin's own counts, library-independent: what a library gets from
    # it. Its prompts are the files its harvest selected, parsed or not, and
    # its agents and rules the agent and rule files it found, until the plugin
    # layer says what it served of them (P9, AGT-14, HTTP-57).
    counts = served or {
        "skills": len(admitted.skills),
        "prompts": len(harvested.prompts),
        "files": len(admitted.files),
        "agents": len(harvested.agents),
        "rules": len(harvested.rules),
    }
    entry.update(counts)
    entry["built"] = harvested.built
    skipped = [*admitted.skipped, *left_out]
    if skipped:
        entry["skipped"] = skipped
    return entry


def _listed_status(plugin: Plugin) -> dict:
    """The ``/health`` entry of a plugin no library holds (HTTP-52): what the
    index says of it, since nothing of its fetch or its root is known."""
    return {
        "status": "listed",
        "fetch": plugin.fetch.key,
        "category": plugin.category,
        "tags": sorted(plugin.tags),
        "keywords": sorted(plugin.keywords),
        "libraries": [],
    }


def _fetch_status(record: FetchRecord, live: bool) -> dict:
    """One fetch's ``/health`` entry, which the published contract describes.

    ``built`` and ``fingerprint`` describe the tree being served, so only a
    record that has one carries them: a failed fetch published an empty
    fingerprint and a timestamp for a tree nobody can read, which an operator
    cannot tell from a real one.
    """
    return {
        "status": record.status,
        **(
            {"built": record.built, "fingerprint": record.fingerprint}
            if record.status in SERVABLE
            else {}
        ),
        # Config, so it is here rather than in the counters /health merges
        # in: an operator has to be able to see that a fetch is live even
        # before anything has read one of its files.
        **({"live": True} if live else {}),
        # A failed record carries why it failed; a stale one why what is being
        # served stopped moving.
        **({"error": record.error} if record.error else {}),
    }


def log_changes(before: dict[str, dict], after: dict[str, dict]) -> None:
    """One log line for each thing a new snapshot changed.

    ``/health`` is where the state of every fetch, plugin and library can be
    read, and nothing reads it unprompted; the log is where a change of that
    state is *noticed*. So a fetch that fails, goes stale or recovers says so
    once, with its reason, when it happens -- at boot, where ``before`` is
    empty, and on every rebuild after -- and says nothing while it stays as it
    was. A library says what it serves whenever that count or its error
    changes, and once each agent or prompt it renames or leaves unserved; a
    plugin says once what it skips and once why it failed; a marketplace says
    once why its catalogue could not be read (HTTP-53), and nothing of what it
    skips.
    """
    for key, now_ in after.get("fetches", {}).items():
        was = before.get("fetches", {}).get(key, {})
        state, error = now_.get("status"), now_.get("error")
        if (state, error) == (was.get("status"), was.get("error")):
            continue
        if state == "failed":
            log.error("fetch %s failed: %s", key, error)
        elif state == "stale":
            log.warning(
                "fetch %s is stale, still serving its last tree: %s", key, error
            )
        else:
            log.info("fetch %s is ok", key)

    for pid, now_ in after.get("plugins", {}).items():
        was = before.get("plugins", {}).get(pid, {})
        if now_.get("status") == "failed" and (
            (now_.get("status"), now_.get("error"))
            != (was.get("status"), was.get("error"))
        ):
            log.error("plugin %s failed: %s", pid, now_.get("error"))
        known = {row["path"] for row in was.get("skipped", ())}
        for row in now_.get("skipped", ()):
            if row["path"] not in known:
                log.warning("plugin %s skips %r: %s", pid, row["path"], row["reason"])
        noted = set(was.get("notes", ()))
        for note in now_.get("notes", ()):
            if note not in noted:
                log.warning("plugin %s: %s", pid, note)
        said_before = was.get("corrected", ())
        for row in now_.get("corrected", ()):
            if row not in said_before:
                log.info("plugin %s corrects %r: %s", pid, row["path"], _said(row))

    for name, now_ in after.get("marketplaces", {}).items():
        was = before.get("marketplaces", {}).get(name, {})
        if now_.get("error") and now_.get("error") != was.get("error"):
            log.warning("marketplace %s: %s", name, now_["error"])

    for name, now_ in after.get("libraries", {}).items():
        was = before.get("libraries", {}).get(name, {})
        watched = (
            "skills",
            "prompts",
            "files",
            "agents",
            "rules",
            "error",
            "conflicts",
            "renamed",
            "unserved",
        )
        if all(now_.get(k) == was.get(k) for k in watched):
            continue
        kinds = [("skills", "skill"), ("prompts", "prompt"), ("files", "file")]
        if now_.get("agents"):
            kinds.append(("agents", "agent"))
        if now_.get("rules"):
            kinds.append(("rules", "rule"))
        counts = [_count(now_.get(key, 0), noun) for key, noun in kinds]
        log.info(
            "library %s is serving %s and %s",
            name,
            ", ".join(counts[:-1]),
            counts[-1],
        )
        if now_.get("error") and now_.get("error") != was.get("error"):
            log.warning("library %s: %s", name, now_["error"])
        for pid, message in now_.get("conflicts", {}).items():
            if message != was.get("conflicts", {}).get(pid):
                log.error("library %s: plugin %s: %s", name, pid, message)
        for key, message in now_.get("renamed", {}).items():
            if message != was.get("renamed", {}).get(key):
                prompt = key.removeprefix("prompt:")
                kind = "agent" if prompt == key else "prompt"
                log.info("library %s serves %s %s: %s", name, kind, prompt, message)
        unserved = was.get("unserved", ())
        for row in now_.get("unserved", ()):
            if row not in unserved:
                log.warning(
                    "library %s: plugin %s: %s %s is not served: %s",
                    name,
                    row["plugin"],
                    row["kind"],
                    row["path"],
                    row["reason"],
                )


def _said(row: Mapping) -> str:
    """One ``corrected`` row as the log says it (SKL-67): folder, name, each value."""
    pieces = []
    if "folder" in row:
        pieces.append(f"folder {row['folder']['from']!r} to {row['folder']['to']!r}")
    if "name" in row:
        pieces.append(f"name {row['name']['from']!r} to {row['name']['to']!r}")
    for value in row.get("values", ()):
        pieces.append(f"{value['key']} {value['from']!r} to {value['to']!r}")
    return ", ".join(pieces)


@dataclass(frozen=True)
class _Admitted:
    """What of one plugin the address space has room for, library-independent."""

    skills: list[Skill]
    files: list[str]
    skipped: list[dict[str, str]]


def _admit(harvested: Harvest, refused: Mapping[str, str] | None = None) -> _Admitted:
    """What of one plugin the address space has room for, and what it has not.

    Returns the skills and library files to serve, and a
    ``skipped`` row -- the plugin-relative path and the reason -- for
    everything left out. A skipped thing is a defect in the plugin, not a
    failure of it: the rest serves, and ``/health`` says what is missing and
    why. Decided per plugin, not per library: a plugin's skills share one
    folder in any library (``folder_for``), so two of them meet below it as
    their names meet. Where a library file lies against them is the library's
    question, answered by ``_outside_skills``.

    A skill is left out when its frontmatter ``name`` breaks the Agent Skills
    naming rule or differs from its directory's name (a skill that is the whole
    plugin excepted) -- SEP-2640 makes the name the last segment of the
    address, so anything else mints a URI that does not resolve, or invents a
    folder -- and when a skill before it already has its name, and so its
    address, as one tree reaching a skill through two skill folders does.

    A library file is left out when it is named like an index the server
    generates.

    A prompt's or an agent's name is the plugin layer's to check, and to claim
    (PLG-25, AGT-6, AGT-8).
    """
    skipped: list[dict[str, str]] = []

    def skip(path: str, reason: str) -> None:
        # Not logged here: a snapshot is rebuilt on every refresh, and this
        # would repeat the same line each time. ``log_changes`` says it once.
        skipped.append({"path": path, "reason": reason})

    root = harvested.root or Path()
    served: dict[str, Skill] = {}
    for skill in harvested.skills:
        path = skill.path
        where = _relative(path, root)
        problem = naming_problem(skill.name)
        # A plugin that is one skill has no directory of its own to match: its
        # root is wherever the cache put it, a commit hash for a git fetch.
        at_root = where == "."
        if problem is None and not at_root and skill.name != path.name:
            problem = f"name {skill.name!r} differs from its directory {path.name!r}"
        if problem is None and skill.name in served:
            first = _relative(served[skill.name].path, root)
            problem = f"{skill.name} is already served by {first}"
        # A folder the export left unrenamed for a collision says why (SKL-68).
        problem = (refused or {}).get(where, problem)
        if problem is not None:
            skip(where, problem)
            continue
        served[skill.name] = skill

    files: list[str] = []
    for rel in harvested.files:
        name = PurePosixPath(rel).name
        if name in RESERVED_NAMES:
            skip(rel, f"{name} is the name of an index the server generates")
            continue
        files.append(rel)
    return _Admitted(list(served.values()), files, skipped)


def _outside_skills(
    library: str, skills: Sequence[Skill], files: Sequence[str]
) -> tuple[list[str], list[dict[str, str]]]:
    """The plugin's library files that do not lie against its own skills here.

    A file whose address is one of the plugin's skills', or lies inside one,
    is left out -- the skill answers that URI, so the file could be listed and
    never read, or read only under a scope that hides the skill -- with a
    ``skipped`` row saying which skill. Asked per library, because a skill's
    address is: ``loki/notes.md`` lies inside the main plugin's ``loki`` and
    beside a nested plugin's. Another plugin's skills are ``_Claims``'.
    """
    roots = sorted(
        (s.address.removeprefix(f"{library}/") for s in skills), key=len, reverse=True
    )
    kept: list[str] = []
    skipped: list[dict[str, str]] = []
    for rel in files:
        inside = next((r for r in roots if _overlap(rel, r)), None)
        if inside is None:
            kept.append(rel)
        else:
            reason = f"its address lies inside the skill at {inside}"
            skipped.append({"path": rel, "reason": reason})
    return kept, skipped


def unrooted(text: str, root: Path) -> str:
    """``text`` with the plugin's root taken out of any path it quotes.

    A parse or read error names the file it failed on, absolutely; in ``/health``
    that would be the cache path ``_relative`` keeps out of every other row.
    Public because the server reads a marketplace off the same kind of root
    and publishes what went wrong the same way.
    """
    for base in (root.resolve(), root):
        text = text.replace(f"{base}/", "")
    return text


def _relative(path: Path, root: Path) -> str:
    """``path`` as the plugin names it: relative to its root, never absolute.

    ``/health`` is unauthenticated, so a cache path does not belong in it. A
    harvest resolves the root it walks, so either spelling may be the prefix.
    """
    for base in (root, root.resolve()):
        if path.is_relative_to(base):
            return path.relative_to(base).as_posix()
    return path.name


def _corrected(
    skills: Sequence[Skill], root: Path, fetch_root: Path, record: Mapping[str, dict]
) -> list[dict]:
    """The ``/health`` rows of ``skills`` the export's ``record`` says were
    corrected (SKL-67), in ``skills``' order.

    The record is keyed by folder relative to the fetch's root, and a row's
    ``path`` is relative to the plugin's, ``.`` for a plugin that is the skill.
    Both spellings of either root may prefix a skill's folder, as ``_relative``
    allows. The strings are upstream's, so each passes through ``scrub``:
    ``/health`` is unauthenticated, and a name is no place for a credential to
    be published from.

    An entry not shaped as kb writes it gives no row rather than an error: the
    tree is served whatever its record says, so a damaged record costs a row,
    never the build.
    """
    rows = []
    for skill in skills:
        found = record.get(_relative(skill.path, fetch_root))
        if not isinstance(found, dict):
            continue
        row: dict = {"path": _relative(skill.path, root)}
        if (folder := _strings(found.get("folder"), ("from", "to"))) is not None:
            row["folder"] = {k: PurePosixPath(v).name for k, v in folder.items()}
        if (name := _strings(found.get("name"), ("from", "to"))) is not None:
            row["name"] = name
        values = found.get("values")
        values = [
            value
            for item in (values if isinstance(values, list) else ())
            if (value := _strings(item, ("key", "from", "to"))) is not None
        ]
        if values:
            row["values"] = values
        if len(row) > 1:
            rows.append(row)
    return rows


def _refused(
    record: Mapping[str, dict], root: Path, fetch_root: Path
) -> dict[str, str]:
    """The reason each folder the export left unrenamed gives, by its folder
    relative to the plugin root (SKL-68): the record's ``skipped`` entries
    inside the plugin, scrubbed, as ``/health`` is unauthenticated."""
    refused = {}
    for folder, found in record.items():
        reason = found.get("skipped") if isinstance(found, dict) else None
        if not isinstance(reason, str):
            continue
        path = fetch_root / folder
        for base in (root, root.resolve()):
            if path.is_relative_to(base):
                refused[path.relative_to(base).as_posix()] = scrub(reason)
                break
    return refused


def _strings(item: object, keys: tuple[str, ...]) -> dict | None:
    """``item``'s ``keys``, scrubbed, when it is a dict holding a str at each."""
    if isinstance(item, dict) and all(isinstance(item.get(k), str) for k in keys):
        return {k: scrub(item[k]) for k in keys}
    return None


def _within(address: str, root: str) -> bool:
    """Whether ``address`` is ``root`` or lies under it, segment-wise."""
    return address == root or address.startswith(f"{root}/")


def _overlap(a: str, b: str) -> bool:
    """Whether either address is the other or lies under it.

    Both directions matter: a file inside a skill shadows the skill's file, and a
    skill under a file's address turns that address into a directory that must
    serve nothing.
    """
    return _within(a, b) or _within(b, a)


@dataclass
class _Claims:
    """What one library's plugins serve so far, so a later one cannot shadow it.

    Two plugins feeding one library can mint the same skill URI or the same
    library-level file URI, and a reader could reach
    only one of each. Serving half of the later plugin would be worse than
    serving none of it -- its skills cite its own files -- so a conflict fails
    that plugin in this library. Overlap counts, not only equality: a library
    file inside another plugin's skill, or a skill inside another plugin's
    skill, overlaps it, in either direction.

    Per library, because addresses are: the same two plugins in two libraries
    are two independent questions, and a plugin failed here serves normally
    there.
    """

    skills: dict[str, str] = field(default_factory=dict)
    files: dict[str, str] = field(default_factory=dict)

    def conflict(
        self,
        library: str,
        skills: list[Skill],
        files: list[str],
    ) -> str | None:
        """Why these cannot be served beside the claims, or None."""
        for skill in skills:
            root = f"{SCHEME}{skill.address}"
            for claimed, owner in self.skills.items():
                if _overlap(root, claimed):
                    return _taken(uri_for(skill), owner)
            for uri, owner in self.files.items():
                if _overlap(uri, root):
                    return _taken(uri, owner)
        for rel in files:
            uri = f"{SCHEME}{library}/{rel}"
            claims = (*self.files.items(), *self.skills.items())
            owner = next((o for c, o in claims if _overlap(uri, c)), None)
            if owner is not None:
                return _taken(uri, owner)
        return None

    def claim(
        self,
        library: str,
        plugin: str,
        skills: list[Skill],
        files: list[str],
    ) -> None:
        for skill in skills:
            self.skills.setdefault(f"{SCHEME}{skill.address}", plugin)
        for rel in files:
            self.files.setdefault(f"{SCHEME}{library}/{rel}", plugin)


def _taken(what: str, owner: str) -> str:
    return f"conflict: {what} is already served by plugin '{owner}'"


def _live_fetches(
    plugins: Iterable[Plugin], fetches: dict[str, FetchRecord]
) -> list[tuple[Fetch, Path]]:
    """Every live fetch that has a tree, paired with the tree it is served from.

    Taken from the records rather than from the cache layout, for the same
    reason ``fingerprint`` is: an export is keyed by its version, and the one
    to revalidate into is the one *this* snapshot serves.
    """
    found: dict[str, tuple[Fetch, Path]] = {}
    for plugin in plugins:
        fetch = plugin.fetch
        record = fetches.get(fetch.key)
        if not is_live(fetch) or record is None or fetch.key in found:
            continue
        if record.status not in SERVABLE or record.root is None:
            continue
        found[fetch.key] = (fetch, Path(record.root))
    return list(found.values())


def stale(record: FetchRecord, error: str) -> FetchRecord:
    """``record`` still served, marked stale, carrying why the refresh failed.

    ``built`` is left alone on purpose: it dates the tree being served, and
    that tree is the one this record already held. A refresh that fails
    changes what is *known* about the fetch, never what is on disk for it.
    """
    return replace(record, status="stale", error=error)


def failed_fetch(key: str, error: str) -> FetchRecord:
    return FetchRecord(
        key=key, status="failed", root=None, fingerprint={}, built=now(), error=error
    )


def failed_plugin(plugin: Plugin, error: str) -> Harvest:
    return Harvest(id=plugin.id, root=None, status="failed", error=error, built=now())
