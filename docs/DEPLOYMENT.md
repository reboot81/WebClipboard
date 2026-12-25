# Cloudflare deployment

Target server: **the Docker host**. Container: **webclipboard**. External Docker network:
**webclipboard-net**. Container port: **8080**. Published host ports: **none**.
No Cloudflare or the Docker host resources are changed automatically by this repository.

Before starting, check `docker network inspect webclipboard-net`. If the dedicated
network does not yet exist, create it with `docker network create webclipboard-net`.
Attach the existing tunnel connector container to it using
`docker network connect webclipboard-net <cloudflared-container>` if necessary.
Preserve its other networks and routes. The connector container's actual name is
deployment-specific; do not rename or replace it.

Copy `.env.example` to `.env`, review proxy trust as described below, then run
`docker compose build --no-cache webclipboard` and `docker compose up -d --force-recreate webclipboard` on the Docker host.

## Access policy

Create or review a self-hosted Access application for **<owner-hostname> only**.
Use the configured audience and `hasau.cloudflareaccess.com` team. Allow
`<authorized-owner-email>` and enforce your passkey/MFA policy through the configured
identity provider or supported Access authentication mechanism. Verify an actual
login and denied identity. Do not assume that allowing an email enforces passkeys.
See [Access policies](https://developers.cloudflare.com/cloudflare-one/access-controls/policies/).

Do not put the guest hostname under that owner Access application or a wildcard
application that would require owner login. The guest hostname is public for static
assets, non-sensitive configuration and bounded pairing endpoints; all clipboard
operations and WebSocket upgrades require an application session.

Backend uses the `Cf-Access-Jwt-Assertion` header and the team's rotating public JWKS.
It validates tokens independently as described in
[Cloudflare JWT validation](https://developers.cloudflare.com/cloudflare-one/access-controls/applications/http-apps/authorization-cookie/validating-json/).
Do not override the Host header to the internal service hostname.

## Tunnel

Use the existing Cloudflare tunnel connector on `webclipboard-net`. Route both
hostnames to the internal origin `http://webclipboard:8080`. For a tunnel managed
by configuration file, adapt:

```yaml
tunnel: YOUR-TUNNEL-UUID
credentials-file: /absolute/path/to/YOUR-TUNNEL-UUID.json
ingress:
  - hostname: <owner-hostname>
    service: http://webclipboard:8080
  - hostname: <guest-hostname>
    service: http://webclipboard:8080
  - service: http_status:404
```

Keep credentials outside this repository. Add both DNS routes for the tunnel.
Validate the ingress file and run the tunnel according to the
[official configuration reference](https://developers.cloudflare.com/cloudflare-one/networks/connectors/cloudflare-tunnel/do-more-with-tunnels/local-management/configuration-file/).
No inbound firewall port needs to be opened. Keep WebSockets enabled and preserve
Origin and Host. HTTPS/WSS terminates at Cloudflare; the dedicated Docker-network origin uses HTTP.

Compose publishes no host port. `expose: 8080` documents the internal service port
and does not create an inbound host mapping. Keep the public Host header unchanged;
`webclipboard` is the network destination, not the browser-facing Host value.
Do not mark this network `internal: true` if the tunnel connector relies on it for
outbound access; the connector must be able to reach Cloudflare.

## Client-IP rate limiting

`CF-Connecting-IP` is used only when the direct peer is in `TRUSTED_PROXY_CIDRS`.
Determine the tunnel connector's IP on `webclipboard-net` using `docker network inspect webclipboard-net` and set
`TRUSTED_PROXY_CIDRS` to that connector address with `/32` (or `/128` for IPv6).
Use a stable connector IP or update the allowlist if its address changes. Avoid trusting all private networks. An untrusted or
missing header falls back to the peer IP, sharing one rate limit rather than
accepting spoofed client IPs. Apply additional limits at Cloudflare's edge if needed.

## Before real clipboard use

Verify owner passkey login, unauthorized identity rejection, guest pairing without
Access login, both WebSocket origins, two independent browsers, 10 MiB transfer,
retention, individual revocation, key rotation, and explicit disconnect. Test
Windows/RDP clipboard permissions on your actual machines. A restored owner page
without keys must require explicit reset. Stop/restart the container and verify
that old guests can no longer connect.

Do not enable request body, cookie, authentication-header or WebSocket payload
logging. Review the limits and risks in SECURITY.md. Docker image build and actual
Cloudflare/passkey integration are deployment acceptance steps, separate from the
local test fixtures.


## Rebuild after frontend changes

Copy the updated frontend sources to the Docker host and run:

```sh
docker compose build --no-cache webclipboard
docker compose up -d --force-recreate webclipboard
docker compose ps
docker compose logs --tail=50 webclipboard
```

The Node build stage compiles `frontend/src/app.js` into `frontend/static/app.js`;
the final runtime image contains the generated bundle and static assets. Restarting
an existing container does not rebuild that image. Application responses mark HTML,
CSS and JavaScript `no-store`; hard-refresh the browser (`Ctrl+Shift+R`, or
`Cmd+Shift+R` on macOS) if a proxy or browser retained an older copy.
