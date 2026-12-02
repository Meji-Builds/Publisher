# ASH

A voice-first personal assistant that listens, remembers what matters, and reminds you before things slip.

| Folder | What it is |
| --- | --- |
| `brain/` | The brain (Python, FastAPI): router, orchestrator, tools, memory, extractor, scheduler, vault, API, terminal chat |
| `mobile/` | Android app (Expo SDK 58, dev build): active + passive listening, confirm sheet, vault, promises |
| `web/` | iPhone PWA (active mode), served by the brain at `/app` |
| `deploy/` | Docker + Tailscale (HTTPS, no open ports) |
| `docs/` | Spec, what to connect, and what ASH can do |

- **What it can do:** [docs/CAPABILITIES.md](docs/CAPABILITIES.md)
- **What you need to connect:** [docs/CONNECT.md](docs/CONNECT.md)
- **Spec:** [docs/ASH_Spec_v1.1.md](docs/ASH_Spec_v1.1.md)

## Quick start (terminal, milestone 1)

```bash
cd brain
uv venv && . .venv/bin/activate        # or python -m venv .venv
uv pip install -e ".[dev]"
cp .env.example .env
ash keygen --write .env                # master key, API token, vault secret
# put your Groq key in .env: ASH_GROQ_API_KEY=...
ash chat -v
```

Try: `remind me to call the bank tomorrow at 10`, `what do I have this week?`,
`remember Bisi's birthday is 4 March`, `forget that`, `search the web for the naira rate today`.

Load a typed transcript and extract memory from it (milestone 3):

```bash
ash ingest samples/transcript.txt --extract
ash chat        # then: /mem commitment   /mem person   /search Tunde
```

## Run the API

```bash
ash serve --host 127.0.0.1 --port 8787    # PWA at http://127.0.0.1:8787/app/
```

For phones, run it behind Tailscale: see `deploy/` and docs/CONNECT.md.

## Tests

```bash
cd brain && python -m pytest -q
cd mobile && npm run typecheck && npm test
```
