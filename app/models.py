"""SQLAlchemy 2.0 ORM models for products, price history, and notification logs."""

from datetime import datetime, timezone
from decimal import Decimal

from sqlalchemy import (
    Boolean,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    Numeric,
    String,
    Text,
    inspect,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.database import Base


def utcnow() -> datetime:
    """Return current timezone-aware UTC datetime."""
    return datetime.now(timezone.utc)


class Product(Base):
    """Monitored e-commerce product with target alert threshold."""

    __tablename__ = "products"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, index=True)
    name: Mapped[str] = mapped_column(String(255), nullable=False)
    url: Mapped[str] = mapped_column(String(2048), nullable=False)
    store_name: Mapped[str] = mapped_column(String(120), nullable=False, index=True)
    category: Mapped[str] = mapped_column(
        String(64),
        nullable=False,
        default="Elektronika",
        server_default="Elektronika",
        index=True,
    )
    css_selector: Mapped[str | None] = mapped_column(String(255), nullable=True)

    target_price: Mapped[Decimal] = mapped_column(Numeric(10, 2), nullable=False)
    currency: Mapped[str] = mapped_column(String(10), nullable=False, default="PLN")

    current_price: Mapped[Decimal | None] = mapped_column(
        Numeric(10, 2), nullable=True
    )
    lowest_price: Mapped[Decimal | None] = mapped_column(
        Numeric(10, 2), nullable=True
    )
    highest_price: Mapped[Decimal | None] = mapped_column(
        Numeric(10, 2), nullable=True
    )

    is_active: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=True, index=True
    )
    last_checked_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utcnow
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utcnow, onupdate=utcnow
    )

    price_history: Mapped[list["PriceHistory"]] = relationship(
        "PriceHistory",
        back_populates="product",
        cascade="all, delete-orphan",
        order_by="PriceHistory.checked_at.asc()",
    )
    notifications: Mapped[list["NotificationLog"]] = relationship(
        "NotificationLog",
        back_populates="product",
        cascade="all, delete-orphan",
        order_by="NotificationLog.sent_at.desc()",
    )

    @property
    def is_below_target(self) -> bool:
        """Return True if current price is known and at or below target price."""
        return (
            self.current_price is not None
            and self.current_price <= self.target_price
        )

    def __repr__(self) -> str:
        return (
            f"<Product id={self.id} name={self.name!r} "
            f"current={self.current_price} target={self.target_price}>"
        )


class PriceHistory(Base):
    """Historical price observation for a monitored product."""

    __tablename__ = "price_history"
    __table_args__ = (
        Index("ix_price_history_product_checked", "product_id", "checked_at"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, index=True)
    product_id: Mapped[int] = mapped_column(
        Integer,
        ForeignKey("products.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    price: Mapped[Decimal] = mapped_column(Numeric(10, 2), nullable=False)
    currency: Mapped[str] = mapped_column(String(10), nullable=False, default="PLN")
    in_stock: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    checked_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utcnow, index=True
    )

    product: Mapped["Product"] = relationship(
        "Product", back_populates="price_history"
    )

    def __repr__(self) -> str:
        return (
            f"<PriceHistory id={self.id} product_id={self.product_id} "
            f"price={self.price} {self.currency}>"
        )


class NotificationLog(Base):
    """Audit log of price-drop alert dispatches and cooldown tracking."""

    __tablename__ = "notification_logs"
    __table_args__ = (
        Index("ix_notification_logs_product_sent", "product_id", "sent_at"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, index=True)
    product_id: Mapped[int] = mapped_column(
        Integer,
        ForeignKey("products.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    old_price: Mapped[Decimal | None] = mapped_column(Numeric(10, 2), nullable=True)
    new_price: Mapped[Decimal] = mapped_column(Numeric(10, 2), nullable=False)
    target_price: Mapped[Decimal] = mapped_column(Numeric(10, 2), nullable=False)
    channel: Mapped[str] = mapped_column(String(32), nullable=False)
    status: Mapped[str] = mapped_column(String(32), nullable=False)
    message: Mapped[str] = mapped_column(Text, nullable=False)
    sent_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utcnow, index=True
    )

    product: Mapped["Product"] = relationship(
        "Product", back_populates="notifications"
    )

    @property
    def product_name(self) -> str | None:
        """Return related product name when loaded (safe on detached instances)."""
        state = inspect(self)
        if "product" in state.unloaded and state.detached:
            return None
        return self.product.name if self.product is not None else None

    def __repr__(self) -> str:
        return (
            f"<NotificationLog id={self.id} product_id={self.product_id} "
            f"channel={self.channel!r} status={self.status!r}>"
        )
