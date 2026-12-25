# PAKE dependency decision

Selected: **@serenity-kit/opaque 1.1.0**, MIT, JavaScript/WASM on opaque-ke.

Evidence checked on 2026-12-25:

- [Official repository](https://github.com/serenity-kit/opaque): browser and Node
  bindings, client/server API, no CDN dependency. GitHub API reported not archived
  and a last push on 2026-10-23.
- npm registry: 1.1.0 was the latest published version (published 2026-02-01).
  The lockfile records package integrity. Upstream main already describes an
  unpublished 1.1.1; this project does not build unversioned main.
- [Upstream changelog](https://github.com/serenity-kit/opaque/blob/main/CHANGELOG.md):
  1.0.0 moved to opaque-ke 4 / RFC 9807; 1.1.0 added finalized RFC stretching naming.
- [Independent 2024 review](https://7asecurity.com/blog/2024/03/7asecurity-completes-opaque-javascript-security-audit/):
  evidence that the project has received external review, **not** a certification
  of 1.1.0, our browser-to-browser usage, or WebClipboard.
- [SPAKE2 Rust documentation](https://docs.rs/spake2/latest/spake2/) explicitly
  disclaims an independent audit. The npm spake2-wasm wrapper was substantially
  older. OPAQUE was selected for its browser packaging and review history.

## Integration

The owner creates four independently sampled EFF long-list words with Web Crypto
randomness and rejection sampling. The owner performs OPAQUE registration locally.
Its ephemeral setup and record remain exclusively in the owner browser. The guest
runs OPAQUE login through the Python HTTP relay; the owner runs the peer's server
API. Registration identities include room and phrase generation. Both sides use
bundled Argon2id (64 MiB, 3 iterations, parallelism 1), with identical parameters.
There is no separately entered encryption password or server-side password file.

The library performs PAKE authentication. Its session key is fed into Web Crypto
HKDF-SHA-256, with context binding the room, pairing attempt, and guest ID, to derive
an AES-256-GCM wrapping key. The owner approves a guest only after finishLogin
succeeds. The clipboard key is generated independently with Web Crypto and wrapped
under that per-guest key. Key envelopes authenticate the room, guest ID and epoch.

The backend atomically consumes a generation on approval. Polling requires a
per-attempt random capability sent in an Authorization header, never a URL. Only
that attempt can claim the resulting host-only HttpOnly guest session cookie.
Registration records, phrases, OPAQUE session keys and clipboard keys never enter
backend state. The room ID in the share URL is public routing metadata, not a
phrase-derived verifier or authorization credential.

OPAQUE API calls receive explicitly constructed, type-checked parameter objects.
Upstream's unpublished 1.1.1 mentions a leak for incorrectly shaped API parameters;
remote request dictionaries are never passed directly to WASM. Message lengths
are bounded, attempts are rate limited, and expired state is discarded.

## Verification boundaries

Tests exercise successful pairing, incorrect phrases, identity mismatch, key
agreement, wrapped-key context binding, AES-GCM tamper rejection, and browser
interoperability. This is functional integration verification, not a new audit,
cryptographic security proof, or guarantee that the dependency has no defects.
Version upgrades require repeating those tests and reviewing upstream release notes.
