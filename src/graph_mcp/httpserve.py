"""Serving over Streamable HTTP behind a Bearer token, for agents that can't start a local process.

Every request, on every path, must be addressed to a name the server knows (see hosts.py): IP addresses, localhost,
and the names in GRAPH_MCP_PUBLIC_URL, the addresses a proxy in front or your network's DNS reaches it at.
"""

from __future__ import annotations

import hmac
import json
from collections.abc import Callable
from typing import Any

import anyio
from mcp.server.mcpserver import MCPServer
from mcp.server.transport_security import TransportSecuritySettings
from starlette.types import ASGIApp, Receive, Scope, Send

from graph_mcp.hosts import HostCheck, Hosts, PublicUrl, proxy_header

LOOPBACK = ("127.0.0.1", "localhost", "::1")
MIN_TOKEN_LENGTH = 32
MCP_PATH = "/mcp"
HEALTH_PATH = "/healthz"
PUBLIC_URL_SETTING = "GRAPH_MCP_PUBLIC_URL"


class BearerAuth:
    """Rejects HTTP requests without the right `Authorization: Bearer <token>`. `/healthz` stays open: 200 when
    `signed_in()` says there's a sign-in, else 503, so a container whose sign-in is gone shows as unhealthy.

    Without a token (--no-auth), it refuses every request a proxy forwarded, `/healthz` included: such a server is for
    this machine only."""

    def __init__(self, app: ASGIApp, token: str | None, signed_in: Callable[[], bool] | None = None) -> None:
        self.app = app
        self.token = token.encode() if token else None
        self.signed_in = signed_in

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)  # lifespan events
            return
        if self.token is None and (header := proxy_header(scope)):
            message = (
                f"This server runs without a token (--no-auth), for this machine only, and doesn't answer through a "
                f"proxy (the request has {header}). Set GRAPH_MCP_TOKEN to put a proxy in front."
            )
            await _respond(send, 403, {"error": message})
            return
        if scope["path"] == HEALTH_PATH:
            if await self._has_sign_in():
                await _respond(send, 200, {"status": "ok"})
            else:
                await _respond(send, 503, {"status": "not signed in"})
            return
        if self.token is not None and not self._authorized(scope):
            await _respond(send, 401, {"error": "unauthorized"}, {"www-authenticate": "Bearer"})
            return
        await self.app(scope, receive, send)

    async def _has_sign_in(self) -> bool:
        if self.signed_in is None:
            return True
        try:  # reads the keychain or the cache file: off the event loop
            return await anyio.to_thread.run_sync(self.signed_in)
        except Exception:  # an unreadable cache counts as no sign-in; details stay out of an open endpoint
            return False

    def _authorized(self, scope: Scope) -> bool:
        assert self.token is not None
        for name, value in scope.get("headers", []):
            if name == b"authorization" and value[:7].lower() == b"bearer ":
                return hmac.compare_digest(value[7:].strip(), self.token)
        return False


async def _respond(send: Send, status: int, body: dict[str, Any], headers: dict[str, str] | None = None) -> None:
    payload = json.dumps(body).encode()
    raw = [(b"content-type", b"application/json"), (b"content-length", str(len(payload)).encode())]
    raw += [(k.encode(), v.encode()) for k, v in (headers or {}).items()]
    await send({"type": "http.response.start", "status": status, "headers": raw})
    await send({"type": "http.response.body", "body": payload})


def check_token(host: str, token: str | None, allow_no_auth: bool, public_urls: tuple[PublicUrl, ...] = ()) -> None:
    if token is None:
        if host in LOOPBACK and allow_no_auth:
            if public_urls:
                raise ValueError(
                    f"--no-auth doesn't go with {PUBLIC_URL_SETTING}: a proxy in front would make your mail and files "
                    "reachable without a token. Set GRAPH_MCP_TOKEN."
                )
            return
        raise ValueError(
            "HTTP needs a token: set GRAPH_MCP_TOKEN (e.g. `openssl rand -hex 32`). Only on a loopback address can "
            "you go without one, with --no-auth."
        )
    if len(token) < MIN_TOKEN_LENGTH:
        raise ValueError(f"GRAPH_MCP_TOKEN is too short; use at least {MIN_TOKEN_LENGTH} characters.")


def http_app(
    server: MCPServer,
    token: str | None,
    signed_in: Callable[[], bool] | None = None,
    public_urls: tuple[PublicUrl, ...] = (),
) -> ASGIApp:
    """The name check first, then the token. The SDK's own Host/Origin check covers /mcp only, and only on a loopback
    address; HostCheck covers the whole server, so the SDK's is switched off."""
    mcp_app = server.streamable_http_app(
        streamable_http_path=MCP_PATH,
        transport_security=TransportSecuritySettings(enable_dns_rebinding_protection=False),
    )
    return HostCheck(BearerAuth(mcp_app, token, signed_in), Hosts(public_urls, PUBLIC_URL_SETTING))


def serve_http(
    server: MCPServer,
    host: str,
    port: int,
    token: str | None,
    signed_in: Callable[[], bool] | None = None,
    public_urls: tuple[PublicUrl, ...] = (),
    trusted_proxies: list[str] | None = None,
) -> None:
    """`trusted_proxies`: the addresses whose X-Forwarded-For/-Proto headers are believed (default 127.0.0.1), so the
    log shows the real client."""
    import uvicorn

    uvicorn.run(
        http_app(server, token, signed_in, public_urls),
        host=host,
        port=port,
        log_level="info",
        proxy_headers=True,
        forwarded_allow_ips=trusted_proxies or ["127.0.0.1"],
    )
