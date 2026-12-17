"""FastAPI application for the Variant PDP backend."""

from __future__ import annotations

import logging
import os
from pathlib import Path
from typing import Optional

from fastapi import FastAPI, Header, Request, Response
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from starlette.exceptions import HTTPException as StarletteHTTPException

from app.assets import render_product_default_svg, render_sku_svg
from app.schemas import (
    AddToCartRequest,
    AddToCartResponse,
    CartOut,
    ErrorDetail,
    ErrorResponse,
    ProductOut,
)
from app.store import DomainError, SQLiteStore

logger = logging.getLogger("variant_pdp")

DEFAULT_DB_PATH = Path(__file__).resolve().parent.parent / "data" / "pdp.db"


def _validate_idempotency_key(raw_key: Optional[str]) -> Optional[str]:
    if raw_key is None:
        return None
    cleaned = raw_key.strip()
    if not cleaned or len(cleaned) > 128 or not cleaned.isascii() or not cleaned.isprintable():
        raise DomainError(
            status_code=400,
            code="INVALID_IDEMPOTENCY_KEY",
            message="Idempotency-Key must be a non-empty printable ASCII string (max 128 chars).",
        )
    return cleaned


def create_app(db_path: Optional[Path] = None) -> FastAPI:
    """Create a FastAPI app bound to the specified SQLite database path."""
    resolved_db = db_path or Path(os.environ.get("PDP_DB_PATH", str(DEFAULT_DB_PATH)))
    store = SQLiteStore(resolved_db)

    app = FastAPI(
        title="Variant PDP API",
        version="1.0.0",
        description="Product detail, variant inventory, and idempotent cart API.",
    )
    app.state.store = store

    # Allow local Vite dev server origins without wildcard credentials risk.
    app.add_middleware(
        CORSMiddleware,
        allow_origins=[
            "http://localhost:5173",
            "http://127.0.0.1:5173",
            "http://localhost:4173",
            "http://127.0.0.1:4173",
        ],
        allow_credentials=False,
        allow_methods=["GET", "POST", "OPTIONS"],
        allow_headers=["Content-Type", "Idempotency-Key"],
        expose_headers=["Idempotency-Replayed"],
    )

    @app.exception_handler(DomainError)
    async def handle_domain_error(_request: Request, exc: DomainError) -> JSONResponse:
        body = ErrorResponse(
            error=ErrorDetail(
                code=exc.code,
                message=exc.message,
                details=exc.details,
            )
        )
        return JSONResponse(status_code=exc.status_code, content=body.model_dump())

    @app.exception_handler(RequestValidationError)
    async def handle_validation_error(
        _request: Request, exc: RequestValidationError
    ) -> JSONResponse:
        issues = [
            {
                "field": ".".join(str(part) for part in err.get("loc", ())),
                "message": err.get("msg", "Invalid value"),
            }
            for err in exc.errors()
        ]
        body = ErrorResponse(
            error=ErrorDetail(
                code="VALIDATION_ERROR",
                message="Request validation failed.",
                details={"issues": issues},
            )
        )
        return JSONResponse(status_code=422, content=body.model_dump())

    @app.exception_handler(StarletteHTTPException)
    async def handle_http_error(
        _request: Request, exc: StarletteHTTPException
    ) -> JSONResponse:
        body = ErrorResponse(
            error=ErrorDetail(
                code=f"HTTP_{exc.status_code}",
                message=str(exc.detail),
            )
        )
        return JSONResponse(status_code=exc.status_code, content=body.model_dump())

    @app.exception_handler(Exception)
    async def handle_unexpected_error(
        _request: Request, exc: Exception
    ) -> JSONResponse:
        logger.exception("Unhandled server error: %s", exc)
        body = ErrorResponse(
            error=ErrorDetail(
                code="INTERNAL_SERVER_ERROR",
                message="An unexpected error occurred while processing the request.",
            )
        )
        return JSONResponse(status_code=500, content=body.model_dump())

    @app.get("/api/health")
    def healthcheck() -> dict[str, str]:
        return {"status": "ok"}

    @app.get("/api/assets/{asset_name}")
    def get_asset(asset_name: str) -> Response:
        if asset_name == "default.svg":
            return Response(
                content=render_product_default_svg(),
                media_type="image/svg+xml",
                headers={"Cache-Control": "no-cache"},
            )
        if not asset_name.endswith(".svg"):
            raise DomainError(
                status_code=404,
                code="ASSET_NOT_FOUND",
                message="Requested asset was not found.",
            )
        sku_id = asset_name[:-4]
        meta = app.state.store.get_sku_asset_meta(sku_id)
        if meta is None:
            raise DomainError(
                status_code=404,
                code="ASSET_NOT_FOUND",
                message="Requested asset was not found.",
            )
        colour, size = meta
        return Response(
            content=render_sku_svg(colour, size, sku_id),
            media_type="image/svg+xml",
            headers={"Cache-Control": "no-cache"},
        )

    @app.get(
        "/api/products/{product_id}",
        response_model=ProductOut,
        responses={404: {"model": ErrorResponse}},
    )
    def get_product(product_id: str) -> ProductOut:
        return app.state.store.get_product(product_id)

    @app.post(
        "/api/cart/items",
        response_model=AddToCartResponse,
        responses={
            400: {"model": ErrorResponse},
            404: {"model": ErrorResponse},
            409: {"model": ErrorResponse},
            422: {"model": ErrorResponse},
            500: {"model": ErrorResponse},
        },
    )
    def add_cart_item(
        payload: AddToCartRequest,
        response: Response,
        idempotency_key: Optional[str] = Header(default=None, alias="Idempotency-Key"),
    ) -> AddToCartResponse:
        validated_key = _validate_idempotency_key(idempotency_key)
        status_code, result = app.state.store.add_to_cart(
            sku_id=payload.sku_id,
            quantity=payload.quantity,
            idempotency_key=validated_key,
        )
        response.status_code = status_code
        if result.idempotent_replay:
            response.headers["Idempotency-Replayed"] = "true"
        return result

    @app.get("/api/cart", response_model=CartOut)
    def get_cart() -> CartOut:
        return app.state.store.get_cart()

    return app


app = create_app()
