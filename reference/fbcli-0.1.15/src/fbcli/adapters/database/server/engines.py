"""Server database engine and session factory creation."""

from __future__ import annotations

from collections.abc import Callable

from sqlalchemy import create_engine
from sqlalchemy.orm import Session, sessionmaker

SessionFactory = Callable[[], Session]


def open_server(db_url: str) -> SessionFactory:
    """Create server engine and sessionmaker for PostgreSQL or SQL Server."""
    engine = create_engine(db_url, pool_pre_ping=True)
    return sessionmaker(bind=engine, autoflush=False, autocommit=False)
