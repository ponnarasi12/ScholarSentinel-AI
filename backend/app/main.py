"""FastAPI application entry point for ScholarSentinel AI (Stage 1)."""

from contextlib import asynccontextmanager
import logging
from fastapi import FastAPI, Request, status
from fastapi.encoders import jsonable_encoder
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from starlette.exceptions import HTTPException as StarletteHTTPException

from app.config import settings
from app.database import init_db
from app.routes.health import router as health_router
from app.routes.research import router as research_router

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s | %(levelname)s | %(name)s | %(message)s",
)
logger = logging.getLogger("scholarsentinel")


@asynccontextmanager
async def lifespan(_: FastAPI):
    """Initialize SQLite tables when the backend server starts."""
    logger.info("Initializing SQLite database at %s", settings.database_path)
    init_db()
    logger.info("Database initialization complete")
    yield


app = FastAPI(
    title=settings.app_name,
    version=settings.app_version,
    description="Autonomous Research Intelligence and Literature Management Agent",
    lifespan=lifespan,
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=list(settings.cors_origins),
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)


@app.exception_handler(StarletteHTTPException)
async def http_exception_handler(_: Request, exc: StarletteHTTPException) -> JSONResponse:
    """Return consistent JSON errors for HTTP exceptions."""
    return JSONResponse(
        status_code=exc.status_code,
        content={"error": exc.detail, "status_code": exc.status_code},
    )


@app.exception_handler(RequestValidationError)
async def validation_exception_handler(_: Request, exc: RequestValidationError) -> JSONResponse:
    """Return consistent JSON errors when request input fails validation."""
    return JSONResponse(
        status_code=422,
        content={
            "error": "Validation error",
            "details": jsonable_encoder(exc.errors()),
            "status_code": 422,
        },
    )


@app.exception_handler(Exception)
async def unexpected_exception_handler(_: Request, exc: Exception) -> JSONResponse:
    """Catch unexpected server errors safely without crashing or leaking secrets."""
    logger.exception("Unhandled exception: %s", exc)
    return JSONResponse(
        status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
        content={
            "error": "Internal server error",
            "status_code": status.HTTP_500_INTERNAL_SERVER_ERROR,
        },
    )


app.include_router(health_router, prefix="/api")
app.include_router(research_router, prefix="/api")


@app.get("/", tags=["Root"])
def read_root() -> dict:
    """Provide basic service metadata and pointers to health and API docs."""
    return {
        "app_name": settings.app_name,
        "version": settings.app_version,
        "stage": settings.stage_label,
        "health_endpoint": "/api/health",
        "docs_url": "/docs",
    }
