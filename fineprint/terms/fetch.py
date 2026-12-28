"""Get a terms page the user was sent a link to. Never crawls, never follows anything else.

A page is fetched only when all of this holds: the link is in a message the user received, it points
to the sender's own site, and the user has a plan with that sender. Otherwise a stranger could learn
that an address is read just by sending it a "terms" link.
"""

from __future__ import annotations

import ipaddress
import json
import socket
from pathlib import Path
from typing import Protocol
from urllib.parse import urljoin, urlsplit

import httpx

from fineprint.ingest.models import site_of

USER_AGENT = "FinePrint/0.1 (personal terms reader; fetches one page at a time)"
MAX_BYTES = 2_000_000
MAX_REDIRECTS = 3
TIMEOUT = httpx.Timeout(10.0)


class FetchError(Exception):
    """The page could not or should not be fetched. The message is shown to the user."""


class Fetcher(Protocol):
    def fetch(self, url: str, sender_domain: str) -> str: ...


class DemoFetcher:
    """Serves the synthetic terms from disk, so the demo needs no network."""

    def __init__(self, folder: Path) -> None:
        self._folder = folder
        self._index: dict[str, str] = json.loads(
            (folder / "index.json").read_text(encoding="utf-8")
        )

    def fetch(self, url: str, sender_domain: str) -> str:
        name = self._index.get(url)
        if name is None:
            raise FetchError("this demo has no copy of that page")
        return (self._folder / name).read_text(encoding="utf-8")


def _is_public(address: str) -> bool:
    ip = ipaddress.ip_address(address)
    return ip.is_global and not ip.is_multicast


def check_url(url: str, sender_domain: str) -> str:
    """Return the host if the address is safe to fetch, otherwise say why not."""
    parts = urlsplit(url)
    host = (parts.hostname or "").rstrip(".")
    if parts.scheme != "https":
        raise FetchError("the link is not a secure https address")
    if not host or parts.username or parts.port not in {None, 443}:
        raise FetchError("the link is not an ordinary web address")
    if site_of(host) != sender_domain:
        raise FetchError(f"the link goes to {host}, not to the sender's own site")
    return host


def _check_addresses(host: str) -> None:
    try:
        found = {str(info[4][0]) for info in socket.getaddrinfo(host, 443, type=socket.SOCK_STREAM)}
    except OSError as exc:
        raise FetchError("the site could not be found") from exc
    if not found or not all(_is_public(a) for a in found):
        raise FetchError("the link points inside a private network")


class HttpFetcher:
    def __init__(self, client: httpx.Client | None = None) -> None:
        # trust_env is off so no cookie jar, .netrc login or proxy setting can leak into the request.
        self._client = client or httpx.Client(
            trust_env=False, timeout=TIMEOUT, follow_redirects=False
        )

    def fetch(self, url: str, sender_domain: str) -> str:
        for _ in range(MAX_REDIRECTS + 1):
            _check_addresses(check_url(url, sender_domain))
            try:
                with self._client.stream("GET", url, headers={"User-Agent": USER_AGENT}) as reply:
                    self._check_peer(reply)
                    if reply.is_redirect:
                        url = urljoin(url, reply.headers.get("location", ""))
                        continue
                    return self._read(reply)
            except httpx.HTTPError as exc:
                raise FetchError(f"the page did not load ({type(exc).__name__})") from exc
        raise FetchError("the link redirects too many times")

    @staticmethod
    def _check_peer(reply: httpx.Response) -> None:
        """Look at the address actually connected to, in case DNS changed since the first check."""
        stream = reply.extensions.get("network_stream")
        peer = stream.get_extra_info("server_addr") if stream else None
        if peer and not _is_public(str(peer[0])):
            raise FetchError("the link points inside a private network")

    @staticmethod
    def _read(reply: httpx.Response) -> str:
        if reply.status_code != 200:
            raise FetchError(f"the site answered with error {reply.status_code}")
        kind = reply.headers.get("content-type", "").split(";")[0].strip().lower()
        if kind not in {"text/html", "application/xhtml+xml", "text/plain"}:
            raise FetchError(
                f"the link is a {kind or 'unknown'} file, which this version cannot read"
            )
        body = b""
        for part in reply.iter_bytes():
            body += part
            if len(body) > MAX_BYTES:
                raise FetchError("the page is too large")
        return body.decode(reply.encoding or "utf-8", errors="replace")
