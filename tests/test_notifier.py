"""Unit tests for price-drop alert dispatching, cooldown anti-spam, and channels."""

from __future__ import annotations

from datetime import timedelta
from decimal import Decimal
from unittest.mock import MagicMock

import pytest
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.config import Settings
from app.models import NotificationLog, Product, utcnow
from app.notifier import is_in_cooldown, notify_price_drop


def _create_product(
    db: Session,
    *,
    name: str = "Sony WH-1000XM5",
    target_price: Decimal = Decimal("1300.00"),
    current_price: Decimal | None = Decimal("1450.00"),
) -> Product:
    product = Product(
        name=name,
        url="mock://x-kom/sony-wh-1000xm5/1249.00",
        store_name="x-kom.pl",
        target_price=target_price,
        currency="PLN",
        current_price=current_price,
        is_active=True,
    )
    db.add(product)
    db.commit()
    db.refresh(product)
    return product


def _clean_settings(**overrides) -> Settings:
    defaults = {
        "DATABASE_URL": "sqlite:///:memory:",
        "ALERT_COOLDOWN_MINUTES": 60,
        "SMTP_HOST": None,
        "SMTP_TO": None,
        "DISCORD_WEBHOOK_URL": None,
        "TELEGRAM_BOT_TOKEN": None,
        "TELEGRAM_CHAT_ID": None,
    }
    defaults.update(overrides)
    return Settings(_env_file=None, **defaults)


def test_threshold_drop_triggers_simulated_console_alert(db_session: Session) -> None:
    product = _create_product(db_session, target_price=Decimal("1300.00"))
    cfg = _clean_settings()

    logs = notify_price_drop(
        db_session,
        product,
        old_price=Decimal("1450.00"),
        new_price=Decimal("1249.00"),
        cfg=cfg,
    )

    assert len(logs) == 1
    assert logs[0].channel == "console"
    assert logs[0].status == "simulated"
    assert logs[0].old_price == Decimal("1450.00")
    assert logs[0].new_price == Decimal("1249.00")
    assert logs[0].target_price == Decimal("1300.00")
    assert "Sony WH-1000XM5" in logs[0].message

    persisted = list(db_session.scalars(select(NotificationLog)).all())
    assert len(persisted) == 1
    assert persisted[0].product_id == product.id


def test_exact_threshold_triggers_alert(db_session: Session) -> None:
    product = _create_product(db_session, target_price=Decimal("1300.00"))
    cfg = _clean_settings()

    logs = notify_price_drop(
        db_session,
        product,
        old_price=Decimal("1350.00"),
        new_price=Decimal("1300.00"),
        cfg=cfg,
    )

    assert len(logs) == 1
    assert logs[0].status == "simulated"


def test_above_threshold_does_not_trigger_alert(db_session: Session) -> None:
    product = _create_product(db_session, target_price=Decimal("1300.00"))
    cfg = _clean_settings()

    logs = notify_price_drop(
        db_session,
        product,
        old_price=Decimal("1450.00"),
        new_price=Decimal("1300.01"),
        cfg=cfg,
    )

    assert logs == []
    assert list(db_session.scalars(select(NotificationLog)).all()) == []


def test_cooldown_prevents_duplicate_alerts(db_session: Session) -> None:
    product = _create_product(db_session, target_price=Decimal("1300.00"))
    cfg = _clean_settings(ALERT_COOLDOWN_MINUTES=60)

    first = notify_price_drop(
        db_session,
        product,
        old_price=Decimal("1450.00"),
        new_price=Decimal("1249.00"),
        cfg=cfg,
    )
    assert len(first) == 1
    assert is_in_cooldown(db_session, product.id, cooldown_minutes=60) is True

    # Immediate second check should be suppressed by cooldown
    second = notify_price_drop(
        db_session,
        product,
        old_price=Decimal("1249.00"),
        new_price=Decimal("1199.00"),
        cfg=cfg,
    )
    assert second == []

    # Backdate the first log beyond cooldown window -> alert allowed again
    first[0].sent_at = utcnow() - timedelta(minutes=65)
    db_session.commit()
    assert is_in_cooldown(db_session, product.id, cooldown_minutes=60) is False

    third = notify_price_drop(
        db_session,
        product,
        old_price=Decimal("1249.00"),
        new_price=Decimal("1199.00"),
        cfg=cfg,
    )
    assert len(third) == 1


def test_mocked_discord_and_telegram_webhooks(
    db_session: Session, monkeypatch: pytest.MonkeyPatch
) -> None:
    product = _create_product(db_session, target_price=Decimal("1300.00"))
    cfg = _clean_settings(
        DISCORD_WEBHOOK_URL="https://discord.com/api/webhooks/123/abc",
        TELEGRAM_BOT_TOKEN="12345:fake-token",
        TELEGRAM_CHAT_ID="987654321",
    )

    calls: list[tuple[str, dict]] = []

    def _fake_post(url: str, *, json: dict, timeout: int):
        calls.append((url, json))
        resp = MagicMock()
        resp.raise_for_status.return_value = None
        return resp

    monkeypatch.setattr("app.notifier.httpx.post", _fake_post)

    logs = notify_price_drop(
        db_session,
        product,
        old_price=Decimal("1400.00"),
        new_price=Decimal("1200.00"),
        cfg=cfg,
    )

    assert len(logs) == 2
    assert {log.channel for log in logs} == {"discord", "telegram"}
    assert all(log.status == "sent" for log in logs)
    assert len(calls) == 2
    assert calls[0][0] == "https://discord.com/api/webhooks/123/abc"
    assert "content" in calls[0][1]
    assert "api.telegram.org/bot12345:fake-token/sendMessage" in calls[1][0]
    assert calls[1][1]["chat_id"] == "987654321"


def test_mocked_smtp_email_alert(
    db_session: Session, monkeypatch: pytest.MonkeyPatch
) -> None:
    product = _create_product(db_session, target_price=Decimal("1300.00"))
    cfg = _clean_settings(
        SMTP_HOST="smtp.example.com",
        SMTP_PORT=587,
        SMTP_USER="alerts@example.com",
        SMTP_PASSWORD="secret-password",
        SMTP_FROM="alerts@example.com",
        SMTP_TO="user@example.com",
    )

    smtp_instance = MagicMock()
    smtp_cm = MagicMock()
    smtp_cm.__enter__.return_value = smtp_instance
    smtp_cm.__exit__.return_value = False
    smtp_cls = MagicMock(return_value=smtp_cm)
    monkeypatch.setattr("app.notifier.smtplib.SMTP", smtp_cls)

    logs = notify_price_drop(
        db_session,
        product,
        old_price=Decimal("1500.00"),
        new_price=Decimal("1250.00"),
        cfg=cfg,
    )

    assert len(logs) == 1
    assert logs[0].channel == "email"
    assert logs[0].status == "sent"
    smtp_cls.assert_called_once_with("smtp.example.com", 587, timeout=cfg.REQUEST_TIMEOUT)
    smtp_instance.starttls.assert_called_once()
    smtp_instance.login.assert_called_once_with("alerts@example.com", "secret-password")
    smtp_instance.send_message.assert_called_once()


def test_failed_channel_logs_failed_status_and_does_not_block_cooldown(
    db_session: Session, monkeypatch: pytest.MonkeyPatch
) -> None:
    product = _create_product(db_session, target_price=Decimal("1300.00"))
    cfg = _clean_settings(DISCORD_WEBHOOK_URL="https://discord.com/api/webhooks/123/abc")

    def _boom(*args, **kwargs):
        raise RuntimeError("webhook down")

    monkeypatch.setattr("app.notifier.httpx.post", _boom)

    logs = notify_price_drop(
        db_session,
        product,
        old_price=Decimal("1400.00"),
        new_price=Decimal("1100.00"),
        cfg=cfg,
    )

    assert len(logs) == 1
    assert logs[0].channel == "discord"
    assert logs[0].status == "failed"
    assert "webhook down" in logs[0].message
    # Failed attempts must not suppress a retry during cooldown
    assert is_in_cooldown(db_session, product.id, cooldown_minutes=60) is False
