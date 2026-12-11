"""HTTPS in Docker: compose.yaml with compose.https.yaml, Caddy in front of graph-mcp, for real.

Marked `docker` and skipped by a plain `pytest`; run them with `pytest -m docker` (Docker with Compose, curl and
openssl needed). The stack runs as its own Compose project with its own image names and volumes, on a free port on
127.0.0.1, so it can't touch a graph-mcp you run or its sign-in.

There's no sign-in in the test stack, so /healthz answers 503 "not signed in", through Caddy too.

Names are resolved with curl's --resolve: graph.test is never looked up in DNS. Let's Encrypt itself isn't contacted:
its tests check what the setup builds and configures, not a certificate.
"""

from __future__ import annotations

import json
import secrets
import shutil
import socket
import subprocess
import time
from collections.abc import Callable, Iterator
from dataclasses import dataclass, field
from pathlib import Path

import pytest

pytestmark = pytest.mark.docker

ROOT = Path(__file__).resolve().parents[2]
NAME = "graph.test"
TOKEN = secrets.token_hex(32)
NOT_SIGNED_IN = 503  # /healthz without a sign-in
# The app's health check (Dockerfile), with 503 counting as up
HEALTH_OR_NOT_SIGNED_IN = (
    "import os, urllib.error, urllib.request\n"
    "try: urllib.request.urlopen(f'http://127.0.0.1:{os.environ[\"GRAPH_MCP_PORT\"]}/healthz', timeout=4)\n"
    "except urllib.error.HTTPError as e: raise SystemExit(e.code != 503)"
)
INIT = {
    "jsonrpc": "2.0",
    "id": 1,
    "method": "initialize",
    "params": {"protocolVersion": "2025-06-18", "capabilities": {}, "clientInfo": {"name": "t", "version": "1"}},
}


def _free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


@dataclass
class Stack:
    tmp: Path
    port: int
    project: str = field(default_factory=lambda: f"graph-mcp-https-test-{secrets.token_hex(3)}")
    env: dict[str, str] = field(default_factory=dict)

    @property
    def certs(self) -> Path:
        return self.tmp / "certs"

    def write_env(self, **changes: str) -> None:
        self.env.update(changes)
        (self.tmp / ".env").write_text("".join(f"{k}={v}\n" for k, v in self.env.items()))

    def compose(self, *args: str, check: bool = True, timeout: float = 600) -> subprocess.CompletedProcess[str]:
        cmd = [
            "docker",
            "compose",
            "--project-name",
            self.project,
            "--project-directory",
            str(ROOT),
            "--env-file",
            str(self.tmp / ".env"),
            "-f",
            str(ROOT / "compose.yaml"),
            "-f",
            str(ROOT / "compose.https.yaml"),
            "-f",
            str(self.tmp / "test.yaml"),
            *args,
        ]
        r = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout)
        if check and r.returncode != 0:
            raise AssertionError(f"{' '.join(args)} failed:\n{r.stdout}\n{r.stderr}")
        return r

    def curl(self, path: str, *args: str, name: str = NAME, scheme: str = "https", ca: Path | None = None) -> str:
        """curl through Caddy, `name` resolved to 127.0.0.1; returns headers and body."""
        ca = ca or self.tmp / "root.crt"
        url = f"{scheme}://{name}:{self.port}{path}"
        cmd = [
            "curl",
            "-sS",
            "-i",
            "--max-time",
            "10",
            "--resolve",
            f"{name}:{self.port}:127.0.0.1",
            "--cacert",
            str(ca),
        ]
        r = subprocess.run([*cmd, *args, url], capture_output=True, text=True)
        if r.returncode != 0:
            raise ConnectionError(f"curl {url}: exit {r.returncode}: {r.stderr.strip()}")
        return r.stdout

    def inspect(self, service: str, template: str) -> str:
        cid = self.compose("ps", "-q", service).stdout.strip()
        return subprocess.run(
            ["docker", "inspect", "-f", template, cid], capture_output=True, text=True, check=True
        ).stdout.strip()

    def up(self) -> None:
        self.compose("up", "-d", "--wait", "--wait-timeout", "120")

    def caddy_logs(self) -> str:
        return self.compose("logs", "caddy", check=False).stdout


# curl -i output, read in text mode: lines end in \n


def _status(response: str) -> int:
    return int(response.split("\n", 1)[0].split()[1])


def _header(response: str, name: str) -> list[str]:
    head = response.split("\n\n", 1)[0]
    return [line.split(":", 1)[1].strip() for line in head.split("\n")[1:] if line.lower().startswith(name + ":")]


def _body(response: str) -> str:
    return response.split("\n\n", 1)[1]


def _wait_for(check: Callable[[], object], seconds: float = 30) -> None:
    """Until `check` returns something true; connection errors and failed asserts count as "not yet"."""
    deadline = time.monotonic() + seconds
    while True:
        try:
            if check():
                return
        except (ConnectionError, OSError, AssertionError):
            if time.monotonic() > deadline:
                raise
        if time.monotonic() > deadline:
            raise AssertionError("timed out")
        time.sleep(0.5)


@pytest.fixture(scope="module")
def stack(tmp_path_factory: pytest.TempPathFactory) -> Iterator[Stack]:
    for tool in ("docker", "curl", "openssl"):
        if not shutil.which(tool):
            pytest.skip(f"needs {tool}")
    tmp = tmp_path_factory.mktemp("https")
    st = Stack(tmp, _free_port())
    st.certs.mkdir()
    # Our own image names, so a graph-mcp you run (graph-mcp:latest) is never replaced by this branch's build; the
    # certs folder from the test's temporary folder. Without a sign-in the app is never healthy, and Caddy waits for
    # it: here its health check also counts "not signed in" as up, checked every 2 seconds.
    (tmp / "test.yaml").write_text(
        f"""
services:
  graph:
    image: graph-mcp-https-test-app:test
    healthcheck:
      test: {json.dumps(["CMD", "python", "-c", HEALTH_OR_NOT_SIGNED_IN])}
      interval: 2s
  caddy:
    image: graph-mcp-https-test-caddy:test
    volumes:
      - {st.certs}:/certs:ro
"""
    )
    st.write_env(
        GRAPH_MCP_CLIENT_ID="00000000-0000-0000-0000-000000000000",
        GRAPH_MCP_TOKEN=TOKEN,
        GRAPH_MCP_BIND="127.0.0.1",
        GRAPH_MCP_PORT=str(st.port),
        GRAPH_MCP_HTTPS_NAME=NAME,
        GRAPH_MCP_HTTPS_CERTS="internal",
        TZ="America/New_York",
    )
    try:
        st.compose("build")
        st.up()
        # Caddy's root certificate: made at the first start
        _wait_for(lambda: st.compose("cp", "caddy:/data/caddy/pki/authorities/local/root.crt", str(tmp / "root.crt")))
        _wait_for(lambda: _status(st.curl("/healthz")) == NOT_SIGNED_IN)
        yield st
    finally:
        print(st.caddy_logs())
        st.compose("down", "-v", "--remove-orphans", check=False)


# ---- Caddy's own certificate authority (the default) ----


def test_https_with_a_valid_certificate(stack: Stack) -> None:
    r = stack.curl("/healthz")
    assert _status(r) == NOT_SIGNED_IN and json.loads(_body(r)) == {"status": "not signed in"}


def test_only_caddy_is_published(stack: Stack) -> None:
    assert stack.inspect("graph", "{{json .HostConfig.PortBindings}}") in ("{}", "null")
    bindings = json.loads(stack.inspect("caddy", "{{json .HostConfig.PortBindings}}"))
    assert bindings == {f"{stack.port}/tcp": [{"HostIp": "127.0.0.1", "HostPort": str(stack.port)}]}


def test_plain_http_is_redirected(stack: Stack) -> None:
    r = stack.curl("/healthz", scheme="http")
    assert _status(r) in (301, 302, 307, 308)
    assert _header(r, "location") == [f"https://{NAME}:{stack.port}/healthz"]


def test_names_caddy_has_no_certificate_for_are_refused(stack: Stack) -> None:
    with pytest.raises(ConnectionError):
        stack.curl("/healthz", name="evil.test")


def test_mcp_through_caddy(stack: Stack) -> None:
    headers = ["-H", "content-type: application/json", "-H", "accept: application/json, text/event-stream"]
    r = stack.curl("/mcp", *headers, "--data", json.dumps(INIT))
    assert _status(r) == 401
    auth = [*headers, "-H", f"authorization: Bearer {TOKEN}"]
    r = stack.curl("/mcp", *auth, "--data", json.dumps(INIT))
    assert _status(r) == 200 and '"name":"graph"' in r
    # a page's request: from the server's own name, fine; from another site, refused
    page = ["-H", f"origin: https://{NAME}:{stack.port}"]
    assert _status(stack.curl("/mcp", *auth, *page, "--data", json.dumps(INIT))) == 200
    r = stack.curl("/mcp", *auth, "-H", "origin: https://evil.test", "--data", json.dumps(INIT))
    assert _status(r) == 403


def test_caddy_is_locked_down(stack: Stack) -> None:
    assert stack.inspect("caddy", "{{.HostConfig.ReadonlyRootfs}}") == "true"
    assert stack.inspect("caddy", "{{json .HostConfig.CapDrop}}") == '["ALL"]'
    assert "no-new-privileges:true" in stack.inspect("caddy", "{{json .HostConfig.SecurityOpt}}")
    assert stack.inspect("caddy", "{{.Config.User}}") == "1000:1000"


def test_an_ip_address_instead_of_a_name(stack: Stack) -> None:
    """Without a name in DNS: Caddy's certificate authority signs a certificate for the address itself."""
    stack.write_env(GRAPH_MCP_HTTPS_NAME="127.0.0.1")
    try:
        stack.up()
        _wait_for(lambda: _status(stack.curl("/healthz", name="127.0.0.1")) == NOT_SIGNED_IN)
        headers = ["-H", "content-type: application/json", "-H", "accept: application/json, text/event-stream"]
        r = stack.curl("/mcp", *headers, "-H", f"authorization: Bearer {TOKEN}", "--data", json.dumps(INIT),
                       name="127.0.0.1")  # fmt: skip
        assert _status(r) == 200
    finally:
        stack.write_env(GRAPH_MCP_HTTPS_NAME=NAME)
        stack.up()
        _wait_for(lambda: _status(stack.curl("/healthz")) == NOT_SIGNED_IN)


# ---- your own certificate files ----


def _own_ca(folder: Path) -> Path:
    """A certificate authority and a certificate for graph.test from it, as an IT department would hand them out. RSA:
    macOS's openssl (LibreSSL) writes EC keys with explicit parameters, which Go (Caddy) rejects."""

    def run(*args: str) -> None:
        subprocess.run(["openssl", *args], cwd=folder, check=True, capture_output=True)

    run("req", "-x509", "-newkey", "rsa:2048", "-nodes", "-days", "2",
        "-subj", "/CN=Test IT CA", "-keyout", "ca.key", "-out", "ca.pem")  # fmt: skip
    (folder / "ext.cnf").write_text(f"subjectAltName=DNS:{NAME}\nextendedKeyUsage=serverAuth\n")
    run("req", "-newkey", "rsa:2048", "-nodes", "-subj", f"/CN={NAME}",
        "-keyout", "key.pem", "-out", "leaf.csr")  # fmt: skip
    run("x509", "-req", "-in", "leaf.csr", "-CA", "ca.pem", "-CAkey", "ca.key", "-CAcreateserial", "-days", "2",
        "-extfile", "ext.cnf", "-out", "cert.pem")  # fmt: skip
    return folder / "ca.pem"


def test_your_own_certificate_files(stack: Stack, tmp_path: Path) -> None:
    ca = _own_ca(tmp_path)
    shutil.copy(tmp_path / "cert.pem", stack.certs / "cert.pem")
    shutil.copy(tmp_path / "key.pem", stack.certs / "key.pem")
    (stack.certs / "key.pem").chmod(0o644)  # readable by the container's uid 1000; on a server: chown 1000, mode 600
    stack.write_env(GRAPH_MCP_HTTPS_CERTS="files")
    try:
        stack.up()
        _wait_for(lambda: _status(stack.curl("/healthz", ca=ca)) == NOT_SIGNED_IN)
        with pytest.raises(ConnectionError):  # not Caddy's own any more
            stack.curl("/healthz")
    finally:
        stack.write_env(GRAPH_MCP_HTTPS_CERTS="internal")
        stack.up()
        _wait_for(lambda: _status(stack.curl("/healthz")) == NOT_SIGNED_IN)


# ---- the settings check, and Let's Encrypt as far as it goes without a domain ----


def _start_with(stack: Stack, **env: str) -> subprocess.CompletedProcess[str]:
    """Run the caddy service once with these settings, as `up` would start it."""
    args = [a for k, v in env.items() for a in ("-e", f"{k}={v}")]
    return stack.compose("run", "--rm", "--no-deps", *args, "caddy", check=False, timeout=60)


@pytest.mark.parametrize(
    ("env", "message"),
    [
        ({"HTTPS_CERTS": "bogus"}, "GRAPH_MCP_HTTPS_CERTS must be internal, files or letsencrypt, not 'bogus'"),
        ({"HTTPS_CERTS": "letsencrypt"}, "GRAPH_MCP_HTTPS_CERTS=letsencrypt needs GRAPH_MCP_HTTPS_DNS"),
        ({"HTTPS_CERTS": "letsencrypt", "HTTPS_DNS": "cloudflare"}, "no add-on for the DNS provider 'cloudflare'"),
        ({"HTTPS_NAME": ""}, "set GRAPH_MCP_HTTPS_NAME"),
    ],
)
def test_bad_settings_get_a_plain_message(stack: Stack, env: dict[str, str], message: str) -> None:
    r = _start_with(stack, **env)
    assert r.returncode != 0 and message in r.stderr, r.stderr


def test_files_missing(stack: Stack) -> None:
    for f in stack.certs.iterdir():
        f.unlink()
    r = _start_with(stack, HTTPS_CERTS="files")
    assert r.returncode != 0 and "/certs/cert.pem is missing" in r.stderr, r.stderr


def test_lets_encrypt_setup(stack: Stack) -> None:
    """Built with a DNS provider's add-on, the configuration asks the right CA for a certificate through that
    provider. (Getting one needs a real domain: try it with GRAPH_MCP_HTTPS_ACME_CA set to Let's Encrypt's staging.)"""
    stack.write_env(GRAPH_MCP_HTTPS_DNS="duckdns")
    try:
        stack.compose("build", "caddy")
        assert "dns.providers.duckdns" in stack.compose("run", "--rm", "--no-deps", "--entrypoint", "caddy", "caddy",
                                                        "list-modules", "--skip-standard").stdout  # fmt: skip
        r = _start_with(stack, HTTPS_CERTS="letsencrypt")
        assert r.returncode != 0 and "needs GRAPH_MCP_HTTPS_DNS_TOKEN" in r.stderr, r.stderr
        staging = "https://acme-staging-v02.api.letsencrypt.org/directory"
        env = {"HTTPS_CERTS": "letsencrypt", "HTTPS_DNS_TOKEN": "a-token", "HTTPS_ACME_CA": staging}
        args = [a for k, v in env.items() for a in ("-e", f"{k}={v}")]
        r = stack.compose("run", "--rm", "--no-deps", *args, "--entrypoint", "caddy", "caddy",
                          "adapt", "--config", "/etc/caddy/Caddyfile", "--validate")  # fmt: skip
        config = json.loads(r.stdout)
        policies = config["apps"]["tls"]["automation"]["policies"]
        (policy,) = [p for p in policies if NAME in p.get("subjects", [])]
        (issuer,) = [i for i in policy["issuers"] if i["module"] == "acme"]
        assert issuer["ca"] == staging
        assert issuer["challenges"]["dns"]["provider"] == {"name": "duckdns", "api_token": "a-token"}
    finally:
        stack.write_env(GRAPH_MCP_HTTPS_DNS="")
        stack.compose("build", "caddy")
