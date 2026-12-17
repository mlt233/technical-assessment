"""Pydantic request/response schemas and structured error models."""

from __future__ import annotations

from typing import Any, Dict, List, Optional
from pydantic import BaseModel, Field, field_validator


class ErrorDetail(BaseModel):
    code: str
    message: str
    details: Optional[Dict[str, Any]] = None


class ErrorResponse(BaseModel):
    error: ErrorDetail


class OptionDimension(BaseModel):
    name: str
    label: str
    values: List[str]


class SKUOut(BaseModel):
    id: str
    price_cents: int
    currency: str
    available_quantity: int
    image_url: str
    options: Dict[str, str]


class ProductOut(BaseModel):
    id: str
    name: str
    subtitle: str
    description: str
    default_image_url: str
    options: List[OptionDimension]
    skus: List[SKUOut]


class AddToCartRequest(BaseModel):
    sku_id: str = Field(..., min_length=1, max_length=64)
    quantity: int = Field(..., ge=1, le=100)

    @field_validator("sku_id")
    @classmethod
    def validate_sku_id(cls, value: str) -> str:
        cleaned = value.strip()
        if not cleaned:
            raise ValueError("sku_id must not be empty")
        return cleaned

    @field_validator("quantity", mode="before")
    @classmethod
    def reject_bool_quantity(cls, value: Any) -> Any:
        # Python treats bool as a subclass of int; reject true/false explicitly.
        if isinstance(value, bool):
            raise ValueError("quantity must be an integer, not a boolean")
        return value


class CartItemOut(BaseModel):
    sku_id: str
    product_id: str
    product_name: str
    options: Dict[str, str]
    unit_price_cents: int
    currency: str
    quantity: int
    line_total_cents: int
    image_url: str


class CartOut(BaseModel):
    items: List[CartItemOut]
    total_item_count: int
    subtotal_cents: int
    currency: str


class AddToCartResponse(BaseModel):
    cart: CartOut
    added_sku_id: str
    added_quantity: int
    sku_available_quantity: int
    idempotent_replay: bool = False
