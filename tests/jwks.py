"""A real OIDC issuer for tests: an RSA key set, published over loopback HTTP.

Real HTTP on purpose: kubed-mcp's verifier fetches ``jwks_uri`` itself, and a mocked
fetch would test the mock. Cut down from kubed-mcp's own ``tests/jwks.py``.
"""

from __future__ import annotations

import json
import threading
from collections.abc import Iterator
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any

import pytest
from fastmcp.server.auth.providers.jwt import RSAKeyPair
from joserfc.jwk import RSAKey

KID = "test-key"
AUDIENCE = "https://mcp.example.com"


class Issuer:
    """One issuer: its signing key under ``KID``, its key set served on loopback."""

    def __init__(self) -> None:
        self.keys = RSAKeyPair.generate()
        jwk = RSAKey.import_key(self.keys.public_key).as_dict(private=False)
        body = json.dumps(
            {"keys": [jwk | {"kid": KID, "use": "sig", "alg": "RS256"}]}
        ).encode()
        self.audience = AUDIENCE

        class Handler(BaseHTTPRequestHandler):
            def do_GET(self) -> None:  # the stdlib's name
                self.send_response(200)
                self.send_header("Content-Type", "application/json")
                self.end_headers()
                self.wfile.write(body)

            def log_message(self, *args: object) -> None:
                pass

        self.http = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        # A short poll, so close() doesn't wait out the stdlib's 0.5 s.
        threading.Thread(
            target=self.http.serve_forever, kwargs={"poll_interval": 0.01}, daemon=True
        ).start()
        port = self.http.server_address[1]
        self.issuer = f"http://127.0.0.1:{port}/realms/example"
        self.jwks_uri = f"{self.issuer}/protocol/openid-connect/certs"

    def mint(self) -> str:
        """A JWT this issuer signs, for its audience, good for five minutes."""
        return self.keys.create_token(
            subject="6b0f",
            issuer=self.issuer,
            audience=self.audience,
            expires_in_seconds=300,
            kid=KID,
        )

    def oidc(self) -> dict[str, Any]:
        """The ``oidc`` section's mapping for this issuer."""
        return {
            "issuer": self.issuer,
            "audience": self.audience,
            "jwks_uri": self.jwks_uri,
        }

    def close(self) -> None:
        """Stop serving the key set; a second call does nothing."""
        self.http.shutdown()
        self.http.server_close()


@pytest.fixture(name="issuer")
def issuer_fixture() -> Iterator[Issuer]:
    """Import it into a test module to take ``issuer``."""
    found = Issuer()
    yield found
    found.close()
