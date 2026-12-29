# Self-hosting on a Linux VPS (optional)

The main deployment is Vercel with Neon: see [DEPLOY_VERCEL.md](DEPLOY_VERCEL.md). This
alternative runs its own PostgreSQL container.

Commands assume Ubuntu 22.04 or 24.04, run from the project folder.

## 1. Install Docker

```bash
curl -fsSL https://get.docker.com -o get-docker.sh
less get-docker.sh                 # read it before running it
sudo sh get-docker.sh
sudo usermod -aG docker $USER      # log out and in; this group is equivalent to root
docker compose version
```

## 2. Domain and firewall

Create an `A` record for your domain pointing to the server's IP (and `AAAA` for IPv6).

```bash
sudo ufw allow OpenSSH
sudo ufw allow 80/tcp
sudo ufw allow 443/tcp
sudo ufw enable
```

Docker bypasses `ufw` for published ports. Compose publishes only Caddy (80, 443) publicly;
the API listens on `127.0.0.1` and PostgreSQL publishes nothing. Also use your provider's
firewall.

## 3. Configure

```bash
cp .env.example .env
chmod 600 .env
python3 -c "import secrets; print(secrets.token_urlsafe(48))"   # run once per secret
nano .env
```

Set `POSTGRES_PASSWORD` (letters, digits, `-`, `_`), `JWT_SECRET`, `METRICS_TOKEN` and
`DOMAIN=ledger.example.com`. PostgreSQL applies the password only when its volume is first
created.

## 4. Start

```bash
docker compose -f compose.selfhosted.yaml build
docker compose -f compose.selfhosted.yaml --profile https up -d
docker compose -f compose.selfhosted.yaml ps
curl https://ledger.example.com/health/ready
```

Compose starts PostgreSQL, runs `alembic upgrade head` once, then starts the API and Caddy.
Caddy gets and renews the certificate. To run migrations by hand:

```bash
docker compose -f compose.selfhosted.yaml run --rm migrate
docker compose -f compose.selfhosted.yaml run --rm migrate alembic current
```

Register in the browser, then grant admin:

```bash
docker compose -f compose.selfhosted.yaml exec api python -m scripts.create_admin you@example.com
```

**Using Nginx instead of Caddy:** omit `--profile https`, proxy to `127.0.0.1:8000`, send
`Host` and `X-Forwarded-For $remote_addr` (replace, do not append), limit bodies to 16k,
block `/metrics`, and use Certbot for the certificate. This setup was not tested.

## 5. Backups

```bash
sh scripts/backup.sh                                  # writes backups/ledger-<time>.dump
sh scripts/restore.sh backups/ledger-<time>.dump --yes   # replaces all data
```

Restore loads into a spare database first, so a damaged file leaves the live one untouched.
Schedule backups with `crontab -e`, and copy them off the server:

```cron
15 2 * * * cd /srv/ledger-platform && sh scripts/backup.sh >> backups/backup.log 2>&1
45 2 * * * cd /srv/ledger-platform && docker compose -f compose.selfhosted.yaml run --rm --no-deps api python -m scripts.purge_idempotency_keys
```

Old backups are not deleted automatically. Practise a restore before you need one.

## 6. Logs and monitoring

```bash
docker compose -f compose.selfhosted.yaml logs -f --tail=100 api
docker compose -f compose.selfhosted.yaml ps
docker stats
df -h
```

Logs are JSON and rotate at 3 x 10 MB per service. Point an external uptime monitor at
`https://your-domain/health/ready`. Metrics are not public; read them on the server:

```bash
curl -H "Authorization: Bearer $(grep ^METRICS_TOKEN= .env | cut -d= -f2)" http://127.0.0.1:8000/metrics
```

Docker restarts a crashed container, but not one that is only marked unhealthy.

## 7. Update and roll back

Keep the same `.env`. The Compose project is named `ledger`, so a new folder uses the same
database volume.

```bash
sh scripts/backup.sh
# note the running APP_VERSION, then copy the new code and choose a new one
sed -i 's/^APP_VERSION=.*/APP_VERSION=2026-02-01/' .env
docker compose -f compose.selfhosted.yaml build
docker compose -f compose.selfhosted.yaml --profile https up -d
curl https://ledger.example.com/health/ready
```

To roll back, set `APP_VERSION` in `.env` to the old value, then start **without** the
migration step:

```bash
docker compose -f compose.selfhosted.yaml --profile https up -d --no-deps --no-build api
```

Older code cannot run migrations it does not know. Migration `0006` only adds an index, so
the previous backend works with it. For a future migration that changes data, restore the
backup instead. Keep old images until the update has proved itself.

## Sizing

| Setting | 1 GB | 2 GB | 4 GB |
|---|---|---|---|
| CPUs assumed | 1 | 2 | 2-4 |
| `WEB_CONCURRENCY` | 1 | 2 | 2-4 |
| Redis | not needed | required | required |
| `DB_POOL_SIZE` per worker | 10 | 10 | 10 |
| `PG_MAX_CONNECTIONS` | 30 | 40 | 60 |
| `PG_SHARED_BUFFERS` | 128MB | 256MB | 512MB |
| `PASSWORD_HASH_CONCURRENCY` | 1-2 | 2 | 2 |
| `API_MEMORY_LIMIT` | 512m | 768m | 1536m |

**Measured** (one worker, one CPU, load test): API and PostgreSQL peaked at 257 MB
together; the API alone peaked near 207 MB. Caddy used about 15 MB after the browser test.
The operating system and Docker were not measured. **The 2 GB and 4 GB columns are
estimates**, not load tests. Add 1 GB of swap on a 1 GB server.

For more than one worker:

```bash
# in .env: WEB_CONCURRENCY=2 and REDIS_URL=redis://redis:6379/0
docker compose -f compose.selfhosted.yaml --profile redis --profile https up -d
```

Workers x (`DB_POOL_SIZE` + `DB_MAX_OVERFLOW`) must stay below `PG_MAX_CONNECTIONS`, leaving
room for migrations and scripts.

**Password hashing** holds 64 MB per concurrent login. On a very small server,
`ARGON2_MEMORY_KIB=19456`, `ARGON2_TIME_COST=2`, `ARGON2_PARALLELISM=1` uses less memory and
CPU, but makes stolen password hashes cheaper to crack. It affects new passwords only.

## Checklist

- [ ] New random secrets, `.env` not in Git
- [ ] HTTPS works and `/metrics` returns 404 from outside
- [ ] Backup copied off the server and a restore practised
- [ ] Uptime monitor and disk space alert
- [ ] One test payment made and checked
