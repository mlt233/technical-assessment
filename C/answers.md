# Task C — Xero Integration Review

## Assumptions & API Version

- **API version**: Xero Accounting API v2.0 (`https://api.xero.com/api.xro/2.0`) and Xero OAuth 2.0 Authorization Code Flow (`https://login.xero.com/identity/connect/authorize`, `https://identity.xero.com/connect/token`, `https://api.xero.com/connections`).
- **SDK / client layer**: Guidance is written at the HTTP wire level (headers, status codes, query parameters) so it applies equally to direct HTTP clients (e.g. `httpx`) or official SDKs (e.g. `xero-python` v9+ targeting Accounting API 2.0).
- **OAuth scopes**: Assumes Xero's current **granular scope model** (mandatory for apps created on/after 2 March 2026): `offline_access`, `accounting.invoices` (or `accounting.invoices.read` for read-only workers), and optionally `accounting.settings.read` for the `/Organisation` smoke check. Legacy apps created earlier may still use `accounting.transactions` / `accounting.transactions.read` during migration.

---

## C1 — Connection Verification

Before reading `/Invoices`, run the smallest 3-step verification sequence:

| Step | Call / Check | Observable Pass Criteria | What It Proves |
| --- | --- | --- | --- |
| **1. Local token pre-check** *(0 API calls)* | Decode stored JWT `access_token` claims (`exp`, `scope`, `client_id`). If `exp` is within a 2–5 min safety buffer, execute `POST https://identity.xero.com/connect/token` (`grant_type=refresh_token`) under a per-tenant lock and persist rotated tokens. | Unexpired JWT containing `accounting.invoices` (or `.read` / legacy `accounting.transactions`) and matching `client_id`. | Token is syntactically valid, fresh, issued for this app, and carries the required invoice scope—without spending API quota. |
| **2. Tenant discovery** | `GET https://api.xero.com/connections`<br>Header: `Authorization: Bearer <access_token>` *(no `Xero-Tenant-Id`)* | HTTP `200`, JSON array contains an entry where `tenantId == stored_tenant_id` and `tenantType == "ORGANISATION"`. | Access token is accepted by Xero (not revoked), the connection is still active (user did not disconnect or reset a Demo Company), and the target tenant is an Accounting organisation. |
| **3. Tenant-scoped read probe** | `GET https://api.xero.com/api.xro/2.0/Organisation`<br>Headers: `Authorization: Bearer <access_token>`, `Xero-Tenant-Id: <tenant_id>`, `Accept: application/json`<br>*(If strictly avoiding `accounting.settings.read`, substitute `GET /api.xro/2.0/Invoices?page=1&pageSize=1&summaryOnly=true`.)* | HTTP `200`, response matches expected `OrganisationID` / `BaseCurrency` (or valid `Invoices` envelope), `X-Correlation-Id` present, and `X-MinLimit-Remaining` / `X-DayLimit-Remaining` > threshold. | `Xero-Tenant-Id` header routing works, the authorising user still has organisation-level Accounting access, the org subscription is active, and rate-limit quota is available. |

---

## C2 — Failure Diagnosis (`GET /connections` Succeeds, `/Invoices` Returns 401 / 403 / 404)

Because `GET /connections` requires neither `Xero-Tenant-Id` nor Accounting scopes, a `200` on `/connections` only proves the bearer token is valid at the identity/connection layer.

```mermaid
flowchart TD
    Start["/connections = 200, /Invoices fails"] --> Status{"HTTP Status?"}

    Status -- "401 Unauthorized" --> C401A{"JWT exp <= now + skew?"}
    C401A -- Yes --> F401A["Token expired between calls (30-min TTL) -> locked refresh & retry once"]
    C401A -- No --> C401B{"Concurrent refresh or env client_id mismatch?"}
    C401B -- Yes --> F401B["Fix refresh lock / align env client_id & token store"]
    C401B -- No --> F401C["Check Authorization header forwarding/proxy stripping & tenant revocation"]

    Status -- "403 Forbidden" --> C403A{"JWT scope has accounting.invoices(.read)?"}
    C403A -- No --> F403A["Missing granular scope (e.g. only openid/offline_access or legacy mismatch) -> re-consent"]
    C403A -- Yes --> C403B{"Xero-Tenant-Id sent & matches connections[].tenantId?"}
    C403B -- No --> F403B["Missing/typo header, connectionId used instead of tenantId, or wrong tenantType"]
    C403B -- Yes --> F403C["Authorising user lost org role/removed, or org subscription lapsed -> mark REAUTH_REQUIRED"]

    Status -- "404 Not Found" --> C404A{"Base URL == https://api.xero.com/api.xro/2.0?"}
    C404A -- No --> F404A["Fix env API base URL / path prefix / reverse-proxy rewrite"]
    C404A -- Yes --> F404B["Single-resource GET /Invoices/{id} targeting wrong tenant/env or deleted InvoiceID"]
```

### Diagnostic Checklist by Root Cause

| Dimension | Typical Status | Observable Check | Safe Production Action |
| --- | --- | --- | --- |
| **Token expiry / race** | `401` | Compare JWT `exp` (30-min TTL) vs UTC now; inspect refresh audit logs for concurrent worker refresh on same tenant. | Refresh once behind a per-tenant distributed lock; if refresh returns `invalid_grant`, stop retrying and flag `REAUTH_REQUIRED`. |
| **Scopes** | `403` | Inspect JWT `scope` claim and Xero Developer Portal app scopes (new apps from March 2026 must request `accounting.invoices` / `.read`, not legacy broad scopes). | Never retry automatically; prompt tenant admin to re-authorise with updated granular scopes. |
| **Tenant headers / IDs** | `403` *(occasionally `401`)* | Verify outbound header name (`Xero-Tenant-Id`), value equals `connections[].tenantId` (not `connections[].id`), and `tenantType == "ORGANISATION"`. | Correct header/mapping; if `tenantId` vanished from `/connections` (disconnected or Demo Company reset), disable sync and notify tenant. |
| **Xero user permissions / org status** | `403` | Inspect error response `Title`/`Detail` and log `X-Correlation-Id`; check authorising user's org role (Standard/Adviser vs removed/restricted) and Xero subscription state. | Pause background sync (`REAUTH_REQUIRED`); alert tenant owner to reconnect using an active Standard/Adviser user. |
| **Environment configuration** | `404` *(or cross-env `401`/`403`)* | Compare `XERO_API_BASE_URL`, JWT `client_id`, outbound URL path, and proxy header-forwarding rules across dev/staging/prod; verify `InvoiceID` belongs to the target tenant. | Isolate secrets, token tables, and tenant IDs strictly per environment; do not retry `404`. |

---

## C3 — Incremental Synchronisation

### Design Principles for a Large Organisation

1. **Pagination**:
   - Always pass `page` (1-indexed) and `pageSize` (default `100`, max `1000`; `200`–`500` balances call count against response payload size/timeouts) plus `order=UpdatedDateUTC ASC`. Using `page` guarantees full invoice detail including `LineItems`.
   - Use the response `pagination` object (`page`, `pageSize`, `pageCount`, `itemCount`) as well as an empty-list guard to control loop termination.
2. **Change windows & `If-Modified-Since`**:
   - Pass `If-Modified-Since` in UTC (`YYYY-MM-DDTHH:MM:SS` or HTTP-date) set to `committed_watermark_utc - OVERLAP` (e.g. a **2-minute lookback overlap**).
   - **Why overlap is required**: `UpdatedDateUTC` granularity, clock skew, and concurrent modifications during multi-page traversal can cause page drift or same-second boundary misses.
   - Handle `304 Not Modified` as a clean zero-change completion. For initial backfills or huge backlog windows, slice requests into bounded time windows using `where=UpdatedDateUTC>=DateTime(...) && UpdatedDateUTC<DateTime(...)` so each paged scan stays small and stable.
3. **Cursor persistence (two-level checkpoint)**:
   - Store per tenant:
     - `committed_watermark_utc`: high-water mark confirmed only after an **entire** run finishes.
     - `in_progress_run`: `{ run_id, window_start_utc, next_page, max_seen_updated_utc, started_at }`.
   - Advance `committed_watermark_utc = max(committed_watermark_utc, max_seen_updated_utc)` **only at run completion**—never use local wall-clock `now()` and never advance the committed watermark mid-run.
4. **Duplicates & idempotent ingestion**:
   - Upsert invoices keyed by `(tenant_id, xero_invoice_id)` with a monotonic version guard (`WHERE excluded.xero_updated_utc >= invoices.xero_updated_utc`) so overlap replays and out-of-order pages never overwrite newer data or create duplicates.
5. **Partial failure & safe replay**:
   - Each page is committed atomically in a local DB transaction together with `in_progress_run.next_page = page + 1` and `max_seen_updated_utc`.
   - If a worker fails on page 12 of 30: pages 1–11 are durably stored, `committed_watermark_utc` remains unchanged. A retry resumes from `next_page` if the run is fresh (e.g. `< 15 min` old); if stale, it discards the old page offset and replays cleanly from `committed_watermark_utc - OVERLAP`.

### Resumable Sync Pseudocode

```python
OVERLAP = timedelta(minutes=2)
STALE_RUN_TTL = timedelta(minutes=15)

def sync_tenant_invoices(tenant_id: str) -> None:
    state = db.load_sync_state(tenant_id)
    now = utcnow()

    if state.in_progress and (now - state.in_progress.started_at) < STALE_RUN_TTL:
        run = state.in_progress
    else:
        since = (state.committed_watermark_utc - OVERLAP) if state.committed_watermark_utc else None
        run = db.start_sync_run(tenant_id, window_start_utc=since, next_page=1)

    while True:
        resp = xero_get_invoices(
            tenant_id=tenant_id,
            page=run.next_page,
            page_size=250,
            order="UpdatedDateUTC ASC",
            if_modified_since=run.window_start_utc,
        )
        if resp.status_code == 304:
            break

        invoices = resp.json().get("Invoices", [])
        meta = resp.json().get("pagination", {})
        max_seen = max((parse_utc(inv["UpdatedDateUTC"]) for inv in invoices), default=run.max_seen_updated_utc)

        with db.transaction():
            db.upsert_invoices_monotonic(tenant_id, invoices)
            run.max_seen_updated_utc = max(filter(None, [run.max_seen_updated_utc, max_seen]), default=None)
            run.next_page += 1
            db.save_in_progress_run(tenant_id, run)

        if not invoices or meta.get("page", run.next_page - 1) >= meta.get("pageCount", 0):
            break

    with db.transaction():
        db.commit_watermark_and_clear_run(tenant_id, run.max_seen_updated_utc)
```

---

## C4 — Rate Limits (`HTTP 429`)

Xero enforces per-org/app limits of **5 concurrent calls**, **60 calls/minute**, and **5,000 calls/day** (paid plans; **1,000 calls/day** on free/trial plans), plus an **app-wide 10,000 calls/minute** limit.

### Response-Header Handling, Backoff & Jitter

- **Proactive throttling (on every `2xx` response)**:
  - Read `X-MinLimit-Remaining`, `X-DayLimit-Remaining`, and `X-AppMinLimit-Remaining`.
  - Pace tenant workers when `X-MinLimit-Remaining <= 5` or `X-AppMinLimit-Remaining <= 500`.
  - Reserve daily budget: when `X-DayLimit-Remaining < 200`, pause low-priority backfills so real-time order invoice creation still succeeds.
- **Reactive `429` handling**:
  - Inspect `X-Rate-Limit-Problem` and `Retry-After` (seconds):
    - `minute` / `day` / `appminute`: Wait at least `Retry-After` seconds plus random jitter (`retry_after + uniform(0.5, 3.0)`) to avoid thundering-herd retries across workers. **Do not block worker threads with long sleeps**—re-enqueue the job with `not_before = now + wait` and set a tenant-level `cooldown_until` timestamp so other jobs for that tenant don't pile into the same 429 window.
    - `concurrent`: Apply short exponential backoff with full jitter (`uniform(0, min(10.0, 0.5 * 2**attempt))`) and re-check semaphore enforcement.

### Concurrency, Retry Budgets & Scheduling

- **Per-tenant concurrency cap**: Enforce a distributed semaphore (e.g. Redis) capped at **3–4 in-flight calls per tenant** (strictly below Xero's hard limit of 5, leaving headroom for token refresh or urgent interactive calls).
- **App-wide token bucket**: Cap aggregate outbound calls below `10,000/min` (e.g. `8,000/min` soft cap).
- **Retry budgets**: Cap per-job attempts (e.g. 5 transient retries) and maintain a rolling tenant retry budget (e.g. trip a circuit breaker if >20% of a tenant's calls over 5 minutes are retries, protecting the 5,000/day quota).
- **Priority & fair scheduling**: Separate queues (`P0` order invoice writes > `P1` incremental sync > `P2` historical backfill), fair-queued per tenant so one throttled org never starves others. Batch writes (up to 50 invoices per `POST`) and prefer Xero Webhooks over high-frequency polling.

### Errors That Must NOT Be Retried

| Status / Error | Retry? | Handling |
| --- | --- | --- |
| `400 Bad Request` (validation error, malformed payload, reused `Idempotency-Key` with different payload) | **No** | Move to DLQ / mark order failed; requires payload or business-data fix. |
| `401 Unauthorized` | **No blind retry** | Trigger at most **one** locked token refresh, then retry once. If refresh fails (`invalid_grant`), mark tenant `REAUTH_REQUIRED` and stop. |
| `403 Forbidden` (missing scope, bad tenant ID, revoked user role) | **No** | Pause tenant sync, alert / prompt re-authorisation. |
| `404 Not Found` | **No** | Fail fast; log URL, tenant ID, and `X-Correlation-Id`. |
| `405` / `413` / `415` / `422` | **No** | Client/contract defect; fail fast to DLQ. |
| `429` / `500` / `502` / `503` / `504` / network timeouts | **Yes (bounded)** | Retry with header-aware backoff/jitter; for **writes**, apply C5 idempotency + reconciliation before resending. |

---

## C5 — Data Integrity (Timeout Recovery & Duplicate Invoice Prevention)

Xero supports the `Idempotency-Key` header on `POST`/`PUT`/`PATCH` (up to 128 chars; same key + different payload returns `400`), **but Xero only retains idempotency keys for 6 minutes**. Relying on `Idempotency-Key` alone is insufficient if a worker crashes or retries after 6 minutes.

### Three-Layer Defence

1. **Layer 1 — Local Outbox & Deterministic Correlation (before calling Xero)**:
   - In a local DB transaction, insert/lock a row in `xero_invoice_outbox` with `UNIQUE(tenant_id, internal_order_id)`:
     - `idempotency_key`: deterministic/persisted UUID string (<= 128 chars) + `key_first_sent_at`
     - `external_reference`: deterministic tag such as `ORD:<internal_order_id>` stored in Xero's `Invoice.Reference` (and/or deterministic `InvoiceNumber` if our system owns numbering)
     - `payload_hash`: ensures retries never mutate payload under the same `Idempotency-Key`
     - `status`: `PENDING` → `IN_FLIGHT` → `SYNCED` (`xero_invoice_id`) | `NEEDS_RECONCILIATION` | `CONFLICT`
2. **Layer 2 — Safe Short-Window Retry (`< 5 minutes` since first send)**:
   - On timeout/connection reset where `now - key_first_sent_at < 5 minutes` (1-minute safety margin before Xero's 6-minute expiry), retry `POST /api.xro/2.0/Invoices` with the **exact same `Idempotency-Key` and identical payload**. If Xero already created the invoice, it returns the original response (`InvoiceID`) without duplicating.
3. **Layer 3 — Read-Before-Write Reconciliation (after 5 minutes or unknown `IN_FLIGHT` state)**:
   - Transition to `NEEDS_RECONCILIATION` (and run a periodic sweeper for stuck `IN_FLIGHT` rows):
     1. Query Xero for an existing invoice matching our deterministic marker:
        `GET /api.xro/2.0/Invoices?where=Reference=="ORD:<internal_order_id>"` (or `?InvoiceNumbers=<deterministic_number>`), filtering out `VOIDED`/`DELETED` as appropriate for domain rules.
     2. **Exactly 1 match**: The timed-out request actually succeeded on Xero. Verify key fields (contact, currency, total) match the internal order, persist `xero_invoice_id`, and mark `SYNCED`—**do not `POST` again**. (If amounts mismatch, flag `CONFLICT` for manual review.)
     3. **0 matches**: Confirmed not created in Xero. Mint a fresh `Idempotency-Key` (since the previous 6-minute window expired), update `key_first_sent_at`, and execute `POST /Invoices`.
     4. **>1 matches**: Stop automatic retries immediately, mark `CONFLICT`, and alert operations to void/clean up the duplicate.

---

## C6 — Observability and Security

### Logs, Metrics, Alerts & Correlation Identifiers

- **Correlation identifiers** (propagated end-to-end):
  - Internal: `trace_id`, `sync_run_id`, `job_id`, `internal_org_id`, `internal_order_id`, `idempotency_key`.
  - Xero-side: `tenant_id`, `xero_invoice_id`, and **`X-Correlation-Id`** captured from **every** Xero response header (required by Xero Support to trace failed calls).
- **Structured JSON logs** (per outbound request & job transition):
  - `timestamp`, `worker_id`, `trace_id`, `job_id`, `tenant_id`, `endpoint_template`, `http_method`, `http_status`, `latency_ms`, `attempt`, `xero_correlation_id`, `rate_limit_problem`, `retry_after_s`, `min_limit_remaining`, `day_limit_remaining`, `outcome`.
- **Metrics** (avoiding unbounded label cardinality on `order_id` or raw `InvoiceID`):
  - `xero_api_requests_total{endpoint, method, status_class}` and `xero_api_latency_seconds{endpoint}` (p50/p95/p99)
  - `xero_rate_limit_429_total{problem}` and gauges for lowest `X-MinLimit-Remaining`, `X-DayLimit-Remaining`, `X-AppMinLimit-Remaining`
  - `xero_sync_lag_seconds` (`now - committed_watermark_utc`), `xero_token_refresh_total{outcome}`
  - `xero_invoice_reconciliation_total{outcome=matched|recreated|conflict}`, `xero_dlq_depth`
- **Alerts**:
  - *Critical*: `xero_invoice_reconciliation_total{outcome="conflict"} > 0`; sustained `5xx` or token-refresh failure spike; `X-AppMinLimit-Remaining < 10%`; tenant `invalid_grant` (actionable ops/customer notification).
  - *Warning*: Tenant `X-DayLimit-Remaining < 500`; `xero_sync_lag_seconds` exceeding SLA (e.g. >30 min); rising DLQ depth or repeated `403`s for a tenant.

### What Must NEVER Be Logged

- OAuth credentials and bearer material: `access_token`, `refresh_token`, `id_token`, OAuth `code`, `client_secret`, raw `Authorization` header. (If token debugging is needed, log only a non-reversible fingerprint such as JWT `jti` or first 8 hex chars of `SHA-256(token)` plus `exp`.)
- Raw unredacted invoice/contact payloads containing customer PII or financial secrets (names, emails, street addresses, tax/ABN/VAT numbers, bank account numbers, line-item pricing).

### Secret & Token Storage and Rotation

- **Application secrets (`client_id`, `client_secret`)**: Stored in a managed secrets service (e.g. AWS Secrets Manager / GCP Secret Manager / HashiCorp Vault), never in code or Git; accessed via least-privilege workload IAM roles and rotated periodically.
- **Per-tenant OAuth tokens**: Stored encrypted at rest using **envelope encryption** (AES-256-GCM with per-record DEKs wrapped by a KMS-managed KEK with key versioning/rotation), isolated in a dedicated table/schema with restricted service-role access.
- **Safe refresh-token rotation**:
  - Xero rotates `refresh_token` on every refresh (30-min access token TTL; 60-day unused refresh token TTL; 30-min grace period for retrying a lost refresh response).
  - Acquire a **per-tenant distributed lock** (or DB `SELECT ... FOR UPDATE`) before calling `/connect/token` so concurrent workers never race on the same refresh token.
  - Atomically persist the new `(access_token, refresh_token, expires_at)` in a single transaction; optionally retain the previous encrypted `refresh_token` for up to 30 minutes solely to recover from mid-commit crashes using Xero's grace period.
  - Run a scheduled keep-alive refresher (e.g. every 30–45 days for idle tenants) so refresh tokens never silently hit the 60-day expiry.
  - On tenant disconnect, revoke via `DELETE https://api.xero.com/connections/{connectionId}` and immediately purge stored encrypted tokens.

---

## Official Xero Documentation References

1. [OAuth 2.0 Authorization Code Flow](https://developer.xero.com/documentation/guides/oauth2/the-code-flow) — token exchange, 30-minute access tokens, refresh token rotation, 60-day expiry, and 30-minute refresh grace period.
2. [OAuth 2.0 Tenants & Connections](https://developer.xero.com/documentation/oauth2/tenants) — `GET /connections`, `DELETE /connections/{connectionId}`, `tenantId`, `tenantType`, and `Xero-Tenant-Id` header.
3. [OAuth 2.0 Scopes](https://developer.xero.com/documentation/guides/oauth2/scopes) — `offline_access`, granular scopes (`accounting.invoices`, `accounting.invoices.read`, `accounting.settings.read`), and additive consent rules.
4. [OAuth 2.0 API Limits](https://developer.xero.com/documentation/guides/oauth2/limits) — concurrent (5), minute (60), daily (5,000 paid / 1,000 free), app-wide minute (10,000) limits, `429`, `Retry-After`, `X-Rate-Limit-Problem`, and remaining quota headers.
5. [Accounting API — Invoices](https://developer.xero.com/documentation/api/accounting/invoices) — `page`, `pageSize` (default 100, max 1000), `pagination` metadata, `If-Modified-Since`, `order`, `where`, and `summaryOnly`.
6. [Accounting API — Requests and Responses](https://developer.xero.com/documentation/api/accounting/requests-and-responses) — `Xero-Tenant-Id`, `X-Correlation-Id`, `Idempotency-Key` (6-minute TTL, 128-char max, `400` on payload mismatch), and HTTP status codes (`304`, `400`, `401`, `403`, `404`, `429`).
7. [Accounting API — Organisation](https://developer.xero.com/documentation/api/accounting/organisation) — `GET /api.xro/2.0/Organisation` tenant verification endpoint.
8. [Xero API Best Practices](https://developer.xero.com/documentation/best-practices/overview/) — batching, caching, rate-limit header tracking, and webhooks vs polling.
