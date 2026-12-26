"""The catalogue, served as MCP resources.

MCP already has a primitive for "material an agent reads", and it is the
resource, not the tool. So this is the real interface and kubed-mcp's resource
tools (``tools.py``) are a mirror of it, kept for the clients -- n8n above all --
to which a resource-only server looks empty.

One provider serves the whole address space rather than one provider per skill.
FastMCP's ``SkillsDirectoryProvider`` is the obvious alternative, and it is
wrong here for two reasons that only show up at scale:

- It names a skill after its folder, so two libraries shipping a ``testing/``
  become one, and the loser is not merely shadowed but absent from the
  server. With four libraries and ninety skills that is a matter of time,
  not luck.
- It lists every skill and every manifest, a second copy of what the plugin
  layer already lists.

The listing is the plugin layer's, one ``SKILL.md`` row per skill, plus this
provider's ``_files.md`` rows; the indexes read and are not listed. ``Catalogue``
resolves content on demand, which is the resource half of progressive
disclosure. A library and a folder
are directories too: ``CatalogueProvider.children`` lists one for
``resources/directory/read`` and ``_index.json``, from the same scoped
``Catalogue.directory``.

A skill's own files are not this provider's. kubed-mcp's plugin layer serves
them, from the plugin set ``skills.SkillServing`` publishes, and this provider
answers only what it misses: the indexes, ``_files.md``, the library files and
the plugin-root fallbacks (SKL-30, SKL-31), so it never shadows a skill file.

``resources/templates/list`` carries one fixed row, ``skill://{library}/{+path}``.
It is how a client learns the space exists, and it is never matched: a read
that misses stays a miss, whatever the template would have expanded to. A read
this provider served is named by its kind's pattern, for the call metrics only
(CFG-21), so reading more addresses adds no series.
"""

from __future__ import annotations

import json
import re
from collections.abc import Callable, Sequence
from contextvars import ContextVar
from dataclasses import dataclass
from functools import cache
from typing import Any

from kubed.mcp import (
    Middleware,
    NotFoundError,
    QuickMCP,
    Resource,
    ResourceTemplate,
    TextResource,
)
from kubed.mcp.gateway import prefix, prefixed
from kubed.mcp.protocol import INVALID_PARAMS, MCPError, Provider, VersionSpec, types
from kubed.mcp.skills import FolderNotFound, NameTheIndex

from ..catalogue.uris import (
    INDEX,
    INDEX_JSON,
    LIBRARY_FILES,
    SCHEME,
    Catalogue,
    climbs,
    resolved,
)
from .request import requested_scope

TEMPLATE_URI = "skill://{library}/{+path}"


def as_prefixed(catalogue: Catalogue, p: str | None) -> Catalogue:
    """``catalogue`` as the request's gateway prefix ``p`` leaves it (SKL-69).

    No prefix, no check: the catalogue as it is. Under one, the skills whose
    description the prefix takes past the limit are left out, measured with
    the writer kubed-mcp writes the prefix with. This is the one writer
    ``Catalogue.under`` memoises a prefix's answer for.
    """
    if p is None:
        return catalogue
    return catalogue.under(p, lambda text: prefixed(text, p))


TEMPLATE_DESCRIPTION = (
    "A skill, index or file this server serves: {library} is a library's name"
    " and {path} a path below it. Start at skill://{library}/_index.md;"
    " resources/list lists each skill's SKILL.md by default."
)


@dataclass
class _Served:
    """What kb answered one read as: its pattern, once kb has served it.

    Mutable on purpose. FastMCP runs each provider in a child task, where a
    ``ContextVar`` set is lost; the holder is set in the request's own task and
    shared by reference, so what the provider writes into it survives.
    """

    pattern: str | None = None


_SERVED: ContextVar[_Served | None] = ContextVar("_SERVED", default=None)


def pattern_for(uri: str) -> str:
    """The pattern a served read is labelled by, from its resolved address."""
    parts = (resolved(uri) or uri).removeprefix(SCHEME).split("/")
    last = parts[-1]
    if len(parts) == 2 and last in (INDEX, INDEX_JSON, LIBRARY_FILES):
        return f"{SCHEME}{{library}}/{last}"
    if len(parts) == 3 and last in (INDEX, INDEX_JSON):
        return f"{SCHEME}{{library}}/{{folder}}/{last}"
    return TEMPLATE_URI


def _parameters(pattern: str) -> dict[str, Any]:
    """The JSON schema of a pattern's ``{name}`` and ``{+name}`` placeholders."""
    names = re.findall(r"\{\+?(\w+)\}", pattern)
    return {
        "type": "object",
        "properties": {name: {"type": "string"} for name in names},
        "required": names,
    }


class SkillTemplate(ResourceTemplate):
    """The template row, without a ``mimeType``.

    MCP says to give one only when every match shares a type, and these do not
    (markdown, a JSON ``_manifest``, a library file's guessed type). FastMCP
    defaults an empty one to ``text/plain``, so the wire row drops it.
    """

    def to_mcp_template(self, **overrides: Any) -> types.ResourceTemplate:
        return super().to_mcp_template(**{"mimeType": None, **overrides})


@cache
def _label(pattern: str) -> SkillTemplate:
    """The unlisted template that names a served read, built once per pattern."""
    return SkillTemplate(
        uri_template=pattern, name="skill", parameters=_parameters(pattern)
    )


class CatalogueProvider(Provider):
    """Every ``skill://`` URI, scoped to whoever is asking.

    The scope is applied here rather than in middleware because it is applied on
    *every* call anyway -- ``Catalogue`` has no method that does not take
    the scope. Middleware would be a second place for it to be forgotten.

    An out-of-scope URI resolves to None, which FastMCP reports as an unknown
    resource. That conflation is deliberate and matches ``SkillIndex``: a scoped
    client must not be able to confirm another library's contents from the shape
    of an error.

    The catalogue arrives as a getter, not a value. A refresh builds a new one
    and swaps the server's snapshot; a provider holding the old object would
    serve the generation it was registered in for the life of the process.
    """

    def __init__(self, catalogue: Callable[[], Catalogue]):
        super().__init__()
        self._catalogue = catalogue

    async def _list_resources(self) -> Sequence[Resource]:
        entries = self._catalogue().entries(requested_scope())
        p = prefix()
        return [
            TextResource(
                uri=entry.uri,
                name=entry.name,
                description=prefixed(entry.description, p),
                mime_type=entry.mime_type,
                tags=set(entry.tags),
                # Listing rows are addresses, not content. The body is fetched
                # when the URI is actually read; putting it here would read the
                # whole catalogue off disk to answer "what is there?".
                text="",
            )
            for entry in entries
        ]

    async def _get_resource(
        self, uri: str, version: VersionSpec | None = None
    ) -> Resource | None:
        p = prefix()
        catalogue = as_prefixed(self._catalogue(), p)
        name = uri.removeprefix(SCHEME)
        parent, _, last = uri.rpartition("/")
        if last == INDEX_JSON:
            children = await self.children(parent)
            if children is not None:
                self._mark(uri)
                return TextResource(
                    uri=uri,
                    name=name,
                    description=f"What is in {parent}",
                    mime_type="application/json",
                    # Text a client reads, so it carries the prefix, as this
                    # provider's _index.md and the plugin layer's own
                    # _index.json do (GW-5): one writer.
                    text=prefixed(json.dumps(children, indent=2), p),
                )
        body = catalogue.read(uri, requested_scope())
        if body is None:
            return None
        self._mark(uri)
        return TextResource(
            uri=uri,
            name=name,
            mime_type=catalogue.mime(uri),
            text=prefixed(body, p),
        )

    @staticmethod
    def _mark(uri: str) -> None:
        """Name the read in flight by its pattern, in ``LabelKbReads``'s holder."""
        served = _SERVED.get()
        if served is not None:
            served.pattern = pattern_for(uri)

    async def children(self, uri: str) -> list[dict] | None:
        """A library's or a folder's direct children, as wire ``Resource`` rows.

        What ``resources/directory/read`` and ``_index.json`` list there, from
        ``Catalogue.directory`` under the caller's scope; None for anything
        else, a skill's own folders included, which are the skill provider's.
        """
        p = prefix()
        entries = as_prefixed(self._catalogue(), p).directory(uri, requested_scope())
        if entries is None:
            return None
        return [
            {**entry.as_dict(), "description": prefixed(entry.description, p)}
            for entry in entries
        ]

    async def _list_resource_templates(self) -> Sequence[ResourceTemplate]:
        return [
            SkillTemplate(
                uri_template=TEMPLATE_URI,
                name="skill",
                description=prefixed(TEMPLATE_DESCRIPTION, prefix()),
                # ResourceTemplate requires it; this row is never matched against.
                parameters=_parameters(TEMPLATE_URI),
            )
        ]

    async def _get_resource_template(
        self, uri: str, version: VersionSpec | None = None
    ) -> ResourceTemplate | None:
        """None for a miss; the read's pattern only after kb served it (CFG-21).

        FastMCP asks for it twice in a read: once in its canonical lookup, before
        its middleware chain, when no provider has the URI, and once more when
        ``_get_resource`` misses in the chain. The default would match any listed
        template, turning every miss into a template read and breaking
        ``NameTheFileToRead`` and the rule that out-of-scope reads exactly as
        absent. The holder ``LabelKbReads`` sets is not there yet at the first
        ask, and stays empty on a miss, so a template is never read through. Once kb
        has served the read the holder names its pattern, and kubed-mcp's read
        observer labels the call metric with it instead of the address.
        """
        served = _SERVED.get()
        if served is None or served.pattern is None:
            return None
        return _label(served.pattern)


class NameTheFileToRead(Middleware):
    """Turn a read of a directory address into an error that says what to read.

    A library, a folder and a skill's root are directories, and a directory
    serves nothing. The provider answers None for them like any other missing
    URI, and FastMCP reports ``Resource not found`` -- true, and no help to an
    agent that learned the shorthand elsewhere. This rewrites that one error to
    name the ``_index.md``, ``SKILL.md`` or ``_manifest`` to read instead.

    The hint is answered from the caller's own scope, so it never confirms a
    directory the caller could not have listed: out of scope, the error is the
    same bare one a missing URI gets. The code is unchanged, -32602.

    It is the first of FastMCP's middleware, so it sees the error after
    kubed-mcp's ``_TakeThePrefix`` has named the sent URI in it. On
    ``resources/read``, kubed-mcp's read seam, outside all of them, takes the
    prefix off before this runs, and renames a miss to the sent address after.
    On the ``read_resource`` tool, the nested read arrives as sent. Either way
    the hint is written through ``prefixed`` once (SKL-41), in the gateway form
    that the seam's rename never matches. Taking the prefix off a URI that
    arrived with it, to find the address to hint, is the one strip kb keeps,
    because the gateway's own is private.
    """

    def __init__(self, catalogue: Callable[[], Catalogue]):
        self._catalogue = catalogue

    async def on_read_resource(self, context, call_next):
        try:
            return await call_next(context)
        except (NotFoundError, FolderNotFound) as miss:
            uri = str(context.message.uri)
            p = prefix()
            # The read_resource tool's nested read arrives as sent, and
            # _TakeThePrefix, inside this, takes the prefix off later; a
            # resources/read arrives plain, the read seam having taken it off already.
            received = (
                uri.removeprefix(p) if p and uri.startswith(f"{p}{SCHEME}") else uri
            )
            address = resolved(received)
            hint = None
            # Named only where GW-4 would read the address as kb does: not one
            # with an escaped slash, which it sends nowhere, and not one whose
            # ".." climbs past the library, which it resolves to another address.
            if (
                address is not None
                and "%2f" not in received.lower()
                and not climbs(received)
            ):
                hint = as_prefixed(self._catalogue(), p).hint(
                    address, requested_scope()
                )
            if hint is not None:
                # On the read_resource tool this is the address as sent, dot
                # segments and all, as kubed-mcp names a miss; on resources/read
                # it is the resolved address the seam passed. The prefix is
                # written below.
                hint = hint.replace(address, received.rstrip("/"))
            elif isinstance(miss, FolderNotFound):
                # A folder inside a skill, which kubed-mcp named: its index.
                hint = miss.hint
            if hint is None:
                raise
            # In the gateway form, which never contains the plain address, so the
            # seam's renaming of a miss leaves it as written: once, on both paths.
            hint = prefixed(hint, p)
            raise MCPError(
                code=INVALID_PARAMS,
                message=f"Resource not found: {uri!r}. {hint}",
                data={"uri": uri},
            ) from None


class LabelKbReads(Middleware):
    """Give each read a holder for the pattern kb names it by, for the call metrics.

    FastMCP's aggregate provider runs every provider in a child task, so a
    ``ContextVar`` set inside ``CatalogueProvider`` is lost to the request. A
    mutable holder set here, in the request's own task, is shared by reference
    and survives. One per read, so a read inside the ``read_resource`` tool's
    ``tools/call`` gets its own. It must enclose kubed-mcp's read observer, which
    sits after ``_TakeThePrefix``, so it goes in outside kubed-mcp's FastMCP
    middleware, inside its read seam.
    """

    async def on_read_resource(self, context, call_next):
        token = _SERVED.set(_Served())
        try:
            return await call_next(context)
        finally:
            _SERVED.reset(token)


def register(mcp: QuickMCP, catalogue: Callable[[], Catalogue]) -> None:
    """Publish the catalogue as ``skill://`` resources, read per request.

    After the plugin layer's skills provider, so a skill's file is always its.
    The hints run outside the rest of FastMCP's middleware, kubed-mcp's
    ``_TakeThePrefix`` included, and inside kubed-mcp's read seam, which names a
    miss by the URI the client sent; the hint carries the prefix once: kb's own
    first, then kubed-mcp's for a folder inside a skill.
    QuickMCP has no way to add a middleware outside its own, so it goes first in
    the FastMCP server's list, and ``LabelKbReads`` right after it, so it too
    encloses kubed-mcp's read observer. kubed-mcp hands every provider the plain
    address (GW-4): the prefix off, and dot segments resolved on ``resources/read``.
    """
    mcp.add_provider(CatalogueProvider(catalogue))
    mcp.server.middleware.insert(0, NameTheFileToRead(catalogue))
    mcp.server.middleware.insert(1, LabelKbReads())
    mcp.add_middleware(NameTheIndex())
