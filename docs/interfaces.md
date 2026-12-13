# Interfaces: the commands, the HTTP server and graph-mcp's MCP tools

For scripts, your own clients and the curious: graph-mcp's commands, what its HTTP server offers and how it checks who's asking, and the tools it gives agents. To use graph-mcp, the [README](../README.md) is enough.

## Commands

| Command | What it does |
|---|---|
| `graph-mcp serve` | Run the MCP server (also what `graph-mcp` alone does). `--transport stdio` (default) or `http`, `--host`, `--port`, `--no-auth` (loopback only), `--public-url`, `--trusted-proxies` |
| `graph-mcp login` | Sign in with a device code; `--browser` signs in through a browser on the machine it runs on instead |
| `graph-mcp status` | Who is signed in, and where the sign-in is kept |
| `graph-mcp logout` | Forget the sign-in |

In Docker, run them with `docker compose run --rm graph <command>`.

## The HTTP server

`graph-mcp serve --transport http` (what runs in Docker) listens on one port, 8766 by default:

| Path | What | Needs |
|---|---|---|
| `/mcp` | The MCP server over Streamable HTTP | the token as `Authorization: Bearer <token>` |
| `/healthz` | `"status": "ok"` while there's a sign-in, else 503 `"not signed in"`, which makes the container unhealthy | nothing |

**The token.** There are no accounts, just the one token (`GRAPH_MCP_TOKEN`, at least 32 characters, e.g. `openssl rand -hex 32`); anyone with it can read your mail, files and notes. A token is required unless the server listens on a loopback address only and you pass `--no-auth` ([without Docker](without-docker.md#http-without-docker)). Such a server is for the machine it runs on only: it refuses every request that a proxy forwarded (they carry `X-Forwarded-For` or a similar header), `/healthz` included, and doesn't start with `GRAPH_MCP_PUBLIC_URL`.

### Names

The server only answers requests addressed to a name it knows: its IP addresses, `localhost`, and the addresses in `GRAPH_MCP_PUBLIC_URL`. Any other name gets `421` with a hint. This stops a malicious web page from reaching the server through a name of its own ("DNS rebinding"), which matters most with `--no-auth`. If you reach the server by a name, such as `http://nas.local:8766` or through a proxy at `https://graph.example.com`, add that address to `GRAPH_MCP_PUBLIC_URL` (several are separated by commas). `compose.https.yaml` does this for its HTTPS name. Requests from web pages (with an `Origin` header) must come from the server's own address, one of those names, or a loopback address (`localhost`, `127.0.0.1`).

**Plain HTTP.** The server itself speaks plain HTTP: the token and everything you read travel unencrypted. HTTPS comes from a proxy in front ([HTTPS](../README.md#https)).

## Tools

All read-only.

| Tool | What it does |
|---|---|
| `whoami` | Which account is signed in |
| `mail_folders` | Folders and subfolders with unread/total counts, and the total without Deleted Items and Junk Email |
| `mail_search` | Search all mail, Outlook syntax (`from:amazon`, `subject:"tax"`, `hasattachments:true`) |
| `mail_list` | Newest messages in a folder, optionally unread only or since a date |
| `mail_get` | One message in full, with its attachments listed |
| `mail_attachment` | One attachment as text |
| `onedrive_list` | List a folder by path |
| `onedrive_search` | Search by name and content |
| `onedrive_shared` | Files and folders shared with you |
| `onedrive_read` | One file as text, by id or path |
| `onenote_notebooks` | Notebooks and their sections |
| `onenote_pages` | Pages, newest first, optionally per section or by title |
| `onenote_read` | One page as text |
| `calendar_events` | Events in a date range (both days included), multi-day and all-day events shown with their days |
| `contacts_search` | Contacts by name |
