# Undertone

A mobile app that turns a one-sentence request and your Spotify listening history
into a 25-track playlist, then exports it to Spotify.

You write something like "songs for walking alone at night, nothing too sad". Undertone
reads your top artists, top tracks and recent plays, picks artists that fit the
request, and builds the list from tracks that exist in Spotify's catalog.

**Stack:** FastAPI · Python 3.12 · SQLAlchemy (async) · PostgreSQL / Supabase ·
React Native / Expo · TypeScript · OpenAI API

> Code comments and most documents under `docs/` are in Turkish.

## How a playlist is made

The model proposes, the server enforces. Any rule that matters is checked in code, and
when a rule has to be relaxed, that is logged.

| Step | Done by | What happens |
|---|---|---|
| 0. Familiarity | LLM | Reads whether the request asks for familiar music, discovery or a mix |
| 1. Artists | LLM | Picks about 24 artists, with qualities to look for and avoid in each |
| Pool | Server | Fetches real tracks by those artists from Spotify |
| 2. Curation | LLM | Picks and orders 25 tracks from the pool, by short candidate id |
| 3. Audit | LLM | Judges each track against the request and replaces the ones that break it |
| Quotas | Server | Applies limits per artist, per album and on already-known tracks; blocks duplicates |

The first version asked the model for track names. When the prompt pushed for discovery,
up to 60% of the suggested tracks could not be found on Spotify. Now the model only
picks artists and the tracks come from the catalog, so it cannot invent a song.

Measured on 2026-09-03 with seven different requests on one account:

- 159 of 163 suggested artists were found in the catalog
- all seven playlists reached 25 tracks
- median generation time was 22.3 seconds

This is a small sample from a single listening profile. Method, earlier runs and known
weaknesses are in [docs/ONERI_MOTORU_LLM_V2.md](docs/ONERI_MOTORU_LLM_V2.md).

An earlier engine, based on tags and a scoring formula, is still in the code and can be
selected with `PLAYLIST_ENGINE=scoring`.

## Features

- Playlist generation, with "more familiar", "more discovery", "more energetic" and
  "darker" variants
- Export to Spotify
- Feedback on playlists and tracks, including "less of this artist"
- A shareable report on the last four weeks of listening
- Credit balance with a transaction ledger
- Turkish and English interface
- Account deletion

## Engineering notes

- **Spotify login** uses OAuth with PKCE. Tokens are encrypted before they are stored;
  without an encryption key the API refuses to connect an account.
- **User auth** goes through Supabase. The API verifies ES256 tokens against its JWKS.
- **Storage** sits behind repository interfaces with SQL and in-memory implementations,
  so the API also runs without a database.
- **Artist metadata** comes from MusicBrainz and Wikidata through a rate-limited
  background worker.
- **Tests:** 1,175 backend tests pass locally without network access or a database. The
  SQL integration tests and the live API checks are opt-in.

## Status

Development stopped in September 2026. The flow from request to Spotify export works, but
Spotify's API terms do not let me offer the app to the public, so it stays a personal
project.

- The Spotify app is in development mode, so only allowlisted accounts can connect.
- The mobile app has no automated tests yet.
- "More energetic" and "darker" only steer the prompt. Spotify's audio feature data is
  not available to the app, so there is nothing to measure them against.

## Repository layout

```text
undertone/
├── apps/
│   ├── api/             # FastAPI backend, Alembic migrations, tests
│   └── mobile/          # Expo / React Native app
├── packages/
│   └── domain-data/     # versioned music ontology, tag aliases, scoring config
├── docs/                # product scope, engine notes, design specs and plans
└── .github/workflows/   # CI
```

## Running it locally

You need Node 20 or later, [pnpm](https://pnpm.io) and [uv](https://docs.astral.sh/uv/).
uv installs Python 3.12 itself.

```bash
corepack enable pnpm
pnpm install
uv sync --project apps/api

cp apps/api/.env.example apps/api/.env
cp apps/mobile/.env.example apps/mobile/.env

pnpm api:migrate        # only if DATABASE_URL is set
pnpm api:dev            # http://localhost:8000
pnpm mobile start
```

The API starts without any keys. The features need these:

| Feature | Variables |
|---|---|
| Persistent data | `DATABASE_URL` (if empty, data is kept in memory and lost on restart) |
| Sign-in | `SUPABASE_URL`, `SUPABASE_ANON_KEY` |
| Spotify | `SPOTIFY_CLIENT_ID`, `SPOTIFY_CLIENT_SECRET`, `TOKEN_ENCRYPTION_KEY` |
| LLM playlist engine | `OPENAI_API_KEY` (without it, the API falls back to the scoring engine) |
| Artist metadata | `MUSICBRAINZ_CONTACT_EMAIL` |

Every setting is explained in [`apps/api/.env.example`](apps/api/.env.example).

## Checks

```bash
pnpm api:test
pnpm api:lint
pnpm api:typecheck
pnpm api:migrate:check  # do the models match the database schema
```

SQL integration tests run only when `TEST_DATABASE_URL` is set. They reset the schema,
so point it at a throwaway database:

```bash
TEST_DATABASE_URL='postgresql+asyncpg://...' pnpm api:test
```

## Documentation

- [Product scope](docs/MVP.md)
- [Live playlist engine](docs/ONERI_MOTORU_LLM_V2.md) and its [prompts](docs/ISTEMLER.md)
- [Tech stack decisions](docs/TECH_STACK.md)
- [Roadmap](docs/ROADMAP.md)
