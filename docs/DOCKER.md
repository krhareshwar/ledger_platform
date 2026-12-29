# Docker: local testing or another container host

Not used by Vercel. No database is created; use a Neon **branch**.

```bash
cp .env.example .env.docker   # DATABASE_URL, MIGRATION_DATABASE_URL, APP_ENV=production,
                              # JWT_SECRET, METRICS_TOKEN, ALLOWED_HOSTS=localhost,127.0.0.1
docker compose build
docker compose run --rm migrate       # only when you choose to migrate
docker compose up -d
curl http://localhost:8000/health/ready
docker compose exec app python -m scripts.check_database
docker compose logs -f app
docker compose down
```

Without Compose:

```bash
docker build -t ledger-platform:local .
docker run --rm -p 8000:8000 --env-file .env.docker ledger-platform:local
```

`HOST_PORT=9000 docker compose up -d` changes the local port. Hosts that set `PORT` are
supported. Production mode requires one worker unless `REDIS_URL` is set.
On an Apple Silicon Mac, add `--platform linux/amd64` when building for an x86 host.
A PostgreSQL on your Mac is reached from a container as `host.docker.internal`.
