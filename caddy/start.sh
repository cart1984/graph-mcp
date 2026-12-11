#!/bin/sh
# Checks the HTTPS settings before Caddy starts, so a mistake gets a plain message instead of a Caddy error.
set -eu

# The app's own names for these settings, for the messages: SETTINGS_PREFIX=MYAPP_ makes HTTPS_NAME read
# MYAPP_HTTPS_NAME, as in the app's .env.
P="${SETTINGS_PREFIX:-}"

fail() {
    echo "HTTPS setup: $*" >&2
    exit 1
}

[ -n "${HTTPS_NAME:-}" ] || fail "set ${P}HTTPS_NAME to the name (or IP address) the app is reached at, e.g. app.example.com"
[ -n "${UPSTREAM:-}" ] || fail "UPSTREAM isn't set (the app's address, e.g. myapp:8000)"
case "${HTTPS_PORT:-}" in
    '' | *[!0-9]*) fail "the port must be a number, not '${HTTPS_PORT:-}'" ;;
esac

export HTTPS_CERTS="${HTTPS_CERTS:-internal}"
export HTTPS_ACME_CA="${HTTPS_ACME_CA:-https://acme-v02.api.letsencrypt.org/directory}"
export HTTPS_DNS="${HTTPS_DNS:-}"
export HTTPS_DNS_TOKEN="${HTTPS_DNS_TOKEN:-}"

case "$HTTPS_CERTS" in
    internal) ;;
    files)
        for f in /certs/cert.pem /certs/key.pem; do
            [ -r "$f" ] || fail "${P}HTTPS_CERTS=files: $f is missing, or uid $(id -u) can't read it (put cert.pem and key.pem into the certs folder)"
        done
        ;;
    letsencrypt)
        [ -n "$HTTPS_DNS" ] || fail "${P}HTTPS_CERTS=letsencrypt needs ${P}HTTPS_DNS, your DNS provider (e.g. cloudflare, duckdns); then: docker compose build"
        caddy list-modules --skip-standard 2>/dev/null | grep -qxF "dns.providers.$HTTPS_DNS" ||
            fail "this Caddy has no add-on for the DNS provider '$HTTPS_DNS' yet: run docker compose build"
        [ -n "$HTTPS_DNS_TOKEN" ] || fail "${P}HTTPS_CERTS=letsencrypt needs ${P}HTTPS_DNS_TOKEN, an API token from your DNS provider"
        ;;
    *) fail "${P}HTTPS_CERTS must be internal, files or letsencrypt, not '$HTTPS_CERTS'" ;;
esac

exec caddy run --config /etc/caddy/Caddyfile --adapter caddyfile
