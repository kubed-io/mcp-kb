"""The catalogue's health: what ``/health`` shows and ``/reindex`` answers.

kubed-mcp owns ``/health``, ``/started`` and ``/ready``; this is kb's part of
the first, as a component.
"""

from __future__ import annotations

import weakref
from collections.abc import Mapping
from typing import TYPE_CHECKING, ClassVar

from kubed.mcp import Component
from pydantic import BaseModel

if TYPE_CHECKING:
    from kubed.mcp import QuickMCP

    from .server import KnowledgeBase


def report(knowledge_base: KnowledgeBase) -> dict:
    """What the knowledge base is serving, as an operator reads it.

    The catalogue as *loaded*, ignoring any ``Kb-Library`` header, because an
    operator asking what this pod serves wants the real answer. ``status`` is
    ``"degraded"`` when a library lacks a plugin it should serve (``_status``),
    and the maps below it say which and why. Each
    fetch carries the ``built`` timestamp and ``fingerprint`` of the tree being
    served, so "is this pod stale?" is answerable without an MCP client.

    Cheap and free of I/O, which is what ``/health`` needs of it: it reads the
    current snapshot's records and counters.
    """
    snapshot = knowledge_base.snapshot
    return {
        "status": _status(snapshot.status),
        "generation": snapshot.generation,
        "built": snapshot.built,
        "skills": len(snapshot.index),
        "prompts": len(snapshot.prompts),
        "agents": len(snapshot.agents),
        "rules": len(snapshot.rules),
        "marketplaces": snapshot.status.get("marketplaces", {}),
        "libraries": snapshot.status.get("libraries", {}),
        "plugins": snapshot.status.get("plugins", {}),
        # The counters are read at report time, not at build time: a
        # live fetch's reads happen long after its snapshot was made.
        "fetches": {
            key: {**info, **snapshot.stats(key)}
            for key, info in snapshot.status.get("fetches", {}).items()
        },
    }


def _status(status: Mapping[str, Mapping]) -> str:
    """``"degraded"`` when a library lacks a plugin it should serve: one left out
    for a conflict, one that failed to load, or one its ``error`` says is not
    there. Else ``"ok"``: a stale fetch still serves its last tree."""
    plugins = status.get("plugins", {})
    for library in status.get("libraries", {}).values():
        if library.get("conflicts") or library.get("error"):
            return "degraded"
        if any(plugins[pid]["status"] == "failed" for pid in library["plugins"]):
            return "degraded"
    return "ok"


class CatalogueHealth(Component):
    """The catalogue's report under ``components.catalogue`` on ``/health``.

    Built before the knowledge base exists (the config load comes first), so it
    is bound to one afterwards by ``bind``. Unbound, it reports nothing.

    It has no ``ready()``: the knowledge base builds its first snapshot in its
    constructor, before the server exists, so there is no moment this process
    answers and has not loaded. A fetch or a plugin that failed is reported, not
    unready: ``degraded`` never takes the server out, since the rest serves.
    """

    name = "catalogue"
    _bound: ClassVar[weakref.WeakKeyDictionary] = weakref.WeakKeyDictionary()

    def __init__(self) -> None:
        self._mcp: QuickMCP | None = None

    @classmethod
    def bind(cls, mcp: QuickMCP, knowledge_base: KnowledgeBase) -> None:
        cls._bound[mcp] = knowledge_base

    def register(self, mcp: QuickMCP, section: BaseModel | None) -> None:
        self._mcp = mcp

    def health(self, section: BaseModel | None) -> dict | None:
        knowledge_base = self._bound.get(self._mcp) if self._mcp else None
        return None if knowledge_base is None else report(knowledge_base)
