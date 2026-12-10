import logging
from contextlib import asynccontextmanager

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse

from audit_agent.api.routes import router
from audit_agent.domain.errors import NotFoundError
from audit_agent.infrastructure.config import settings
from audit_agent.infrastructure.db import init_db

logger = logging.getLogger(__name__)


@asynccontextmanager
async def lifespan(_app: FastAPI):
    init_db()
    if not settings.webhook_secret:
        logger.warning("AUDIT_WEBHOOK_SECRET is empty; the API accepts unsigned run requests")
    yield


def create_app() -> FastAPI:
    app = FastAPI(
        title=settings.app_name,
        version="0.1.0",
        description="Multi-agent code audit service triggered from CI.",
        lifespan=lifespan,
    )
    app.include_router(router, prefix="/api/v1")

    @app.exception_handler(NotFoundError)
    async def _not_found(_request: Request, exc: NotFoundError) -> JSONResponse:
        return JSONResponse(
            status_code=404,
            content={"detail": str(exc)},
        )

    @app.get("/")
    def root() -> dict[str, str]:
        return {
            "name": settings.app_name,
            "docs": "/docs",
            "health": "/api/v1/health",
        }

    return app
