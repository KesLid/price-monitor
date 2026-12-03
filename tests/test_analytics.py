"""Unit & API tests for v1.1 analytics, Deal Score, categories, and JSON import/export."""

from __future__ import annotations

from datetime import timedelta
from decimal import Decimal

from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from app.models import PriceHistory, Product, utcnow
from app.services import (
    compute_product_analytics,
    export_products_payload,
    get_analytics_overview,
    import_products_payload,
)


def _make_product_with_history(
    db: Session,
    *,
    name: str,
    store_name: str,
    category: str,
    target_price: str,
    prices: list[str],
    url: str,
    is_active: bool = True,
) -> Product:
    now = utcnow()
    decimals = [Decimal(p) for p in prices]
    product = Product(
        name=name,
        url=url,
        store_name=store_name,
        category=category,
        target_price=Decimal(target_price),
        currency="PLN",
        current_price=decimals[-1] if decimals else None,
        lowest_price=min(decimals) if decimals else None,
        highest_price=max(decimals) if decimals else None,
        is_active=is_active,
    )
    db.add(product)
    db.flush()

    total = len(decimals)
    for idx, val in enumerate(decimals):
        db.add(
            PriceHistory(
                product_id=product.id,
                price=val,
                currency="PLN",
                in_stock=True,
                checked_at=now - timedelta(days=total - 1 - idx),
            )
        )

    db.commit()
    db.refresh(product)
    return product


class TestComputeProductAnalytics:
    def test_zero_history_points(self, db_session: Session) -> None:
        product = _make_product_with_history(
            db_session,
            name="Nowy Produkt",
            store_name="x-kom.pl",
            category="Audio",
            target_price="500.00",
            prices=[],
            url="mock://x-kom/new-item/550.00",
        )
        analytics = compute_product_analytics(product)

        assert analytics.product_id == product.id
        assert analytics.data_points == 0
        assert analytics.current_price is None
        assert analytics.min_price is None
        assert analytics.max_price is None
        assert analytics.avg_price is None
        assert analytics.median_price is None
        assert analytics.price_change_pct is None
        assert analytics.last_delta_pct is None
        assert analytics.distance_to_target_pct is None
        assert analytics.trend == "stable"
        assert analytics.deal_score == 0
        assert analytics.recommendation == "wait"
        assert analytics.recommendation_label == "Poczekaj na spadek ceny"

    def test_single_history_point(self, db_session: Session) -> None:
        product = _make_product_with_history(
            db_session,
            name="Myszka",
            store_name="Allegro",
            category="Akcesoria",
            target_price="300.00",
            prices=["290.00"],
            url="mock://allegro/mouse/290.00",
        )
        analytics = compute_product_analytics(product)

        assert analytics.data_points == 1
        assert analytics.current_price == Decimal("290.00")
        assert analytics.min_price == Decimal("290.00")
        assert analytics.max_price == Decimal("290.00")
        assert analytics.avg_price == Decimal("290.00")
        assert analytics.median_price == Decimal("290.00")
        assert analytics.price_change_pct == 0.0
        assert analytics.last_delta_pct == 0.0
        assert analytics.distance_to_target_pct == -3.33
        assert analytics.trend == "stable"
        assert 0 <= analytics.deal_score <= 100

    def test_falling_below_target_gives_buy_now(self, db_session: Session) -> None:
        product = _make_product_with_history(
            db_session,
            name="Sony WH-1000XM5",
            store_name="x-kom.pl",
            category="Audio",
            target_price="1300.00",
            prices=["1600.00", "1550.00", "1500.00", "1400.00", "1300.00", "1200.00"],
            url="mock://x-kom/sony/1200.00",
        )
        analytics = compute_product_analytics(product)

        assert analytics.data_points == 6
        assert analytics.min_price == Decimal("1200.00")
        assert analytics.max_price == Decimal("1600.00")
        assert analytics.median_price == Decimal("1450.00")
        assert analytics.avg_price == Decimal("1425.00")
        assert analytics.price_change_pct == -25.0
        assert analytics.distance_to_target_pct < 0
        assert analytics.trend == "falling"
        assert analytics.deal_score >= 75
        assert analytics.recommendation == "buy_now"
        assert analytics.recommendation_label == "Świetna okazja — kup teraz"

    def test_rising_above_target_gives_wait(self, db_session: Session) -> None:
        product = _make_product_with_history(
            db_session,
            name="Drogi Monitor",
            store_name="Morele.net",
            category="Monitory",
            target_price="1200.00",
            prices=["1300.00", "1350.00", "1450.00", "1550.00", "1650.00"],
            url="mock://morele/monitor/1650.00",
        )
        analytics = compute_product_analytics(product)

        assert analytics.trend == "rising"
        assert analytics.distance_to_target_pct > 0
        assert analytics.deal_score < 50
        assert analytics.recommendation == "wait"
        assert analytics.recommendation_label == "Poczekaj na spadek ceny"

    def test_stable_near_target_gives_good_price(self, db_session: Session) -> None:
        product = _make_product_with_history(
            db_session,
            name="Klawiatura",
            store_name="RTV Euro AGD",
            category="Akcesoria",
            target_price="450.00",
            prices=[
                "520.00",
                "462.00",
                "461.00",
                "460.00",
                "461.00",
                "460.00",
                "460.00",
                "460.00",
            ],
            url="mock://euro/kb/460.00",
        )
        analytics = compute_product_analytics(product)

        assert analytics.trend == "stable"
        assert 50 <= analytics.deal_score < 75
        assert analytics.recommendation == "good_price"
        assert analytics.recommendation_label == "Dobra cena — warto rozważyć"


class TestAnalyticsAndPortabilityEndpoints:
    def test_product_analytics_endpoint_and_404(self, client: TestClient) -> None:
        assert client.get("/api/products/9999/analytics").status_code == 404

        client.post("/api/seed")
        products = client.get("/api/products").json()
        first_id = products[0]["id"]

        resp = client.get(f"/api/products/{first_id}/analytics")
        assert resp.status_code == 200
        data = resp.json()

        assert data["product_id"] == first_id
        assert data["data_points"] == 30
        assert Decimal(str(data["min_price"])) <= Decimal(str(data["median_price"]))
        assert Decimal(str(data["median_price"])) <= Decimal(str(data["max_price"]))
        assert 0 <= data["deal_score"] <= 100
        assert data["trend"] in {"falling", "rising", "stable"}
        assert data["recommendation"] in {"buy_now", "good_price", "wait"}
        assert data["recommendation_label"]

    def test_analytics_overview_empty_and_seeded(self, client: TestClient) -> None:
        empty = client.get("/api/analytics/overview")
        assert empty.status_code == 200
        assert empty.json() == {
            "stores": [],
            "categories": [],
            "top_deals": [],
            "avg_deal_score": 0.0,
        }

        client.post("/api/seed")
        overview_resp = client.get("/api/analytics/overview")
        assert overview_resp.status_code == 200
        overview = overview_resp.json()

        assert len(overview["stores"]) == 6
        assert overview["categories"] == [
            "AGD",
            "Akcesoria",
            "Audio",
            "Laptopy",
            "Monitory",
            "Smartwatche",
        ]
        assert len(overview["top_deals"]) == 5
        assert overview["avg_deal_score"] > 0

        # Verify store summary fields
        for store in overview["stores"]:
            assert store["product_count"] >= 1
            assert 0.0 <= store["avg_deal_score"] <= 100.0
            assert Decimal(str(store["potential_savings"])) >= Decimal("0.00")

    def test_export_and_import_json_deduplication_and_ssrf(
        self, client: TestClient
    ) -> None:
        # Create one initial product
        create_resp = client.post(
            "/api/products",
            json={
                "name": "AirPods Pro 2",
                "url": "mock://x-kom/airpods-pro-2/999.00",
                "store_name": "x-kom.pl",
                "category": "Audio",
                "target_price": "950.00",
            },
        )
        assert create_resp.status_code == 201

        # Export JSON
        export_resp = client.get("/api/export/json")
        assert export_resp.status_code == 200
        exported = export_resp.json()
        assert len(exported) == 1
        assert exported[0]["name"] == "AirPods Pro 2"
        assert exported[0]["category"] == "Audio"
        assert exported[0]["target_price"] == 950.0

        # Import mixed batch:
        # 1) existing URL (with trailing slash & uppercase -> duplicate skipped)
        # 2) new valid product -> imported
        # 3) same new URL repeated inside batch -> duplicate skipped
        # 4) SSRF loopback URL -> rejected in errors
        # 5) file:// unsafe scheme -> rejected in errors
        # 6) negative target_price -> rejected in errors
        payload = [
            {
                "name": "AirPods Pro 2 Duplicate",
                "url": "MOCK://X-KOM/AIRPODS-PRO-2/999.00/",
                "store_name": "x-kom.pl",
                "category": "Audio",
                "target_price": 900.0,
            },
            {
                "name": "Kindle Paperwhite 12",
                "url": "mock://amazon/kindle-pw-12/699.00",
                "store_name": "Amazon.pl",
                "category": "Czytniki",
                "target_price": 650.0,
            },
            {
                "name": "Kindle Batch Duplicate",
                "url": "mock://amazon/kindle-pw-12/699.00",
                "store_name": "Amazon.pl",
                "category": "Czytniki",
                "target_price": 650.0,
            },
            {
                "name": "SSRF Attempt",
                "url": "http://127.0.0.1:8000/api/health",
                "store_name": "Evil",
                "target_price": 100.0,
            },
            {
                "name": "File Scheme Attempt",
                "url": "file:///etc/passwd",
                "store_name": "Evil",
                "target_price": 100.0,
            },
            {
                "name": "Bad Price",
                "url": "mock://shop/item/50.00",
                "store_name": "Shop",
                "target_price": -10.0,
            },
        ]

        import_resp = client.post("/api/import/json", json=payload)
        assert import_resp.status_code == 200
        result = import_resp.json()
        assert result["imported"] == 1
        assert result["skipped"] == 2
        assert len(result["errors"]) == 3

        # Verify only the 2 valid unique products exist in DB
        all_products = client.get("/api/products").json()
        assert len(all_products) == 2
        categories = client.get("/api/products", params={"category": "czytniki"}).json()
        assert len(categories) == 1
        assert categories[0]["name"] == "Kindle Paperwhite 12"

    def test_service_helpers_direct(self, db_session: Session) -> None:
        result = import_products_payload(
            db_session,
            [
                {
                    "name": "Direct Item",
                    "url": "mock://direct/item/199.00",
                    "store_name": "x-kom.pl",
                    "category": "Akcesoria",
                    "target_price": "180.00",
                }
            ],
        )
        assert result.imported == 1
        assert result.skipped == 0
        assert result.errors == []

        exported = export_products_payload(db_session)
        assert len(exported) == 1
        assert exported[0]["category"] == "Akcesoria"

        overview = get_analytics_overview(db_session)
        assert overview.categories == ["Akcesoria"]
        assert len(overview.stores) == 1
