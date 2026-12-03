"""Core business services: price checking, analytics, import/export, and demo seeding."""

from __future__ import annotations

import logging
import statistics
from collections import defaultdict
from datetime import timedelta
from decimal import Decimal, ROUND_HALF_UP
from typing import Any, Literal

from pydantic import ValidationError
from sqlalchemy import func, select
from sqlalchemy.orm import Session, joinedload

from app.models import NotificationLog, PriceHistory, Product, utcnow
from app.notifier import _as_utc, build_alert_message, notify_price_drop
from app.schemas import (
    AnalyticsOverviewOut,
    CheckResultOut,
    DashboardStatsOut,
    PriceAnalyticsOut,
    ProductImportItem,
    ProductImportResultOut,
    ProductOut,
    StoreSummaryOut,
)
from app.scraper import fetch_price

logger = logging.getLogger(__name__)

_QUANT = Decimal("0.01")

_RECOMMENDATION_LABELS: dict[Literal["buy_now", "good_price", "wait"], str] = {
    "buy_now": "Świetna okazja — kup teraz",
    "good_price": "Dobra cena — warto rozważyć",
    "wait": "Poczekaj na spadek ceny",
}


def _product_potential_savings(product: Product) -> Decimal:
    """Compute estimated savings for a single product."""
    if product.current_price is None:
        return Decimal("0.00")
    if (
        product.highest_price is not None
        and product.highest_price > product.current_price
    ):
        return (product.highest_price - product.current_price).quantize(_QUANT)
    if product.current_price < product.target_price:
        return (product.target_price - product.current_price).quantize(_QUANT)
    return Decimal("0.00")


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

    potential_savings = sum(
        (_product_potential_savings(product) for product in products),
        Decimal("0.00"),
    )

    return DashboardStatsOut(
        total_products=total_products,
        active_products=active_products,
        below_target_count=below_target_count,
        total_checks=total_checks,
        total_notifications=total_notifications,
        potential_savings=potential_savings.quantize(_QUANT),
    )


def compute_product_analytics(product: Product) -> PriceAnalyticsOut:
    """Compute price statistics, trend direction, deal score (0-100), and buy advice."""
    sorted_history = sorted(
        product.price_history or [],
        key=lambda entry: _as_utc(entry.checked_at),
    )
    prices = [Decimal(entry.price) for entry in sorted_history]
    data_points = len(prices)

    if prices:
        current_price = (
            Decimal(product.current_price)
            if product.current_price is not None
            else prices[-1]
        ).quantize(_QUANT, rounding=ROUND_HALF_UP)
        min_price = min(prices).quantize(_QUANT, rounding=ROUND_HALF_UP)
        max_price = max(prices).quantize(_QUANT, rounding=ROUND_HALF_UP)
        avg_price = (sum(prices) / Decimal(len(prices))).quantize(
            _QUANT, rounding=ROUND_HALF_UP
        )
        median_price = Decimal(str(statistics.median(prices))).quantize(
            _QUANT, rounding=ROUND_HALF_UP
        )
    elif product.current_price is not None:
        current_price = Decimal(product.current_price).quantize(
            _QUANT, rounding=ROUND_HALF_UP
        )
        min_price = Decimal(product.lowest_price or current_price).quantize(
            _QUANT, rounding=ROUND_HALF_UP
        )
        max_price = Decimal(product.highest_price or current_price).quantize(
            _QUANT, rounding=ROUND_HALF_UP
        )
        avg_price = current_price
        median_price = current_price
    else:
        return PriceAnalyticsOut(
            product_id=product.id,
            product_name=product.name,
            data_points=0,
            current_price=None,
            target_price=Decimal(product.target_price).quantize(_QUANT),
            min_price=None,
            max_price=None,
            avg_price=None,
            median_price=None,
            price_change_pct=None,
            last_delta_pct=None,
            distance_to_target_pct=None,
            trend="stable",
            deal_score=0,
            recommendation="wait",
            recommendation_label=_RECOMMENDATION_LABELS["wait"],
        )

    if data_points >= 2 and prices[0] > 0:
        price_change_pct: float | None = round(
            float((prices[-1] - prices[0]) / prices[0] * 100), 2
        )
    elif data_points == 1:
        price_change_pct = 0.0
    else:
        price_change_pct = None

    if data_points >= 2 and prices[-2] > 0:
        last_delta_pct: float | None = round(
            float((prices[-1] - prices[-2]) / prices[-2] * 100), 2
        )
    elif data_points == 1:
        last_delta_pct = 0.0
    else:
        last_delta_pct = None

    target = Decimal(product.target_price)
    distance_to_target_pct: float | None = (
        round(float((current_price - target) / target * 100), 2)
        if target > 0
        else None
    )

    trend: Literal["falling", "rising", "stable"] = "stable"
    if data_points >= 2:
        recent_window = prices[-7:]
        if recent_window[0] > 0:
            window_change = float(
                (recent_window[-1] - recent_window[0]) / recent_window[0] * 100
            )
            if window_change <= -1.0 or (
                last_delta_pct is not None and last_delta_pct <= -1.5
            ):
                trend = "falling"
            elif window_change >= 1.0 or (
                last_delta_pct is not None and last_delta_pct >= 1.5
            ):
                trend = "rising"

    # Deal score (0..100): target proximity + min/max position + below-average + trend
    score = 45.0

    if target > 0:
        dist_ratio = float((current_price - target) / target)
        if dist_ratio <= 0:
            score += 25.0 + min(10.0, abs(dist_ratio) * 100.0)
        else:
            score += max(-25.0, -dist_ratio * 125.0)

    if max_price > min_price:
        range_pos = float((max_price - current_price) / (max_price - min_price))
        score += (range_pos - 0.5) * 25.0

    if avg_price > 0:
        avg_diff = float((avg_price - current_price) / avg_price)
        score += max(-10.0, min(10.0, avg_diff * 100.0))

    if trend == "falling":
        score += 5.0
    elif trend == "rising":
        score -= 3.0

    deal_score = max(0, min(100, int(round(score))))

    if deal_score >= 75:
        recommendation: Literal["buy_now", "good_price", "wait"] = "buy_now"
    elif deal_score >= 50:
        recommendation = "good_price"
    else:
        recommendation = "wait"

    return PriceAnalyticsOut(
        product_id=product.id,
        product_name=product.name,
        data_points=data_points,
        current_price=current_price,
        target_price=target.quantize(_QUANT),
        min_price=min_price,
        max_price=max_price,
        avg_price=avg_price,
        median_price=median_price,
        price_change_pct=price_change_pct,
        last_delta_pct=last_delta_pct,
        distance_to_target_pct=distance_to_target_pct,
        trend=trend,
        deal_score=deal_score,
        recommendation=recommendation,
        recommendation_label=_RECOMMENDATION_LABELS[recommendation],
    )


def get_analytics_overview(db: Session) -> AnalyticsOverviewOut:
    """Compute store-level summaries, sorted unique categories, and top deals."""
    products = list(
        db.scalars(
            select(Product)
            .options(joinedload(Product.price_history))
            .order_by(Product.id.asc())
        )
        .unique()
        .all()
    )

    analytics_by_id = {
        product.id: compute_product_analytics(product) for product in products
    }

    by_store: dict[str, list[Product]] = defaultdict(list)
    for product in products:
        by_store[product.store_name].append(product)

    stores: list[StoreSummaryOut] = []
    for store_name, store_products in sorted(
        by_store.items(),
        key=lambda item: (-len(item[1]), item[0].lower()),
    ):
        avg_store_score = round(
            sum(analytics_by_id[p.id].deal_score for p in store_products)
            / len(store_products),
            1,
        )
        store_savings = sum(
            (_product_potential_savings(p) for p in store_products),
            Decimal("0.00"),
        ).quantize(_QUANT)

        stores.append(
            StoreSummaryOut(
                store_name=store_name,
                product_count=len(store_products),
                active_count=sum(1 for p in store_products if p.is_active),
                below_target_count=sum(1 for p in store_products if p.is_below_target),
                avg_deal_score=avg_store_score,
                potential_savings=store_savings,
            )
        )

    categories = sorted({p.category for p in products if p.category})

    ranked_products = sorted(
        products,
        key=lambda p: (
            analytics_by_id[p.id].deal_score,
            1 if p.is_below_target else 0,
            -p.id,
        ),
        reverse=True,
    )
    top_deals = [ProductOut.model_validate(p) for p in ranked_products[:5]]

    overall_avg_score = (
        round(
            sum(analytics_by_id[p.id].deal_score for p in products) / len(products),
            1,
        )
        if products
        else 0.0
    )

    return AnalyticsOverviewOut(
        stores=stores,
        categories=categories,
        top_deals=top_deals,
        avg_deal_score=overall_avg_score,
    )


def export_products_payload(db: Session) -> list[dict[str, Any]]:
    """Serialize all monitored products into a portable JSON-ready list."""
    products = list(
        db.scalars(select(Product).order_by(Product.id.asc())).all()
    )
    return [
        {
            "name": product.name,
            "url": product.url,
            "store_name": product.store_name,
            "category": product.category,
            "target_price": float(Decimal(product.target_price).quantize(_QUANT)),
            "currency": product.currency,
            "css_selector": product.css_selector,
            "is_active": product.is_active,
        }
        for product in products
    ]


def _normalize_url_key(url: str) -> str:
    """Normalize a product URL for duplicate detection."""
    return url.strip().rstrip("/").lower()


def import_products_payload(
    db: Session,
    items: list[ProductImportItem] | list[dict[str, Any]],
) -> ProductImportResultOut:
    """Import products from a list of validated items, deduplicating by normalized URL."""
    existing_urls = {
        _normalize_url_key(url)
        for url in db.scalars(select(Product.url)).all()
    }

    imported = 0
    skipped = 0
    errors: list[str] = []

    for idx, raw_item in enumerate(items):
        if isinstance(raw_item, ProductImportItem):
            item = raw_item
        else:
            try:
                item = ProductImportItem.model_validate(raw_item)
            except ValidationError as exc:
                errors.append(f"Pozycja #{idx + 1}: {exc.errors()[0]['msg']}")
                continue

        url_key = _normalize_url_key(item.url)
        if url_key in existing_urls:
            skipped += 1
            continue

        existing_urls.add(url_key)
        product = Product(
            name=item.name,
            url=item.url,
            store_name=item.store_name,
            category=item.category,
            target_price=item.target_price,
            currency=item.currency,
            css_selector=item.css_selector,
            is_active=item.is_active,
        )
        db.add(product)
        imported += 1

    if imported > 0:
        db.commit()

    return ProductImportResultOut(
        imported=imported,
        skipped=skipped,
        errors=errors,
    )


_SAMPLE_PRODUCTS = [
    {
        "name": "Sony WH-1000XM5 (Czarne)",
        "url": "mock://x-kom/sony-wh-1000xm5/1249.00?vary=true",
        "store_name": "x-kom.pl",
        "category": "Audio",
        "target_price": Decimal("1300.00"),
        "currency": "PLN",
        "is_active": True,
        "daily_prices": [
            "1649.00", "1649.00", "1629.00", "1619.00", "1629.00",
            "1599.00", "1599.00", "1579.00", "1569.00", "1589.00",
            "1559.00", "1549.00", "1539.00", "1519.00", "1529.00",
            "1499.00", "1499.00", "1479.00", "1469.00", "1449.00",
            "1439.00", "1419.00", "1429.00", "1399.00", "1379.00",
            "1349.00", "1329.00", "1299.00", "1279.00", "1249.00",
        ],
    },
    {
        "name": "Garmin Forerunner 265 GPS AMOLED",
        "url": "mock://morele/garmin-forerunner-265/1849.00?vary=true",
        "store_name": "Morele.net",
        "category": "Smartwatche",
        "target_price": Decimal("1750.00"),
        "currency": "PLN",
        "is_active": True,
        "daily_prices": [
            "2049.00", "2049.00", "2029.00", "2019.00", "1999.00",
            "1999.00", "2019.00", "1989.00", "1979.00", "1969.00",
            "1959.00", "1949.00", "1959.00", "1939.00", "1929.00",
            "1919.00", "1909.00", "1919.00", "1899.00", "1889.00",
            "1899.00", "1879.00", "1869.00", "1879.00", "1869.00",
            "1859.00", "1869.00", "1859.00", "1849.00", "1849.00",
        ],
    },
    {
        "name": 'Apple MacBook Air 13" M3 16GB/512GB',
        "url": "mock://mediaexpert/macbook-air-m3/5299.00?vary=true",
        "store_name": "Media Expert",
        "category": "Laptopy",
        "target_price": Decimal("5400.00"),
        "currency": "PLN",
        "is_active": True,
        "daily_prices": [
            "5999.00", "5999.00", "5949.00", "5949.00", "5899.00",
            "5899.00", "5879.00", "5849.00", "5849.00", "5799.00",
            "5819.00", "5779.00", "5749.00", "5729.00", "5699.00",
            "5699.00", "5649.00", "5599.00", "5619.00", "5579.00",
            "5549.00", "5499.00", "5479.00", "5449.00", "5429.00",
            "5419.00", "5399.00", "5369.00", "5349.00", "5299.00",
        ],
    },
    {
        "name": 'Samsung Odyssey G5 34" UWQHD 165Hz',
        "url": "mock://euro/samsung-odyssey-g5-34/1599.00?vary=true",
        "store_name": "RTV Euro AGD",
        "category": "Monitory",
        "target_price": Decimal("1500.00"),
        "currency": "PLN",
        "is_active": True,
        "daily_prices": [
            "1799.00", "1799.00", "1789.00", "1769.00", "1769.00",
            "1749.00", "1749.00", "1759.00", "1739.00", "1719.00",
            "1719.00", "1699.00", "1689.00", "1699.00", "1679.00",
            "1669.00", "1669.00", "1679.00", "1659.00", "1649.00",
            "1639.00", "1649.00", "1629.00", "1619.00", "1619.00",
            "1609.00", "1609.00", "1599.00", "1609.00", "1599.00",
        ],
    },
    {
        "name": "Logitech MX Master 3S Grafitowa",
        "url": "mock://allegro/logitech-mx-master-3s/359.00?vary=true",
        "store_name": "Allegro",
        "category": "Akcesoria",
        "target_price": Decimal("380.00"),
        "currency": "PLN",
        "is_active": True,
        "daily_prices": [
            "469.00", "469.00", "459.00", "459.00", "449.00",
            "449.00", "439.00", "445.00", "439.00", "429.00",
            "429.00", "425.00", "419.00", "419.00", "415.00",
            "409.00", "415.00", "405.00", "399.00", "399.00",
            "395.00", "389.00", "392.00", "385.00", "382.00",
            "379.00", "375.00", "369.00", "365.00", "359.00",
        ],
    },
    {
        "name": "De'Longhi Magnifica Evo ECAM 290.61.B",
        "url": "mock://mediamarkt/delonghi-magnifica-evo/1949.00?vary=true",
        "store_name": "Media Markt",
        "category": "AGD",
        "target_price": Decimal("1850.00"),
        "currency": "PLN",
        "is_active": False,
        "daily_prices": [
            "2199.00", "2199.00", "2179.00", "2149.00", "2149.00",
            "2129.00", "2119.00", "2099.00", "2099.00", "2079.00",
            "2089.00", "2059.00", "2049.00", "2049.00", "2029.00",
            "2019.00", "1999.00", "2019.00", "1999.00", "1989.00",
            "1979.00", "1989.00", "1979.00", "1969.00", "1969.00",
            "1959.00", "1959.00", "1949.00", "1949.00", "1949.00",
        ],
    },
]


def seed_sample_data(db: Session, force: bool = False) -> int:
    """Populate database with 6 Polish e-commerce products and 30 days of history.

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
        total_days = len(prices)

        product = Product(
            name=spec["name"],
            url=spec["url"],
            store_name=spec["store_name"],
            category=spec["category"],
            css_selector=None,
            target_price=spec["target_price"],
            currency=spec["currency"],
            current_price=current,
            lowest_price=lowest,
            highest_price=highest,
            is_active=spec["is_active"],
            last_checked_at=now - timedelta(minutes=15),
            created_at=now - timedelta(days=total_days),
            updated_at=now - timedelta(minutes=15),
        )
        db.add(product)
        db.flush()  # Populate product.id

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
