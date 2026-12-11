# Caddy for HTTPS in front of the app: the official image, or, with CADDY_DNS set (e.g. cloudflare, duckdns), the
# official image with that DNS provider's add-on built in, for Let's Encrypt certificates through a DNS record.
#
# Without CADDY_DNS only `base` is used: BuildKit skips the builder stage, so nothing is compiled or downloaded besides
# the official image.

ARG CADDY_VERSION=2.11
ARG CADDY_DNS=

FROM caddy:${CADDY_VERSION}-builder AS builder
ARG CADDY_DNS
RUN xcaddy build --with "github.com/caddy-dns/${CADDY_DNS}"

FROM caddy:${CADDY_VERSION} AS base

FROM caddy:${CADDY_VERSION} AS base-with-dns
COPY --from=builder /usr/bin/caddy /usr/bin/caddy
# The builder marks its binary as needing a capability (to listen on ports below 1024), and a container without any
# capabilities can't even start such a binary. Caddy doesn't need it: Docker lets a container use any port.
RUN setcap -r /usr/bin/caddy

FROM base${CADDY_DNS:+-with-dns}

# The settings check and the configuration (both the same for every app: the app's address comes from UPSTREAM).
COPY Caddyfile /etc/caddy/Caddyfile
COPY --chmod=755 start.sh /usr/local/bin/start-caddy
# Run as uid 1000, not root: Caddy keeps its certificates and keys in /data, and a new volume takes these folders'
# owner.
RUN mkdir -p /data/caddy /config/caddy && chown -R 1000:1000 /data /config
USER 1000:1000
# Healthy once Caddy listens on its port: a broken setting shows as a restarting container, not a healthy one.
HEALTHCHECK --interval=30s --timeout=5s --start-period=10s --start-interval=1s \
    CMD nc -z 127.0.0.1 "$HTTPS_PORT" || exit 1
ENTRYPOINT ["start-caddy"]
