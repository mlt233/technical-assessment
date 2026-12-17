"""API tests for Variant PDP: success, validation, idempotency, errors, and stock race."""

from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
import threading
from typing import Tuple

from fastapi.testclient import TestClient
import pytest

from app.main import create_app
from app.store import DEFAULT_PRODUCT_ID


@pytest.fixture()
def client(tmp_path: Path) -> TestClient:
    app = create_app(db_path=tmp_path / "test_pdp.db")
    with TestClient(app, raise_server_exceptions=False) as test_client:
        yield test_client


def test_get_product_and_assets_seeded(client: TestClient) -> None:
    resp = client.get(f"/api/products/{DEFAULT_PRODUCT_ID}")
    assert resp.status_code == 200
    data = resp.json()

    assert data["id"] == DEFAULT_PRODUCT_ID
    assert len(data["options"]) >= 2
    assert len(data["skus"]) >= 6

    skus_by_id = {sku["id"]: sku for sku in data["skus"]}
    assert skus_by_id["SKU-OBS-L"]["available_quantity"] == 0  # out-of-stock SKU
    assert skus_by_id["SKU-OBS-M"]["available_quantity"] == 1  # last-unit SKU

    # Sand / L is an unavailable combination (not in SKU list)
    combos = {(sku["options"]["colour"], sku["options"]["size"]) for sku in data["skus"]}
    assert ("Sand", "L") not in combos

    # Verify SVG asset endpoint serves valid image for a SKU and default
    svg_resp = client.get(skus_by_id["SKU-OBS-S"]["image_url"])
    assert svg_resp.status_code == 200
    assert svg_resp.headers["content-type"].startswith("image/svg+xml")
    assert "<svg" in svg_resp.text


def test_add_to_cart_success_and_ignores_client_price_and_stock(client: TestClient) -> None:
    # Client attempts to spoof price_cents and available_quantity
    resp = client.post(
        "/api/cart/items",
        headers={"Idempotency-Key": "req-success-1"},
        json={
            "sku_id": "SKU-OBS-S",
            "quantity": 2,
            "price_cents": 1,
            "available_quantity": 999,
        },
    )
    assert resp.status_code == 200
    body = resp.json()
    assert body["added_sku_id"] == "SKU-OBS-S"
    assert body["added_quantity"] == 2
    assert body["sku_available_quantity"] == 2  # seeded 4 -> 2
    assert body["idempotent_replay"] is False
    assert body["cart"]["total_item_count"] == 2
    assert body["cart"]["subtotal_cents"] == 2 * 18900  # authoritative server price
    assert body["cart"]["items"][0]["unit_price_cents"] == 18900

    cart_resp = client.get("/api/cart")
    assert cart_resp.status_code == 200
    assert cart_resp.json()["total_item_count"] == 2
    assert cart_resp.json()["subtotal_cents"] == 37800


def test_validation_and_structured_error_responses(client: TestClient) -> None:
    # Unknown product -> 404 structured error
    r_prod = client.get("/api/products/does-not-exist")
    assert r_prod.status_code == 404
    assert r_prod.json()["error"]["code"] == "PRODUCT_NOT_FOUND"

    # Unknown SKU -> 404 structured error
    r_sku = client.post(
        "/api/cart/items",
        headers={"Idempotency-Key": "req-unknown-sku"},
        json={"sku_id": "SKU-NOPE", "quantity": 1},
    )
    assert r_sku.status_code == 404
    assert r_sku.json()["error"]["code"] == "SKU_NOT_FOUND"

    # Invalid quantities (0, negative, boolean, non-int) -> 422 structured error
    for bad_qty in (0, -3, True, "two"):
        r_bad = client.post(
            "/api/cart/items",
            json={"sku_id": "SKU-OBS-S", "quantity": bad_qty},
        )
        assert r_bad.status_code == 422
        assert r_bad.json()["error"]["code"] == "VALIDATION_ERROR"

    # Invalid Idempotency-Key (blank or >128 chars) -> 400 structured error
    for bad_key in ("   ", "x" * 129):
        r_key = client.post(
            "/api/cart/items",
            headers={"Idempotency-Key": bad_key},
            json={"sku_id": "SKU-OBS-S", "quantity": 1},
        )
        assert r_key.status_code == 400
        assert r_key.json()["error"]["code"] == "INVALID_IDEMPOTENCY_KEY"

    # Out-of-stock SKU -> 409 INSUFFICIENT_STOCK with authoritative available_quantity
    r_oos = client.post(
        "/api/cart/items",
        headers={"Idempotency-Key": "req-oos"},
        json={"sku_id": "SKU-OBS-L", "quantity": 1, "available_quantity": 50},
    )
    assert r_oos.status_code == 409
    err = r_oos.json()["error"]
    assert err["code"] == "INSUFFICIENT_STOCK"
    assert err["details"]["available_quantity"] == 0

    # Exceeding available stock -> 409 with current stock
    r_over = client.post(
        "/api/cart/items",
        headers={"Idempotency-Key": "req-over"},
        json={"sku_id": "SKU-OBS-M", "quantity": 2},
    )
    assert r_over.status_code == 409
    assert r_over.json()["error"]["details"]["available_quantity"] == 1


def test_unexpected_server_error_is_structured(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    def boom(*_args: object, **_kwargs: object) -> object:
        raise RuntimeError("simulated database failure")

    monkeypatch.setattr(client.app.state.store, "get_cart", boom)
    resp = client.get("/api/cart")
    assert resp.status_code == 500
    body = resp.json()
    assert body["error"]["code"] == "INTERNAL_SERVER_ERROR"
    assert "simulated database failure" not in body["error"]["message"]


def test_idempotency_replay_and_payload_conflict(client: TestClient) -> None:
    key = "idem-order-key-001"
    first = client.post(
        "/api/cart/items",
        headers={"Idempotency-Key": key},
        json={"sku_id": "SKU-SAG-S", "quantity": 2},
    )
    assert first.status_code == 200
    assert first.json()["sku_available_quantity"] == 1  # seeded 3 -> 1
    assert first.json()["idempotent_replay"] is False

    # Repeat exact same key + payload -> must NOT add twice or decrement stock again
    second = client.post(
        "/api/cart/items",
        headers={"Idempotency-Key": key},
        json={"sku_id": "SKU-SAG-S", "quantity": 2},
    )
    assert second.status_code == 200
    assert second.headers.get("Idempotency-Replayed") == "true"
    assert second.json()["idempotent_replay"] is True
    assert second.json()["cart"]["total_item_count"] == 2
    assert second.json()["sku_available_quantity"] == 1

    # Reusing same key with different payload -> 409 IDEMPOTENCY_CONFLICT
    conflict = client.post(
        "/api/cart/items",
        headers={"Idempotency-Key": key},
        json={"sku_id": "SKU-SAG-S", "quantity": 1},
    )
    assert conflict.status_code == 409
    assert conflict.json()["error"]["code"] == "IDEMPOTENCY_CONFLICT"

    # Confirm final cart and stock untouched by replay and conflict
    cart = client.get("/api/cart").json()
    assert cart["total_item_count"] == 2


def test_concurrent_last_unit_stock_race_prevents_overselling(tmp_path: Path) -> None:
    """Two concurrent requests with different keys racing for the final unit of SKU-OBS-M."""
    app = create_app(db_path=tmp_path / "race_last_unit.db")
    barrier = threading.Barrier(2)

    def attempt(worker_idx: int) -> Tuple[int, dict]:
        with TestClient(app) as local_client:
            barrier.wait()
            resp = local_client.post(
                "/api/cart/items",
                headers={"Idempotency-Key": f"race-key-{worker_idx}"},
                json={"sku_id": "SKU-OBS-M", "quantity": 1},
            )
            return resp.status_code, resp.json()

    with ThreadPoolExecutor(max_workers=2) as pool:
        results = list(pool.map(attempt, [0, 1]))

    statuses = sorted(status for status, _ in results)
    assert statuses == [200, 409], f"Expected one 200 and one 409, got {results}"

    failed_body = next(body for status, body in results if status == 409)
    assert failed_body["error"]["code"] == "INSUFFICIENT_STOCK"
    assert failed_body["error"]["details"]["available_quantity"] == 0

    with TestClient(app) as verify_client:
        cart = verify_client.get("/api/cart").json()
        assert cart["total_item_count"] == 1
        product = verify_client.get(f"/api/products/{DEFAULT_PRODUCT_ID}").json()
        sku_obs_m = next(s for s in product["skus"] if s["id"] == "SKU-OBS-M")
        assert sku_obs_m["available_quantity"] == 0


def test_concurrent_same_idempotency_key_on_last_unit_succeeds_once(tmp_path: Path) -> None:
    """Two concurrent retries sharing the SAME Idempotency-Key for the final unit."""
    app = create_app(db_path=tmp_path / "race_same_key.db")
    barrier = threading.Barrier(2)

    def attempt(_idx: int) -> Tuple[int, dict]:
        with TestClient(app) as local_client:
            barrier.wait()
            resp = local_client.post(
                "/api/cart/items",
                headers={"Idempotency-Key": "shared-retry-key"},
                json={"sku_id": "SKU-OBS-M", "quantity": 1},
            )
            return resp.status_code, resp.json()

    with ThreadPoolExecutor(max_workers=2) as pool:
        results = list(pool.map(attempt, [0, 1]))

    assert [status for status, _ in results] == [200, 200]
    replay_flags = sorted(body["idempotent_replay"] for _, body in results)
    assert replay_flags == [False, True]

    with TestClient(app) as verify_client:
        assert verify_client.get("/api/cart").json()["total_item_count"] == 1


def test_high_contention_eight_threads_two_units(tmp_path: Path) -> None:
    """Eight concurrent callers racing for 2 available units of SKU-SAG-L."""
    app = create_app(db_path=tmp_path / "race_eight.db")
    barrier = threading.Barrier(8)

    def attempt(idx: int) -> int:
        with TestClient(app) as local_client:
            barrier.wait()
            resp = local_client.post(
                "/api/cart/items",
                headers={"Idempotency-Key": f"burst-{idx}"},
                json={"sku_id": "SKU-SAG-L", "quantity": 1},
            )
            return resp.status_code

    with ThreadPoolExecutor(max_workers=8) as pool:
        statuses = list(pool.map(attempt, range(8)))

    assert statuses.count(200) == 2
    assert statuses.count(409) == 6

    with TestClient(app) as verify_client:
        assert verify_client.get("/api/cart").json()["total_item_count"] == 2
        product = verify_client.get(f"/api/products/{DEFAULT_PRODUCT_ID}").json()
        sku = next(s for s in product["skus"] if s["id"] == "SKU-SAG-L")
        assert sku["available_quantity"] == 0
