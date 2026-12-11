"""FastAPI application factory and startup lifecycle for CPI Intelligence."""

from __future__ import annotations

import logging
import time
import uuid
from contextlib import asynccontextmanager

from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from sqlalchemy.engine import Engine

from backend.config import configure_logging
from backend.database import create_engine_from_url
from backend.graph import create_neo4j_driver
from backend.routes import router
from backend.service import CPIService

logger = logging.getLogger("cpi_intelligence.api")


def create_app(
    pg_engine: Engine | None = None,
    neo4j_driver=None,
    enable_neo4j_on_startup: bool = True,
) -> FastAPI:
    """Create and configure the FastAPI application with injected or default datastores."""
    configure_logging()

    @asynccontextmanager
    async def lifespan(application: FastAPI):
        engine = pg_engine or create_engine_from_url()
        driver = neo4j_driver
        owns_driver = False
        if driver is None and enable_neo4j_on_startup:
            driver = create_neo4j_driver()
            owns_driver = True

        application.state.cpi_service = CPIService(pg_engine=engine, neo4j_driver=driver)
        logger.info("CPI Intelligence API initialized.")
        try:
            yield
        finally:
            if owns_driver and driver is not None:
                driver.close()

    app = FastAPI(
        title="CPI Intelligence API",
        description="Evidence-aware, semantic-guided statistical retrieval engine over MoSPI CPI data (Base 2024 = 100).",
        version="1.0.0",
        lifespan=lifespan,
    )

    app.add_middleware(
        CORSMiddleware,
        allow_origins=[
            "http://localhost:5173",
            "http://127.0.0.1:5173",
            "http://localhost:3000",
            "http://127.0.0.1:3000",
        ],
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
    )

    @app.middleware("http")
    async def request_context_middleware(request: Request, call_next):
        request_id = request.headers.get("X-Request-ID") or str(uuid.uuid4())
        request.state.request_id = request_id
        t0 = time.perf_counter()
        response = await call_next(request)
        duration_ms = round((time.perf_counter() - t0) * 1000, 2)
        response.headers["X-Request-ID"] = request_id
        logger.info(
            "http_request request_id=%s method=%s path=%s status=%s duration_ms=%s",
            request_id,
            request.method,
            request.url.path,
            response.status_code,
            duration_ms,
        )
        return response

    @app.exception_handler(Exception)
    async def safe_exception_handler(request: Request, exc: Exception) -> JSONResponse:
        request_id = getattr(request.state, "request_id", "unknown")
        logger.error("Unhandled API exception request_id=%s error=%s", request_id, type(exc).__name__)
        return JSONResponse(
            status_code=500,
            content={
                "request_id": request_id,
                "status": "TOOL_ERROR",
                "error": "We're temporarily unable to retrieve the requested statistics. Please try again.",
            },
        )

    app.include_router(router)
    return app


app = create_app()
