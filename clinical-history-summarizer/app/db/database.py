"""
SQLAlchemy engine and session factory.
Reads DATABASE_URL from environment (via .env / pydantic-settings).
"""

from __future__ import annotations

import os
import re
from fastapi import HTTPException
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker, DeclarativeBase
from dotenv import load_dotenv

load_dotenv()

# Missing configuration must not stop the app from starting: the web page and
# /ready still need to load and say what is wrong.
DATABASE_URL = os.environ.get("DATABASE_URL", "")

# Hosts hand out postgres:// or postgresql://; use the psycopg2 driver for both.
DATABASE_URL = re.sub(r"^postgres(ql)?://", "postgresql+psycopg2://", DATABASE_URL)

# SQLite (for trying the app without Postgres) has no connection pool settings.
_pool = {} if DATABASE_URL.startswith("sqlite") else {"pool_size": 5, "max_overflow": 10}
engine = create_engine(
    DATABASE_URL,
    pool_pre_ping=True,     # detect stale connections
    hide_parameters=True,   # keep note text out of error messages and logs
    **_pool,
) if DATABASE_URL else None

SessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=engine)


class Base(DeclarativeBase):
    """Base class for all SQLAlchemy ORM models."""
    pass


def get_db():
    """FastAPI dependency — yields a DB session and closes it after the request."""
    if engine is None:
        raise HTTPException(503, "No database is configured. Set DATABASE_URL on the server.")
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()
