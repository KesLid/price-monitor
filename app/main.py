"""FastAPI web application, REST API, and dashboard for E-commerce Price Monitor."""

from __future__ import annotations

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Any

from fastapi import Depends, FastAPI, HTTPException, Query, Request, Response, status
from fastapi.responses import HTMLResponse
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates
from sqlalchemy import func, select
from sqlalchemy.orm import Session, joinedload, selectinload

from app import __version__, database
from app.database import get_db
from app.models import NotificationLog, Product
from app.schemas import (
    AnalyticsOverviewOut,
    CheckResultOut,
    DashboardStatsOut,
    NotificationLogOut,
    PriceAnalyticsOut,
    ProductCreate,
    ProductDetailOut,
    ProductImportResultOut,
    ProductOut,
    ProductUpdate,
)
from app.services import (
    check_all_active_products,
    check_product_price,
    compute_product_analytics,
    export_products_payload,
    get_analytics_overview,
    get_dashboard_stats,
    import_products_payload,
    seed_sample_data,
)

BASE_DIR = Path(__file__).resolve().parent
TEMPLATES_DIR = BASE_DIR / "templates"
STATIC_DIR = BASE_DIR / "static"


@asynccontextmanager
async def lifespan(_app: FastAPI) -> AsyncIterator[None]:
    """Initialize database tables on application startup."""
    database.init_db()
    yield


app = FastAPI(
    title="Monitor Cen E-commerce API",
    description="System monitorowania cen, analityki okazji i powiadomień e-commerce (FastAPI + PostgreSQL).",
    version=__version__,
    lifespan=lifespan,
)

app.mount("/static", StaticFiles(directory=str(STATIC_DIR)), name="static")
templates = Jinja2Templates(directory=str(TEMPLATES_DIR))


@app.get("/", response_class=HTMLResponse, include_in_schema=False)
def dashboard_page(request: Request) -> HTMLResponse:
    """Render the interactive Polish price monitoring dashboard."""
    return templates.TemplateResponse(request=request, name="index.html")


@app.get("/api/health", tags=["system"])
def health_check() -> dict[str, str]:
    """Liveness health check endpoint."""
    return {"status": "ok", "version": __version__}


@app.get("/api/stats", response_model=DashboardStatsOut, tags=["dashboard"])
def get_stats(db: Session = Depends(get_db)) -> DashboardStatsOut:
    """Return aggregated dashboard KPI statistics."""
    return get_dashboard_stats(db)


@app.get("/api/products", response_model=list[ProductOut], tags=["products"])
def list_products(
    active_only: bool | None = Query(default=None),
    store: str | None = Query(default=None),
    category: str | None = Query(default=None),
    below_target: bool | None = Query(default=None),
    db: Session = Depends(get_db),
) -> list[Product]:
    """List monitored products with optional filtering by active state, store, category, and deal status."""
    stmt = select(Product).order_by(Product.id.asc())

    if active_only is True:
        stmt = stmt.where(Product.is_active.is_(True))

    if store is not None and store.strip():
        stmt = stmt.where(func.lower(Product.store_name) == store.strip().lower())

    if category is not None and category.strip():
        stmt = stmt.where(func.lower(Product.category) == category.strip().lower())

    products = list(db.scalars(stmt).all())

    if below_target is True:
        products = [p for p in products if p.is_below_target]
    elif below_target is False:
        products = [p for p in products if not p.is_below_target]

    return products


@app.post(
    "/api/products",
    response_model=ProductOut,
    status_code=status.HTTP_201_CREATED,
    tags=["products"],
)
def create_product(
    payload: ProductCreate,
    db: Session = Depends(get_db),
) -> Product:
    """Create a new monitored product."""
    product = Product(**payload.model_dump())
    db.add(product)
    db.commit()
    db.refresh(product)
    return product


@app.get(
    "/api/products/{product_id}",
    response_model=ProductDetailOut,
    tags=["products"],
)
def get_product_detail(
    product_id: int,
    db: Session = Depends(get_db),
) -> Product:
    """Return full details, price history, and notifications for a single product."""
    stmt = (
        select(Product)
        .options(
            selectinload(Product.price_history),
            selectinload(Product.notifications).joinedload(NotificationLog.product),
        )
        .where(Product.id == product_id)
    )
    product = db.scalar(stmt)
    if product is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Product not found",
        )
    return product


@app.get(
    "/api/products/{product_id}/analytics",
    response_model=PriceAnalyticsOut,
    tags=["analytics"],
)
def get_product_analytics(
    product_id: int,
    db: Session = Depends(get_db),
) -> PriceAnalyticsOut:
    """Compute price trend, median, Deal Score (0-100), and purchase recommendation."""
    stmt = (
        select(Product)
        .options(selectinload(Product.price_history))
        .where(Product.id == product_id)
    )
    product = db.scalar(stmt)
    if product is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Product not found",
        )
    return compute_product_analytics(product)


@app.get(
    "/api/analytics/overview",
    response_model=AnalyticsOverviewOut,
    tags=["analytics"],
)
def get_analytics_summary(db: Session = Depends(get_db)) -> AnalyticsOverviewOut:
    """Return store-level breakdown, available categories, and top deals by Deal Score."""
    return get_analytics_overview(db)


@app.patch(
    "/api/products/{product_id}",
    response_model=ProductOut,
    tags=["products"],
)
def update_product(
    product_id: int,
    payload: ProductUpdate,
    db: Session = Depends(get_db),
) -> Product:
    """Partially update a monitored product (e.g. target price, category, or active state)."""
    product = db.get(Product, product_id)
    if product is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Product not found",
        )

    updates = payload.model_dump(exclude_unset=True)
    for field, value in updates.items():
        setattr(product, field, value)

    db.commit()
    db.refresh(product)
    return product


@app.delete(
    "/api/products/{product_id}",
    status_code=status.HTTP_204_NO_CONTENT,
    tags=["products"],
)
def delete_product(
    product_id: int,
    db: Session = Depends(get_db),
) -> Response:
    """Delete a monitored product and cascade-remove its history and notification logs."""
    product = db.get(Product, product_id)
    if product is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Product not found",
        )

    db.delete(product)
    db.commit()
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@app.post(
    "/api/products/{product_id}/check",
    response_model=CheckResultOut,
    tags=["monitoring"],
)
def trigger_product_check(
    product_id: int,
    db: Session = Depends(get_db),
) -> CheckResultOut:
    """Immediately fetch and record the current price for a single product."""
    product = db.get(Product, product_id)
    if product is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Product not found",
        )
    return check_product_price(db, product)


@app.post(
    "/api/check-all",
    response_model=list[CheckResultOut],
    tags=["monitoring"],
)
def trigger_check_all(db: Session = Depends(get_db)) -> list[CheckResultOut]:
    """Run price checks for all currently active monitored products."""
    return check_all_active_products(db)


@app.get(
    "/api/notifications",
    response_model=list[NotificationLogOut],
    tags=["notifications"],
)
def list_notifications(
    limit: int = Query(default=50, ge=1, le=500),
    db: Session = Depends(get_db),
) -> list[NotificationLog]:
    """Return recent alert notification logs ordered newest first."""
    stmt = (
        select(NotificationLog)
        .options(joinedload(NotificationLog.product))
        .order_by(NotificationLog.sent_at.desc(), NotificationLog.id.desc())
        .limit(limit)
    )
    return list(db.scalars(stmt).all())


@app.get("/api/export/json", tags=["portability"])
def export_products_json(db: Session = Depends(get_db)) -> list[dict[str, Any]]:
    """Export all monitored products as a portable JSON list."""
    return export_products_payload(db)


@app.post(
    "/api/import/json",
    response_model=ProductImportResultOut,
    tags=["portability"],
)
def import_products_json(
    items: list[dict[str, Any]],
    db: Session = Depends(get_db),
) -> ProductImportResultOut:
    """Import products from JSON with SSRF URL validation and duplicate URL skipping."""
    return import_products_payload(db, items)


@app.post("/api/seed", tags=["system"])
def seed_database(
    force: bool = Query(default=False),
    db: Session = Depends(get_db),
) -> dict[str, int]:
    """Seed database with realistic Polish e-commerce sample products and 30-day price history."""
    count = seed_sample_data(db, force=force)
    return {"seeded": count}
