# graph-mcp without Docker

The [README](../README.md) runs graph-mcp in Docker. It also runs as a plain command on your own machine: then agents on that machine start it themselves, over stdio, with no token and no network, and the sign-in lives in your keychain. You can use both; each keeps its own sign-in. You need the app registration either way ([step 1](../README.md#getting-started)).

## Install

You need Python 3.12 or newer and [uv](https://docs.astral.sh/uv/). Install graph-mcp as a command on your `PATH`:

```bash
uv tool install git+https://github.com/cart1984/graph-mcp
```

Or from a local checkout (edits take effect right away): `uv tool install --editable ~/projects/graph-mcp`.

## Sign in

Once per machine:

```bash
GRAPH_MCP_CLIENT_ID=<your client id> graph-mcp login
```

It prints a code; enter it at [microsoft.com/devicelogin](https://microsoft.com/devicelogin) and approve the permissions.

If the page rejects the code (*"The code you entered has expired"* or *"That code didn't work"* right after you enter it), sign in through the browser instead. It opens Microsoft's sign-in page and catches the answer on `http://localhost` (the redirect URI from step 1.3):

```bash
GRAPH_MCP_CLIENT_ID=<your client id> graph-mcp login --browser
```

`graph-mcp status` shows who is signed in, `graph-mcp logout` forgets the sign-in. All agents on the machine share this one sign-in.

**Where it's kept:** in your OS keychain. Where there's none (headless Linux), in a file, `~/.config/graph-mcp/token-cache.json`, mode 0600. It holds a refresh token and isn't encrypted: anyone who can read it can read your mail, so keep it where only you can. `GRAPH_MCP_TOKEN_CACHE` and `GRAPH_MCP_CACHE_FILE` choose ([settings](../README.md#appendix-settings)).

## Add it to your agents

Every client starts the same command, `graph-mcp`, with `GRAPH_MCP_CLIENT_ID` set. Personal accounts need nothing else.

Claude Code:

```bash
claude mcp add --scope user graph -e GRAPH_MCP_CLIENT_ID=<id> -- graph-mcp
```

Claude Desktop, Cursor, Gemini CLI (`claude_desktop_config.json`, `~/.cursor/mcp.json`, `~/.gemini/settings.json`):

```json
{
  "mcpServers": {
    "graph": {
      "command": "graph-mcp",
      "env": { "GRAPH_MCP_CLIENT_ID": "<id>" }
    }
  }
}
```

GUI apps on macOS may not see your shell's `PATH`; if the server doesn't start, use the full path from `which graph-mcp` (usually `~/.local/bin/graph-mcp`).

VS Code (user or workspace `mcp.json`):

```json
{
  "servers": {
    "graph": {
      "type": "stdio",
      "command": "graph-mcp",
      "env": { "GRAPH_MCP_CLIENT_ID": "<id>" }
    }
  }
}
```

Codex (`~/.codex/config.toml`):

```toml
[mcp_servers.graph]
command = "graph-mcp"
env = { GRAPH_MCP_CLIENT_ID = "<id>" }
```

The other [settings](../README.md#appendix-settings) go into `env` the same way, e.g. `GRAPH_MCP_DOWNLOADS` to keep the originals of files you read.

## HTTP without Docker

For agents on other machines, e.g. on a server without containers:

```bash
GRAPH_MCP_CLIENT_ID=<id> GRAPH_MCP_TOKEN=$(openssl rand -hex 32) graph-mcp serve --transport http --host <address>
```

Agents connect as in [Connecting agents](../README.md#connecting-agents). A token is required except on a loopback address, where `--no-auth` is allowed ([the HTTP server](interfaces.md#the-http-server)). It's plain HTTP; `compose.https.yaml` is for Docker only, so for HTTPS put a proxy of your own in front ([docs/proxies.md](proxies.md#your-own-proxy)).
