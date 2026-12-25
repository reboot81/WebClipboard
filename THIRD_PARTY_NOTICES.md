# Third-party notices

## Bundled browser components

- **@serenity-kit/opaque 1.1.0**, MIT. Upstream:
  https://github.com/serenity-kit/opaque. Includes WASM built on opaque-ke and its
  Rust dependencies. Upstream sources and license information remain authoritative.
  The package's MIT license is reproduced in `docs/licenses/opaque-MIT.txt`.
  No changes to the dependency source are made; esbuild bundles it locally.
- **EFF Large Wordlist**, Electronic Frontier Foundation, 7,776 entries.
  https://www.eff.org/files/2016/07/18/eff_large_wordlist.txt
  Included unchanged at `frontend/static/eff_large_wordlist.txt`.
  Source: https://www.eff.org/dice. EFF's published copyright policy licenses its
  original material under CC BY 4.0 unless otherwise stated:
  https://www.eff.org/copyright and https://creativecommons.org/licenses/by/4.0/.
  This application is not endorsed by EFF.

## Runtime dependencies

Pinned distributions and their transitive dependencies are listed in
`requirements.txt`; the Python container includes each distribution's license
metadata. Principal components: FastAPI (MIT), Starlette (BSD-3-Clause), Uvicorn
(BSD-3-Clause), PyJWT (MIT), cryptography (Apache-2.0 OR BSD-3-Clause), websockets
(BSD-3-Clause). Consult installed distribution metadata for exact license texts.

## Build and test tools

esbuild (MIT), Playwright (Apache-2.0), pytest (MIT), pytest-asyncio (Apache-2.0),
Ruff (MIT), pip-audit (Apache-2.0), and their dependencies. Build/test packages are
not copied into the runtime image. Node and Python base images carry their own
license notices.

- **Aldrich** typeface by Matthew Desmond, SIL Open Font License 1.1. Bundled
  locally from Google Fonts; see `docs/licenses/Aldrich-OFL.txt`.
