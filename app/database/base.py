"""Declarative base shared by all ORM models (Phase 2 models import this)."""

from sqlalchemy.orm import DeclarativeBase


class Base(DeclarativeBase):
    """Base class for PostgreSQL-backed models."""
