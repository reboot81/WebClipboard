# Acceptance coverage

| Requirement | Automated coverage |
| --- | --- |
| Independent browser sessions / owner and guest | Playwright in Chromium, Firefox, WebKit |
| Four-word pairing, wrong phrase, single use | OPAQUE integration, backend state machine, browser tests |
| Five-minute expiry | Server deadline tests; owner UI timer uses the configured TTL |
| UTF-8, multiline, whitespace | Crypto round trip and browser transfer |
| 10 MiB plaintext and oversize rejection | Crypto round trip, backend limits, Chromium transfer |
| Modified ciphertext / key context rejection | Web Crypto integration tests |
| Invalid signature, issuer, audience, expiry, email | JWT validation tests with ephemeral signing keys |
| Unexpected hostname/origin, unauthorized WebSocket | Backend tests |
| Per-owner clipboard isolation | Backend tests |
| Concurrent edits / conflict choice | Backend revision tests and deterministic browser transport test |
| Clear propagation and TTL | Backend and browser tests |
| Absolute session expiry / no extension | Backend tests and client deadline handling |
| Disconnect, individual revoke, key rotation | Backend and browser tests |
| Temporary network loss / rotation acknowledgement loss | Browser transport tests |
| No plaintext on transport / local persistence | Browser request/frame inspection and storage checks |
| No payload logs | Backend log-capture test and source review |
| Per-IP and global limits, proxy trust | Backend tests |
| Server restart / guest reload | Backend lifecycle and browser tests |

Tests use synthetic data and a loopback HTTPS fixture. They do not authenticate
against the real Cloudflare account. Browser API tests run on the current macOS
host. **Actual Windows/RDP interoperability, production passkey policy, Cloudflare
Tunnel routing, and Docker image execution remain deployment acceptance checks.**

See STATUS.md for the latest executed result counts. Passing tests do not establish
an independent security audit or prove absence of all defects.
