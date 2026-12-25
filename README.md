# WebClipboard

A small self-hosted clipboard for plain text between macOS, Windows, and RDP
browser sessions. Python 3.12+/FastAPI, vanilla JavaScript, WebSockets, and
browser-side encryption. No native client, browser extension, database, or CDN.

## Authentication and pairing

- Owner: `https://<owner-hostname>`, protected by Cloudflare Access and your
  passkey policy. Backend validates Access JWTs and an explicit email allowlist.
- Guest: `https://<guest-hostname>`, authenticated by a four-word, single-use phrase.
- The owner browser generates EFF words and runs the OPAQUE peer. The backend only
  relays bounded protocol messages. See [PAKE selection](docs/PAKE.md).
- Phrases rotate after 300 seconds and successful pairing. Pairing attempts time
  out after at most 60 seconds. Guests expire after 3600 seconds without extension.
- Clipboard keys are random AES-256 keys. AES-GCM uses random 96-bit nonces and
  authenticated version/room/key-epoch context. Keys and plaintext stay in memory.

## Run on the Docker host with Docker

Use Docker Engine with Compose on the Docker host. Node is only required by the image build
stage, not on the host. Ensure the external network `webclipboard-net` exists
and the tunnel connector is attached before starting. Copy the configuration:

```sh
cp .env.example .env
docker compose build
docker compose up -d
```

Windows PowerShell 5.1:

```powershell
Copy-Item .env.example .env
docker compose build
docker compose up -d
```

The configured Access application audience, team, domains and owner email are
included in `.env.example`; these identifiers are not secrets. Review them before
use. Missing authentication configuration fails closed. Never commit `.env` or
Cloudflare tunnel credentials.

The container is named `webclipboard` and joins the existing external network
`webclipboard-net`. It exposes port 8080 only inside Docker; **no host port is
published**. It runs as UID 10001 with a read-only filesystem, no Linux capabilities,
no core dumps and a memory limit. Connect the Cloudflare tunnel container to the same
network and use `http://webclipboard:8080` as the origin for both hostnames.
See [deployment instructions](docs/DEPLOYMENT.md). HTTPS/WSS is required at the browser.

## Usage

1. Open the owner hostname and authenticate with your Cloudflare passkey policy.
2. Select **Open clipboard**. Open the displayed guest link on another computer,
   then enter the four words. Keep the owner tab open for pairing and key rotation.
3. Paste text into the editor. Edits synchronize after a short debounce. **Copy
   all** writes the complete text to your OS clipboard; there is no automatic read.
4. **Clear shared text** clears every connected editor. Conflicts preserve local
   edits and require an explicit choice between local and remote text. Browser
   textarea/clipboard behavior determines line-ending normalization.
5. Manage individual guests under **Connected devices**. **Disconnect** revokes
   the current application session and clears its local text/key references. It
   does not sign out of Cloudflare Access.

A successful guest disconnect/revocation immediately removes server authorization,
pauses updates, and asks the owner to rotate the clipboard key. Remaining guests
receive the new key; content retention is not extended. If the owner is offline,
updates wait until it reconnects. Existing ciphertext remains in RAM until expiry.
If a network failure prevents disconnect confirmation, the UI stays locked and
provides a revocation retry; it never claims the remote session was revoked.

## Memory-only lifecycle

- Clipboard retention is 3600 seconds after the last accepted content change.
  Reads, reconnects and key rotations do not extend it.
- Server restart removes all clipboard content, pairing state and guest sessions.
- Reloading a guest loses its key and revokes its previous session; pair again. Reloading an owner loses all keys.
  **Reset clipboard and revoke all devices** explicitly discards that old room.
- Only one owner controller per identity is supported. Separate allowlisted
  identities have isolated rooms. Guests use the displayed room link; with one
  active room, the bare guest URL also works.
- Session cookies are host-only, Secure, HttpOnly and SameSite=Strict, with no
  persistence expiry. Server-side absolute expiry is authoritative. Browser session
  restore may preserve session cookies, but it does not restore application keys.
- Explicit disconnect never automatically reconnects. Temporary network failures
  reconnect with the existing key and the original session expiry.

See [SECURITY.md](SECURITY.md) for limitations, especially already disclosed text,
JavaScript delivery, browser memory, and endpoint compromise.

## Configuration

| Variable | Default / purpose |
| --- | --- |
| `AUTH_PROVIDER` | `cloudflare` only |
| `CF_ACCESS_TEAM_DOMAIN`, `CF_ACCESS_AUD` | Required issuer/team and application audience |
| `OWNER_HOSTNAME`, `GUEST_HOSTNAME` | Required distinct hostnames, without scheme or path |
| `ALLOWED_IDENTITIES` | Required comma-separated Access email allowlist |
| `ALLOWED_ORIGINS` | Exactly the two HTTPS origins |
| `PAIRING_WORD_COUNT` | `4`; other values rejected |
| `PAIRING_TTL_SECONDS` | `300` |
| `GUEST_SESSION_TTL_SECONDS` | `3600`; never extended |
| `CLIPBOARD_TTL_SECONDS` | `3600` |
| `MAX_CLIPBOARD_BYTES` | `10485760` UTF-8 bytes |
| `MAX_CONNECTIONS_PER_USER` | `5` sessions including the owner |
| `MAX_TOTAL_CONNECTIONS` | `20` sessions |
| `MAX_TOTAL_MEMORY_BYTES` | `104857600` application ciphertext budget; see security notes |
| `PAIRING_ATTEMPTS_PER_IP_PER_MINUTE` | `5` |
| `PAIRING_ATTEMPTS_GLOBAL_PER_MINUTE` | `20` |
| `TRUSTED_PROXY_CIDRS` | Loopback only; adjust for the actual tunnel connector source |
| `HOST`, `PORT` | `0.0.0.0`, `8080`; Compose fixes these inside the container |
| `LOG_LEVEL` | `INFO`; access/payload logging remains disabled |

## Development and verification

Python 3.12+ and Node 22+ are required. No authentication bypass is available in
production code. The browser test server is separate and binds only to loopback.

```sh
python3.12 -m venv .venv
.venv/bin/python -m pip install -r requirements-dev.txt
npm ci
npm run build
.venv/bin/python -m pytest -q
npm test
npx playwright install chromium firefox webkit
npm run test:browser
.venv/bin/ruff check app tests
.venv/bin/pip-audit -r requirements.txt
npm audit
```

On Windows use `py -3.12 -m venv .venv`, `.venv\Scripts\python.exe`, and
`.venv\Scripts\ruff.exe`/`pip-audit.exe`. Playwright selects the Windows Python path
automatically. Tests create temporary local certificates and test credentials
under ignored `.test-runtime/`; never deploy or commit these files.

For local development only, load `.env` into the shell, override `HOST=127.0.0.1`,
and run `.venv/bin/python -m app` behind a local HTTPS proxy. Production on the Docker host uses
the internal Docker network. Use one worker only: state is held in one process.

[STATUS.md](STATUS.md) records executed verification and remaining acceptance checks.

## Cloudflare configuration for WebClipboard

WebClipboard uses two hostnames with different authentication mechanisms. Both
are routed through Cloudflare Tunnel to the same Docker container on the Docker host.

### 1. Docker networking

Create a dedicated Docker network and attach the existing Cloudflare Tunnel
connector:

```sh
docker network create webclipboard-net
docker network connect webclipboard-net <cloudflared-container>
```

Ensure the network attachment is included in the persistent tunnel container
configuration so it survives container recreation. The WebClipboard container uses
this external network. No host ports are published.

### 2. Cloudflare Zero Trust authentication

Navigate to **Zero Trust → Integrations → Identity providers**. Add and enable
Passkeys as an identity provider.

### 3. Cloudflare Access application

Navigate to **Zero Trust → Access controls → Applications → Add an application →
Self-hosted** and configure:

| Setting | Value |
| --- | --- |
| Application name | WebClipboard Admin |
| Application hostname | `<owner-hostname>` |
| Session duration | 24 hours |
| Identity provider | Passkeys |
| Accept all identity providers | Disabled |
| Policy name | WebClipboard Owner |
| Policy action | Allow |
| Include | `<authorized-owner-email>` |

Save the application and retrieve its Application Audience (AUD) and Zero Trust
Team Domain. Put those values in `.env`; the backend independently validates the
Access JWT and still enforces the application session's configured one-hour limit.

### 4. Cloudflare Tunnel

Navigate to **Zero Trust → Networks → Connectors → Cloudflare Tunnels**. Select the
existing tunnel and add these published application routes:

| Hostname | Service |
| --- | --- |
| `<owner-hostname>` | `http://webclipboard:8080` |
| `<guest-hostname>` | `http://webclipboard:8080` |

Cloudflare should automatically create the corresponding proxied DNS CNAME records.
Do not create a Cloudflare Access application for the guest hostname. Guest
authentication uses WebClipboard's temporary four-word pairing mechanism.

### 5. Cache configuration

Navigate to **Domain → Caching → Cache Rules → Create rule**.

Rule name: `WebClipboard - Bypass cache`

Custom filter expression:

```text
(http.host eq "<owner-hostname>") or (http.host eq "<guest-hostname>")
```

Set **Cache eligibility** to **Bypass cache**. The application also returns
`Cache-Control: no-store` for sensitive pages and static assets.

### 6. WebSocket support

Navigate to **Domain → Network** and ensure WebSockets are enabled. WebClipboard
uses WebSockets for real-time clipboard synchronization.

### 7. Application environment variables

Configure the application's `.env` file on the Docker host:

```dotenv
AUTH_PROVIDER=cloudflare
CF_ACCESS_AUD=<application-audience>
CF_ACCESS_TEAM_DOMAIN=<team-name>.cloudflareaccess.com

OWNER_HOSTNAME=<owner-hostname>
GUEST_HOSTNAME=<guest-hostname>

ALLOWED_IDENTITIES=<authorized-owner-email>
ALLOWED_ORIGINS=https://<owner-hostname>,https://<guest-hostname>
```

Keep `.env` and tunnel credentials out of Git. The remaining application defaults
are listed in the [configuration table](#configuration).

### 8. Architecture

```text
Owner browser                         Guest browser
<owner-hostname>                      <guest-hostname>
Cloudflare Access / Passkey           Four-word pairing
          \                              /
           Cloudflare Edge
           HTTPS / WSS · Cache bypass
                     |
           Cloudflare Tunnel connector
                     |
           Docker network: webclipboard-net
                     |
           Container: webclipboard
           HTTP :8080 · no published ports
           encrypted clipboard data only
```

### 9. Security considerations

- Validate Cloudflare Access JWT signatures, audience, issuer and expiration on
  the backend.
- Restrict allowed HTTP origins and WebSocket origins.
- Enforce application-level authentication and rate limiting on the guest hostname.
- Configure additional Cloudflare rate limiting for pairing endpoints where supported.
- Encrypt clipboard contents client-side before transmission. Cloudflare terminates
  TLS and must not receive plaintext clipboard contents.
- Do not expose the backend directly to the internet.
- Publish the guest hostname only after authentication, session management and
  encryption have been tested.

### 10. Verification and troubleshooting

Verify public DNS resolution and HTTPS connectivity:

```sh
dig <owner-hostname> @1.1.1.1 +short
dig <guest-hostname> @1.1.1.1 +short

curl -I https://<owner-hostname>
curl -I https://<guest-hostname>
```

If public DNS resolution works but local resolution fails, check for cached NXDOMAIN
responses in the local DNS resolver, operating system and browser.

The admin hostname must require Cloudflare Access authentication. The guest hostname
must display the WebClipboard pairing interface without requiring Cloudflare
authentication.

To deploy frontend changes, rebuild and recreate the container on the Docker host:

```sh
docker compose build --no-cache webclipboard
docker compose up -d --force-recreate webclipboard
```

This configuration assumes the application implements the specified environment
variables and authentication mechanisms. Cloudflare dashboard labels may change,
and rate-limiting capabilities depend on the Cloudflare subscription.
