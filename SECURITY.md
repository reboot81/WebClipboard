# Security model

## Trusted components

Trust the two web origins and their JavaScript delivery, Cloudflare Access policy,
TLS, the tunnel connector, application host, browser/Web Crypto/WASM implementations,
and the owner's device. The owner can read and modify shared content; each paired
guest can read and modify its owner's clipboard until revoked or expired.

The backend must be reachable only through the tunnel or trusted local paths.
Host/Origin checks and JWT validation do not make a publicly exposed origin safe.
The real client IP header is accepted only from configured proxy CIDRs. Configure
those CIDRs narrowly; do not trust arbitrary forwarded headers.

## What the backend stores

Only ciphertext, nonce, room ID, revision, epoch, retention deadlines, application
session credentials, owner identity and bounded PAKE relay messages are stored in
RAM. It does not receive clipboard plaintext, pairing phrases, registration records,
OPAQUE setup/session keys, or AES keys. No database or application persistence.

Server-issued bearer session credentials exist on the backend, as required for
application authorization. These are not encryption keys. Browser cookies are
Secure, HttpOnly, SameSite=Strict and host-only. Polling capabilities never enter
URLs or application logs. No telemetry or third-party assets are loaded by the UI.

## Limitations

- A compromised origin can deliver modified JavaScript that steals text and keys.
  Browser-delivered encryption does not protect against that origin at load time.
- A malicious relay can deny service, manipulate metadata, or replay data. AES-GCM
  authenticates content context but does not provide a trusted audit log or durable
  anti-rollback state. No history is intentionally kept.
- Revocation prevents authorized future access and causes key rotation. It cannot
  erase text or keys already copied by a guest, clear the OS clipboard, or undo
  screenshots. An authorized guest can always copy content.
- JavaScript/WASM garbage collection does not guarantee secure memory erasure.
  Typed-array overwrites and reference release are best effort only. Swap, browser
  crash dumps, extensions, device malware, screen capture, and host memory inspection
  can expose data. Configure host swap/core-dump policies appropriately.
- A network-disconnected guest cannot receive revocation instantly. Its local UI
  clears at known retention/session deadlines; previously received text remains
  accessible to a compromised or modified client regardless.
- A failed disconnect request clears local state, but remote revocation is pending
  until retry succeeds or the original session expires. The UI states this explicitly.
- Owner offline or asleep: pairing is unavailable and revocation freezes writes until
  the owner returns and rotates the key. Losing the owner key requires a reset.
- PAKE package review history is not an audit of this application. See docs/PAKE.md.

## Resource bounds

Single worker, fixed session/connection limits, one socket per session, bounded
HTTP bodies and binary messages, per-session message limits, per-IP/global request
and pairing limits, bounded pending attempts, and expiry cleanup. Slow socket sends
time out. The ciphertext budget reserves space for new payload copies; it is not
an exact process-RSS limit. Python objects, TLS/WebSocket buffers and crypto/client
memory add overhead. Compose applies a separate 512 MiB process/container limit.
Tune limits together; large payloads and many devices require additional memory.
Global application limits do not replace Cloudflare edge-level abuse protection.

## Deployment review

Require the passkey/MFA policy in Cloudflare Access for the owner hostname. Backend
validates signature (RS256, trusted remote JWKS), issuer, audience, required claims,
timestamps, subject and allowed email independently; an unverified email header is
never trusted. The backend cannot verify how a passkey ceremony was configured
from the email claim alone. Test the actual Access policy before production use.

Do not enable request-body, authorization-header, cookie or WebSocket payload logs
in the app, tunnel proxy or development tools. Do not deploy the test server or
ship its generated certificates. Dependency updates require integration checks.
Report suspected issues privately to the repository owner; avoid including real
clipboard contents, credentials or encryption keys in reports.
