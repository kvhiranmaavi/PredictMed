
import os

from fastapi import HTTPException
from app.core.environment import BACKEND_ROOT  # load backend/.env first
from sqlalchemy import create_engine
from sqlalchemy.orm import DeclarativeBase, sessionmaker


class Base(DeclarativeBase):
    pass


DATABASE_URL = os.getenv("DATABASE_URL")
engine = create_engine(DATABASE_URL, pool_pre_ping=True) if DATABASE_URL else None
SessionLocal = sessionmaker(bind=engine, autoflush=False, expire_on_commit=False) if engine else None


def get_db():
    if SessionLocal is None:
        raise HTTPException(503, "Database is not configured. Set DATABASE_URL in backend/.env.")
    session = SessionLocal()
    try:
        yield session
    finally:
        session.close()


def require_database_url() -> str:
    if not DATABASE_URL:
        raise RuntimeError("DATABASE_URL is not configured; set it in the environment or backend/.env")
    return DATABASE_URL
