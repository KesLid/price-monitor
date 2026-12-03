"""In-process ASGI FastAPI integration tests via TestClient (no network binding)."""

from __future__ import annotations

from decimal import Decimal

from fastapi.testclient import TestClient


def test_health_endpoint(client: TestClient) -> None:
    response = client.get("/api/health")
    assert response.status_code == 200
    assert response.json() == {"status": "ok", "version": "1.1.0"}


def test_dashboard_html_root_response(client: TestClient) -> None:
    response = client.get("/")
    assert response.status_code == 200
    assert "text/html" in response.headers["content-type"]
    assert "Monitor Cen" in response.text
    assert "/static/app.js" in response.text
    assert "/static/styles.css" in response.text

    css_resp = client.get("/static/styles.css")
    assert css_resp.status_code == 200
    assert "text/css" in css_resp.headers["content-type"]

    js_resp = client.get("/static/app.js")
    assert js_resp.status_code == 200
    assert "javascript" in js_resp.headers["content-type"]


def test_product_crud_lifecycle_and_ssrf_validation(client: TestClient) -> None:
    # Reject SSRF / unsafe URL on POST
    bad_resp = client.post(
        "/api/products",
        json={
            "name": "Internal Secret",
            "url": "http://127.0.0.1:8000/api/health",
            "store_name": "Evil",
            "target_price": "100.00",
        },
    )
    assert bad_resp.status_code == 422

    # Create valid product with mock:// URL
    create_resp = client.post(
        "/api/products",
        json={
            "name": "Sony WH-1000XM5",
            "url": "mock://x-kom/sony-wh-1000xm5/1249.00",
            "store_name": "x-kom.pl",
            "target_price": "1300.00",
            "currency": "pln",
            "css_selector": " .price ",
        },
    )
    assert create_resp.status_code == 201
    created = create_resp.json()
    product_id = created["id"]
    assert created["name"] == "Sony WH-1000XM5"
    assert created["category"] == "Elektronika"
    assert created["currency"] == "PLN"
    assert created["css_selector"] == ".price"
    assert created["is_active"] is True
    assert created["is_below_target"] is False

    # Detail GET
    detail_resp = client.get(f"/api/products/{product_id}")
    assert detail_resp.status_code == 200
    detail = detail_resp.json()
    assert detail["id"] == product_id
    assert detail["category"] == "Elektronika"
    assert detail["price_history"] == []
    assert detail["notifications"] == []

    # PATCH target_price, category & is_active
    patch_resp = client.patch(
        f"/api/products/{product_id}",
        json={"target_price": "1250.00", "category": "Audio", "is_active": False},
    )
    assert patch_resp.status_code == 200
    patched = patch_resp.json()
    assert Decimal(str(patched["target_price"])) == Decimal("1250.00")
    assert patched["category"] == "Audio"
    assert patched["is_active"] is False

    # Reject SSRF URL on PATCH
    bad_patch = client.patch(
        f"/api/products/{product_id}",
        json={"url": "http://169.254.169.254/latest/meta-data/"},
    )
    assert bad_patch.status_code == 422

    # DELETE product
    del_resp = client.delete(f"/api/products/{product_id}")
    assert del_resp.status_code == 204

    # Subsequent GET returns 404
    assert client.get(f"/api/products/{product_id}").status_code == 404
    assert client.patch(f"/api/products/{product_id}", json={"is_active": True}).status_code == 404
    assert client.delete(f"/api/products/{product_id}").status_code == 404
    assert client.post(f"/api/products/{product_id}/check").status_code == 404


def test_seed_filtering_stats_and_notifications(client: TestClient) -> None:
    # Seed populates 6 products
    seed_resp = client.post("/api/seed")
    assert seed_resp.status_code == 200
    assert seed_resp.json() == {"seeded": 6}

    # Calling seed again without force returns 0
    repeat_resp = client.post("/api/seed")
    assert repeat_resp.status_code == 200
    assert repeat_resp.json() == {"seeded": 0}

    # All products
    all_products = client.get("/api/products").json()
    assert len(all_products) == 6

    # Filter active_only=true (5 active, 1 paused in seed)
    active_products = client.get("/api/products", params={"active_only": "true"}).json()
    assert len(active_products) == 5
    assert all(p["is_active"] is True for p in active_products)

    # Filter by store (case-insensitive)
    xkom_products = client.get("/api/products", params={"store": "X-KOM.PL"}).json()
    assert len(xkom_products) == 1
    assert xkom_products[0]["store_name"] == "x-kom.pl"

    # Filter by category (case-insensitive)
    audio_products = client.get("/api/products", params={"category": "audio"}).json()
    assert len(audio_products) == 1
    assert audio_products[0]["category"] == "Audio"

    # Filter below_target=true (3 deals in seed) and false (3 above target)
    deals = client.get("/api/products", params={"below_target": "true"}).json()
    assert len(deals) == 3
    assert all(p["is_below_target"] is True for p in deals)

    non_deals = client.get("/api/products", params={"below_target": "false"}).json()
    assert len(non_deals) == 3
    assert all(p["is_below_target"] is False for p in non_deals)

    # Stats endpoint (30 days of history per seeded product)
    stats_resp = client.get("/api/stats")
    assert stats_resp.status_code == 200
    stats = stats_resp.json()
    assert stats["total_products"] == 6
    assert stats["active_products"] == 5
    assert stats["below_target_count"] == 3
    assert stats["total_checks"] == 6 * 30
    assert stats["total_notifications"] == 3
    assert Decimal(str(stats["potential_savings"])) > Decimal("0.00")

    # Notifications endpoint with product_name populated and limit applied
    notif_resp = client.get("/api/notifications", params={"limit": 2})
    assert notif_resp.status_code == 200
    notifs = notif_resp.json()
    assert len(notifs) == 2
    assert all(n["product_name"] for n in notifs)


def test_single_product_check_and_check_all(client: TestClient) -> None:
    p1 = client.post(
        "/api/products",
        json={
            "name": "Deal Monitor",
            "url": "mock://shop/monitor/1400.00",
            "store_name": "RTV Euro AGD",
            "target_price": "1500.00",
            "is_active": True,
        },
    ).json()
    p2 = client.post(
        "/api/products",
        json={
            "name": "Expensive GPU",
            "url": "mock://shop/gpu/3200.00",
            "store_name": "Morele.net",
            "target_price": "2800.00",
            "is_active": True,
        },
    ).json()
    p3 = client.post(
        "/api/products",
        json={
            "name": "Paused Console",
            "url": "mock://shop/console/1500.00",
            "store_name": "Media Markt",
            "target_price": "1800.00",
            "is_active": False,
        },
    ).json()

    # Single product check triggers alert for p1
    single_resp = client.post(f"/api/products/{p1['id']}/check")
    assert single_resp.status_code == 200
    single = single_resp.json()
    assert single["success"] is True
    assert Decimal(str(single["new_price"])) == Decimal("1400.00")
    assert single["alert_triggered"] is True

    # Detail now includes 1 history point and 1 notification
    detail = client.get(f"/api/products/{p1['id']}").json()
    assert len(detail["price_history"]) == 1
    assert len(detail["notifications"]) == 1
    assert detail["is_below_target"] is True

    # /api/check-all checks only the 2 active products (p1 & p2, skips paused p3)
    batch_resp = client.post("/api/check-all")
    assert batch_resp.status_code == 200
    batch = batch_resp.json()
    assert len(batch) == 2
    checked_ids = {item["product_id"] for item in batch}
    assert checked_ids == {p1["id"], p2["id"]}

    # p1 is now in cooldown so second check should not trigger a duplicate alert
    p1_result = next(item for item in batch if item["product_id"] == p1["id"])
    assert p1_result["alert_triggered"] is False

    # p3 remains unchecked
    p3_detail = client.get(f"/api/products/{p3['id']}").json()
    assert p3_detail["current_price"] is None
    assert p3_detail["price_history"] == []
