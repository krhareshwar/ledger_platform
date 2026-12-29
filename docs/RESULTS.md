# Earlier measurements and deployment test results

## Vercel and Neon preparation

| Check | Result |
|---|---|
| `uv run pytest`, direct PostgreSQL 16 | 144 passed |
| Same suite through PgBouncer (transaction mode, TLS) | 143 passed, 1 skipped |
| Browser journey against a Vercel-like run (`VERCEL=1`, only uploaded files, pooler) | passed |
| Docker image: build, health, `PORT`, shutdown, Compose app and migrate | passed (stand-in base images) |
| Real Vercel deployment and real Neon database | **not tested** |

The measurements below are from the previous version.

Sandbox: 1 CPU, 4 GB RAM, Python 3.12, PostgreSQL 16. Load generator, API and database
shared the CPU. "Before" is the separate backend and frontend server; "after" is this app.

## Tests

| Check | Result |
|---|---|
| `uv run pytest` (API tests and browser journey) | 134 passed |
| `ruff check` | passed |
| Browser journey through Caddy HTTPS, API and PostgreSQL containers | passed |
| Backup, restore, rejected corrupt backup, restart persistence, rollback | passed |
| Two workers with Redis: shared rate limit | passed |

The containers used **stand-in base images built from Ubuntu packages**, because public
registries were unreachable. The Dockerfile and `compose.yaml` were unchanged apart from
image names. Official images, a public certificate and PostgreSQL 17 were not tested.

## Whole stack memory and static files

Before means API, Redis (then required in production) and the frontend server.

| Measure | Before | After |
|---|---|---|
| Memory of all app processes after light load (PSS) | 96.7 MB | 71.4 MB |
| Static file req/s | 603 | 659 |
| Static file p50 / p95 | 16 / 19 ms | 10 / 45 ms |
| Rejected API call req/s | 362 | 572 |
| Rejected API call p50 / p95 | 28 / 31 ms | 12 / 47 ms |
| `/health` req/s | 303 | 406 |
| `/health` p50 / p95 | 33 / 37 ms | 16 / 67 ms |

Medians and throughput improved; **p95 was worse** without the separate proxy process.

## API under heavy load

Medians of three runs of `benchmarks/benchmark.py`, both without Redis. The API code paths
are nearly unchanged, so request performance is about the same.

| Measure | Before | After |
|---|---|---|
| Startup | 0.88 s | 0.75 s |
| Idle RAM | 98 MB | 75 MB |
| Peak RAM | 228 MB | 207 MB |

Idle RAM fell mainly because the Redis library is now loaded only when used.

## Requests (before -> after)

| Operation | req/s | p95 ms | CPU ms | SQL statements | Peak DB connections |
|---|---|---|---|---|---|
| login | 5.6 -> 5.7 | 1845.2 -> 1806.8 | 171.62 -> 170 | 5 -> 5 | 11 -> 11 |
| account create | 168.8 -> 170.8 | 80.4 -> 68.5 | 3.95 -> 3.82 | 7 -> 7 | 10 -> 10 |
| account get | 269 -> 276.5 | 129.8 -> 124.5 | 2.31 -> 2.26 | 2 -> 2 | 10 -> 10 |
| history | 148.9 -> 149.9 | 73.1 -> 74.4 | 3.57 -> 3.53 | 4 -> 4 | 10 -> 10 |
| payments list | 33.4 -> 33.5 | 344.2 -> 338 | 4.13 -> 4.4 | 3 -> 3 | 10 -> 10 |
| admin payments list | 84.5 -> 82.8 | 149.2 -> 168.3 | 3.5 -> 3.7 | 3 -> 3 | 10 -> 10 |
| idempotency key | 242.7 -> 242.4 | 125.8 -> 121.5 | 2.5 -> 2.5 | 4 -> 4 | 10 -> 10 |
| payment | 113.3 -> 110.8 | 310.2 -> 302.8 | 5.93 -> 6.02 | 11 -> 11 | 10 -> 10 |
| payment replay | 208.4 -> 205.7 | 147.3 -> 151.5 | 3.12 -> 3.17 | 5 -> 5 | 10 -> 10 |
| payment same sender | 95.3 -> 96.9 | 799.1 -> 733.1 | 6.65 -> 6.5 | 11 -> 11 | 10 -> 10 |

## Image size

| Measure | Before (backend only) | After (with frontend) |
|---|---|---|
| Image on the stand-in base (88.5 MB) | 112.6 MB | 112.6 MB |

Sizes are as reported by `docker image inspect` here; official images will differ.

## Removed

- `server.py` (the development proxy) and the separate frontend folder, README and test;
  the browser test is now `tests/e2e/`.
- `docker-compose.yml`, replaced by `compose.yaml`.
- `docs/UPGRADE.md`, `docs/ONE_ACCOUNT.md` and `docs/PERFORMANCE.md`.
- No runtime dependency was removed: the previous version had already removed the unused
  ones. Redis is kept but optional. `playwright` was added for development only.

## Changes that matter

- One process serves the web app and the API; no proxy server or CORS setup.
- Frontend files are served from memory, only at their exact paths.
- Redis is needed only for more than one worker.
- An admin's own account is fetched with one request (`?mine=true`) instead of paging
  through every account.
- `/health` is checked at most every 30 seconds, not on every page.
- A logout during a token refresh can no longer restore the session.
- Fixed Compose project name, log rotation, read-only non-root container, backups.

## Not measured

Soak tests, 2 GB and 4 GB servers, many concurrent users over a real network, and images
built from the official base images.
