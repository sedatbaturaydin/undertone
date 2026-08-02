# Undertone

An AI-assisted personal music recommendation app. It reads your Spotify listening
history alongside a request you write in plain language, and produces a
personalised playlist.

The LLM only turns the prompt into a structured intent. Track selection and
ordering belong to a mathematical recommendation engine — the model never picks
songs.

> Documentation and code comments are written in Turkish; commit messages and this
> README are in English.

## Documentation

- [docs/MVP.md](docs/MVP.md) — product scope, flow, data model, acceptance criteria
- [docs/TECH_STACK.md](docs/TECH_STACK.md) — technology decisions and architecture
- [docs/DESIGN_NOTES.md](docs/DESIGN_NOTES.md) — scoring and latency design notes
- [docs/ROADMAP.md](docs/ROADMAP.md) — status of the six phases and the open items assigned to each

## Status

Phases 1, 2A and 2B are done: monorepo and CI, Supabase auth with a persistent data
layer, Spotify OAuth (PKCE) with encrypted token storage, and listening data sync
(top tracks, top artists, recently played) stored behind a provider-neutral model.

Playlist generation is still a stub. The real pipeline arrives in phases 3–4.
See [docs/ROADMAP.md](docs/ROADMAP.md) for the detailed state.

## Repository layout

```text
undertone/
├── apps/
│   ├── mobile/          # Expo / React Native (TypeScript)
│   └── api/             # FastAPI (Python 3.12, managed with uv)
│       └── migrations/  # Alembic (lives next to app; env.py imports app.models)
├── packages/
│   ├── api-client/      # TypeScript client generated from OpenAPI
│   ├── domain-data/     # versioned ontology, alias and intensity maps
│   └── config/          # shared repo config
├── docs/
├── infra/               # scripts
└── .github/workflows/   # CI
```

## Requirements

- **Node ≥ 20** and **pnpm** (`corepack enable pnpm`)
- **uv** (downloads its own Python 3.12; no system Python needed)

## Setup

```bash
corepack enable pnpm          # enable pnpm
pnpm install                  # mobile + TS package dependencies
uv sync --project apps/api    # backend dependencies (including Python 3.12)

cp apps/api/.env.example apps/api/.env        # fill in your Supabase details
cp apps/mobile/.env.example apps/mobile/.env  # URL + anon key of the same project
pnpm api:migrate                              # create the database schema
```

## Development

```bash
pnpm api:dev                  # FastAPI (http://localhost:8000)
pnpm mobile start             # Expo dev server
pnpm api:test                 # backend tests
pnpm api:lint                 # ruff
pnpm api:typecheck            # pyright
pnpm api:migrate              # apply migrations
pnpm api:migrate:check        # does the schema still match the models
```

SQL integration tests only run when `TEST_DATABASE_URL` is set; otherwise they are
skipped. **Careful:** these tests reset the schema (`downgrade base` →
`upgrade head`), so point them at a throwaway database only.

```bash
TEST_DATABASE_URL='postgresql+asyncpg://...' pnpm api:test
```

> **Note:** `make` is not installed on Windows; tasks run through `pnpm` scripts and
> `uv`. The `Makefile` is kept at parity only for environments that have make.

## Service keys

Supabase is configured: the PostgreSQL database and email/password auth both work.
Values live in `apps/api/.env` and `apps/mobile/.env` (both gitignored; templates
are the `.env.example` files).

Tokens are verified with **ES256 via JWKS** — the default for new Supabase projects,
which is why `SUPABASE_JWT_SECRET` is left empty.

Spotify is configured for phase 2. Last.fm (phase 2C) and OpenAI (phase 3) are not
yet, and the app runs against stub providers until they are. MusicBrainz needs no
key.

Leaving `DATABASE_URL` empty drops the backend to an in-memory store, losing data on
restart — a deliberate mode for trying things out without any keys.
