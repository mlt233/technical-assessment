# Variant PDP — Full-Stack App

A production-minded Variant Product Detail Page (PDP) backed by a FastAPI + SQLite API and a React + TypeScript (Vite) frontend.

## Structure

```text
app/
├── dev.sh                 # Single-command launcher for backend + frontend
├── backend/
│   ├── pyproject.toml     # Python 3.11+ dependencies (FastAPI, Uvicorn, Pydantic, pytest, httpx)
│   ├── app/
│   │   ├── main.py        # FastAPI routes, CORS, structured exception handlers
│   │   ├── schemas.py     # Strict Pydantic v2 request/response and error schemas
│   │   ├── store.py       # SQLite repository (WAL + BEGIN IMMEDIATE atomic stock & idempotency)
│   │   └── assets.py      # Offline-safe per-SKU SVG product artwork
│   └── tests/
│       └── test_api.py    # API tests: success, validation, idempotency, concurrent stock race
└── frontend/
    ├── package.json       # React 19, TypeScript, Vite, Vitest, Testing Library
    └── src/
        ├── types/         # Strict TypeScript domain and API contracts (no any)
        ├── domain/        # Pure variant resolution, clamping, and privacy-safe analytics
        ├── api/           # Typed fetch client and structured error parser
        ├── hooks/         # Product/cart state, double-click lock, optimistic UI + rollback
        ├── components/    # Accessible responsive UI components (375px & 1280px)
        └── test/          # Unit and integration tests
```

## Setup & Usage

### Prerequisites
- Python **3.11+** (recommended via [`uv`](https://docs.astral.sh/uv/))
- Node.js **20+** and `npm`

### Install Dependencies

```bash
# Backend (from repository root)
uv sync --directory app/backend --python 3.12

# Frontend (from repository root)
npm install --prefix app/frontend
```

### Run Locally

**Single-command launcher** (starts backend on `http://127.0.0.1:8000` and frontend on `http://localhost:5173`):

```bash
./app/dev.sh
```

**Or run each service separately**:

```bash
# Terminal 1 — Backend API (FastAPI OpenAPI docs at http://127.0.0.1:8000/docs)
uv run --directory app/backend uvicorn app.main:app --host 127.0.0.1 --port 8000 --reload

# Terminal 2 — Frontend Vite dev server (proxies /api -> http://127.0.0.1:8000)
npm run dev --prefix app/frontend
```

### Run Tests & Build

```bash
# Backend tests (success, validation, idempotency, 2-thread & 8-thread stock race)
uv run --directory app/backend pytest -v

# Frontend tests (variant resolution, invalid/OOS states, duplicate-click, 409 stock recovery)
npm test --prefix app/frontend

# Frontend TypeScript typecheck + production bundle
npm run build --prefix app/frontend
```

## Seeded Domain Data

The SQLite database (`app/backend/data/pdp.db`, override via `PDP_DB_PATH`) auto-seeds on first startup:

- **Product**: `merino-overshirt` — *Merino Field Overshirt*
- **Option dimensions**: `colour` (`Obsidian`, `Sage`, `Sand`) × `size` (`S`, `M`, `L`)
- **8 SKUs**:
  - `SKU-OBS-S` (`Obsidian / S`): `18900` AUD cents (`$189.00`), qty `4`
  - `SKU-OBS-M` (`Obsidian / M`): `18900` AUD cents (`$189.00`), qty `1` *(last-unit test target)*
  - `SKU-OBS-L` (`Obsidian / L`): `19900` AUD cents (`$199.00`), qty `0` *(out-of-stock SKU)*
  - `SKU-SAG-S` (`Sage / S`): `19500` AUD cents (`$195.00`), qty `3`
  - `SKU-SAG-M` (`Sage / M`): `19500` AUD cents (`$195.00`), qty `5`
  - `SKU-SAG-L` (`Sage / L`): `20500` AUD cents (`$205.00`), qty `2`
  - `SKU-SND-S` (`Sand / S`): `18500` AUD cents (`$185.00`), qty `6`
  - `SKU-SND-M` (`Sand / M`): `18500` AUD cents (`$185.00`), qty `2`
  - *Unavailable combination*: `Sand / L` (omitted from SKUs)

---

## API Contract

> FastAPI's interactive OpenAPI specification is available at `http://127.0.0.1:8000/docs` as a supplement to this reference.

### Structured Error Envelope

Every `4xx` and `5xx` error returns:

```json
{
  "error": {
    "code": "ERROR_CODE",
    "message": "Human-readable explanation",
    "details": {}
  }
}
```

### 1. `GET /api/products/{id}`

Returns the product, option dimensions, and all valid SKUs with authoritative server prices and stock.

**Request**
```http
GET /api/products/merino-overshirt HTTP/1.1
Accept: application/json
```

**`200 OK`**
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

**`404 Not Found`**
```json
{
  "error": {
    "code": "PRODUCT_NOT_FOUND",
    "message": "Product 'unknown-id' was not found.",
    "details": { "product_id": "unknown-id" }
  }
}
```

---

### 2. `POST /api/cart/items`

Validates SKU existence, quantity (`1..100`), and real-time stock strictly on the server (ignoring any client-supplied price or stock fields), atomically reserves stock, and updates the cart.

**Request**
```http
POST /api/cart/items HTTP/1.1
Content-Type: application/json
Idempotency-Key: 9b1deb4d-3b7d-4bad-9bdd-2b0d7b3dcb6d

{
  "sku_id": "SKU-OBS-S",
  "quantity": 2
}
```

**`200 OK`** *(replayed requests with the same `Idempotency-Key` and identical payload also return `Idempotency-Replayed: true` and `"idempotent_replay": true` without adding twice)*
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

**`409 Conflict` (`INSUFFICIENT_STOCK`)** — includes authoritative `available_quantity` so the UI reconciles without a full page refresh:
```json
{
  "error": {
    "code": "INSUFFICIENT_STOCK",
    "message": "Only 1 unit(s) currently available for SKU-OBS-M.",
    "details": {
      "sku_id": "SKU-OBS-M",
      "requested_quantity": 2,
      "available_quantity": 1
    }
  }
}
```

**Status Code Reference**

| Status | `error.code` | Cause |
| --- | --- | --- |
| `200` | — | Item added (or safely replayed via `Idempotency-Key`). |
| `400` | `INVALID_IDEMPOTENCY_KEY` | Blank, non-ASCII, or `> 128` character `Idempotency-Key`. |
| `404` | `SKU_NOT_FOUND` | Unknown `sku_id`. |
| `409` | `INSUFFICIENT_STOCK` | Requested quantity exceeds current server stock (or SKU is out of stock). |
| `409` | `IDEMPOTENCY_CONFLICT` | Same `Idempotency-Key` reused with a different `(sku_id, quantity)` payload. |
| `422` | `VALIDATION_ERROR` | Malformed JSON body, missing field, boolean/non-integer, or `quantity` outside `1..100`. |
| `500` | `INTERNAL_SERVER_ERROR` | Unexpected server failure (stack trace logged server-side, never exposed). |

---

### 3. `GET /api/cart`

Returns current cart lines, total item count, and server-computed subtotal.

**Request**
```http
GET /api/cart HTTP/1.1
Accept: application/json
```

**`200 OK`**
```json
{
  "items": [],
  "total_item_count": 0,
  "subtotal_cents": 0,
  "currency": "AUD"
}
```

### Auxiliary Endpoints
- `GET /api/health` → `200 OK` (`{"status": "ok"}`)
- `GET /api/assets/{sku_id}.svg` / `GET /api/assets/default.svg` → `200 OK` (`image/svg+xml`)

---

## Concurrency, Optimistic UI & Analytics Notes

- **Preventing overselling**: SQLite runs in `WAL` mode (`busy_timeout=5000`, explicit transactions). Every `POST /api/cart/items` acquires `BEGIN IMMEDIATE` up front, checks `idempotency_keys`, executes a guarded atomic `UPDATE skus SET available_quantity = available_quantity - ? WHERE id = ? AND available_quantity >= ?` (verifying `rowcount == 1`), upserts `cart_items`, and persists the idempotency record in a single commit. Concurrent callers racing for the last unit deterministically yield exactly one `200` and one `409 INSUFFICIENT_STOCK`.
- **Optimistic UI with rollback**: Clicking *Add to cart* optimistically increments the header cart count (`optimisticCartDelta`) while locking the CTA via a synchronous ref guard (`isSubmittingRef`) and `aria-busy="true"`. On `200`, authoritative `cart` and `sku_available_quantity` replace local state; on any failure, `optimisticCartDelta` immediately rolls back to `0` (and `409 INSUFFICIENT_STOCK` updates the SKU's stock, clamps quantity, and triggers a silent product refresh). Transient `5xx`/network errors retain the pending `Idempotency-Key` so retrying cannot double-add.
- **Analytics (`src/domain/analytics.ts`)**: Dispatches typed `view_item`, `select_item`, and `add_to_cart` events containing only non-sensitive merchandising metadata (`product_id`, `sku_id`, `options`, `price_cents`, `currency`, `quantity`, `in_stock`)—never PII, tokens, or request headers.
