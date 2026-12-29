# API examples

All bodies are JSON. Money is a string. Errors look like:

```json
{"error": {"code": "INSUFFICIENT_FUNDS", "message": "Insufficient account balance.",
           "request_id": "0d7a5b1e-9c2f-4a3b-8f61-2e4c7b9a1d05"}}
```

IDs, tokens and timestamps below are shortened or illustrative.

## 1. Register: `POST /api/v1/auth/register` -> 201

```bash
curl -X POST localhost:8000/api/v1/auth/register -H 'Content-Type: application/json' \
  -d '{"email": "arun@example.com", "password": "correct-horse-battery"}'
```
```json
{"id": "9b1f...", "email": "arun@example.com", "role": "user",
 "created_at": "2026-12-26T10:00:00Z"}
```
`409 DUPLICATE_EMAIL` if taken.

## 2. Log in: `POST /api/v1/auth/login` -> 200

Same body as registration.

```json
{"access_token": "eyJ...", "refresh_token": "q3V...", "token_type": "bearer",
 "expires_in": 900}
```

## 3. Use the token: `GET /api/v1/auth/me` -> 200

```bash
TOKEN=eyJ...
curl localhost:8000/api/v1/auth/me -H "Authorization: Bearer $TOKEN"
```
Returns the same user object as registration. `401` without a valid token.

## 4. Create an account: `POST /api/v1/accounts` -> 201

```bash
curl -X POST localhost:8000/api/v1/accounts -H "Authorization: Bearer $TOKEN" \
  -H 'Content-Type: application/json' -d '{"owner_name": "Arun", "currency": "INR"}'
```
```json
{"id": "a111...", "owner_user_id": "9b1f...", "owner_name": "Arun", "balance": "0.00",
 "currency": "INR", "status": "active", "created_at": "2026-12-26T10:01:00Z"}
```
Fund it as an admin: `POST /api/v1/admin/accounts/{id}/fund` with
`{"amount": "1000.00", "currency": "INR"}` and an `Idempotency-Key`.

## 5. Get a key: `POST /api/v1/idempotency-keys` -> 201

```bash
curl -X POST localhost:8000/api/v1/idempotency-keys -H "Authorization: Bearer $TOKEN"
```
```json
{"key": "6c2e...", "created_at": "2026-12-26T10:02:00Z",
 "expires_at": "2026-12-27T10:02:00Z"}
```

## 6. Pay: `POST /api/v1/payments` -> 201

```bash
curl -i -X POST localhost:8000/api/v1/payments -H "Authorization: Bearer $TOKEN" \
  -H "Idempotency-Key: $KEY" -H 'Content-Type: application/json' \
  -d '{"from_account_id": "a111...", "to_account_id": "b222...",
       "amount": "250.00", "currency": "INR"}'
```
```json
{"id": "p333...", "kind": "transfer", "from_account_id": "a111...",
 "to_account_id": "b222...", "amount": "250.00", "currency": "INR",
 "status": "completed", "created_at": "2026-12-26T10:03:00Z",
 "completed_at": "2026-12-26T10:03:00Z"}
```

## 7. Retry: repeat request 6 exactly -> 201

Same body as before, plus the header `Idempotent-Replayed: true`. No second transfer.
After a timeout or 503, always retry with the **same** key. Changing the request returns
`409 IDEMPOTENCY_CONFLICT`.

## 8. History -> 200

`GET /api/v1/payments?limit=20&offset=0`

```json
{"items": [{"id": "p333...", "kind": "transfer", "from_account_id": "a111...",
            "to_account_id": "b222...", "amount": "250.00", "currency": "INR",
            "status": "completed", "created_at": "2026-12-26T10:03:00Z",
            "completed_at": "2026-12-26T10:03:00Z"}],
 "total": 1, "limit": 20, "offset": 0}
```

`GET /api/v1/accounts/{id}/transactions` returns ledger entries in the same page shape.

## 9. Refresh: `POST /api/v1/auth/refresh` -> 200

```json
{"refresh_token": "q3V..."}
```
Returns a new token pair (as in step 2). Store the new refresh token and discard the old.
Never send two refreshes at once: the second counts as reuse and ends the session.

## 10. Log out: `POST /api/v1/auth/logout` -> 204

```json
{"refresh_token": "r8K..."}
```
No response body.

## Listing accounts

`GET /api/v1/accounts?limit=20&offset=0` returns your account; admins see all accounts.
Add `mine=true` to limit an admin to their own account.
