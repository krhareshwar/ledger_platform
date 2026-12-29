"""Benchmark a running build of the API: latency, throughput, CPU, RAM, DB work.

Starts its own server (one Uvicorn worker) from --project and EMPTIES the target
database, whose name must end in _bench. See README.md.
"""

import argparse
import asyncio
import json
import os
import statistics
import subprocess
import sys
import time
import uuid
from datetime import UTC, datetime, timedelta
from pathlib import Path

import asyncpg
import httpx
import jwt
from argon2 import PasswordHasher

PASSWORD = "benchmark-password-1"
SECRET = "benchmark-only-secret-0123456789-0123456789"
SYSTEM_ID = uuid.UUID(int=1)
USERS = 2500
HISTORY = 20_000  # ledger entries on the "busy" account
PORT = 8765
BASE = f"http://127.0.0.1:{PORT}"
TICK = os.sysconf("SC_CLK_TCK")


def token(user_id, session_id) -> dict[str, str]:
    now = datetime.now(UTC)
    claims = {
        "sub": str(user_id), "sid": str(session_id), "iat": now,
        "exp": now + timedelta(hours=1), "iss": "ledger-payment-api",
        "aud": "ledger-payment-api-clients",
    }
    return {"Authorization": f"Bearer {jwt.encode(claims, SECRET, 'HS256')}"}


async def seed(dsn: str) -> dict:
    db = await asyncpg.connect(dsn)
    await db.execute(
        "TRUNCATE audit_logs, idempotency_keys, ledger_entries, payments, "
        "accounts, refresh_tokens, users CASCADE"
    )
    # Same Argon2 settings as the server, so login is measured realistically.
    password_hash = PasswordHasher(
        memory_cost=int(os.environ.get("ARGON2_MEMORY_KIB", "65536")),
        time_cost=int(os.environ.get("ARGON2_TIME_COST", "3")),
        parallelism=int(os.environ.get("ARGON2_PARALLELISM", "4")),
    ).hash(PASSWORD)
    users = [(uuid.uuid4(), f"u{i}@example.com", uuid.uuid4()) for i in range(USERS)]
    await db.executemany(
        "INSERT INTO users (id, email, password_hash, role) VALUES ($1,$2,$3,$4)",
        [(u, e, password_hash, "admin" if i == 0 else "user")
         for i, (u, e, _) in enumerate(users)],
    )
    expires = datetime.now(UTC) + timedelta(days=1)
    await db.executemany(
        "INSERT INTO refresh_tokens (id, user_id, family_id, token_hash, expires_at)"
        " VALUES ($1,$2,$3,$4,$5)",
        [(uuid.uuid4(), u, f, uuid.uuid4().hex * 2, expires) for u, _, f in users],
    )
    await db.execute(
        "INSERT INTO accounts (id, owner_name, kind) VALUES ($1,'System','system')",
        SYSTEM_ID,
    )
    # Users 1..1000 get accounts; the rest are used to create new ones.
    accounts = [uuid.uuid4() for _ in range(1000)]
    await db.executemany(
        "INSERT INTO accounts (id, owner_user_id, owner_name, balance) "
        "VALUES ($1,$2,'Bench',1000000)",
        [(a, users[i + 1][0]) for i, a in enumerate(accounts)],
    )
    # Unrelated history, so queries work against a table of realistic size.
    for first, second, count in ((0, 1, HISTORY), (2, 3, 80_000)):
        await db.execute(
            "INSERT INTO payments (id, idempotency_key, request_fingerprint,"
            " from_account_id, to_account_id, amount, currency, status,"
            " created_at, completed_at) "
            "SELECT gen_random_uuid(), gen_random_uuid()::text, repeat('0',64),"
            " $1, $2, 1, 'INR', 'completed', now() - g * interval '1 second', now()"
            " FROM generate_series(1, $3::int) g",
            accounts[first], accounts[second], count,
        )
    await db.execute(
        "INSERT INTO ledger_entries (id, payment_id, account_id, entry_type, amount,"
        " created_at) SELECT gen_random_uuid(), id, from_account_id, 'debit', amount,"
        " created_at FROM payments WHERE from_account_id = $1", accounts[0],
    )
    await db.execute("ANALYZE")
    await db.close()
    return {"users": users, "accounts": accounts}


def proc_stat(pid: int) -> tuple[float, int, int]:
    """(CPU seconds, resident KiB, peak resident KiB)."""
    fields = Path(f"/proc/{pid}/stat").read_text().rsplit(") ", 1)[1].split()
    status = dict(
        line.split(":", 1)
        for line in Path(f"/proc/{pid}/status").read_text().splitlines()
    )
    return (
        (int(fields[11]) + int(fields[12])) / TICK,
        int(status["VmRSS"].split()[0]),
        int(status["VmHWM"].split()[0]),
    )


class Meter:
    def __init__(self, server_pid: int, stats: asyncpg.Connection, db_name: str):
        self.pid, self.stats, self.db_name = server_pid, stats, db_name
        self.results: dict = {}

    async def statements(self) -> int:
        return await self.stats.fetchval(
            "SELECT coalesce(sum(calls),0)::bigint FROM pg_stat_statements s "
            "JOIN pg_database d ON d.oid = s.dbid WHERE d.datname = $1", self.db_name)

    async def run(self, name, requests, concurrency, expect=(200, 201)):
        latencies, bad, peak_conns, done = [], [], 0, False
        queue = iter(enumerate(requests))
        responses = [None] * len(requests)

        async def worker():
            for index, request in queue:
                started = time.perf_counter()
                response = await request()
                latencies.append((time.perf_counter() - started) * 1000)
                responses[index] = response
                if response.status_code not in expect:
                    bad.append(f"{response.status_code} {response.text[:200]}")

        async def sample():
            nonlocal peak_conns
            while not done:
                count = await self.stats.fetchval(
                    "SELECT count(*) FROM pg_stat_activity WHERE datname = $1",
                    self.db_name)
                peak_conns = max(peak_conns, count)
                await asyncio.sleep(0.05)

        cpu0, q0 = proc_stat(self.pid)[0], await self.statements()
        sampler = asyncio.create_task(sample())
        started = time.perf_counter()
        await asyncio.gather(*(worker() for _ in range(concurrency)))
        elapsed = time.perf_counter() - started
        done = True
        await sampler
        cpu1, q1 = proc_stat(self.pid)[0], await self.statements()
        if bad:
            raise SystemExit(f"{name}: {len(bad)} unexpected responses, e.g. {bad[0]}")
        latencies.sort()
        n = len(latencies)
        self.results[name] = {
            "rps": round(n / elapsed, 1),
            "p50_ms": round(statistics.median(latencies), 1),
            "p95_ms": round(latencies[int(n * 0.95) - 1], 1),
            "p99_ms": round(latencies[int(n * 0.99) - 1], 1),
            "cpu_ms_per_req": round((cpu1 - cpu0) * 1000 / n, 2),
            "statements_per_req": round((q1 - q0) / n, 1),
            "peak_db_conns": peak_conns,
            "rss_mb": round(proc_stat(self.pid)[1] / 1024, 1),
        }
        return responses


async def main(args) -> None:
    db_url = os.environ["BENCH_DATABASE_URL"]
    dsn = db_url.replace("+asyncpg", "")
    db_name = dsn.rsplit("/", 1)[1].split("?")[0]
    if not db_name.endswith("_bench"):
        raise SystemExit("The benchmark database name must end in _bench")
    env = os.environ | {
        "DATABASE_URL": db_url, "APP_ENV": "development", "JWT_SECRET": SECRET,
        "AUTH_RATE_LIMIT": "1000000", "PAYMENT_RATE_LIMIT": "1000000",
        "LOG_LEVEL": "INFO", "ALLOWED_HOSTS": '["127.0.0.1"]',
    }
    python = Path(args.project).resolve() / ".venv/bin/python"
    subprocess.run([python, "-m", "alembic", "upgrade", "head"], cwd=args.project,
                   env=env, check=True, capture_output=True)
    data = await seed(dsn)
    stats = await asyncpg.connect(dsn.rsplit("/", 1)[0] + "/postgres")
    await stats.execute("CREATE EXTENSION IF NOT EXISTS pg_stat_statements")

    log = open(args.log, "w")
    started = time.perf_counter()
    server = subprocess.Popen(
        [python, "-m", "uvicorn", "app.main:app", "--port", str(PORT),
         "--no-access-log", *args.server_args.split()],
        cwd=args.project, env=env, stdout=log, stderr=log)
    try:
        async with httpx.AsyncClient(base_url=BASE, timeout=60) as http:
            while True:
                try:
                    if (await http.get("/health/live")).status_code == 200:
                        break
                except httpx.HTTPError:
                    await asyncio.sleep(0.02)
                if server.poll() is not None:
                    raise SystemExit("Server failed to start; see the log")
            startup = time.perf_counter() - started
            await asyncio.sleep(2)
            idle = proc_stat(server.pid)[1] / 1024
            meter = Meter(server.pid, stats, db_name)
            await scenarios(http, meter, data)
            await asyncio.sleep(3)
            _, after, peak = proc_stat(server.pid)
    finally:
        server.terminate()
        server.wait(timeout=40)

    checker = await asyncpg.connect(dsn)
    total = await checker.fetchval("SELECT sum(balance) FROM accounts")
    unbalanced = await checker.fetchval(
        "SELECT count(*) FROM (SELECT payment_id FROM ledger_entries l JOIN payments p"
        " ON p.id = l.payment_id WHERE p.request_fingerprint <> repeat('0',64)"
        " GROUP BY payment_id HAVING count(*) <> 2 OR sum(CASE WHEN entry_type="
        "'credit' THEN l.amount ELSE -l.amount END) <> 0) x")
    await checker.close()
    await stats.close()
    if total != 1000 * 1_000_000 or unbalanced:
        raise SystemExit(f"Ledger check FAILED: total={total} bad={unbalanced}")
    output = {
        "startup_s": round(startup, 2), "idle_rss_mb": round(idle, 1),
        "peak_rss_mb": round(peak / 1024, 1), "after_load_rss_mb": round(after / 1024, 1),
        "ledger_check": "passed", "scenarios": meter.results,
    }
    Path(args.out).write_text(json.dumps(output, indent=1))
    print(args.out, "startup", output["startup_s"], "idle", output["idle_rss_mb"],
          "peak", output["peak_rss_mb"], file=sys.stderr)


async def scenarios(http, meter, data) -> None:
    users, accounts = data["users"], data["accounts"]
    auth = [token(u, f) for u, _, f in users]

    def get(path, headers):
        return lambda: http.get(path, headers=headers)

    def post(path, headers, body=None):
        return lambda: http.post(path, headers=headers, json=body)

    await meter.run("warmup", [get("/api/v1/auth/me", auth[1])] * 100, 10)
    await meter.run("login", [
        post("/api/v1/auth/login", {}, {"email": users[i][1], "password": PASSWORD})
        for i in range(10, 90)], 10)
    await meter.run("account_create", [
        post("/api/v1/accounts", auth[i], {"owner_name": "New", "currency": "INR"})
        for i in range(1200, 1600)], 10)
    await meter.run("account_get", [
        get(f"/api/v1/accounts/{accounts[i % 500]}", auth[i % 500 + 1])
        for i in range(2000)], 20)
    await meter.run("history", [
        get(f"/api/v1/accounts/{accounts[0]}/transactions?limit=20", auth[1])
        for _ in range(300)], 10)
    await meter.run("payments_list", [
        get("/api/v1/payments?limit=20", auth[i % 400 + 11]) for i in range(150)], 10)
    await meter.run("admin_payments_list", [
        get("/api/v1/payments?limit=20", auth[0]) for _ in range(100)], 10)

    count = 600
    keys = await meter.run("idempotency_key", [
        post("/api/v1/idempotency-keys", auth[i % 300 + 11]) for i in range(count)], 20)
    payments = [
        post("/api/v1/payments",
             auth[i % 300 + 11] | {"Idempotency-Key": keys[i].json()["key"]},
             {"from_account_id": str(accounts[i % 300 + 10]),
              "to_account_id": str(accounts[500 + i % 300]),
              "amount": "1.00", "currency": "INR"})
        for i in range(count)]
    first = await meter.run("payment", payments, 20)
    replay = await meter.run("payment_replay", payments, 20)
    assert [r.json()["id"] for r in first] == [r.json()["id"] for r in replay]

    # 200 payments from ONE sender at concurrency 50: all serialise on its row.
    keys = await meter.run("keys_hot", [
        post("/api/v1/idempotency-keys", auth[401]) for _ in range(200)], 20)
    await meter.run("payment_same_sender", [
        post("/api/v1/payments",
             auth[401] | {"Idempotency-Key": k.json()["key"]},
             {"from_account_id": str(accounts[400]), "to_account_id": str(accounts[401]),
              "amount": "1.00", "currency": "INR"})
        for k in keys], 50)
    del meter.results["warmup"], meter.results["keys_hot"]


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--project", default=".")
    parser.add_argument("--out", default="benchmark.json")
    parser.add_argument("--log", default=os.devnull)
    parser.add_argument("--server-args", default="")
    asyncio.run(main(parser.parse_args()))
