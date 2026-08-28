"""Refuse a URL that points back inside the deployment.

An agent that can be asked to read a URL can be asked to read *any* URL, and
the interesting ones are not on the public web. `http://169.254.169.254/` is
cloud instance credentials; `http://127.0.0.1:11434` is the local Ollama; the
gateway and this process's own control plane are both on loopback. A page
fetched from any of them becomes ordinary run evidence and can surface in the
answer, so "deliver a webhook" and "read a page" are the same privilege
pointed in a dangerous direction.

Two checks, because one is not enough:

* :func:`public_http_url` is pure and is the *contract* check — it refuses a
  non-http(s) scheme, an address literal that is private/loopback/link-local,
  and the hostnames that always mean "inside".
* :func:`resolve_public_host` is the *fetch-time* check. A name like
  ``evil.test`` passes the pure check and resolves to ``127.0.0.1``, so the
  destination has to be inspected after DNS as well.

This does not defend against DNS rebinding, where the answer changes between
the check and the connection. That needs a pinned-address transport and is a
separate layer.
"""
from __future__ import annotations

import asyncio
import ipaddress
import socket
from urllib.parse import urlsplit

__all__ = ["UnsafeURL", "public_http_url", "resolve_public_host"]

#: Names that always mean "this deployment", plus the cloud metadata endpoints.
BLOCKED_HOSTS = frozenset({
    "localhost", "ip6-localhost", "ip6-loopback",
    "metadata", "metadata.google.internal", "metadata.goog",
    "instance-data",
})

#: Suffixes reserved for names that never resolve on the public internet.
BLOCKED_SUFFIXES = ("localhost", ".localhost", ".local", ".internal", ".home.arpa")


class UnsafeURL(ValueError):
    """A URL names a destination inside the deployment rather than the web."""


def _address_is_internal(address: ipaddress.IPv4Address | ipaddress.IPv6Address) -> bool:
    if address.is_private or address.is_loopback or address.is_link_local:
        return True
    if address.is_reserved or address.is_multicast or address.is_unspecified:
        return True
    # ::ffff:127.0.0.1 and friends: judge the address they actually reach.
    mapped = getattr(address, "ipv4_mapped", None)
    if mapped is not None and _address_is_internal(mapped):
        return True
    sixtofour = getattr(address, "sixtofour", None)
    return bool(sixtofour is not None and _address_is_internal(sixtofour))


def _as_address(host: str) -> ipaddress.IPv4Address | ipaddress.IPv6Address | None:
    """The address a host literal denotes, in any spelling a client accepts.

    ``http://2130706433/`` and ``http://0x7f000001/`` both reach loopback, so a
    guard that only understands dotted quads is a guard that can be spelled
    around.
    """
    candidate = host.strip("[]")
    try:
        return ipaddress.ip_address(candidate)
    except ValueError:
        pass
    try:
        packed = int(candidate, 16) if candidate.lower().startswith("0x") else int(candidate, 10)
    except ValueError:
        return None
    try:
        return ipaddress.ip_address(packed)
    except ValueError:
        return None


def _host_of(url: str, label: str) -> str:
    parts = urlsplit(url)
    if parts.scheme not in {"http", "https"}:
        raise UnsafeURL(f"{label} must be an absolute http(s) URL")
    host = (parts.hostname or "").strip().rstrip(".")
    if not host:
        raise UnsafeURL(f"{label} must name a host")
    return host


def public_http_url(url: str, *, label: str = "url") -> str:
    """Return ``url`` unchanged, or raise :class:`UnsafeURL`.

    Pure: it inspects the URL as written and never resolves a name.
    """
    host = _host_of(url, label)
    lowered = host.lower()
    if lowered in BLOCKED_HOSTS or lowered.endswith(BLOCKED_SUFFIXES):
        raise UnsafeURL(f"{label} points at {host!r}, which is inside this deployment")
    address = _as_address(lowered)
    if address is None:
        return url  # a public-looking name; resolve_public_host checks it later
    if _address_is_internal(address):
        raise UnsafeURL(f"{label} points at the private address {host}")
    return url


async def resolve_public_host(url: str, *, label: str = "url") -> str:
    """Check the URL, then check every address its host resolves to."""
    public_http_url(url, label=label)
    host = _host_of(url, label)
    if _as_address(host.lower()) is not None:
        return url  # already a literal, and already judged above
    loop = asyncio.get_running_loop()
    try:
        infos = await loop.getaddrinfo(host, None, proto=socket.IPPROTO_TCP)
    except OSError as error:
        raise UnsafeURL(f"{label} host {host!r} could not be resolved: {error}") from error
    for info in infos:
        candidate = str(info[4][0]).split("%", 1)[0]
        try:
            address = ipaddress.ip_address(candidate)
        except ValueError:
            continue
        if _address_is_internal(address):
            raise UnsafeURL(f"{label} host {host!r} resolves to the private address {candidate}")
    return url
