# Technical Assessment

## Repository Structure

```text
/A    Python solution + automated tests (Inventory Reservation Ledger)
/B    Python solution + automated tests (Fulfilment Split Optimiser)
/C    Written answers in answers.md (Xero Integration Review)
/app  FastAPI backend + React/TypeScript frontend (Variant PDP)
README.md
```

## Setup Steps

- **Python**: Python 3.9+ for Tasks A & B (standard library only); **Python 3.11+** (managed via `uv` or a venv) for `/app/backend`.
- **Node.js**: Node.js 20+ and `npm` for `/app/frontend`.

### Full-Stack App (`/app`) Setup

```bash
# Backend dependencies (Python 3.11+ with FastAPI, Uvicorn, Pydantic, pytest, httpx)
uv sync --directory app/backend --python 3.12

# Frontend dependencies (React, TypeScript, Vite, Vitest, Testing Library)
npm install --prefix app/frontend
```

## Commands

### Task A — Inventory Reservation Ledger

Run the CLI via `stdin` or with an input file path:

```bash
./A/ledger.py < input.txt
python3 A/ledger.py input.txt
```

Run automated tests:

```bash
python3 -m unittest discover -s A -v
```

### Task B — Fulfilment Split Optimiser

Run the CLI via `stdin` or with an input file path:

```bash
./B/optimiser.py < input.txt
python3 B/optimiser.py input.txt
```

Run automated tests (including brute-force differential tests and `W=30, Q=2000` scale tests):

```bash
python3 -m unittest discover -s B -v
```

### Full-Stack App — Variant PDP (`/app`)

Launch both backend (`http://127.0.0.1:8000`) and frontend (`http://localhost:5173`) with a single command:

```bash
./app/dev.sh
```

Or run each service individually:

```bash
# Backend API
uv run --directory app/backend uvicorn app.main:app --host 127.0.0.1 --port 8000 --reload

# Frontend dev server (proxies /api -> http://127.0.0.1:8000)
npm run dev --prefix app/frontend
```

Run backend & frontend automated tests and production build:

```bash
# Backend API tests (success, validation, idempotency, concurrent stock race)
uv run --directory app/backend pytest -v

# Frontend unit & integration tests (variant resolution, duplicate click, 409 stock sync)
npm test --prefix app/frontend

# Frontend TypeScript check + production bundle
npm run build --prefix app/frontend
```

## API Contract (`/app/backend`)

> Full request/response examples, seeded SKU details, and app-specific usage are also documented in [`app/README.md`](app/README.md). FastAPI's interactive OpenAPI page at `http://127.0.0.1:8000/docs` supplements this reference.

All error responses use a consistent JSON envelope:

```json
{
  "error": {
    "code": "ERROR_CODE",
    "message": "Human-readable description",
    "details": {}
  }
}
```

### 1. `GET /api/products/{id}`

Returns product metadata, option dimensions, and all valid SKUs (seeded product ID: `merino-overshirt`).

- **`200 OK`**:
```json
{
  "id": "merino-overshirt",
  "name": "Merino Field Overshirt",
  "subtitle": "320gsm Australian Merino Wool · All-Season Layer",
  "description": "Structured heavyweight overshirt milled from breathable superfine merino twill...",
  "default_image_url": "/api/assets/default.svg",
  "options": [
    { "name": "colour", "label": "Colour", "values": ["Obsidian", "Sage", "Sand"] },
    { "name": "size", "label": "Size", "values": ["S", "M", "L"] }
  ],
  "skus": [
    {
      "id": "SKU-OBS-S",
      "price_cents": 18900,
      "currency": "AUD",
      "available_quantity": 4,
      "image_url": "/api/assets/SKU-OBS-S.svg",
      "options": { "colour": "Obsidian", "size": "S" }
    }
  ]
}
```
- **`404 Not Found`** (`PRODUCT_NOT_FOUND`): Product ID does not exist.

### 2. `POST /api/cart/items`

Atomically validates SKU existence and stock on the server, decrements available quantity, and adds to cart. Any client-supplied `price` or `stock` fields are ignored.

- **Request headers**:
  - `Content-Type: application/json`
  - `Idempotency-Key: <printable ASCII, 1..128 chars>` *(optional at raw HTTP level; always sent by the frontend)*
- **Request body**:
```json
{
  "sku_id": "SKU-OBS-S",
  "quantity": 2
}
```
- **`200 OK`** *(replayed idempotent requests also include header `Idempotency-Replayed: true` and `"idempotent_replay": true`)*:
```json
{
  "cart": {
    "items": [
      {
        "sku_id": "SKU-OBS-S",
        "product_id": "merino-overshirt",
        "product_name": "Merino Field Overshirt",
        "options": { "colour": "Obsidian", "size": "S" },
        "unit_price_cents": 18900,
        "currency": "AUD",
        "quantity": 2,
        "line_total_cents": 37800,
        "image_url": "/api/assets/SKU-OBS-S.svg"
      }
    ],
    "total_item_count": 2,
    "subtotal_cents": 37800,
    "currency": "AUD"
  },
  "added_sku_id": "SKU-OBS-S",
  "added_quantity": 2,
  "sku_available_quantity": 2,
  "idempotent_replay": false
}
```
- **Error status codes**:
  - `400 Bad Request` (`INVALID_IDEMPOTENCY_KEY`): Blank, non-ASCII, or `> 128` char `Idempotency-Key`.
  - `404 Not Found` (`SKU_NOT_FOUND`): Unknown `sku_id`.
  - `409 Conflict` (`INSUFFICIENT_STOCK`): Requested quantity exceeds current stock; `error.details.available_quantity` returns the authoritative remaining stock so the UI can reconcile without a full page reload.
  - `409 Conflict` (`IDEMPOTENCY_CONFLICT`): Same `Idempotency-Key` reused with a different `(sku_id, quantity)` payload.
  - `422 Unprocessable Entity` (`VALIDATION_ERROR`): Invalid body or `quantity` outside `1..100` / non-integer.
  - `500 Internal Server Error` (`INTERNAL_SERVER_ERROR`): Unexpected server failure without leaking tracebacks.

### 3. `GET /api/cart`

Returns the current cart items, total item count, and subtotal computed strictly from server-side SKU prices.

- **`200 OK`**:
```json
{
  "items": [],
  "total_item_count": 0,
  "subtotal_cents": 0,
  "currency": "AUD"
}
```

## Architecture Notes

### Task A

- **Core design (`A/ledger.py`)**: Separates pure input parsing/validation (`parse_header`, `parse_command`, `parse_batch`) from deterministic state transitions (`InventoryLedger`) and CLI I/O (`main`).
- **Two-phase batch execution**: `run_ledger` parses and validates the header and all `N` commands before instantiating or mutating `InventoryLedger`, guaranteeing zero partial state changes or partial `stdout` on malformed batch input.
- **Data structures & invariants**:
  - Tracks `on_hand` and `reserved` as `O(1)` counters alongside `_reservations: dict[str, int]` (storing only orders with `qty > 0`, deleting entries immediately when reduced to `0`) and `_processed_events: set[str]`.
  - Maintains `0 <= reserved <= on_hand` and `reserved == sum(_reservations.values())`.
- **Complexity** (detailed breakdown in `A/COMPLEXITY.md`):
  - **Time**: `O(N + M log M)` where `N` is command count and `M <= N` is the number of open reservations at the end (worst case `O(N log N)`).
  - **Space**: `O(N)` for `_processed_events`, active reservations, and two-phase batch buffering.

### Task B

- **Core design (`B/optimiser.py`)**: Dynamic programming over target quantities `0..Q` across warehouses sorted by `warehouse_id`, accelerated with a **monotonic deque (sliding-window minimum)** to avoid both `O(2^W)` subset enumeration and `O(W * Q^2)` naive DP.
- **State & transition**: `dp[q] = (warehouses_used, total_cost, alloc_tuple)`. Using warehouse `i` to allocate `x = q - p` (`1 <= x <= stock_i`) transforms cost into `(prev_cost[p] - p * unit_i) + (fixed_i + q * unit_i)`, decoupling predecessor comparison from `q`.
- **Complexity** (detailed breakdown in `B/ANALYSIS.md`):
  - **Time**: `O(W * Q)` deque transitions (`O(W^2 * Q)` worst case under exhaustive ties); handles max constraints (`W=30, Q=2000`) in `< 0.1s`.
  - **Space**: `O(W * Q)`.

### Task C

- Written architecture and production integration review in `C/answers.md`, grounded in Xero Accounting API v2.0 and OAuth 2.0 documentation (covering C1–C6 with a Mermaid diagnosis decision tree, resumable sync pseudocode, rate-limit governance, 3-layer duplicate prevention, observability, and token rotation).

### Full-Stack App (`/app`)

- **Oversell prevention & concurrency (`app/backend/app/store.py`)**:
  - Uses SQLite in `WAL` mode (`busy_timeout=5000`, `isolation_level=None`) with explicit `BEGIN IMMEDIATE` write transactions. `BEGIN IMMEDIATE` acquires SQLite's write lock up front so concurrent add-to-cart requests serialise cleanly instead of deadlocking on lock upgrades.
  - Inside the same atomic transaction: (1) check `idempotency_keys` (replaying cached responses for identical payloads or rejecting mismatched payloads with `409 IDEMPOTENCY_CONFLICT`), (2) execute a conditional decrement `UPDATE skus SET available_quantity = available_quantity - ? WHERE id = ? AND available_quantity >= ?` and inspect `rowcount == 1`, (3) upsert `cart_items`, and (4) store the idempotency record before `COMMIT`.
- **Frontend separation of concerns (`app/frontend/src/`)**:
  - `domain/variantResolver.ts`: Pure functions deriving variant resolution (`available`, `out_of_stock`, `invalid_combination`, `incomplete`), contextual option availability, preview image, and quantity clamping during render (zero `useEffect` state sync bugs).
  - `api/client.ts`: Typed `fetch` layer parsing structured `ApiError` / `NetworkError` payloads and forwarding `Idempotency-Key`.
  - `hooks/useProductDetail.ts`: Parallel initial fetch (`Promise.all`), synchronous `isSubmittingRef` double-click guard, transient-failure `Idempotency-Key` retention, optimistic cart badge update with deterministic rollback, and live stock reconciliation on `200` and `409 INSUFFICIENT_STOCK` without full page reload.
- **Optimistic UI rollback strategy**:
  - Submitting add-to-cart increments `displayedCartCount` optimistically by `quantity` (`optimisticCartDelta`) while locking the CTA (`aria-busy="true"`).
  - On `200`, `optimisticCartDelta` resets to `0` and authoritative `response.cart` + `response.sku_available_quantity` replace local state.
  - On any error (`409`, `422`, `5xx`, network error), `optimisticCartDelta` immediately rolls back to `0`; for `409 INSUFFICIENT_STOCK`, the SKU's `available_quantity` and quantity input are immediately clamped to `error.details.available_quantity` alongside a silent product refresh.
- **Privacy-safe analytics (`app/frontend/src/domain/analytics.ts`)**:
  - Emits typed `view_item`, `select_item`, and `add_to_cart` events containing only product/SKU IDs, options, currency, unit price, and quantity—no PII, tokens, or request headers.

## Assumptions

### Task A

1. **Validation before idempotency**: Input syntax/type checks run before idempotency lookup, so malformed input always fails explicitly and never records `event_id` in `_processed_events`.
2. **Idempotency on business rejections**: Both `OK` and business-`REJECTED` commands mark `event_id` as processed; replaying a processed `event_id` returns `DUPLICATE` with current `on_hand` and `reserved` without changing state, even if payload fields differ or stock availability changed.
3. **Open reservations output format**: Printed as `OPEN <count>` followed by `<count>` lines of `<order_id> <qty>` sorted lexicographically (ASCII order) by `order_id`. When no open reservations exist, only `OPEN 0` is emitted (matching the prompt example).
4. **Strict parsing & bounds**:
   - `event_id` and `order_id` must be non-empty printable non-whitespace ASCII tokens; control characters and non-ASCII text are rejected.
   - `S` and `N` must be non-negative pure ASCII decimal integers (`N = 0` is accepted and emits `OPEN 0`); `qty` must be a positive pure ASCII decimal integer (`>= 1`). Python arbitrary-precision `int` handles `>= 10^12` without overflow.
   - The number of command lines must strictly match `N` (missing/extra/blank lines fail validation).

### Task B

1. **Unique warehouse IDs**: Each warehouse line must have a unique, non-empty printable non-whitespace ASCII `warehouse_id`; duplicates are rejected as malformed input.
2. **Zero-stock warehouses**: Valid input, excluded from allocation candidates since a used warehouse must have `allocated_qty >= 1` (never emitted with `0` even if `fixed_cost == 0`).
3. **Lexicographical tie-breaking**: Two equal-count, equal-cost plans are compared element-by-element as sorted lists of `(warehouse_id, allocated_qty)` tuples (ASCII order on `warehouse_id`, ascending integer order on `allocated_qty`).
4. **Numeric strictness**: `W` and `Q` must be positive pure ASCII decimal integers (`>= 1`); `stock`, `fixed_cost`, and `unit_cost` must be non-negative pure ASCII decimal integers (`>= 0`). Total line count must equal `1 + W`.

### Task C

- Targets Xero Accounting API v2.0 (`https://api.xero.com/api.xro/2.0`) and OAuth 2.0 Authorization Code Flow with granular scopes (`offline_access`, `accounting.invoices`, and optionally `accounting.settings.read`), remaining SDK-agnostic at the HTTP wire level.

### Full-Stack App (`/app`)

1. **Seeded catalog**: 1 product (`merino-overshirt`) with 2 dimensions (`Colour`: Obsidian/Sage/Sand, `Size`: S/M/L) and 8 SKUs—including an unavailable combination (`Sand / L`), an out-of-stock SKU (`SKU-OBS-L`, qty `0`), and a last-unit SKU (`SKU-OBS-M`, qty `1`). Per-SKU SVG artwork is served from `/api/assets/{sku_id}.svg` so the app works reliably offline.
2. **Stock reservation on add-to-cart**: Adding to cart decrements `skus.available_quantity` immediately to model explicit inventory reservation and enable deterministic concurrent last-unit race testing.
3. **Single-cart scope**: Matches the assessment's "do not overbuild" boundary—no user authentication, session cookies, checkout, or payment processing.
4. **Option interaction model**: The primary dimension (`Colour`) remains switchable across colours that have any SKU; secondary dimensions (`Size`) explicitly disable impossible combinations (e.g. `L` is disabled when `Sand` is active). Switching to `Sand` while `L` is selected surfaces the explicit `invalid_combination` state with available alternatives.

## Known Limitations

### Task A

- **In-memory batch buffering**: Two-phase validation holds all `N` parsed commands in memory (`O(N)`). This easily handles `N = 200,000` in `< 1s`, but unbounded streaming workloads would require per-command validation backed by a transactional store/WAL instead of full-batch buffering.
- **Unbounded idempotency set**: `_processed_events` grows linearly with unique `event_id`s (`O(U)`). A production service would persist idempotency keys in a database/KV store with a retention or archival policy.
- **Single-process, single-SKU scope**: No persistence layer or concurrent multi-writer locking is included, matching the deterministic CLI specification.

### Task B

- **Pseudo-polynomial in `Q`**: Runtime scales linearly with `Q` (`O(W * Q)` transitions). While fast for `Q <= 2,000`, orders with `Q >= 10^7` would require a different formulation (e.g., MIP / branch-and-bound with LP relaxations or unit-quantised scaling).
- **Single-SKU independent optimisation**: Models a single requested quantity `Q` without multi-SKU basket coupling (where fixed shipping cost could be shared across multiple SKUs from the same warehouse).

### Full-Stack App (`/app`)

- **Single-node SQLite concurrency**: `BEGIN IMMEDIATE` serialises concurrent writers cleanly on a single host, but horizontal scaling across multiple backend instances would require a shared RDBMS (e.g. PostgreSQL with `SELECT ... FOR UPDATE` or conditional `UPDATE`) plus TTL eviction on `idempotency_keys`.
- **No cart reservation expiry**: Reserved cart quantities do not auto-release after a timeout; in production, reservations would carry an expiration timestamp swept by a background job.
- **No cart item removal/checkout**: Intentionally omitted per the assessment's scope boundaries.
