import logging
import re
import time
import uuid
from contextlib import asynccontextmanager

from fastapi import FastAPI, Request, Response
from fastapi.middleware.cors import CORSMiddleware
from prometheus_client import CONTENT_TYPE_LATEST, generate_latest
from sqlalchemy import text
from sqlalchemy.exc import OperationalError

from .config import get_settings
from .database import Base, engine
from .logging_config import configure_logging
from .metrics import LATENCY, REQUESTS
from .migrate import run_migrations
from .routers import auth, tasks, workspaces

log = logging.getLogger("taskflow")
settings = get_settings()
QUIET_PATHS = {"/health", "/ready", "/metrics"}
REQUEST_ID = re.compile(r"^[A-Za-z0-9._-]{1,64}$")


def init_db(retries: int = 30, delay: float = 2.0) -> None:
    """Bring the schema up to date, waiting for the database to accept connections (Docker / Kubernetes)."""
    for attempt in range(retries):
        try:
            if settings.auto_migrate:
                run_migrations(engine)
            else:
                Base.metadata.create_all(bind=engine)
            return
        except OperationalError:
            if attempt == retries - 1:
                raise
            log.warning("Database not ready yet, retrying", extra={"status": attempt + 1})
            time.sleep(delay)


@asynccontextmanager
async def lifespan(_: FastAPI):
    configure_logging(settings.log_level)
    settings.validate_for_runtime()
    init_db()
    log.info("TaskFlow API started", extra={"path": settings.environment})
    yield


app = FastAPI(title="TaskFlow API", version="2.0.0", lifespan=lifespan)

app.add_middleware(
    CORSMiddleware,
    allow_origins=[o.strip() for o in settings.cors_origins.split(",")],
    allow_methods=["*"],
    allow_headers=["*"],
    expose_headers=["X-Request-ID"],
)


@app.middleware("http")
async def observe(request: Request, call_next):
    """Request ID, structured access log and Prometheus metrics for every request."""
    incoming = request.headers.get("x-request-id", "")
    request_id = incoming if REQUEST_ID.match(incoming) else uuid.uuid4().hex[:16]
    started = time.perf_counter()
    status_code = 500
    try:
        response = await call_next(request)
        status_code = response.status_code
        response.headers["X-Request-ID"] = request_id
        return response
    finally:
        elapsed = time.perf_counter() - started
        route = request.scope.get("route")
        path = route.path if route else "unmatched"  # the route template keeps metric cardinality bounded
        REQUESTS.labels(request.method, path, str(status_code)).inc()
        LATENCY.labels(request.method, path).observe(elapsed)
        if path not in QUIET_PATHS:
            log.info(
                "request",
                extra={
                    "request_id": request_id,
                    "method": request.method,
                    "path": request.url.path,
                    "status": status_code,
                    "duration_ms": round(elapsed * 1000, 1),
                },
            )


app.include_router(auth.router)
app.include_router(workspaces.router)
app.include_router(tasks.router)


@app.get("/health", tags=["ops"])
def health():
    """Liveness probe."""
    return {"status": "ok"}


@app.get("/ready", tags=["ops"])
def ready():
    """Readiness probe: verifies the database connection."""
    with engine.connect() as conn:
        conn.execute(text("SELECT 1"))
    return {"status": "ready"}


@app.get("/metrics", tags=["ops"], include_in_schema=False)
def metrics():
    """Prometheus scrape endpoint. Not routed through the public ingress; scrape it inside the cluster."""
    return Response(generate_latest(), media_type=CONTENT_TYPE_LATEST)
