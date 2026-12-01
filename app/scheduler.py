"""APScheduler background worker executing periodic e-commerce price checks."""

from __future__ import annotations

import argparse
import logging
import signal
import sys
from datetime import datetime, timezone
from types import FrameType

from apscheduler.schedulers.blocking import BlockingScheduler
from sqlalchemy.orm import Session

from app.config import settings
from app.database import SessionLocal, init_db
from app.schemas import CheckResultOut
from app.services import check_all_active_products

logger = logging.getLogger(__name__)


def run_once(db: Session | None = None) -> list[CheckResultOut]:
    """Execute a single monitoring cycle across all active products.

    Accepts an optional SQLAlchemy Session for isolated unit testing.
    """
    if db is not None:
        return check_all_active_products(db)

    init_db()
    session = SessionLocal()
    try:
        results = check_all_active_products(session)
        succeeded = sum(1 for r in results if r.success)
        alerts = sum(1 for r in results if r.alert_triggered)
        logger.info(
            "Price check cycle completed: %d/%d succeeded, %d alert(s) triggered",
            succeeded,
            len(results),
            alerts,
        )
        return results
    finally:
        session.close()


def run_scheduler(interval_minutes: int | None = None) -> None:
    """Start the blocking APScheduler loop with graceful SIGTERM/SIGINT shutdown."""
    interval = interval_minutes or settings.CHECK_INTERVAL_MINUTES
    init_db()

    scheduler = BlockingScheduler(timezone="UTC")
    scheduler.add_job(
        run_once,
        trigger="interval",
        minutes=interval,
        id="price_check_cycle",
        max_instances=1,
        coalesce=True,
        next_run_time=datetime.now(timezone.utc),
    )

    def _handle_shutdown(signum: int, _frame: FrameType | None) -> None:
        logger.info("Received signal %s — shutting down scheduler gracefully", signum)
        if scheduler.running:
            scheduler.shutdown(wait=False)

    signal.signal(signal.SIGINT, _handle_shutdown)
    if hasattr(signal, "SIGTERM"):
        signal.signal(signal.SIGTERM, _handle_shutdown)

    logger.info(
        "Starting Price Monitor scheduler (interval=%d min)", interval
    )
    try:
        scheduler.start()
    except (KeyboardInterrupt, SystemExit):
        logger.info("Scheduler stopped cleanly")


def main(argv: list[str] | None = None) -> int:
    """CLI entrypoint supporting `--once` and `--interval` flags."""
    logging.basicConfig(
        level=getattr(logging, settings.LOG_LEVEL.upper(), logging.INFO),
        format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
    )

    parser = argparse.ArgumentParser(
        description="E-commerce Price Monitor background scheduler"
    )
    parser.add_argument(
        "--once",
        action="store_true",
        help="Run a single price-check cycle and exit immediately",
    )
    parser.add_argument(
        "--interval",
        type=int,
        default=None,
        help="Override CHECK_INTERVAL_MINUTES for this run",
    )
    args = parser.parse_args(argv)

    if args.once:
        run_once()
        return 0

    run_scheduler(interval_minutes=args.interval)
    return 0


if __name__ == "__main__":
    sys.exit(main())
