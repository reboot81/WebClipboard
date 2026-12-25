# WebClipboard development

- Communicate with the user in Swedish; write code and documentation in English.
- Preserve existing work. Inspect Git status before changes. Do not commit or push unless explicitly requested.
- Python 3.12+, FastAPI, vanilla JavaScript, in-memory state, one Uvicorn worker.
- Use established cryptographic libraries. Never implement PAKE primitives.
- Owner and guest are separate hostnames. Fail closed on missing authentication configuration.
- Never persist or log clipboard payloads, pairing phrases, keys, or guest credentials.
- Update STATUS.md and DECISIONS.md when changing architecture or completing milestones.
- Run pytest, npm test, npm run build, and browser integration tests for relevant changes.
- Cloudflare deployment and policy modifications require explicit authorization.
