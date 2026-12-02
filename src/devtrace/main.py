"""ASGI application entry point and resource lifecycle."""

from __future__ import annotations

from contextlib import asynccontextmanager

from fastapi import FastAPI

from devtrace.api.routes import router
from devtrace.config import DatabaseSettings
from devtrace.database import create_database_engine, create_session_factory
from devtrace.security.approval import ApprovalStore


@asynccontextmanager
async def lifespan(app: FastAPI):
    """Initialize shared resources on startup and release them on shutdown."""

    settings = DatabaseSettings.from_environment()
    engine = create_database_engine(settings)

    app.state.database_engine = engine
    app.state.session_factory = (
        create_session_factory(engine) if engine is not None else None
    )
    app.state.approval_store = (
        ApprovalStore(app.state.session_factory)
        if app.state.session_factory is not None
        else None
    )

    try:
        yield
    finally:
        if engine is not None:
            engine.dispose()


app = FastAPI(
    title="DevTrace",
    version="0.1.0",
    description=(
        "Evidence-grounded CI/CD failure investigation "
        "with deterministic analysis and optional AI."
    ),
    lifespan=lifespan,
)

app.include_router(router)