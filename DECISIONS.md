# Architectural decisions

## Browser-to-browser OPAQUE

Use @serenity-kit/opaque 1.1.0, locally bundled. The owner browser performs both
registration roles locally, then acts as the OPAQUE server for guest login. The
FastAPI backend is only a bounded message relay; it receives neither the phrase,
registration record, server setup, nor session key. OPAQUE replaces the suggested
SPAKE2 without introducing custom PAKE primitives. Each phrase has a fresh setup
and registration record, discarded after success or expiry.

The upstream repository was not archived and reported activity on 2026-10-23 at
selection time. Published version 1.1.0 dates to 2026-02-01. The 2024 external
review does not constitute an audit of this version or this application.
See docs/PAKE.md for evidence and integration boundaries.

## Volatile keys and ownership

One active owner controller per identity. Reloading the owner without its in-memory
key requires explicit reset, revoking all old guests and clearing the clipboard.
Transient reconnects retain keys. Explicit owner disconnect releases its keys but
does not delete the clipboard or sign out of Cloudflare. Guest expiry/revocation
freezes writes until the owner rotates the key. Remaining guests retain their
absolute session expiry and receive the new key under their pairwise wrapping keys.

## Session and transport binding

Application sessions use host-only Secure HttpOnly SameSite=Strict cookies. HTTP
mutations and WebSocket upgrades enforce exact hostname/origin pairing. Guest
pairing uses bounded HTTP polling, not an unauthenticated WebSocket. A random
per-attempt capability binds polling and final session claim to the initiating
guest. OPAQUE identities bind the room and phrase generation; authenticated key
wrapping binds room, attempt, guest session ID, and key epoch.

## State and concurrency

All state is process RAM with one worker. Per-room locks serialize changes.
Encrypted binary WebSocket frames carry versioned metadata and ciphertext.
Revision checks reject stale writes; clients keep conflicting local text until
the user explicitly selects the remote version or retries their local version.
Rotation preserves the current content retention deadline rather than extending it.

## Authentication

Cloudflare Access on the owner hostname authenticates using the user's passkey
policy. Backend independently validates RS256 signature, issuer, audience,
timestamps, subject, and email allowlist. It does not infer a passkey ceremony
from an email header. The guest hostname uses application pairing only.

## the Docker host deployment

Production runs as container `webclipboard` on the Docker host, attached to external Docker
network `webclipboard-net`. No Docker port is published. Both tunnel hostnames
route to `http://webclipboard:8080` over that network. The existing tunnel connector
must share the network, and its actual peer IP must be configured for trusted
`CF-Connecting-IP` handling. These files do not modify the Docker host or Cloudflare.
