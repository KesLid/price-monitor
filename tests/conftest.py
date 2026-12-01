"""Shared pytest fixtures using isolated in-memory SQLite and ASGI TestClient."""

from __future__ import annotations

import os
from collections.abc import Generator

# Ensure importing app.database / app.main never attempts to connect to PostgreSQL.
os.environ["DATABASE_URL"] = "sqlite:///:memory:"

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session, sessionmaker

import app.database as database_module
from app.database import Base, create_db_engine, get_db


@pytest.fixture()
def db_session() -> Generator[Session, None, None]:
    """Provide an isolated in-memory SQLite session with all tables created."""
    engine = create_db_engine("sqlite:///:memory:")
    Base.metadata.create_all(bind=engine)
    TestingSessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=engine)
    session = TestingSessionLocal()
    try:
        yield session
    finally:
        session.close()
        Base.metadata.drop_all(bind=engine)
        engine.dispose()


@pytest.fixture()
def client(
    db_session: Session, monkeypatch: pytest.MonkeyPatch
) -> Generator[TestClient, None, None]:
    """Provide an in-process ASGI FastAPI TestClient backed by the test SQLite DB."""
    from app.main import app

    bind_engine = db_session.get_bind()
    monkeypatch.setattr(database_module, "engine", bind_engine)

    def _override_get_db() -> Generator[Session, None, None]:
        yield db_session

    app.dependency_overrides[get_db] = _override_get_db
    try:
        with TestClient(app) as test_client:
            yield test_client
    finally:
        app.dependency_overrides.clear()
