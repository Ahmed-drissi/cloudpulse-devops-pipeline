import json
import logging
import time
from contextlib import asynccontextmanager
from typing import Annotated

import redis
from fastapi import Depends, FastAPI, HTTPException, Request, Response, status
from prometheus_client import CONTENT_TYPE_LATEST, Counter, Histogram, generate_latest
from sqlalchemy import text
from sqlalchemy.orm import Session

from app.config import settings
from app.db import engine, get_db, get_redis
from app.models import Base, Link
from app.schemas import LinkCreate, LinkResponse

logging.basicConfig(
    level=settings.log_level.upper(),
    format="%(asctime)s %(levelname)s %(name)s %(message)s",
)
logger = logging.getLogger(settings.app_name)

REQUEST_COUNT = Counter(
    "http_requests_total",
    "Total HTTP requests",
    ["method", "path", "status_code"],
)
REQUEST_LATENCY = Histogram(
    "http_request_duration_seconds",
    "HTTP request latency in seconds",
    ["method", "path"],
)

CACHE_TTL_SECONDS = 60


@asynccontextmanager
async def lifespan(_: FastAPI):
    """Create database tables on startup."""
    Base.metadata.create_all(bind=engine)
    logger.info("Application started in %s mode", settings.app_env)
    yield


app = FastAPI(
    title="CloudPulse API",
    version="0.1.0",
    description="Containerized FastAPI microservice with PostgreSQL, Redis, and metrics.",
    lifespan=lifespan,
)

DbSession = Annotated[Session, Depends(get_db)]
RedisClient = Annotated[redis.Redis, Depends(get_redis)]


@app.middleware("http")
async def record_metrics(request: Request, call_next):
    """Record Prometheus request count and latency for every HTTP request."""
    start = time.perf_counter()
    response = await call_next(request)
    elapsed = time.perf_counter() - start
    path = request.url.path
    REQUEST_COUNT.labels(request.method, path, response.status_code).inc()
    REQUEST_LATENCY.labels(request.method, path).observe(elapsed)
    return response


@app.get("/health", tags=["observability"])
def health_check() -> dict[str, str]:
    """Liveness probe."""
    return {"status": "ok", "service": settings.app_name}


@app.get("/ready", tags=["observability"])
def readiness_check(db: DbSession, cache: RedisClient) -> dict[str, str]:
    """Readiness probe verifying PostgreSQL and Redis connectivity."""
    try:
        db.execute(text("SELECT 1"))
    except Exception as exc:
        logger.error("Database readiness check failed: %s", exc)
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="database_unavailable",
        ) from exc

    try:
        cache.ping()
    except Exception as exc:
        logger.error("Redis readiness check failed: %s", exc)
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="redis_unavailable",
        ) from exc

    return {"status": "ready", "database": "ok", "redis": "ok"}


@app.get("/metrics", tags=["observability"])
def metrics() -> Response:
    """Expose Prometheus metrics."""
    return Response(content=generate_latest(), media_type=CONTENT_TYPE_LATEST)


@app.post(
    "/api/v1/links",
    response_model=LinkResponse,
    status_code=status.HTTP_201_CREATED,
    tags=["links"],
)
def create_link(payload: LinkCreate, db: DbSession) -> Link:
    """Create a new link in the database."""
    link = Link(
        title=payload.title,
        url=str(payload.url),
        description=payload.description,
    )
    db.add(link)
    db.commit()
    db.refresh(link)
    return link


@app.get("/api/v1/links", response_model=list[LinkResponse], tags=["links"])
def list_links(db: DbSession) -> list[Link]:
    """List all stored links ordered by newest first."""
    return db.query(Link).order_by(Link.id.desc()).all()


@app.get("/api/v1/links/{link_id}", response_model=LinkResponse, tags=["links"])
def get_link(link_id: int, db: DbSession, cache: RedisClient) -> LinkResponse:
    """Fetch a single link by ID using Redis read-through caching."""
    cache_key = f"link:{link_id}"
    try:
        cached = cache.get(cache_key)
        if cached:
            return LinkResponse(**json.loads(cached))
    except redis.RedisError as exc:
        logger.warning("Redis read failed for %s: %s", cache_key, exc)

    link = db.query(Link).filter(Link.id == link_id).first()
    if not link:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Link not found")

    serialized = LinkResponse.model_validate(link)
    try:
        cache.setex(cache_key, CACHE_TTL_SECONDS, serialized.model_dump_json())
    except redis.RedisError as exc:
        logger.warning("Redis write failed for %s: %s", cache_key, exc)

    return serialized


@app.delete("/api/v1/links/{link_id}", status_code=status.HTTP_204_NO_CONTENT, tags=["links"])
def delete_link(link_id: int, db: DbSession, cache: RedisClient) -> Response:
    """Delete a link by ID and invalidate its cache entry."""
    link = db.query(Link).filter(Link.id == link_id).first()
    if not link:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Link not found")

    db.delete(link)
    db.commit()

    try:
        cache.delete(f"link:{link_id}")
    except redis.RedisError as exc:
        logger.warning("Redis delete failed for link:%s: %s", link_id, exc)

    return Response(status_code=status.HTTP_204_NO_CONTENT)
