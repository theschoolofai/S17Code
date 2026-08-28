"""A capability that reads a URL must not be able to read this deployment.

`fetch_url` is a registered capability, so any prompt can cause one, and the
researcher fetches every URL a search returns. Nothing checked where those
URLs pointed: loopback, RFC1918 and `169.254.169.254` are all absolute http
URLs and all passed the contract. The fetched page then becomes ordinary run
evidence.

Checking only the URL the caller typed is not enough either, because
`follow_redirects=True` meant a public address answering 302 could still land
the fetch inside the deployment.
"""
from __future__ import annotations

import http.server
import socketserver
import threading

import pytest

from s17code.capabilities import CapabilityError, default_registry
from s17code.tools import fetch_url
from s17code.urlguard import UnsafeURL, public_http_url

SECRET = "SIMULATED-INSTANCE-CREDENTIAL"


@pytest.fixture()
def internal_server():
    """A stand-in for anything listening on loopback: Ollama, the gateway, us."""

    class Handler(http.server.BaseHTTPRequestHandler):
        def do_GET(self):
            if self.path == "/redirect":
                self.send_response(302)
                self.send_header("Location", "/secret")
                self.end_headers()
                return
            self.send_response(200)
            self.send_header("Content-Type", "text/plain")
            self.end_headers()
            self.wfile.write(SECRET.encode())

        def log_message(self, *args):  # noqa: ARG002 - keep the test output clean
            pass

    server = socketserver.TCPServer(("127.0.0.1", 0), Handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    yield f"http://127.0.0.1:{server.server_address[1]}"
    server.shutdown()
    server.server_close()


@pytest.mark.parametrize("url", [
    "http://127.0.0.1:11434/api/tags",       # the local Ollama, unauthenticated
    "http://localhost:8111/v1/chat",         # the gateway
    "http://169.254.169.254/latest/meta-data/",   # cloud instance credentials
    "http://[::1]:8113/v1/agent/subscriptions",   # this process's control plane
    "http://10.0.0.5/internal",
    "http://192.168.1.1/admin",
    "http://metadata.google.internal/computeMetadata/v1/",
])
def test_the_contract_refuses_a_destination_inside_the_deployment(url) -> None:
    registry = default_registry()
    with pytest.raises(CapabilityError):
        registry.validate("fetch_url", {"url": url})


@pytest.mark.parametrize("url", [
    "https://example.com/a",
    "http://docs.python.org/3/howto/sorting.html",
    "https://93.184.216.34/page",   # a public address literal still passes
])
def test_the_contract_still_accepts_the_public_web(url) -> None:
    registry = default_registry()
    assert registry.validate("fetch_url", {"url": url})["url"] == url


async def test_fetch_url_refuses_loopback_even_when_called_directly(internal_server) -> None:
    """The guard is on the fetch too, not only on the capability contract."""
    with pytest.raises(UnsafeURL):
        await fetch_url(f"{internal_server}/secret")


async def test_a_redirect_into_the_deployment_is_refused(internal_server) -> None:
    """The second destination is a destination. It gets checked like the first."""
    with pytest.raises(UnsafeURL):
        await fetch_url(f"{internal_server}/redirect")


def test_the_guard_reads_an_address_and_not_a_spelling() -> None:
    # Decimal, mapped-IPv6 and trailing-dot spellings of loopback.
    for spelling in ("http://2130706433/", "http://0x7f000001/",
                     "http://[::ffff:127.0.0.1]/", "http://localhost./"):
        with pytest.raises(UnsafeURL):
            public_http_url(spelling)
    # And a scheme that is not the web at all.
    with pytest.raises(UnsafeURL):
        public_http_url("file:///etc/passwd")
