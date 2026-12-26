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

# `/reindex` is unauthenticated: `str(exc)` can carry an internal path or a
# remote URL, so the caller gets this fixed message and the real exception,
# with its traceback, goes to the log instead.
REINDEX_FAILURE_MESSAGE = "reindex failed; see the server log"


def register(mcp: QuickMCP, knowledge_base: KnowledgeBase) -> None:
    """Register the HTTP routes on ``mcp``'s server, beside the MCP transport."""
    # While `server.openapi` is on, kubed-mcp's built-in owns `/openapi.yaml`
    # and refuses to start beside a second route there, so kb registers none.
    if not mcp.config.server.openapi:
        # Built once, here, rather than per request or lazily on first hit: the
        # document describes the routes this function registers, not the
        # catalogue, so nothing about it can change while the process runs.
        spec_yaml = yaml.safe_dump(build_spec(), sort_keys=False, width=100)

        @mcp.custom_route("/openapi.yaml", methods=["GET"])
        async def openapi_yaml(_request: Request) -> Response:
            """This HTTP surface as OpenAPI 3.1.

            Unauthenticated, like the probes: there is no auth on this server
            at all, so there is no credential to gate a description of it
            behind.
            """
            return Response(spec_yaml, media_type="text/yaml")

    @mcp.custom_route("/reindex", methods=["POST"])
    async def reindex(_request: Request) -> JSONResponse:
        """Rebuild every fetch now, and report the catalogue that results.

        Unauthenticated on purpose. This server is read-only, and the endpoint
        takes no input: it re-reads exactly this generation's fetches, the
        marketplaces' and the held plugins' (HTTP-12), which the background
        loop would re-read on its own anyway. There
        is nothing here to authorise that the config has not already decided.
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
