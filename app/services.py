"""Core business services: price checking, dashboard KPIs, and realistic demo seeding."""

from __future__ import annotations

import logging
from datetime import timedelta
from decimal import Decimal

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.models import NotificationLog, PriceHistory, Product, utcnow
from app.notifier import build_alert_message, notify_price_drop
from app.schemas import CheckResultOut, DashboardStatsOut
from app.scraper import fetch_price

logger = logging.getLogger(__name__)

_QUANT = Decimal("0.01")


def check_product_price(db: Session, product: Product) -> CheckResultOut:
    """Fetch latest price for a single product, update history, and trigger alerts."""
    old_price = product.current_price
    now = utcnow()

    try:
        scraped = fetch_price(product.url, css_selector=product.css_selector)
    except Exception as exc:
        logger.warning(
            "Price check failed for product %s (%s): %s",
            product.id,
            product.name,
            exc,
        )
        product.last_checked_at = now
        db.commit()
        return CheckResultOut(
            product_id=product.id,
            product_name=product.name,
            success=False,
            old_price=old_price,
            new_price=None,
            target_price=product.target_price,
            alert_triggered=False,
            error=str(exc),
            checked_at=now,
        )

    history = PriceHistory(
        product_id=product.id,
        price=scraped.price,
        currency=scraped.currency or product.currency,
        in_stock=scraped.in_stock,
        checked_at=now,
    )
    db.add(history)

    product.current_price = scraped.price
    product.lowest_price = (
        min(product.lowest_price, scraped.price)
        if product.lowest_price is not None
        else scraped.price
    )
    product.highest_price = (
        max(product.highest_price, scraped.price)
        if product.highest_price is not None
        else scraped.price
    )
    product.last_checked_at = now

    db.commit()
    db.refresh(product)

    logs = notify_price_drop(db, product, old_price, scraped.price)
    alert_triggered = any(log.status in ("sent", "simulated") for log in logs)

    return CheckResultOut(
        product_id=product.id,
        product_name=product.name,
        success=True,
        old_price=old_price,
        new_price=scraped.price,
        target_price=product.target_price,
        alert_triggered=alert_triggered,
        error=None,
        checked_at=now,
    )


def check_all_active_products(db: Session) -> list[CheckResultOut]:
    """Run price checks for every active monitored product."""
    products = list(
        db.scalars(
            select(Product)
            .where(Product.is_active.is_(True))
            .order_by(Product.id.asc())
        ).all()
    )
    return [check_product_price(db, product) for product in products]


def get_dashboard_stats(db: Session) -> DashboardStatsOut:
    """Compute aggregated KPI metrics for the dashboard."""
    products = list(db.scalars(select(Product)).all())
    total_products = len(products)
    active_products = sum(1 for p in products if p.is_active)
    below_target_count = sum(1 for p in products if p.is_below_target)

    total_checks = int(db.scalar(select(func.count(PriceHistory.id))) or 0)
    total_notifications = int(db.scalar(select(func.count(NotificationLog.id))) or 0)

    potential_savings = Decimal("0.00")
    for product in products:
        if product.current_price is None:
            continue
        if (
            product.highest_price is not None
            and product.highest_price > product.current_price
        ):
            potential_savings += product.highest_price - product.current_price
        elif product.current_price < product.target_price:
            potential_savings += product.target_price - product.current_price

    return DashboardStatsOut(
        total_products=total_products,
        active_products=active_products,
        below_target_count=below_target_count,
        total_checks=total_checks,
        total_notifications=total_notifications,
        potential_savings=potential_savings.quantize(_QUANT),
    )


_SAMPLE_PRODUCTS = [
    {
        "name": "Sony WH-1000XM5 (Czarne)",
        "url": "mock://x-kom/sony-wh-1000xm5/1249.00?vary=true",
        "store_name": "x-kom.pl",
        "target_price": Decimal("1300.00"),
        "currency": "PLN",
        "is_active": True,
        "daily_prices": [
            "1599.00", "1589.00", "1579.00", "1549.00", "1549.00",
            "1499.00", "1479.00", "1449.00", "1399.00", "1399.00",
            "1349.00", "1329.00", "1289.00", "1249.00",
        ],
    },
    {
        "name": "NVIDIA GeForce RTX 4070 SUPER 12GB",
        "url": "mock://morele/rtx-4070-super/2749.00?vary=true",
        "store_name": "Morele.net",
        "target_price": Decimal("2650.00"),
        "currency": "PLN",
        "is_active": True,
        "daily_prices": [
            "2949.00", "2929.00", "2899.00", "2899.00", "2879.00",
            "2849.00", "2859.00", "2829.00", "2799.00", "2819.00",
            "2789.00", "2769.00", "2759.00", "2749.00",
        ],
    },
    {
        "name": 'Apple MacBook Air 13" M3 16GB/512GB',
        "url": "mock://mediaexpert/macbook-air-m3/5299.00?vary=true",
        "store_name": "Media Expert",
        "target_price": Decimal("5400.00"),
        "currency": "PLN",
        "is_active": True,
        "daily_prices": [
            "5899.00", "5899.00", "5799.00", "5749.00", "5699.00",
            "5699.00", "5599.00", "5549.00", "5499.00", "5449.00",
            "5429.00", "5399.00", "5349.00", "5299.00",
        ],
    },
    {
        "name": 'Samsung Odyssey G5 34" UWQHD 165Hz',
        "url": "mock://euro/samsung-odyssey-g5-34/1599.00?vary=true",
        "store_name": "RTV Euro AGD",
        "target_price": Decimal("1500.00"),
        "currency": "PLN",
        "is_active": True,
        "daily_prices": [
            "1749.00", "1749.00", "1719.00", "1699.00", "1689.00",
            "1669.00", "1679.00", "1649.00", "1639.00", "1629.00",
            "1619.00", "1609.00", "1599.00", "1599.00",
        ],
    },
    {
        "name": "Logitech MX Master 3S Grafitowa",
        "url": "mock://allegro/logitech-mx-master-3s/359.00?vary=true",
        "store_name": "Allegro",
        "target_price": Decimal("380.00"),
        "currency": "PLN",
        "is_active": True,
        "daily_prices": [
            "449.00", "439.00", "429.00", "429.00", "419.00",
            "415.00", "409.00", "399.00", "395.00", "389.00",
            "385.00", "379.00", "369.00", "359.00",
        ],
    },
    {
        "name": "PlayStation 5 Slim Digital Edition 1TB",
        "url": "mock://mediamarkt/ps5-slim-digital/1949.00?vary=true",
        "store_name": "Media Markt",
        "target_price": Decimal("1850.00"),
        "currency": "PLN",
        "is_active": False,
        "daily_prices": [
            "2099.00", "2099.00", "2079.00", "2049.00", "2049.00",
            "2029.00", "1999.00", "1999.00", "1989.00", "1979.00",
            "1969.00", "1959.00", "1949.00", "1949.00",
        ],
    },
]


def seed_sample_data(db: Session, force: bool = False) -> int:
    """Populate database with 6 Polish e-commerce products and 14 days of history.

    Returns the number of seeded products (0 if data already exists and force=False).
    """
    existing_count = int(db.scalar(select(func.count(Product.id))) or 0)
    if existing_count > 0 and not force:
        return 0

    if force and existing_count > 0:
        existing_products = list(db.scalars(select(Product)).all())
        for item in existing_products:
            db.delete(item)
        db.commit()

    now = utcnow()
    created_products: list[Product] = []

    for spec in _SAMPLE_PRODUCTS:
        prices = [Decimal(p) for p in spec["daily_prices"]]
        current = prices[-1]
        lowest = min(prices)
        highest = max(prices)

        product = Product(
            name=spec["name"],
            url=spec["url"],
            store_name=spec["store_name"],
            css_selector=None,
            target_price=spec["target_price"],
            currency=spec["currency"],
            current_price=current,
            lowest_price=lowest,
            highest_price=highest,
            is_active=spec["is_active"],
            last_checked_at=now - timedelta(minutes=15),
            created_at=now - timedelta(days=14),
            updated_at=now - timedelta(minutes=15),
        )
        db.add(product)
        db.flush()  # Populate product.id

        total_days = len(prices)
        for idx, price_val in enumerate(prices):
            days_ago = total_days - 1 - idx
            checked_at = now - timedelta(days=days_ago, minutes=15)
            db.add(
                PriceHistory(
                    product_id=product.id,
                    price=price_val,
                    currency=product.currency,
                    in_stock=True,
                    checked_at=checked_at,
                )
            )

        if current <= product.target_price:
            prev_price = prices[-2]
            channel = "discord" if product.store_name == "x-kom.pl" else "console"
            status = "sent" if channel == "discord" else "simulated"
            db.add(
                NotificationLog(
                    product_id=product.id,
                    old_price=prev_price,
                    new_price=current,
                    target_price=product.target_price,
                    channel=channel,
                    status=status,
                    message=build_alert_message(product, prev_price, current),
                    sent_at=now - timedelta(hours=2),
                )
            )

        created_products.append(product)

    db.commit()
    return len(created_products)
