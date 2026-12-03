"""Pydantic v2 request and response schemas for the Price Monitor API."""

from datetime import datetime
from decimal import Decimal
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, computed_field, field_validator

from app.scraper import validate_product_url


class ProductCreate(BaseModel):
    """Payload for creating a monitored product."""

    name: str = Field(..., min_length=1, max_length=255)
    url: str = Field(..., min_length=1, max_length=2048)
    store_name: str = Field(..., min_length=1, max_length=120)
    category: str = Field(default="Elektronika", min_length=1, max_length=64)
    target_price: Decimal = Field(..., gt=0, max_digits=10, decimal_places=2)
    currency: str = Field(default="PLN", min_length=1, max_length=10)
    css_selector: str | None = Field(default=None, max_length=255)
    is_active: bool = True

    @field_validator("name", "store_name", "category")
    @classmethod
    def _strip_required_text(cls, value: str) -> str:
        cleaned = value.strip()
        if not cleaned:
            raise ValueError("Field cannot be blank")
        return cleaned

    @field_validator("url")
    @classmethod
    def _validate_url(cls, value: str) -> str:
        return validate_product_url(value)

    @field_validator("currency")
    @classmethod
    def _normalize_currency(cls, value: str) -> str:
        cleaned = value.strip().upper()
        if not cleaned:
            return "PLN"
        return cleaned

    @field_validator("css_selector")
    @classmethod
    def _normalize_selector(cls, value: str | None) -> str | None:
        if value is None:
            return None
        cleaned = value.strip()
        return cleaned or None


class ProductUpdate(BaseModel):
    """Payload for partially updating a monitored product."""

    name: str | None = Field(default=None, min_length=1, max_length=255)
    url: str | None = Field(default=None, min_length=1, max_length=2048)
    store_name: str | None = Field(default=None, min_length=1, max_length=120)
    category: str | None = Field(default=None, min_length=1, max_length=64)
    target_price: Decimal | None = Field(
        default=None, gt=0, max_digits=10, decimal_places=2
    )
    currency: str | None = Field(default=None, min_length=1, max_length=10)
    css_selector: str | None = Field(default=None, max_length=255)
    is_active: bool | None = None

    @field_validator("name", "store_name", "category")
    @classmethod
    def _strip_optional_text(cls, value: str | None) -> str | None:
        if value is None:
            return None
        cleaned = value.strip()
        if not cleaned:
            raise ValueError("Field cannot be blank")
        return cleaned

    @field_validator("url")
    @classmethod
    def _validate_url(cls, value: str | None) -> str | None:
        if value is None:
            return None
        return validate_product_url(value)

    @field_validator("currency")
    @classmethod
    def _normalize_currency(cls, value: str | None) -> str | None:
        if value is None:
            return None
        cleaned = value.strip().upper()
        return cleaned or None

    @field_validator("css_selector")
    @classmethod
    def _normalize_selector(cls, value: str | None) -> str | None:
        if value is None:
            return None
        cleaned = value.strip()
        return cleaned or None


class ProductOut(BaseModel):
    """Serialized representation of a monitored product."""

    model_config = ConfigDict(from_attributes=True)

    id: int
    name: str
    url: str
    store_name: str
    category: str = "Elektronika"
    css_selector: str | None = None
    target_price: Decimal
    currency: str
    current_price: Decimal | None = None
    lowest_price: Decimal | None = None
    highest_price: Decimal | None = None
    is_active: bool
    last_checked_at: datetime | None = None
    created_at: datetime
    updated_at: datetime

    @computed_field
    @property
    def is_below_target(self) -> bool:
        """True when current price is known and at or below target threshold."""
        return (
            self.current_price is not None
            and self.current_price <= self.target_price
        )


class PriceHistoryOut(BaseModel):
    """Serialized historical price record."""

    model_config = ConfigDict(from_attributes=True)

    id: int
    product_id: int
    price: Decimal
    currency: str
    in_stock: bool
    checked_at: datetime


class NotificationLogOut(BaseModel):
    """Serialized alert notification log record."""

    model_config = ConfigDict(from_attributes=True)

    id: int
    product_id: int
    product_name: str | None = None
    old_price: Decimal | None = None
    new_price: Decimal
    target_price: Decimal
    channel: str
    status: str
    message: str
    sent_at: datetime


class ProductDetailOut(ProductOut):
    """Product details including price history and alert notification logs."""

    price_history: list[PriceHistoryOut] = Field(default_factory=list)
    notifications: list[NotificationLogOut] = Field(default_factory=list)


class DashboardStatsOut(BaseModel):
    """Aggregated KPI metrics for the monitoring dashboard."""

    total_products: int
    active_products: int
    below_target_count: int
    total_checks: int
    total_notifications: int
    potential_savings: Decimal


class CheckResultOut(BaseModel):
    """Result of executing a price check on a single product."""

    product_id: int
    product_name: str
    success: bool
    old_price: Decimal | None = None
    new_price: Decimal | None = None
    target_price: Decimal
    alert_triggered: bool = False
    error: str | None = None
    checked_at: datetime


class PriceAnalyticsOut(BaseModel):
    """Computed price trend, deal score, and purchase recommendation for a product."""

    product_id: int
    product_name: str
    data_points: int
    current_price: Decimal | None = None
    target_price: Decimal
    min_price: Decimal | None = None
    max_price: Decimal | None = None
    avg_price: Decimal | None = None
    median_price: Decimal | None = None
    price_change_pct: float | None = None
    last_delta_pct: float | None = None
    distance_to_target_pct: float | None = None
    trend: Literal["falling", "rising", "stable"]
    deal_score: int = Field(..., ge=0, le=100)
    recommendation: Literal["buy_now", "good_price", "wait"]
    recommendation_label: str


class StoreSummaryOut(BaseModel):
    """Per-store aggregated metrics for analytics comparison."""

    store_name: str
    product_count: int
    active_count: int
    below_target_count: int
    avg_deal_score: float
    potential_savings: Decimal


class AnalyticsOverviewOut(BaseModel):
    """Cross-catalog analytics overview with store breakdown, categories, and top deals."""

    stores: list[StoreSummaryOut]
    categories: list[str]
    top_deals: list[ProductOut]
    avg_deal_score: float


class ProductImportItem(ProductCreate):
    """Single product entry for bulk JSON import (inherits SSRF URL validation)."""


class ProductImportResultOut(BaseModel):
    """Summary of a bulk product import operation."""

    imported: int
    skipped: int
    errors: list[str] = Field(default_factory=list)
