"""FastAPI application entry point, structured logging, request IDs, CORS, and health/readiness checks."""
from contextlib import asynccontextmanager
import logging
import time
import uuid

from fastapi import APIRouter, FastAPI, Request, status
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from sqlalchemy import text
from sqlalchemy.exc import OperationalError, ProgrammingError

from .config import FRONTEND_ORIGIN, SEED_DEMO_USERS
from .core.redis import redis_ping
from .database import SessionLocal
from .routers import account, admin, agencies, ai, analytics, auth, campaigns, creators, notifications, reports, revenue
from .seed import seed_demo_users

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s %(levelname)s %(name)s %(message)s",
)
log = logging.getLogger("creatoriq")


@asynccontextmanager
async def lifespan(app: FastAPI):
    """Handle application startup tasks such as optional demo user seeding."""
    if SEED_DEMO_USERS:
        try:
            with SessionLocal() as db:
                seed_demo_users(db)
        except (OperationalError, ProgrammingError):
            log.error("Database tables not found. Run: alembic upgrade head")
    yield


app = FastAPI(title="CreatorIQ API", version="0.3.0", lifespan=lifespan)

_allowed_origins = [o.strip() for o in FRONTEND_ORIGIN.split(",") if o.strip()] or ["http://localhost:5173"]
app.add_middleware(
    CORSMiddleware,
    allow_origins=_allowed_origins,
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)


@app.middleware("http")
async def request_id_and_logging_middleware(request: Request, call_next):
    """Attach a unique X-Request-ID header and log structured request timing."""
    req_id = request.headers.get("X-Request-ID") or str(uuid.uuid4())
    request.state.request_id = req_id
    start = time.perf_counter()
    response = await call_next(request)
    elapsed_ms = round((time.perf_counter() - start) * 1000, 1)
    response.headers["X-Request-ID"] = req_id
    log.info(
        "request_id=%s method=%s path=%s status=%s duration_ms=%s",
        req_id,
        request.method,
        request.url.path,
        response.status_code,
        elapsed_ms,
    )
    return response


@app.exception_handler(Exception)
async def unhandled_exception_handler(request: Request, exc: Exception):
    """Return a clean JSON error with request_id without leaking internal stack traces."""
    req_id = getattr(request.state, "request_id", "unknown")
    log.exception("Unhandled error request_id=%s path=%s", req_id, request.url.path)
    return JSONResponse(
        status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
        content={"detail": "Internal server error", "request_id": req_id},
    )


v1_router = APIRouter(prefix="/api/v1")
legacy_router = APIRouter(prefix="/api", include_in_schema=False)

for r in (auth, account, creators, agencies, admin, analytics, campaigns, revenue, notifications, reports, ai):
    v1_router.include_router(r.router)
    legacy_router.include_router(r.router)

app.include_router(v1_router)
app.include_router(legacy_router)


@app.get("/api/v1/health", tags=["Health"])
@app.get("/api/health", tags=["Health"], include_in_schema=False)
def health():
    """Check database and Redis connectivity and report overall service status."""
    db_ok = False
    try:
        with SessionLocal() as db:
            db.execute(text("SELECT 1"))
            db_ok = True
    except Exception:
        db_ok = False
    redis_ok = redis_ping()
    return {
        "status": "ok" if (db_ok and redis_ok) else "degraded",
        "database": "ok" if db_ok else "error",
        "redis": "ok" if redis_ok else "error",
    }


@app.get("/api/v1/ready", tags=["Health"])
def readiness():
    """Kubernetes/load-balancer readiness probe: returns 503 if PostgreSQL is unreachable."""
    try:
        with SessionLocal() as db:
            db.execute(text("SELECT 1"))
        return {"ready": True, "database": "ok"}
    except Exception:
        return JSONResponse(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            content={"ready": False, "database": "error"},
        )
