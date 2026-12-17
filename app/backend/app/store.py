"""SQLite-backed inventory, product, cart, and idempotency store.

Concurrency & oversell prevention strategy:
- SQLite runs in WAL mode with a 5s busy_timeout and autocommit disabled
  (isolation_level=None) so transactions are controlled explicitly.
- Every add-to-cart mutation opens a `BEGIN IMMEDIATE` transaction, which
  acquires SQLite's RESERVED write lock up front and serialises concurrent
  writers across threads/connections.
- Inside that single atomic transaction we:
    1. Check `idempotency_keys` (if Idempotency-Key was supplied) so replays
       return the cached response without double-decrementing stock, and
       payload mismatches fail with 409 IDEMPOTENCY_CONFLICT.
    2. Execute a guarded conditional stock decrement:
           UPDATE skus
           SET available_quantity = available_quantity - ?
           WHERE id = ? AND available_quantity >= ?
       If rowcount == 0, we roll back and return 409 INSUFFICIENT_STOCK along
       with the authoritative current `available_quantity`.
    3. Upsert `cart_items` and store the response in `idempotency_keys`, then
       COMMIT atomically.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timezone
import hashlib
import json
from pathlib import Path
import sqlite3
import time
from typing import Any, Dict, List, Optional, Tuple

from app.schemas import (
    AddToCartResponse,
    CartItemOut,
    CartOut,
    OptionDimension,
    ProductOut,
    SKUOut,
)

DEFAULT_PRODUCT_ID = "merino-overshirt"


class DomainError(Exception):
    """Structured domain exception mapped cleanly to HTTP ErrorResponse."""

    def __init__(
        self,
        status_code: int,
        code: str,
        message: str,
        details: Optional[Dict[str, Any]] = None,
    ) -> None:
        super().__init__(message)
        self.status_code = status_code
        self.code = code
        self.message = message
        self.details = details


@dataclass(frozen=True)
class SeedSKU:
    id: str
    colour: str
    size: str
    price_cents: int
    available_quantity: int


SEED_OPTIONS: Tuple[OptionDimension, ...] = (
    OptionDimension(
        name="colour",
        label="Colour",
        values=["Obsidian", "Sage", "Sand"],
    ),
    OptionDimension(
        name="size",
        label="Size",
        values=["S", "M", "L"],
    ),
)

# 8 SKUs across 3 colours x 3 sizes:
# - Sand / L is intentionally omitted (unavailable combination)
# - Obsidian / L has available_quantity = 0 (out-of-stock SKU)
# - Obsidian / M has available_quantity = 1 (last-unit race & low-stock case)
SEED_SKUS: Tuple[SeedSKU, ...] = (
    SeedSKU("SKU-OBS-S", "Obsidian", "S", 18900, 4),
    SeedSKU("SKU-OBS-M", "Obsidian", "M", 18900, 1),
    SeedSKU("SKU-OBS-L", "Obsidian", "L", 19900, 0),
    SeedSKU("SKU-SAG-S", "Sage", "S", 19500, 3),
    SeedSKU("SKU-SAG-M", "Sage", "M", 19500, 5),
    SeedSKU("SKU-SAG-L", "Sage", "L", 20500, 2),
    SeedSKU("SKU-SND-S", "Sand", "S", 18500, 6),
    SeedSKU("SKU-SND-M", "Sand", "M", 18500, 2),
)


def _hash_add_request(sku_id: str, quantity: int) -> str:
    payload = json.dumps(
        {"sku_id": sku_id, "quantity": quantity},
        sort_keys=True,
        separators=(",", ":"),
    )
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()


class SQLiteStore:
    """Thread-safe SQLite repository with atomic stock reservation."""

    def __init__(self, db_path: Path) -> None:
        self.db_path = Path(db_path)
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self._init_schema_and_seed()

    def _connect(self) -> sqlite3.Connection:
        conn = sqlite3.connect(
            str(self.db_path),
            timeout=5.0,
            isolation_level=None,  # Explicit BEGIN / COMMIT / ROLLBACK
            check_same_thread=False,
        )
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA foreign_keys = ON;")
        conn.execute("PRAGMA busy_timeout = 5000;")
        return conn

    def _begin_immediate_with_retry(self, conn: sqlite3.Connection) -> None:
        """Acquire SQLite write lock with brief backoff on transient SQLITE_BUSY."""
        deadline = time.monotonic() + 5.0
        while True:
            try:
                conn.execute("BEGIN IMMEDIATE;")
                return
            except sqlite3.OperationalError as exc:
                if "locked" not in str(exc).lower() or time.monotonic() >= deadline:
                    raise
                time.sleep(0.005)

    def _init_schema_and_seed(self) -> None:
        conn = self._connect()
        try:
            conn.execute("PRAGMA journal_mode = WAL;")
            # Execute DDL individually inside BEGIN IMMEDIATE (executescript
            # implicitly commits any active transaction in Python's sqlite3).
            self._begin_immediate_with_retry(conn)
            try:
                conn.execute(
                    """
                    CREATE TABLE IF NOT EXISTS products (
                        id TEXT PRIMARY KEY,
                        name TEXT NOT NULL,
                        subtitle TEXT NOT NULL,
                        description TEXT NOT NULL,
                        default_image_url TEXT NOT NULL,
                        options_json TEXT NOT NULL
                    );
                    """
                )
                conn.execute(
                    """
                    CREATE TABLE IF NOT EXISTS skus (
                        id TEXT PRIMARY KEY,
                        product_id TEXT NOT NULL REFERENCES products(id),
                        colour TEXT NOT NULL,
                        size TEXT NOT NULL,
                        price_cents INTEGER NOT NULL CHECK (price_cents >= 0),
                        currency TEXT NOT NULL,
                        available_quantity INTEGER NOT NULL CHECK (available_quantity >= 0),
                        image_url TEXT NOT NULL
                    );
                    """
                )
                conn.execute(
                    """
                    CREATE TABLE IF NOT EXISTS cart_items (
                        sku_id TEXT PRIMARY KEY REFERENCES skus(id),
                        quantity INTEGER NOT NULL CHECK (quantity > 0)
                    );
                    """
                )
                conn.execute(
                    """
                    CREATE TABLE IF NOT EXISTS idempotency_keys (
                        idempotency_key TEXT PRIMARY KEY,
                        request_hash TEXT NOT NULL,
                        status_code INTEGER NOT NULL,
                        response_json TEXT NOT NULL,
                        created_at TEXT NOT NULL
                    );
                    """
                )
                existing = conn.execute(
                    "SELECT COUNT(*) AS cnt FROM products;"
                ).fetchone()
                if existing is not None and existing["cnt"] == 0:
                    self._seed_locked(conn)
                conn.execute("COMMIT;")
            except Exception:
                if conn.in_transaction:
                    conn.execute("ROLLBACK;")
                raise
        finally:
            conn.close()

    def _seed_locked(self, conn: sqlite3.Connection) -> None:
        options_json = json.dumps([opt.model_dump() for opt in SEED_OPTIONS])
        conn.execute(
            """
            INSERT INTO products (id, name, subtitle, description, default_image_url, options_json)
            VALUES (?, ?, ?, ?, ?, ?);
            """,
            (
                DEFAULT_PRODUCT_ID,
                "Merino Field Overshirt",
                "320gsm Australian Merino Wool · All-Season Layer",
                (
                    "Structured heavyweight overshirt milled from breathable superfine "
                    "merino twill. Finished with corozo nut buttons, reinforced chest "
                    "pockets, and double-needle felled seams for daily wear."
                ),
                "/api/assets/default.svg",
                options_json,
            ),
        )
        for sku in SEED_SKUS:
            conn.execute(
                """
                INSERT INTO skus (id, product_id, colour, size, price_cents, currency, available_quantity, image_url)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?);
                """,
                (
                    sku.id,
                    DEFAULT_PRODUCT_ID,
                    sku.colour,
                    sku.size,
                    sku.price_cents,
                    "AUD",
                    sku.available_quantity,
                    f"/api/assets/{sku.id}.svg",
                ),
            )

    def get_sku_asset_meta(self, sku_id: str) -> Optional[Tuple[str, str]]:
        """Return (colour, size) for a known SKU id, or None."""
        conn = self._connect()
        try:
            row = conn.execute(
                "SELECT colour, size FROM skus WHERE id = ?;",
                (sku_id,),
            ).fetchone()
            if row is None:
                return None
            return str(row["colour"]), str(row["size"])
        finally:
            conn.close()

    def get_product(self, product_id: str) -> ProductOut:
        conn = self._connect()
        try:
            prod = conn.execute(
                "SELECT * FROM products WHERE id = ?;",
                (product_id,),
            ).fetchone()
            if prod is None:
                raise DomainError(
                    status_code=404,
                    code="PRODUCT_NOT_FOUND",
                    message=f"Product '{product_id}' was not found.",
                    details={"product_id": product_id},
                )

            sku_rows = conn.execute(
                """
                SELECT id, price_cents, currency, available_quantity, image_url, colour, size
                FROM skus
                WHERE product_id = ?
                ORDER BY id ASC;
                """,
                (product_id,),
            ).fetchall()

            options = [
                OptionDimension.model_validate(item)
                for item in json.loads(prod["options_json"])
            ]
            skus = [
                SKUOut(
                    id=row["id"],
                    price_cents=row["price_cents"],
                    currency=row["currency"],
                    available_quantity=row["available_quantity"],
                    image_url=row["image_url"],
                    options={"colour": row["colour"], "size": row["size"]},
                )
                for row in sku_rows
            ]
            return ProductOut(
                id=prod["id"],
                name=prod["name"],
                subtitle=prod["subtitle"],
                description=prod["description"],
                default_image_url=prod["default_image_url"],
                options=options,
                skus=skus,
            )
        finally:
            conn.close()

    def _read_cart_locked(self, conn: sqlite3.Connection) -> CartOut:
        rows = conn.execute(
            """
            SELECT
                c.sku_id,
                c.quantity,
                s.product_id,
                p.name AS product_name,
                s.colour,
                s.size,
                s.price_cents,
                s.currency,
                s.image_url
            FROM cart_items c
            JOIN skus s ON s.id = c.sku_id
            JOIN products p ON p.id = s.product_id
            ORDER BY c.sku_id ASC;
            """
        ).fetchall()

        items: List[CartItemOut] = []
        total_item_count = 0
        subtotal_cents = 0
        currency = "AUD"

        for row in rows:
            qty = int(row["quantity"])
            unit_price = int(row["price_cents"])
            line_total = qty * unit_price
            currency = str(row["currency"])
            total_item_count += qty
            subtotal_cents += line_total
            items.append(
                CartItemOut(
                    sku_id=row["sku_id"],
                    product_id=row["product_id"],
                    product_name=row["product_name"],
                    options={"colour": row["colour"], "size": row["size"]},
                    unit_price_cents=unit_price,
                    currency=currency,
                    quantity=qty,
                    line_total_cents=line_total,
                    image_url=row["image_url"],
                )
            )

        return CartOut(
            items=items,
            total_item_count=total_item_count,
            subtotal_cents=subtotal_cents,
            currency=currency,
        )

    def get_cart(self) -> CartOut:
        conn = self._connect()
        try:
            return self._read_cart_locked(conn)
        finally:
            conn.close()

    def add_to_cart(
        self,
        sku_id: str,
        quantity: int,
        idempotency_key: Optional[str] = None,
    ) -> Tuple[int, AddToCartResponse]:
        """Atomically reserve stock and add a SKU to the cart.

        Returns (http_status_code, AddToCartResponse).
        """
        req_hash = _hash_add_request(sku_id, quantity)
        conn = self._connect()
        try:
            self._begin_immediate_with_retry(conn)
            try:
                # 1. Idempotency check inside the write lock so concurrent identical
                #    retries return the original success rather than racing stock.
                if idempotency_key is not None:
                    idem = conn.execute(
                        """
                        SELECT request_hash, status_code, response_json
                        FROM idempotency_keys
                        WHERE idempotency_key = ?;
                        """,
                        (idempotency_key,),
                    ).fetchone()
                    if idem is not None:
                        if idem["request_hash"] != req_hash:
                            conn.execute("ROLLBACK;")
                            raise DomainError(
                                status_code=409,
                                code="IDEMPOTENCY_CONFLICT",
                                message=(
                                    "Idempotency-Key was already used with a "
                                    "different request payload."
                                ),
                                details={"idempotency_key": idempotency_key},
                            )
                        cached = AddToCartResponse.model_validate_json(
                            idem["response_json"]
                        )
                        replayed = cached.model_copy(update={"idempotent_replay": True})
                        conn.execute("ROLLBACK;")
                        return int(idem["status_code"]), replayed

                # 2. Verify SKU existence on the server.
                sku_row = conn.execute(
                    "SELECT id, available_quantity FROM skus WHERE id = ?;",
                    (sku_id,),
                ).fetchone()
                if sku_row is None:
                    conn.execute("ROLLBACK;")
                    raise DomainError(
                        status_code=404,
                        code="SKU_NOT_FOUND",
                        message=f"SKU '{sku_id}' does not exist.",
                        details={"sku_id": sku_id},
                    )

                # 3. Guarded atomic stock decrement prevents overselling.
                cursor = conn.execute(
                    """
                    UPDATE skus
                    SET available_quantity = available_quantity - ?
                    WHERE id = ? AND available_quantity >= ?;
                    """,
                    (quantity, sku_id, quantity),
                )
                if cursor.rowcount != 1:
                    current_avail = int(sku_row["available_quantity"])
                    conn.execute("ROLLBACK;")
                    raise DomainError(
                        status_code=409,
                        code="INSUFFICIENT_STOCK",
                        message=(
                            f"Only {current_avail} unit(s) currently available "
                            f"for {sku_id}."
                            if current_avail > 0
                            else f"{sku_id} is currently out of stock."
                        ),
                        details={
                            "sku_id": sku_id,
                            "requested_quantity": quantity,
                            "available_quantity": current_avail,
                        },
                    )

                remaining_row = conn.execute(
                    "SELECT available_quantity FROM skus WHERE id = ?;",
                    (sku_id,),
                ).fetchone()
                assert remaining_row is not None
                remaining_qty = int(remaining_row["available_quantity"])

                # 4. Upsert cart line atomically in the same transaction.
                conn.execute(
                    """
                    INSERT INTO cart_items (sku_id, quantity)
                    VALUES (?, ?)
                    ON CONFLICT(sku_id) DO UPDATE SET
                        quantity = cart_items.quantity + excluded.quantity;
                    """,
                    (sku_id, quantity),
                )

                cart = self._read_cart_locked(conn)
                response_model = AddToCartResponse(
                    cart=cart,
                    added_sku_id=sku_id,
                    added_quantity=quantity,
                    sku_available_quantity=remaining_qty,
                    idempotent_replay=False,
                )

                # 5. Persist idempotency record in the same commit.
                if idempotency_key is not None:
                    conn.execute(
                        """
                        INSERT INTO idempotency_keys (
                            idempotency_key,
                            request_hash,
                            status_code,
                            response_json,
                            created_at
                        )
                        VALUES (?, ?, ?, ?, ?);
                        """,
                        (
                            idempotency_key,
                            req_hash,
                            200,
                            response_model.model_dump_json(),
                            datetime.now(timezone.utc).isoformat(),
                        ),
                    )

                conn.execute("COMMIT;")
                return 200, response_model
            except DomainError:
                raise
            except Exception:
                if conn.in_transaction:
                    conn.execute("ROLLBACK;")
                raise
        finally:
            conn.close()
