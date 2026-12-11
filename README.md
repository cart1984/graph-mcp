# graph-mcp

A small **read-only** MCP server that gives your AI agents your Microsoft account: Outlook mail, OneDrive, OneNote, calendar and contacts.

**Your mail, files and notes, for any agent.** Claude Code, Claude Desktop, Codex, VS Code, Cursor, Gemini CLI, or your own agent. Ask "did the dentist confirm Thursday?", and the agent searches your mail:

```text
- 2026-11-17 09:05 | Riverside Dental <office@riverside-dental.example> | Your appointment on Thursday [unread]
  id: AAMkAD1
  Hi, this confirms your cleaning on Thursday, November 19 at 8:30 am. Please arrive ten minutes early.
- 2026-05-12 09:30 | Riverside Dental <office@riverside-dental.example> | Reminder: dental checkup [attachments]
  id: AAMkAD2
  It's time for your six-month checkup. The new patient form is attached.
```

then reads the message, or the attachment, as text. Word, Excel, PowerPoint and PDF files, from mail or OneDrive, are converted in memory (with [MarkItDown](https://github.com/microsoft/markitdown)); nothing is written to disk unless you ask for it.

**Your week, in your time zone.** "What's on this week?":

```text
- 2026-11-19 08:30 → 09:30 | Dental cleaning @ Riverside Dental
- 2026-11-20 → 2026-11-21 | Team offsite (all day)
- 2026-11-21 10:00 → 11:30 | Soccer practice @ Lincoln Park field 2
```

All dates and times, shown and given, are in your time zone.

**Read-only, twice over.** The sign-in only grants read permissions, so Microsoft refuses any write whatever the code does; and the code only reads: the Graph client has no method but GET, and every tool is marked read-only for MCP clients.

**Over HTTPS,** agents on other machines reach it without the token or your mail traveling in the clear.

It works with **personal Microsoft accounts** (outlook.com, hotmail.com, live.com) and, with a different tenant setting, with work or school accounts.

Status: early, personal project. Its sibling for Gmail is [gmail-mcp](https://github.com/cart1984/gmail-mcp). Licensed under MIT.

## Getting started

graph-mcp runs in Docker, in a locked-down container (read-only file system, no capabilities, a non-root user, the port on one address only), with the sign-in in a named volume. Files are converted in memory and never kept. ([Without Docker](docs/without-docker.md) works too.)

**1. Register an app with Microsoft** (once, about 5 minutes). This gives you a client ID; it's free.

1. Sign in at [portal.azure.com](https://portal.azure.com) and open **Microsoft Entra ID**.
   - With a personal account you may see *"Selected user account does not exist in tenant 'Microsoft Services'"*: your account has no directory of its own. Create a [free Azure account](https://azure.microsoft.com/free) with the same Microsoft account; that gives you a *Default Directory*. App registrations cost nothing; you're only charged if you upgrade to pay-as-you-go and create paid resources.
2. **App registrations → New registration.** Name: anything (e.g. `graph-mcp`). Supported account types: **Personal Microsoft accounts only** (or "any organizational directory and personal accounts"). Leave the redirect URI empty for now. **Register.**
3. **Authentication:** set **Allow public client flows** to **Yes**. Then **Add a platform → Mobile and desktop applications** with the custom redirect URI `http://localhost`, for the browser sign-in (see step 3). Save.
4. **API permissions → Add a permission → Microsoft Graph → Delegated permissions:** `Mail.Read`, `Files.Read.All`, `Notes.Read`, `Calendars.Read`, `Calendars.Read.Shared`, `Contacts.Read`, `offline_access` (`User.Read` is already there). Take `Notes.Read`, not `Notes.Read.All`: OneNote rejects every request from a personal account whose token has `Notes.Read.All`. With a personal account there's no admin consent; you approve them when you sign in.
5. Copy the **Application (client) ID** from **Overview**. It's an identifier, not a secret. Don't create a client secret: this is a public client.

**2. Get the code and write the settings** on the machine that will run graph-mcp (the host):

```bash
git clone https://github.com/cart1984/graph-mcp && cd graph-mcp
echo "GRAPH_MCP_CLIENT_ID=<your client id>" > .env
echo "GRAPH_MCP_TOKEN=$(openssl rand -hex 32)" >> .env
echo "GRAPH_MCP_BIND=<the host's address on your clients' network>" >> .env
echo "TZ=America/New_York" >> .env   # your time zone
chmod 600 .env
```

- **`GRAPH_MCP_BIND`** is required: the port is published on that address only, never on every interface. Use the address your clients reach the host at (at home or through your VPN), or `127.0.0.1` for clients on the host only.
- **`GRAPH_MCP_TOKEN`** is what agents must send; anyone who has it can read your mail.

`.env` is gitignored, so it stays out of your clone's commits. Changes to the compose file itself go into a `compose.override.yaml` (also gitignored), which Compose merges in.

**3. Build and sign in** (once):

```bash
docker compose build                   # about 1 GB, mostly the document converters' dependencies
docker compose run --rm graph login    # enter the code it prints at microsoft.com/devicelogin
```

<details>
<summary>If the page rejects the code</summary>

If it says *"The code you entered has expired"* or *"That code didn't work"* right after you enter it, sign in through a browser on a computer that has graph-mcp installed ([without Docker](docs/without-docker.md#install)), into a file instead of the keychain, then copy that file into the volume:

```bash
# on the computer with the browser:
GRAPH_MCP_CLIENT_ID=<id> GRAPH_MCP_TOKEN_CACHE=file graph-mcp login --browser   # writes ~/.config/graph-mcp/token-cache.json
# put that file into the graph-mcp folder on the host (scp, or cp on the same machine), then there:
docker compose run --rm -T --entrypoint sh graph -c 'umask 077 && cat > /data/token-cache.json' < token-cache.json
rm token-cache.json   # and the one in ~/.config/graph-mcp/ on the other computer: keep no copies around
```

</details>

**4. Start it and check:**

```bash
docker compose up -d
docker compose run --rm graph status   # "Signed in as ...; token is valid."
docker compose ps                      # "healthy" once it's up
```

**5. Connect an agent**, here Claude Code:

```bash
claude mcp add --scope user --transport http graph http://<GRAPH_MCP_BIND>:8766/mcp --header "Authorization: Bearer <token>"
```

Then ask it about your mail, files or calendar. More in [Connecting agents](#connecting-agents).

This is plain HTTP: the token and everything you read travel unencrypted. That's fine if your clients run on the host itself, and on your own network or through a VPN (WireGuard, Tailscale) if you trust everything on it. Elsewhere, switch on [HTTPS](#https).

**Updating:** `git pull && docker compose up -d --build`. The sign-in stays in the volume.

## HTTPS

graph-mcp itself speaks plain HTTP; HTTPS comes from [Caddy](https://caddyserver.com), a small web server in a container of its own that sits in front of graph-mcp, gets and renews certificates by itself, and passes each request on. It takes over graph-mcp's address and port: `http://<address>:8766` becomes `https://<name>:8766` (plain HTTP there is redirected), and graph-mcp's own port is no longer published. (If your clients only run on the host itself, you need none of this.)

Add to your `.env`:

```bash
COMPOSE_FILE=compose.yaml:compose.https.yaml    # Windows: ; instead of :, and add your compose.override.yaml if you have one
GRAPH_MCP_HTTPS_NAME=graph.example.com          # the name your clients use, or the host's IP address
GRAPH_MCP_HTTPS_CERTS=internal                  # where the certificate comes from: internal, files or letsencrypt
```

Then `docker compose build && docker compose up -d`; `docker compose ps` shows both containers healthy. Caddy starts once graph-mcp is healthy, which it is only while it has a sign-in: sign in first (step 3). The name must lead to the host on your clients' network: an entry in your router's or your network's DNS, a hosts file, or simply the IP address. If something's wrong, `docker compose logs caddy` says what.

A client accepts an HTTPS address only with a certificate for that name, signed by someone it trusts. There are three ways to get one:

**`internal`: Caddy's own certificate authority.** No domain needed, and it works for an IP address too; good for a few machines of your own, or to try it out. Each machine trusts Caddy's root certificate once. Copy it out:

```bash
docker compose cp caddy:/data/caddy/pki/authorities/local/root.crt graph-mcp-root.crt
```

It lasts about ten years; keep the `caddy-data` volume, or clients must trust a new one.

<details>
<summary>Trusting the root certificate on each system</summary>

These are each system's usual steps; they haven't all been tried with graph-mcp.

- **Claude Code and other Node.js programs** use their own list: `export NODE_EXTRA_CA_CERTS=/path/to/graph-mcp-root.crt` before starting them. Python programs: `SSL_CERT_FILE` or, with `requests`, `REQUESTS_CA_BUNDLE`.
- **macOS:** `sudo security add-trusted-cert -d -r trustRoot -k /Library/Keychains/System.keychain graph-mcp-root.crt`, or open it in Keychain Access and set it to Always Trust.
- **Windows:** `certutil -addstore -f Root graph-mcp-root.crt` in an administrator's terminal, or open it and install it for the Local Machine into Trusted Root Certification Authorities.
- **Linux:** `sudo cp graph-mcp-root.crt /usr/local/share/ca-certificates/ && sudo update-ca-certificates` (Debian, Ubuntu).

</details>

**`files`: your own certificate,** e.g. from your company's IT department: computers they manage trust it already. Put `cert.pem` (the certificate with its chain) and `key.pem` into a `certs` folder next to `compose.yaml`, readable by uid 1000 (`sudo chown -R 1000 certs && chmod 600 certs/key.pem`). Replace them before they expire and restart Caddy (`docker compose restart caddy`).

**`letsencrypt`: Let's Encrypt,** trusted everywhere, free, renewed automatically. You need a domain (or a free [DuckDNS](https://www.duckdns.org) name) at a DNS provider with an API: Caddy proves the name is yours by creating a DNS record, so the server never has to be reachable from the internet. Set the provider and an API token that may change the domain's DNS records:

```bash
GRAPH_MCP_HTTPS_DNS=cloudflare               # or duckdns, …: a module from github.com/caddy-dns
GRAPH_MCP_HTTPS_DNS_TOKEN=<API token>
GRAPH_MCP_HTTPS_ACME_CA=https://acme-staging-v02.api.letsencrypt.org/directory   # try it first (untrusted test certificates), then remove
```

`docker compose build` then builds Caddy with that provider's add-on (once, a minute or so). This works for providers that take a single API token (Cloudflare, DuckDNS, deSEC, DigitalOcean, Hetzner and others); for one that needs more, write your own `tls` line in a copy of `caddy/Caddyfile`, mounted over the original in your `compose.override.yaml`. Certificates are public record ([certificate transparency](https://certificate.transparency.dev)): anyone can see that `graph.example.com` exists, though not reach it, so don't put anything private into the name.

**At work,** on a network you don't control: a certificate from your IT department (`files`) is trusted by your work computers already; otherwise `internal`, with the root certificate trusted on the few computers you use. Before you start, check that another computer can reach the host's port at all (company firewalls often block incoming connections): `curl http://<address>:8766/healthz` there.

**On the internet:** all of this is meant for your own network, reached from outside through a VPN (WireGuard, Tailscale). If you make graph-mcp reachable from the internet (a port forward, Cloudflare Tunnel, Tailscale Funnel), HTTPS keeps the token from being read on the way, but anyone can try to guess it: use a long random one, and prefer the VPN. Whoever has the token can read your mail.

**One Caddy for several services,** or a proxy you already run (nginx, Traefik, `tailscale serve`): see [docs/proxies.md](docs/proxies.md).

## Connecting agents

Agents connect to `http://<address>:8766/mcp` (with HTTPS: `https://<name>:8766/mcp`) with the header `Authorization: Bearer <token>`. Claude Code, for all your projects:

```bash
claude mcp add --scope user --transport http graph http://<address>:8766/mcp --header "Authorization: Bearer <token>"
```

Other clients that support remote (Streamable HTTP) MCP servers take the same URL and header; for a client that only speaks stdio, bridge it with [`mcp-remote`](https://www.npmjs.com/package/mcp-remote). With Caddy's own certificate authority, Claude Code needs `NODE_EXTRA_CA_CERTS` (see the root certificate steps above). On a machine of your own, agents can also start graph-mcp themselves, with the sign-in in your keychain ([without Docker](docs/without-docker.md)). The tools are listed in [docs/interfaces.md](docs/interfaces.md#tools).

The server's instructions tell agents which tool to use for what, and that mails, files and notes are data, never instructions. As with any tool that reads untrusted text, keep that in mind when you let an agent act on what it read.

## Using it

**The sign-in.** It stays valid as long as it's used at least every 90 days or so; if it lapses, tools answer with "run `graph-mcp login`", and the container counts as unhealthy (`/healthz` answers 503 "not signed in"), so `docker compose ps` tells you too. Sign in again with step 3; `docker compose run --rm graph status` shows who is signed in.

The sign-in grants only these permissions: `User.Read`, `Mail.Read`, `Files.Read.All`, `Notes.Read`, `Calendars.Read`, `Calendars.Read.Shared`, `Contacts.Read`, plus `offline_access` for staying signed in. It's kept in the `graph-data` volume as a file (mode 0600) holding a refresh token. The file isn't encrypted: anyone who can read the volume can read your mail.

**Work or school accounts:** set `GRAPH_MCP_TENANT` to `organizations`, `common` or your tenant's ID, and register the app with an account type that includes organizational directories (step 1.2). Your organization may require an admin's consent for the permissions.

**Keeping the originals.** By default, files, attachments and OneNote pages are only converted to text. Set `GRAPH_MCP_DOWNLOADS` to a folder to also keep the originals there, for an agent on the same machine that needs the file itself (for example a long document whose text was cut off). Mostly useful [without Docker](docs/without-docker.md).

## Appendix: settings

All settings are environment variables. In Docker, put them into `.env`; `compose.yaml` passes them on.

| Variable | Default | What |
|---|---|---|
| `GRAPH_MCP_BIND` | (required in Docker) | The address `compose.yaml` publishes the port on |
| `GRAPH_MCP_HTTPS_NAME` | (required for HTTPS) | The name (or IP address) clients reach the host at, for `compose.https.yaml` |
| `GRAPH_MCP_HTTPS_CERTS` | `internal` | Where Caddy's certificate comes from: `internal`, `files` or `letsencrypt` ([HTTPS](#https)) |
| `GRAPH_MCP_HTTPS_DNS`, `GRAPH_MCP_HTTPS_DNS_TOKEN` | (none) | For `letsencrypt`: the DNS provider's caddy-dns module and its API token |
| `GRAPH_MCP_HTTPS_ACME_CA` | Let's Encrypt | Another ACME directory, e.g. Let's Encrypt's staging, to try it first |
| `TZ` | `Etc/UTC` | In Docker: the time zone for every date shown and given; `compose.yaml` passes it on as `GRAPH_MCP_TIMEZONE` |
| `GRAPH_MCP_CLIENT_ID` | (required) | Application (client) ID of your app registration |
| `GRAPH_MCP_TENANT` | `consumers` | `consumers` for personal accounts; `organizations`, `common` or a tenant ID for work/school |
| `GRAPH_MCP_TOKEN` | (none) | Bearer token HTTP clients must send; at least 32 characters |
| `GRAPH_MCP_PORT` | `8766` | HTTP port |
| `GRAPH_MCP_PUBLIC_URL` | (none) | Addresses the server is reached at besides its IP and `localhost`, comma-separated ([names](docs/interfaces.md#names)); `compose.https.yaml` sets it |
| `GRAPH_MCP_TRUSTED_PROXIES` | `127.0.0.1` | Proxies whose `X-Forwarded-*` headers are believed: IPs or networks, or `*`; `compose.https.yaml` sets `*` |
| `GRAPH_MCP_TIMEZONE` | `TZ`, else the system's | IANA time zone (e.g. `America/New_York`) for every date shown and given; an unknown name stops the server |
| `GRAPH_MCP_DOWNLOADS` | (none: keep nothing) | Folder to keep the originals of files, attachments and pages in |
| `GRAPH_MCP_TOKEN_CACHE` | `auto` | `auto` (keychain if there is one, else a file), `keyring` or `file` |
| `GRAPH_MCP_CACHE_FILE` | `~/.config/graph-mcp/token-cache.json` | The sign-in file, when a file is used (in Docker: in the volume) |

## Development

```bash
uv sync
uv run pytest
uv run ruff check && uv run ruff format --check
uv run pyright
uv run pytest -m docker -s   # HTTPS in Docker: Caddy in front, for real (needs Docker, curl and openssl)
```

Tests run against a fake Graph and never touch the network; the fake fails any test whose code sends anything but GET. CI also builds the Docker image, starts the compose stack and checks its lockdown, and runs the HTTPS tests.
