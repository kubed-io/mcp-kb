"""Plain HTTP endpoints served alongside the MCP transport.

Operational, not agent-facing: these answer "what is this pod running?" for a
kubelet probe or a human with curl, and are deliberately outside the MCP
protocol so checking them needs no MCP client.

``/reindex`` and the catalogue's section of ``/health`` read the knowledge
base's current snapshot when they are called, not one captured at
registration, so what they report is what the server is serving right now.
``/health``, ``/started`` and ``/ready`` are kubed-mcp's; ``health.CatalogueHealth``
is how the report reaches ``/health``. ``/openapi.yaml`` describes ``/reindex``
and is the one built once, at registration, and only while ``server.openapi`` is
off; on, kubed-mcp's own document has the path and refuses to start beside a
second route there -- see ``spec/builder.py``.

``/reindex`` is a ``mcp.route``, so kubed-mcp checks its caller's bearer whenever
sign-in is set (HTTP-58); ``/openapi.yaml`` is a ``custom_route``, which it never
checks (HTTP-56). kb reads no ``Authorization`` header itself.
"""

from __future__ import annotations

import logging
import traceback
from typing import TYPE_CHECKING

import yaml
from kubed.mcp import QuickMCP
from starlette.requests import Request
from starlette.responses import JSONResponse, Response

from .config import redact
from .health import report
from .spec import build_spec

if TYPE_CHECKING:
    from .server import KnowledgeBase

log = logging.getLogger(__name__)

# `str(exc)` can carry an internal path or a remote URL, and the caller -- anyone,
# with sign-in off -- should see neither, so the caller gets this fixed message
# and the real exception, with its traceback, goes to the log instead.
REINDEX_FAILURE_MESSAGE = "reindex failed; see the server log"


def register(mcp: QuickMCP, knowledge_base: KnowledgeBase) -> None:
    """Register the HTTP routes on ``mcp``'s server, beside the MCP transport."""
    # While `server.openapi` is on, kubed-mcp's built-in owns `/openapi.yaml`
    # and refuses to start beside a second route there, so kb registers none.
    if not mcp.config.server.openapi:
        # Built once, here, rather than per request or lazily on first hit: the
        # document describes the routes this function registers, not the
        # catalogue, so nothing about it can change while the process runs.
        document = build_spec(sign_in=mcp.auth is not None)
        spec_yaml = yaml.safe_dump(document, sort_keys=False, width=100)

        @mcp.custom_route("/openapi.yaml", methods=["GET"])
        async def openapi_yaml(_request: Request) -> Response:
            """This HTTP surface as OpenAPI 3.1.

            Open whatever is set, like the probes (HTTP-56): a ``custom_route``,
            which kubed-mcp's sign-in never checks, because a description of
            the surface is no credential to gate behind one.
            """
            return Response(spec_yaml, media_type="text/yaml")

    # A `mcp.route`, so kubed-mcp checks the caller before the handler runs
    # (its AUTH-13), and out of kubed-mcp's own document, which leaves
    # `/reindex` to kb's (HTTP-18).
    @mcp.route("POST", "/reindex", include_in_schema=False)
    async def reindex(_request: Request) -> JSONResponse:
        """Rebuild every fetch now, and report the catalogue that results.

        Open with neither ``auth.token`` nor ``oidc`` set (HTTP-24): the endpoint
        takes no input, and re-reads exactly this generation's fetches, the
        marketplaces' and the held plugins' (HTTP-12), which the background
        loop would re-read on its own anyway. With sign-in set it lets in the
        bearers ``/mcp`` lets in, and kubed-mcp refuses any other with ``401``
        before this runs, so a refused call rebuilds nothing (HTTP-58).
        The response is the catalogue report plus ``rebuilt``, the fetch keys actually
        rebuilt this pass -- with ``force=True`` that is every fetch that did
        not fail identically to how it already had, changed or not, not only
        the ones whose content moved.

        A rebuild that raises something ``build_fetch`` did not already turn
        into a failed record must still answer: this is the only manual
        recovery lever the server has, and an unhandled 500 would take it away
        for good.
        """
        try:
            rebuilt = await knowledge_base.refresh_async(force=True)
        except Exception as exc:  # noqa: BLE001 - recovery must always answer
            # The traceback is how a failure gets fixed, so it is logged whole —
            # but through the redactor, because credentials never reach a log.
            trace = "".join(traceback.format_exception(exc))
            secrets = knowledge_base.config.secrets()
            log.error("reindex failed\n%s", redact(trace, secrets))
            return JSONResponse(
                {"status": "error", "error": REINDEX_FAILURE_MESSAGE}, status_code=500
            )
        return JSONResponse({**report(knowledge_base), "rebuilt": rebuilt})
