# CloudPulse API — End-to-End DevOps & CI/CD Project

[![CI/CD Pipeline](https://github.com/Ahmed-drissi/cloudpulse-devops-pipeline/actions/workflows/ci-cd.yml/badge.svg)](https://github.com/Ahmed-drissi/cloudpulse-devops-pipeline/actions/workflows/ci-cd.yml)

A production-style containerized microservice (**FastAPI + PostgreSQL + Redis + Nginx**) featuring a multi-stage non-root Docker build, Prometheus metrics, health/readiness probes, and an automated GitHub Actions CI/CD pipeline with Trivy vulnerability scanning and GHCR publishing.

## Architecture

```mermaid
flowchart LR
    Client([Client / Browser]) --> Nginx[Nginx Reverse Proxy :8080]
    Nginx --> API[FastAPI App :8000]
    API -->|Read-Through Cache| Redis[(Redis 7)]
    API -->|Persistence| Postgres[(PostgreSQL 16)]
    API -->|/metrics| Prom([Prometheus Scraper])
```

### CI/CD Pipeline Flow

```mermaid
flowchart LR
    PR[Push / Pull Request] --> Lint[Ruff Lint]
    Lint --> Test[Pytest Suite]
    Test --> Build[Docker Multi-Stage Build]
    Build --> Scan[Trivy Vulnerability Scan]
    Scan -->|main branch| Push[Push to GHCR]
    Push --> Deploy[Production Deploy Gate]
```

## Tech Stack

- **Application:** Python 3.12, FastAPI, SQLAlchemy 2.0, Pydantic v2, Prometheus Client
- **Data & Caching:** PostgreSQL 16, Redis 7 (read-through caching with graceful fallback)
- **Reverse Proxy:** Nginx 1.27 with security headers
- **Containers:** Multi-stage `Dockerfile` (non-root user, built-in `HEALTHCHECK`), Docker Compose
- **CI/CD & Security:** GitHub Actions, Ruff, Pytest, Trivy container scanner, GitHub Container Registry (`ghcr.io`)

## Quick Start (Local)

1. **Copy environment variables:**
   ```bash
   cp .env.example .env
   ```

2. **Start the full stack with Docker Compose:**
   ```bash
   docker compose up --build -d
   ```

3. **Verify the endpoints:**
   - Liveness probe: `http://localhost:8080/health`
   - Readiness probe (DB + Redis): `http://localhost:8080/ready`
   - Prometheus metrics: `http://localhost:8080/metrics`
   - Interactive API docs (Swagger): `http://localhost:8080/docs`

4. **Test the CRUD + Redis cache flow:**
   ```bash
   curl -X POST http://localhost:8080/api/v1/links \
     -H "Content-Type: application/json" \
     -d '{"title": "Docker Docs", "url": "https://docs.docker.com", "description": "Container docs"}'

   curl http://localhost:8080/api/v1/links
   ```

5. **Stop the stack:**
   ```bash
   docker compose down -v
   ```

## Running Tests Locally (Without Docker)

```bash
python -m venv .venv
# Windows PowerShell: .venv\Scripts\Activate.ps1
# Linux/macOS: source .venv/bin/activate
pip install -r requirements-dev.txt
ruff check .
pytest -v
```

## Key DevOps Design Decisions

- **Multi-stage Dockerfile:** Separates build dependencies from the minimal `python:3.12-slim` runtime image to reduce attack surface and image size.
- **Non-root container execution:** Runs `uvicorn` as UID `10001` (`appuser`) instead of `root`.
- **Health vs. Readiness probes:** `/health` confirms the process is alive; `/ready` verifies live PostgreSQL and Redis connectivity for orchestrator traffic routing.
- **Shift-left container security:** GitHub Actions builds the image locally and runs **Trivy** (`CRITICAL` / `HIGH`, ignoring unfixed) *before* pushing to `ghcr.io`.
- **Health-checked Compose startup:** `api` waits for `postgres` and `redis` to pass their healthchecks (`service_healthy`), and `nginx` waits for `api`.
