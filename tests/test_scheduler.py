"""Unit tests for the APScheduler price-monitoring worker (`run_once`)."""

from __future__ import annotations

from decimal import Decimal

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models import NotificationLog, PriceHistory, Product
from app.scheduler import run_once


def test_run_once_checks_only_active_products_and_logs_history(
    db_session: Session,
) -> None:
    active_deal = Product(
        name="Sony WH-1000XM5",
        url="mock://x-kom/sony-wh-1000xm5/1200.00",
        store_name="x-kom.pl",
        target_price=Decimal("1300.00"),
        currency="PLN",
        is_active=True,
    )
    active_above = Product(
        name="RTX 4070 SUPER",
        url="mock://morele/rtx-4070/2800.00",
        store_name="Morele.net",
        target_price=Decimal("2500.00"),
        currency="PLN",
        is_active=True,
    )
    paused = Product(
        name="PS5 Slim",
        url="mock://mediamarkt/ps5/1700.00",
        store_name="Media Markt",
        target_price=Decimal("1900.00"),
        currency="PLN",
        is_active=False,
    )
    db_session.add_all([active_deal, active_above, paused])
    db_session.commit()

    results = run_once(db=db_session)

    assert len(results) == 2
    by_name = {r.product_name: r for r in results}

    assert by_name["Sony WH-1000XM5"].success is True
    assert by_name["Sony WH-1000XM5"].new_price == Decimal("1200.00")
    assert by_name["Sony WH-1000XM5"].alert_triggered is True

    assert by_name["RTX 4070 SUPER"].success is True
    assert by_name["RTX 4070 SUPER"].new_price == Decimal("2800.00")
    assert by_name["RTX 4070 SUPER"].alert_triggered is False

    history = list(db_session.scalars(select(PriceHistory)).all())
    assert len(history) == 2

    notifications = list(db_session.scalars(select(NotificationLog)).all())
    assert len(notifications) == 1
    assert notifications[0].product_id == active_deal.id

    db_session.refresh(paused)
    assert paused.current_price is None
    assert paused.last_checked_at is None
