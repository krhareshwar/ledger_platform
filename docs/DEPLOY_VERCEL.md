# Production: Vercel + Neon + GitHub

Vercel runs the app with its **native FastAPI runtime**, entry point `app.main:app`
(`[tool.vercel]` in `pyproject.toml`). It does not use the Dockerfile or Compose. The same
function serves the web page and the API. Migrations are run by you, from your Mac.

## What was wrong before

| Affected file | Cause | Correction |
|---|---|---|
| `app/db/session.py` | Neon's string starts `postgresql://`, so SQLAlchemy looked for `psycopg` | `app/db/url.py` converts it |
| `app/db/session.py` | asyncpg rejects `sslmode` and `channel_binding` | Removed from the URL; TLS passed separately |
| `app/db/session.py` | `lock_timeout` sent at connection start; the pooler rejects it | Set inside each transaction on pooled connections |
| `app/db/session.py` | Cached prepared statements are unsafe across pooled server connections | Cache off, unique statement names |
| `app/core/config.py` | A settings error printed the database URL and secrets | Input hidden from errors |
| `app/core/config.py` | Default allowed hosts rejected every Vercel address with 400 | Vercel host names added automatically |
| `app/core/config.py` | Several instances each count rate limits separately | Redis, or an explicit opt-in |
| `app/api/dependencies.py` | Client address behind Vercel's proxy | Uses `x-forwarded-for` on Vercel only |
| `migrations/env.py` | Migrations used the application URL and needed `JWT_SECRET` | `MIGRATION_DATABASE_URL`; pooled hosts refused |
| `Dockerfile` | Port fixed at 8000 | Uses `PORT` |
| `Dockerfile` | Health check queried the database every 30 s, keeping Neon awake | Liveness only |
| `compose.yaml` | Always created a local PostgreSQL and ignored your database URL | App only; old file is `compose.selfhosted.yaml` |
| `.env.example`, `.gitignore` | Mixed local, Docker and server settings; `.env.neon` not ignored | One example; every `.env*` ignored |
| `vercel.json`, `.vercelignore` | Missing | Added |

The frontend needed no change: it uses relative URLs, and its files are inside the
function, so they load at `/`, `/js/...`, `/css/...` and `/assets/...`.

## 1. Neon connection strings

In the Neon console, open **Connect**. Copy the string twice:

- **Pooled** (connection pooling on; host contains `-pooler`): `DATABASE_URL`, for the app.
- **Direct** (pooling off; no `-pooler`): `MIGRATION_DATABASE_URL`, for Alembic.

Paste them **unchanged**. The app converts them:

```text
postgresql://USER:PASS@ep-x-pooler.REGION.aws.neon.tech/neondb?sslmode=require&channel_binding=require
  becomes postgresql+asyncpg://USER:PASS@ep-x-pooler.REGION.aws.neon.tech/neondb
  with TLS that verifies the certificate and host name
```

`channel_binding` is dropped because asyncpg does not take that option.

## 2. Try it on a Neon branch first

In Neon, create a branch (for example `preview`) from your main branch and copy its two
strings. A branch has its own host. Then on your Mac:

```bash
uv sync
cp .env.example .env        # local settings: APP_ENV=development, JWT_SECRET, ...
cp .env.example .env.neon   # keep ONLY DATABASE_URL and MIGRATION_DATABASE_URL, from the branch
```

`--env-file .env.neon` overrides those two values; everything else comes from `.env`.

```bash
uv run --env-file .env.neon python -m scripts.check_database   # connectivity, changes nothing
uv run --env-file .env.neon alembic current                    # applied revision
uv run alembic history                                         # all migrations
uv run alembic heads                                           # newest revision: 0006
uv run --env-file .env.neon alembic upgrade head               # apply pending ones
uv run --env-file .env.neon alembic current                    # success: 0006 (head)
uv run --env-file .env.neon alembic check                      # models match the database
uv run --env-file .env.neon uvicorn app.main:app --reload      # try the app
```

Pending migrations are those after `current` in `history`. Never run `alembic downgrade`,
`stamp` or the tests against Neon.

Before the first `upgrade`, look at `current`:

- `none` and an empty database: `upgrade head` creates everything.
- A revision such as `0004`: only later migrations run.
- `none` but tables already exist: **stop**. These migrations did not create them.
- `0005` stops with a list: your data has users with several accounts or unowned accounts.
  It changes nothing; see `SELF_HOSTING.md` and decide deliberately.

## 3. GitHub

```bash
git init && git add . && git status     # confirm no .env file is listed
git commit -m "Ledger platform"
git branch -M main
git remote add origin git@github.com:YOUR_NAME/YOUR_REPO.git
git push -u origin main
```

CI runs lint, tests, `alembic check` and an image build. Vercel deploys on push **without
waiting for CI**, so work on branches and merge only when CI is green (branch protection
can require it).

## 4. Vercel project

1. **Add New > Project**, import the repository. Root Directory: the folder containing
   `pyproject.toml`. Framework preset: **FastAPI**. Leave build and output settings empty.
2. **Settings > Functions**: choose the region closest to your Neon region.
3. **Settings > Environment Variables**:

| Variable | Production | Preview |
|---|---|---|
| `DATABASE_URL` | pooled, main branch | pooled, preview branch |
| `APP_ENV` | `production` | `production` |
| `JWT_SECRET` | new random value | a different one |
| `METRICS_TOKEN` | random, 32+ characters | random |
| `REDIS_URL` or `RATE_LIMIT_PER_INSTANCE` | see below | `true` is enough |
| `ALLOWED_HOSTS` | custom domains only, if any | leave unset |

```bash
uv run python -c "import secrets; print(secrets.token_urlsafe(48))"
```

Do **not** add `MIGRATION_DATABASE_URL` or `TEST_DATABASE_URL`. Keep "Automatically expose
system environment variables" on. Changes to variables need a redeploy.

**Rate limiting.** Vercel may run several instances. For real limits, create a hosted Redis
and set `REDIS_URL` (`rediss://...`). `RATE_LIMIT_PER_INSTANCE=true` needs no extra service
but lets an attacker get more attempts; add a Vercel Firewall rule for `/api/v1/auth/`.

4. Migrate production from your Mac, **before** deploying code that needs it. First create
   a Neon branch from main as a restore point. Put the main branch's strings in
   `.env.production` and run the commands in step 2 with `--env-file .env.production`
   (skip the `uvicorn` line).
5. Deploy.

## 5. Make yourself admin

Register on the deployed site, then:

```bash
uv run --env-file .env.production python -m scripts.create_admin you@example.com
```

Monthly or daily housekeeping uses the same pattern with `scripts.purge_idempotency_keys`.

## 6. Verify the deployment

```bash
URL=https://your-project.vercel.app
curl -s $URL/health/live                                   # {"status":"ok"}
curl -s $URL/health/ready                                  # database and rate_limiter "up"
curl -sI $URL/ | grep -iE "^HTTP|content-security|strict"  # 200 and both headers
curl -s -o /dev/null -w '%{http_code} %{content_type}\n' $URL/js/app.js
curl -s $URL/api/v1/auth/me                                # AUTHENTICATION_FAILED
curl -s -o /dev/null -w '%{http_code}\n' $URL/docs         # 404 in production
```

In the browser (these create **real records**; use a Preview deployment first):

- [ ] Page is styled; no errors in the console
- [ ] Register, log in, create an account
- [ ] Admin can fund it; a second user receives a payment
- [ ] Balances and history match; a second account is refused
- [ ] Log out
- [ ] Vercel logs show no errors and no secrets

The automated browser test **empties its database**, so it runs only locally.

## Rollback

1. **Code:** Vercel > Deployments > previous good deployment > **Instant Rollback** (or
   promote it). Then revert the commit in Git so the next push does not restore the fault.
2. **Database:** a Vercel rollback does not undo migrations. `0006` only adds an index, so
   older code works with it. If a migration or bug damaged data, use Neon's restore from
   your restore-point branch or point in time. Writes made after that point are lost.

## If something fails

| Symptom | Likely cause |
|---|---|
| `FUNCTION_INVOCATION_FAILED` | A required variable is missing; the runtime log names it |
| `Invalid host header` (400) | Add your custom domain to `ALLOWED_HOSTS` |
| `/health/ready` is 503 | Wrong `DATABASE_URL`, or Neon unavailable; run `check_database` |
| `relation ... does not exist` | Migrations not applied to that branch |
| Preview URL asks you to log in | Vercel Deployment Protection |

`/metrics` counts only the instance that answers, so it is of little use on Vercel.
