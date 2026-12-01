"""Multi-channel price-drop alert dispatcher with cooldown deduplication."""

from __future__ import annotations

import logging
import smtplib
from datetime import datetime, timedelta, timezone
from decimal import Decimal
from email.message import EmailMessage

import httpx
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.config import Settings, settings
from app.models import NotificationLog, Product, utcnow

logger = logging.getLogger(__name__)


def _as_utc(dt: datetime) -> datetime:
    """Normalize naive (SQLite) or aware (PostgreSQL) datetimes to UTC."""
    if dt.tzinfo is None:
        return dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(timezone.utc)


def is_in_cooldown(
    db: Session,
    product_id: int,
    cooldown_minutes: int | None = None,
    now: datetime | None = None,
) -> bool:
    """Return True if a successful/simulated alert was sent within the cooldown window."""
    cooldown = (
        settings.ALERT_COOLDOWN_MINUTES
        if cooldown_minutes is None
        else cooldown_minutes
    )
    if cooldown <= 0:
        return False

    latest = db.scalar(
        select(NotificationLog)
        .where(
            NotificationLog.product_id == product_id,
            NotificationLog.status.in_(("sent", "simulated")),
        )
        .order_by(NotificationLog.sent_at.desc())
        .limit(1)
    )
    if latest is None:
        return False

    reference = _as_utc(now or utcnow())
    return (reference - _as_utc(latest.sent_at)) < timedelta(minutes=cooldown)


def build_alert_message(
    product: Product, old_price: Decimal | None, new_price: Decimal
) -> str:
    """Compose a concise human-readable Polish price-drop alert message."""
    prev_segment = (
        f", poprzednio: {old_price:.2f} {product.currency}"
        if old_price is not None
        else ""
    )
    return (
        f"Alert cenowy! {product.name} ({product.store_name}): "
        f"{new_price:.2f} {product.currency} "
        f"(próg: {product.target_price:.2f} {product.currency}{prev_segment}) "
        f"— {product.url}"
    )


def send_email_notification(
    subject: str, body: str, cfg: Settings | None = None
) -> None:
    """Send an alert email via SMTP with STARTTLS."""
    active_cfg = cfg or settings
    if not (active_cfg.SMTP_HOST and active_cfg.SMTP_TO):
        raise ValueError("SMTP_HOST and SMTP_TO must be configured for email alerts")

    msg = EmailMessage()
    msg["Subject"] = subject
    msg["From"] = active_cfg.SMTP_FROM or active_cfg.SMTP_USER or "alerts@price-monitor.local"
    msg["To"] = active_cfg.SMTP_TO
    msg.set_content(body)

    with smtplib.SMTP(
        active_cfg.SMTP_HOST,
        active_cfg.SMTP_PORT,
        timeout=active_cfg.REQUEST_TIMEOUT,
    ) as smtp:
        smtp.ehlo()
        smtp.starttls()
        smtp.ehlo()
        if active_cfg.SMTP_USER and active_cfg.SMTP_PASSWORD:
            smtp.login(active_cfg.SMTP_USER, active_cfg.SMTP_PASSWORD)
        smtp.send_message(msg)


def send_discord_notification(message: str, cfg: Settings | None = None) -> None:
    """Post an alert message to a configured Discord webhook."""
    active_cfg = cfg or settings
    if not active_cfg.DISCORD_WEBHOOK_URL:
        raise ValueError("DISCORD_WEBHOOK_URL must be configured for Discord alerts")

    response = httpx.post(
        active_cfg.DISCORD_WEBHOOK_URL,
        json={"content": message},
        timeout=active_cfg.REQUEST_TIMEOUT,
    )
    response.raise_for_status()


def send_telegram_notification(message: str, cfg: Settings | None = None) -> None:
    """Send an alert message via the Telegram Bot API."""
    active_cfg = cfg or settings
    if not (active_cfg.TELEGRAM_BOT_TOKEN and active_cfg.TELEGRAM_CHAT_ID):
        raise ValueError(
            "TELEGRAM_BOT_TOKEN and TELEGRAM_CHAT_ID must be configured for Telegram alerts"
        )

    endpoint = (
        f"https://api.telegram.org/bot{active_cfg.TELEGRAM_BOT_TOKEN}/sendMessage"
    )
    response = httpx.post(
        endpoint,
        json={"chat_id": active_cfg.TELEGRAM_CHAT_ID, "text": message},
        timeout=active_cfg.REQUEST_TIMEOUT,
    )
    response.raise_for_status()


def notify_price_drop(
    db: Session,
    product: Product,
    old_price: Decimal | None,
    new_price: Decimal,
    *,
    cfg: Settings | None = None,
    force: bool = False,
) -> list[NotificationLog]:
    """Dispatch alerts when new_price <= target_price and persist NotificationLogs.

    Respects cooldown deduplication unless `force=True`. Falls back to a
    `'console'` simulated notification when no external channel credentials are
    configured.
    """
    active_cfg = cfg or settings

    if new_price > product.target_price:
        return []

    if not force and is_in_cooldown(
        db, product.id, cooldown_minutes=active_cfg.ALERT_COOLDOWN_MINUTES
    ):
        logger.debug(
            "Skipping alert for product %s (%s): still in cooldown window",
            product.id,
            product.name,
        )
        return []

    message = build_alert_message(product, old_price, new_price)
    subject = f"Obniżka ceny: {product.name} — {new_price:.2f} {product.currency}"
    now = utcnow()
    logs: list[NotificationLog] = []

    channels: list[tuple[str, object]] = []
    if active_cfg.SMTP_HOST and active_cfg.SMTP_TO:
        channels.append(("email", lambda: send_email_notification(subject, message, active_cfg)))
    if active_cfg.DISCORD_WEBHOOK_URL:
        channels.append(("discord", lambda: send_discord_notification(message, active_cfg)))
    if active_cfg.TELEGRAM_BOT_TOKEN and active_cfg.TELEGRAM_CHAT_ID:
        channels.append(("telegram", lambda: send_telegram_notification(message, active_cfg)))

    if not channels:
        logger.info("[SIMULATED ALERT] %s", message)
        logs.append(
            NotificationLog(
                product_id=product.id,
                old_price=old_price,
                new_price=new_price,
                target_price=product.target_price,
                channel="console",
                status="simulated",
                message=message,
                sent_at=now,
            )
        )
    else:
        for channel_name, sender in channels:
            try:
                sender()  # type: ignore[operator]
                status = "sent"
                log_message = message
            except Exception as exc:
                logger.exception(
                    "Failed to send %s alert for product %s", channel_name, product.id
                )
                status = "failed"
                log_message = f"{message} [Error: {exc}]"

            logs.append(
                NotificationLog(
                    product_id=product.id,
                    old_price=old_price,
                    new_price=new_price,
                    target_price=product.target_price,
                    channel=channel_name,
                    status=status,
                    message=log_message,
                    sent_at=now,
                )
            )

    db.add_all(logs)
    db.commit()
    for log_entry in logs:
        db.refresh(log_entry)

    return logs
