# Ledger platform

A digital wallet: FastAPI backend and a plain HTML/CSS/JavaScript web app, served together
from one origin, with PostgreSQL. It has JWT authentication, one account per user,
idempotent payments, a double-entry ledger and audit records.

- **[Deploy to production: Vercel + Neon](docs/DEPLOY_VERCEL.md)**
- [Docker](docs/DOCKER.md)
- [Optional self-hosting](docs/SELF_HOSTING.md)
- [Measurements and test results](docs/RESULTS.md)
- [API examples](docs/API.md)

## screenshot of application overview

```text
docs/
└── images/
    ├── dashboard.png
    ├── payment-history.png
    └── admin-dashboard.png
```

## Layout

```text
app/          api, core, db, domain, middleware, models, repositories, schemas, services
frontend/     index.html, css/, js/, assets/
migrations/   Alembic 0001-0006
tests/        API tests, plus e2e/ browser journey
scripts/      admin, database check, seed data, key purge, backup, restore
benchmarks/   benchmark.py
deploy/       Caddyfile (self-hosting)
vercel.json, .vercelignore, Dockerfile, compose.yaml, compose.selfhosted.yaml
```

## Run locally with uv

Needs Python 3.12, uv and PostgreSQL 13 or newer.

```bash
uv sync
cp .env.example .env    # set DATABASE_URL, TEST_DATABASE_URL, JWT_SECRET
createdb -h localhost -U USER ledger
createdb -h localhost -U USER ledger_test
uv run alembic upgrade head
uv run uvicorn app.main:app --reload
```

Open http://127.0.0.1:8000. API docs are at `/docs` when `APP_ENV=development`.
Frontend files are read at startup, so restart after editing them.

Make a registered user an admin:

```bash
uv run python -m scripts.create_admin you@example.com
```

## Test

One command runs the API tests and the browser journey. It **empties every table** in
`TEST_DATABASE_URL`, whose database name must end in `_test`.

```bash
uv run playwright install chromium     # once
uv run pytest
uv run ruff check app tests scripts migrations benchmarks
```

## Benchmark (Linux)

It starts its own server and **empties** a database whose name ends in `_bench`. PostgreSQL
needs `shared_preload_libraries=pg_stat_statements`.

```bash
createdb -h localhost -U USER ledger_bench
BENCH_DATABASE_URL=postgresql+asyncpg://USER:PASSWORD@localhost:5432/ledger_bench \
  uv run python benchmarks/benchmark.py --out benchmarks/result.json
```

## Configuration files

| File | Used by |
|---|---|
| `.env` | local app and tests |
| `.env.neon`, `.env.production` | migrations and scripts against Neon from your machine |
| `.env.docker` | Docker |
| Vercel project settings | production |

None are committed. `.env.example` lists every variable.

## Testing through a connection pooler

Neon's pooled host behaves like PgBouncer in transaction mode. To run the tests that way,
point `TEST_DATABASE_URL` at a local PgBouncer in front of a `_test` database and set
`DB_POOLER=true`.

## Limitations

- INR only. No withdrawals, refunds, password reset, email verification or MFA.
- No user or account search: a payer needs the receiver's account ID.
- Tokens are kept in `sessionStorage`. A duplicated browser tab shares a single-use refresh
  token and can end the session for both.
- One server and one database: no replication or automatic failover.
- Metrics are per process.
