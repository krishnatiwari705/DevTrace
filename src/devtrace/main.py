
"""ASGI application entry point and resource lifecycle."""

from __future__ import annotations

from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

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

# Allow the local Next.js frontend to communicate with FastAPI.
app.add_middleware(
    CORSMiddleware,
    allow_origins=[
        "http://localhost:3000",
        "http://127.0.0.1:3000",
    ],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

app.include_router(router)
