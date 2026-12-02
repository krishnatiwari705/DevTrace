
"""SQLAlchemy database engine and session configuration."""

from __future__ import annotations

from sqlalchemy import Engine, create_engine
from sqlalchemy.orm import DeclarativeBase, Session, sessionmaker

from devtrace.config import DatabaseSettings


class Base(DeclarativeBase):
    """Base class for all SQLAlchemy ORM models."""


def create_database_engine(
    settings: DatabaseSettings | None = None,
) -> Engine | None:
    """Create the PostgreSQL engine when database integration is enabled."""
    settings = settings or DatabaseSettings.from_environment()

    if not settings.enabled:
        return None

    if not settings.database_url:
        raise ValueError("Database URL is required when PostgreSQL is enabled.")

    return create_engine(
        settings.database_url,
        echo=settings.echo,
        pool_pre_ping=True,
        pool_size=5,
        max_overflow=10,
    )


def create_session_factory(
    engine: Engine,
) -> sessionmaker[Session]:
    """Create a reusable SQLAlchemy session factory."""
    return sessionmaker(
        bind=engine,
        autoflush=False,
        expire_on_commit=False,
    )
