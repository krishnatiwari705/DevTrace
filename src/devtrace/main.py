"""ASGI application entry point."""

from fastapi import FastAPI

from devtrace.api.routes import router


app = FastAPI(
    title="DevTrace",
    version="0.1.0",
    description=(
        "Deterministic and explainable CI/CD log analysis. "
        "AI agents and integrations are intentionally deferred."
    ),
)
app.include_router(router)

