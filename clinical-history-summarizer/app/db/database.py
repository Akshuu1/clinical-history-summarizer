"""
SQLAlchemy engine and session factory.
Reads DATABASE_URL from environment (via .env / pydantic-settings).
"""

from __future__ import annotations

import os
import re
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker, DeclarativeBase
from dotenv import load_dotenv

load_dotenv()

DATABASE_URL: str | None = os.environ.get("DATABASE_URL")
if not DATABASE_URL:
    raise ValueError(
        "DATABASE_URL environment variable is not set. "
        "Add it to your .env file or your deployment environment "
        "variables before starting the application."
    )
# Hosts hand out postgres:// or postgresql://; use the psycopg2 driver for both.
DATABASE_URL = re.sub(r"^postgres(ql)?://", "postgresql+psycopg2://", DATABASE_URL)

# SQLite (for trying the app without Postgres) has no connection pool settings.
_pool = {} if DATABASE_URL.startswith("sqlite") else {"pool_size": 5, "max_overflow": 10}
engine = create_engine(
    DATABASE_URL,
    pool_pre_ping=True,     # detect stale connections
    hide_parameters=True,   # keep note text out of error messages and logs
    **_pool,
)

SessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=engine)


class Base(DeclarativeBase):
    """Base class for all SQLAlchemy ORM models."""
    pass


def get_db():
    """FastAPI dependency — yields a DB session and closes it after the request."""
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()
