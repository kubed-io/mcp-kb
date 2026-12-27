"""Plugins: what the config declares and a marketplace publishes, resolved.

A ``Plugin`` is the unit a library selects and a catalogue harvests. A
``Fetch`` is the tree it lives in -- one URL at one ref, materialised once
however many plugins read it -- and the two are separate because a
marketplace's seven entries are usually seven plugins in *one* repository:
resolving them into one ``Fetch`` is what stops seven clones of it.

Nothing here imports FastMCP, and nothing here resolves a credential: a
``Fetch`` carries the ``BasicAuth`` *reference* its source declared, and
``sources/`` resolves it at the moment it connects.
"""

from __future__ import annotations

import hashlib
import re
from collections.abc import Mapping
from dataclasses import dataclass, field
from typing import TYPE_CHECKING
from urllib.parse import urlsplit

from ..config import BUILTIN_SCHEMES
from .address import Address

if TYPE_CHECKING:
    from ..config import (
        BasicAuth,
        Config,
        MarketplaceConfig,
        PluginConfig,
        SourceConfig,
    )
    from .manifest import Components, Dependency


@dataclass(frozen=True)
class Fetch:
    """One URL at one ref, materialised once into the cache, however many
    plugins read it."""

    key: str
    backend: str
    url: str
    ref: str | None = None
    auth: BasicAuth | None = None
    cache: str = "snapshot"
    refresh_seconds: int | None = None

    @property
    def slug(self) -> str:
        """This fetch's place in the cache: readable, then a digest.

        The readable half is for whoever is looking at the cache directory; the
        digest is what makes it unique, since the readable half is truncated
        and two long keys can flatten onto one prefix. Per ref, because two
        refs of one repository are two trees.
        """
        readable = re.sub(r"[^a-z0-9]+", "-", self.key.lower()).strip("-")[:60]
        return f"{readable}-{hashlib.sha256(self.key.encode()).hexdigest()[:8]}"

    @property
    def live(self) -> bool:
        return self.cache == "live"

    @property
    def scheme(self) -> str:
        """The address scheme, which names the loader that materialises it."""
        return self.key.partition("://")[0]


@dataclass(frozen=True)
class Globs:
    """What a plugin serves, per kind, relative to its root.

    ``None`` for a kind means "nothing was said about it": the plugin's own
    manifest decides, and failing that the conventions. An empty tuple is a
    decision -- serve none of that kind.

    ``skills`` is not globs but the declared skill *folders*, each a skill or
    the parent of skills (``harvest.skill_dirs``), searched after the
    conventional ``skills/``: ``None`` declares none, so ``skills/`` alone is
    read, and ``()`` serves no skill at all.

    ``commands`` is not a kind and serves nothing: it is which of the
    ``prompts`` patterns came from a *command* declaration -- a manifest's
    ``commands`` or an entry's -- because that is a Claude signal and the file
    it selects may sit anywhere, penpot's ``prompts/`` included. A config's own
    ``prompts:`` glob is not a command declaration and leaves it empty.
    Only a declared *folder* is a pattern; ``command_files`` are the ``.md``
    files those declarations list, read as paths and served beside
    ``prompts`` (PLG-21). ``command_dirs`` are the folders as written.

    ``agents`` is ``None`` for the default ``agents/`` scan, as the other kinds
    are, and ``()`` for a plugin that is not Claude-format and so has none.
    """

    skills: tuple[str, ...] | None = None
    prompts: tuple[str, ...] | None = None
    files: tuple[str, ...] | None = None
    commands: tuple[str, ...] = ()
    agents: tuple[str, ...] | None = None
    command_dirs: tuple[str, ...] = ()
    command_files: tuple[str, ...] = ()


@dataclass(frozen=True)
class Plugin:
    """A resolved plugin: its metadata, the tree it lives in, and where in it."""

    id: str
    name: str
    description: str
    category: str | None
    tags: tuple[str, ...]
    keywords: tuple[str, ...]
    version: str | None
    fetch: Fetch
    subdir: str
    globs: Globs
    dialect: str = "auto"
    marketplace: str | None = None
    # A marketplace entry's own components; None for a declared plugin.
    entry: Components | None = None
    strict: bool = True
    # Set by ``with_manifest``: it has a plugin.json or is a marketplace entry,
    # the MCP server names it declares (read, never run), and what its
    # manifest and entry got wrong without failing it.
    claude_format: bool = False
    servers: tuple[str, ...] = ()
    notes: tuple[str, ...] = ()
    # Set by ``with_manifest`` too: each declared skill folder that names one
    # the export renamed, as ``(upstream, served)``. ``upstream`` is the path as
    # the plugin layer quotes it (no ``./``, no trailing ``/``), and ``served``
    # the folder the served tree holds, ``./``-relative. The layer reads
    # ``plugin.json`` off disk, so ``entry_for`` hands it each ``served``, and
    # ``QuietSelection`` drops its note that ``upstream`` is no folder (SRC-57).
    moved_skills: tuple[tuple[str, str], ...] = ()
    # The plugins this one needs (PLG-28). ``marketplace._plugin`` sets the
    # entry's; ``with_manifest`` then makes it the manifest's items, then the
    # entry's, each once.
    dependencies: tuple[Dependency, ...] = ()
    # The marketplaces, by configured name, this plugin's own dependencies may
    # cross to (LIB-45): its marketplace's allowance for an entry, its
    # declaration's for a declared plugin, and never a catalogue's (LIB-49). It
    # asks with it wherever it was pulled in from (LIB-46).
    allows: tuple[str, ...] = ()
    # A marketplace entry as its catalogue publishes it, less ``source``: what
    # kubed-mcp merges with the plugin's ``plugin.json``. None for a declared
    # plugin. Not compared or hashed, as a dict cannot be, and everything it
    # says is in the fields above.
    manifest_entry: Mapping[str, object] | None = field(
        default=None, compare=False, repr=False
    )

    @property
    def address(self) -> str:
        """``<scheme>://<path>[//<subdir>][?ref=<ref>]``: kb's own address for
        the plugin, which kubed-mcp is handed in place of any cache path."""
        key, mark, ref = self.fetch.key.partition("?")
        subdir = f"//{self.subdir}" if self.subdir else ""
        return f"{key}{subdir}{mark}{ref}"

    @property
    def labels(self) -> frozenset[str]:
        """What a selector and a scope match on.

        The ``tags`` and ``keywords`` of the plugin's declaration or its
        marketplace entry, never a ``plugin.json``'s (PLG-17): the two mean
        the same thing to whoever is searching, so they are one set.
        """
        return frozenset(self.tags) | frozenset(self.keywords)


def fetch_for(config: Config, address: Address) -> Fetch:
    """The fetch an address resolves to, through the source that names it."""
    builtin = address.scheme in BUILTIN_SCHEMES
    return source_fetch(None if builtin else config.source(address.scheme), address)


def source_fetch(source: SourceConfig | None, address: Address) -> Fetch:
    """The fetch an address resolves to through ``source``, None for ``file://``."""
    if source is None:
        return Fetch(key=address.key, backend="file", url=address.path, ref=address.ref)

    backend = source.backend
    if backend == "git":
        base = source.url.removeprefix("git+")
    elif backend == "webdav":
        base = source.url.removeprefix("webdav+")
    else:
        base = urlsplit(source.url).path
    return Fetch(
        key=address.key,
        backend=backend,
        url=f"{base.rstrip('/')}/{address.path}",
        ref=address.ref,
        auth=source.auth,
        cache=source.cache,
        refresh_seconds=source.refresh_seconds,
    )


def plugin_from_config(config: Config, plugin: PluginConfig) -> Plugin:
    """One declared plugin, resolved. Its id is its name: ours need no library."""
    address = plugin.address
    return Plugin(
        id=plugin.name,
        name=plugin.name,
        description=plugin.description,
        category=plugin.category,
        tags=tuple(plugin.tags),
        keywords=tuple(plugin.keywords),
        version=plugin.version,
        fetch=fetch_for(config, address),
        subdir=address.subdir,
        globs=Globs(
            skills=_tuple(plugin.skills),
            prompts=_tuple(plugin.prompts),
            files=_tuple(plugin.files),
        ),
        dialect=plugin.dialect,
        allows=tuple(plugin.allow_cross_marketplace_dependencies_on),
    )


def declared_plugins(config: Config) -> list[Plugin]:
    """Every plugin the config declares, in the order it declares them."""
    return [plugin_from_config(config, plugin) for plugin in config.plugins]


def marketplace_fetches(
    config: Config,
) -> dict[str, tuple[MarketplaceConfig, Fetch, Address]]:
    """Each declared marketplace, by name in ``marketplaces:`` order, with the
    fetch and address its catalog is at.

    The address travels with the fetch because the marketplace's own subdir is
    what an entry's relative ``source`` is relative to.
    """
    found: dict[str, tuple[MarketplaceConfig, Fetch, Address]] = {}
    for market in config.marketplaces:
        address = market.address
        found[market.name] = (market, fetch_for(config, address), address)
    return found


def _tuple(patterns: list[str] | None) -> tuple[str, ...] | None:
    return None if patterns is None else tuple(patterns)
