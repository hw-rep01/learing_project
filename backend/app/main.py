"""
FastAPI application entry point.

- Wires routers under a configurable API prefix
- CORS from settings, security headers, request logging
- Global exception handling with clean JSON errors
- Bootstrap admin creation on startup
- Swagger docs at /docs (OpenAPI)
"""
import logging
import time
import uuid

from fastapi import FastAPI, Request, status
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from sqlalchemy import select

from app.core.config import get_settings
from app.core.constants import UserRole
from app.core.database import SessionLocal, init_db
from app.core.security import hash_password
from app.models.user import User

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s | %(levelname)-7s | %(name)s | %(message)s",
)
logger = logging.getLogger("app")

settings = get_settings()

app = FastAPI(
    title=settings.APP_NAME,
    description=(
        "AI-powered academic study platform: content management, four-stage AI "
        "study companion, exam simulation, progress tracking and notifications. "
        "Everything is configurable via environment variables or the admin API."
    ),
    version="1.0.0",
    debug=settings.DEBUG,
    docs_url="/docs",
    redoc_url="/redoc",
    openapi_url="/openapi.json",
)

# --------------------------------------------------------------- #
# Middleware
# --------------------------------------------------------------- #
app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.CORS_ORIGINS,
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)


@app.middleware("http")
async def security_and_timing(request: Request, call_next):
    """Add hardening headers and measure request latency."""
    start = time.perf_counter()
    request_id = uuid.uuid4().hex[:12]
    try:
        response = await call_next(request)
    except Exception:  # defensive – logged below by global handler anyway
        raise
    elapsed_ms = (time.perf_counter() - start) * 1000
    response.headers["X-Request-ID"] = request_id
    response.headers["X-Content-Type-Options"] = "nosniff"
    response.headers["X-Frame-Options"] = "DENY"
    response.headers["Referrer-Policy"] = "no-referrer"
    response.headers["Content-Security-Policy"] = (
        "default-src 'self'; img-src 'self' data:; style-src 'self' 'unsafe-inline'"
    )
    logger.info("%s %s %s %.1fms rid=%s", request.method, request.url.path,
                response.status_code, elapsed_ms, request_id)
    return response


# --------------------------------------------------------------- #
# Exception handlers – consistent error shape
# --------------------------------------------------------------- #
@app.exception_handler(RequestValidationError)
async def validation_handler(request: Request, exc: RequestValidationError):
    """Return 422 with a readable list of field errors."""
    return JSONResponse(
        status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
        content={
            "error": "validation_error",
            "message": "Invalid request data",
            "details": [
                {"field": ".".join(str(p) for p in e["loc"][1:]), "msg": e["msg"]}
                for e in exc.errors()
            ],
        },
    )


@app.exception_handler(Exception)
async def unhandled_handler(request: Request, exc: Exception):
    """Catch-all so internals never leak to clients."""
    logger.exception("Unhandled error on %s %s: %s", request.method, request.url.path, exc)
    return JSONResponse(
        status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
        content={"error": "internal_error", "message": "An unexpected error occurred."},
    )


# --------------------------------------------------------------- #
# Routers
# --------------------------------------------------------------- #
from app.api.routes.admin import admin_router, notifications_router  # noqa: E402
from app.api.routes.auth import router as auth_router, users_router  # noqa: E402
from app.api.routes.content import lectures_router, router as courses_router  # noqa: E402
from app.api.routes.progress import router as progress_router  # noqa: E402
from app.api.routes.study import router as study_router  # noqa: E402

for r in (auth_router, users_router, courses_router, lectures_router, study_router,
          progress_router, notifications_router, admin_router):
    app.include_router(r, prefix=settings.API_V1_PREFIX)


@app.get("/", tags=["Meta"])
def root():
    """Service banner & pointers."""
    return {
        "name": settings.APP_NAME,
        "status": "ok",
        "docs": "/docs",
        "health": "/health",
    }


@app.get("/health", tags=["Meta"])
def health():
    """Liveness/readiness probe including a DB roundtrip."""
    try:
        with SessionLocal() as db:
            db.execute(select(1))
        db_ok = True
    except Exception:
        db_ok = False
    payload = {"status": "ok" if db_ok else "degraded", "database": db_ok}
    return JSONResponse(status_code=200 if db_ok else 503, content=payload)


def bootstrap_admin() -> None:
    """Create the configured first-admin account if no users exist yet."""
    with SessionLocal() as db:
        exists = db.scalar(select(User).limit(1))
        if exists is None:
            admin = User(
                email=settings.FIRST_ADMIN_EMAIL.lower(),
                full_name="Platform Administrator",
                hashed_password=hash_password(settings.FIRST_ADMIN_PASSWORD),
                role=UserRole.ADMIN,
            )
            db.add(admin)
            db.commit()
            logger.info("Bootstrap admin created: %s", settings.FIRST_ADMIN_EMAIL)


@app.on_event("startup")
def on_startup() -> None:
    """Initialize schema + admin account."""
    init_db()
    bootstrap_admin()
    logger.info("%s started (AI provider: %s)", settings.APP_NAME, settings.AI_PROVIDER)
