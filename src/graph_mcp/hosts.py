"""Which names the server answers to, for the whole server: every path, /mcp included.

A web page can make a browser send requests to any name, and a name can point anywhere: a malicious page can point its
own name at this server ("DNS rebinding") and then talk to it as if it were the same site. Signing in stops such a
page, but a server started with --no-auth doesn't ask for it. So every request must be addressed to a name this server
knows, and a request from a web page (it carries an Origin header) must come from one:

- IP addresses (`10.0.0.5:8769`, `[::1]`): a page can't make a browser send someone else's address as the Host.
- `localhost`.
- The names in the public URLs (the app's `…_PUBLIC_URL`): how a proxy in front, or a name in your network's DNS,
  reaches the server, e.g. `https://app.example.com`.

A request to any other name gets 421 (Misdirected Request), with a hint about the setting.

The public URLs also tell the server which names are reached over HTTPS, so a sign-in cookie, if the app has one, gets
its `Secure` flag behind a proxy even if the proxy's forwarded headers aren't trusted.
"""

from __future__ import annotations

import ipaddress
import json
import logging
import re
from collections.abc import Iterable
from dataclasses import dataclass
from urllib.parse import urlsplit

from starlette.types import ASGIApp, Receive, Scope, Send

log = logging.getLogger(__name__)

LOOPBACK_NAMES = frozenset({"localhost", "127.0.0.1", "::1"})
_REPORTED_LIMIT = 100  # names already reported in the log, so a scanner can't flood it


@dataclass(frozen=True)
class PublicUrl:
    """One address the server is reached at: `https://app.example.com` or `http://nas.local:8769`."""

    scheme: str
    host: str  # lowercase, without brackets or a trailing dot
    port: int | None

    def __str__(self) -> str:
        host = f"[{self.host}]" if ":" in self.host else self.host
        return f"{self.scheme}://{host}" + (f":{self.port}" if self.port else "")


def hostname(value: str) -> str | None:
    """The name in a Host header or URL authority (`App.Example.com.:8769` → `app.example.com`), or None if it
    isn't one."""
    try:
        parts = urlsplit("//" + value.strip())
        _ = parts.port  # raises for a port that isn't a number
    except ValueError:
        return None
    name = (parts.hostname or "").rstrip(".")
    if not name or parts.username is not None or parts.path or parts.query or parts.fragment:
        return None
    return name


def is_ip(name: str) -> bool:
    try:
        ipaddress.ip_address(name)
    except ValueError:
        return False
    return True


def parse_public_urls(values: str | Iterable[str], setting: str) -> tuple[PublicUrl, ...]:
    """Public URLs from a setting: one or more, separated by commas or spaces. Only a scheme, a name and a port: the
    server is always served at the root of its address, never under a path."""
    joined = values if isinstance(values, str) else ",".join(values)
    raw = re.split(r"[\s,]+", joined)
    urls: list[PublicUrl] = []
    for value in filter(None, raw):
        problem = f"{setting}: {value!r} isn't a URL like https://app.example.com or http://192.168.1.5:8769"
        try:
            parts = urlsplit(value)
            port = parts.port
        except ValueError:
            raise ValueError(problem) from None
        scheme = parts.scheme.lower()
        if scheme not in ("http", "https") or not parts.hostname:
            raise ValueError(problem)
        if parts.username is not None or parts.query or parts.fragment:
            raise ValueError(problem)
        if parts.path not in ("", "/"):
            raise ValueError(f"{setting}: {value!r} has a path; the server is only reached at the root of an address")
        url = PublicUrl(scheme, parts.hostname.rstrip("."), port)
        if url not in urls:
            urls.append(url)
    return tuple(urls)


class Hosts:
    """The names a server answers to (see the module's docstring). `setting` names the setting in hints and log
    lines, e.g. MYAPP_PUBLIC_URL."""

    def __init__(self, public_urls: Iterable[PublicUrl] = (), setting: str = "PUBLIC_URL") -> None:
        self.public_urls = tuple(public_urls)
        self.setting = setting
        self.names = frozenset({"localhost", *(u.host for u in self.public_urls)})
        self.https_names = frozenset(u.host for u in self.public_urls if u.scheme == "https")

    def host_ok(self, name: str | None) -> bool:
        return name is not None and (name in self.names or is_ip(name))

    def origin_ok(self, origin: str, host: str | None) -> bool:
        """A page's origin: the request's own name (a page the server itself serves), a known name, or this machine."""
        if origin == "null":  # sandboxed frames, local files: no name to check
            return False
        try:
            parts = urlsplit(origin)
        except ValueError:
            return False
        name = (parts.hostname or "").rstrip(".")
        if parts.scheme not in ("http", "https") or not name:
            return False
        return name == host or name in self.names or name in LOOPBACK_NAMES

    def is_https_name(self, host_header: str) -> bool:
        """Whether a request with this Host header came in through a public HTTPS address."""
        return hostname(host_header) in self.https_names


class HostCheck:
    """ASGI middleware: answer only requests addressed to a known name, and from web pages on one."""

    def __init__(self, app: ASGIApp, hosts: Hosts) -> None:
        self.app = app
        self.hosts = hosts
        self._reported: set[str] = set()

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] not in ("http", "websocket"):
            await self.app(scope, receive, send)
            return
        headers = {k: v for k, v in scope.get("headers", []) if k in (b"host", b"origin")}
        host_header = headers.get(b"host", b"").decode("latin-1")
        host = hostname(host_header) if host_header else None
        setting = self.hosts.setting
        if not self.hosts.host_ok(host):
            self._report("name", host_header or "(none)")
            hint = (
                f"This server doesn't answer to {host_header!r}. If that's how you reach it, add the address to "
                f"{setting} (e.g. https://{host or 'app.example.com'}). Behind a proxy, that's often the proxy's "
                "own name for the server: have the proxy pass on the Host the browser sent (nginx: "
                "proxy_set_header Host $host)."
            )
            await _refuse(scope, send, 421, hint)
            return
        origin = headers.get(b"origin")
        if origin is not None and not self.hosts.origin_ok(origin.decode("latin-1"), host):
            self._report("origin", origin.decode("latin-1"))
            hint = (
                f"Requests from pages on {origin.decode('latin-1')!r} aren't allowed. If that's this server's "
                f"address, add it to {setting}."
            )
            await _refuse(scope, send, 403, hint)
            return
        await self.app(scope, receive, send)

    def _report(self, kind: str, value: str) -> None:
        key = f"{kind}:{value}"
        if key in self._reported or len(self._reported) >= _REPORTED_LIMIT:
            return
        self._reported.add(key)
        log.warning("Refused a request for an unknown %s, %r: see %s", kind, value, self.hosts.setting)


async def _refuse(scope: Scope, send: Send, status: int, message: str) -> None:
    if scope["type"] == "websocket":
        await send({"type": "websocket.close", "code": 1008})
        return
    body = json.dumps({"error": message}).encode()
    await send(
        {
            "type": "http.response.start",
            "status": status,
            "headers": [(b"content-type", b"application/json"), (b"content-length", str(len(body)).encode())],
        }
    )
    await send({"type": "http.response.body", "body": body})


# Headers a proxy adds to say whom it forwards for, and how the request came in.
PROXY_HEADERS = (b"forwarded", b"x-forwarded-for", b"x-forwarded-proto", b"x-forwarded-host", b"x-real-ip")


def proxy_header(scope: Scope) -> str | None:
    """The first header in a request that says a proxy forwarded it, or None. A server without a token (--no-auth)
    refuses such requests: it's meant for this machine only, and a proxy in front would open it to the network, even
    one that addresses its requests to 127.0.0.1. (A proxy that adds none of these headers can't be told apart from
    a program on this machine.)"""
    for name, _ in scope.get("headers", []):
        if name in PROXY_HEADERS:
            return name.decode("latin-1")
    return None


def check_trusted_proxies(value: str, setting: str) -> list[str]:
    """Addresses whose X-Forwarded-For/-Proto headers are believed: IPs or networks, comma-separated, or `*`."""
    entries = [v for v in re.split(r"[\s,]+", value) if v]
    if not entries:
        raise ValueError(f"{setting} is empty; leave it unset for the default, 127.0.0.1.")
    for entry in entries:
        if entry == "*":
            continue
        try:
            ipaddress.ip_network(entry, strict=False)
        except ValueError:
            raise ValueError(f"{setting}: {entry!r} isn't an IP address or a network like 172.16.0.0/12.") from None
    return entries
