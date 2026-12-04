from collections.abc import Generator

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.pool import StaticPool

from app.db import get_db, get_redis
from app.main import app
from app.models import Base


class FakeRedis:
    """In-memory Redis stub for fast, isolated unit tests."""

    def __init__(self) -> None:
        self.store: dict[str, str] = {}

    def ping(self) -> bool:
        return True

    def get(self, key: str) -> str | None:
        return self.store.get(key)

    def setex(self, key: str, _ttl: int, value: str) -> bool:
        self.store[key] = value
        return True

    def delete(self, key: str) -> int:
        return 1 if self.store.pop(key, None) is not None else 0


@pytest.fixture()
def client() -> Generator[TestClient, None, None]:
    """Provide a FastAPI TestClient backed by in-memory SQLite and FakeRedis."""
    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    TestingSessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=engine)
    Base.metadata.create_all(bind=engine)
    fake_redis = FakeRedis()

    def override_get_db() -> Generator[Session, None, None]:
        db = TestingSessionLocal()
        try:
            yield db
        finally:
            db.close()

    app.dependency_overrides[get_db] = override_get_db
    app.dependency_overrides[get_redis] = lambda: fake_redis

    with TestClient(app) as test_client:
        yield test_client

    app.dependency_overrides.clear()


def test_health_and_ready(client: TestClient) -> None:
    health = client.get("/health")
    assert health.status_code == 200
    assert health.json()["status"] == "ok"

    ready = client.get("/ready")
    assert ready.status_code == 200
    assert ready.json() == {"status": "ready", "database": "ok", "redis": "ok"}


def test_metrics_endpoint(client: TestClient) -> None:
    client.get("/health")
    metrics = client.get("/metrics")
    assert metrics.status_code == 200
    assert "http_requests_total" in metrics.text


def test_link_crud_and_cache(client: TestClient) -> None:
    create_resp = client.post(
        "/api/v1/links",
        json={
            "title": "GitHub",
            "url": "https://github.com",
            "description": "Code hosting",
        },
    )
    assert create_resp.status_code == 201
    created = create_resp.json()
    link_id = created["id"]
    assert created["title"] == "GitHub"

    list_resp = client.get("/api/v1/links")
    assert list_resp.status_code == 200
    assert len(list_resp.json()) == 1

    # First read populates cache; second read hits cache
    first_get = client.get(f"/api/v1/links/{link_id}")
    second_get = client.get(f"/api/v1/links/{link_id}")
    assert first_get.status_code == 200
    assert second_get.status_code == 200
    assert second_get.json()["url"] == "https://github.com/"

    delete_resp = client.delete(f"/api/v1/links/{link_id}")
    assert delete_resp.status_code == 204

    missing_resp = client.get(f"/api/v1/links/{link_id}")
    assert missing_resp.status_code == 404
