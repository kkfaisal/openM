"""Database engine, session, and bootstrap."""
from __future__ import annotations

from sqlalchemy import create_engine, event
from sqlalchemy.orm import DeclarativeBase, sessionmaker

from .config import settings


class Base(DeclarativeBase):
    pass


connect_args = {}
if settings.database_url.startswith("sqlite"):
    connect_args["check_same_thread"] = False

engine = create_engine(
    settings.database_url,
    connect_args=connect_args,
    future=True,
)

# Enable foreign keys for SQLite (needed for relationships to cascade).
if settings.database_url.startswith("sqlite"):

    @event.listens_for(engine, "connect")
    def _set_sqlite_pragma(dbapi_connection, connection_record):  # noqa: ANN001
        cursor = dbapi_connection.cursor()
        cursor.execute("PRAGMA foreign_keys=ON")
        cursor.close()


SessionLocal = sessionmaker(bind=engine, autoflush=False, autocommit=False, future=True)


def get_db():
    """FastAPI dependency yielding a database session."""
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()


def init_db() -> None:
    """Create tables, seed the Core section, and load runtime settings."""
    from . import models  # noqa: F401  (ensure models are registered)
    from .config import set_openai_api_key
    from .seed import seed_if_empty

    Base.metadata.create_all(bind=engine)
    with SessionLocal() as db:
        seed_if_empty(db)
        # Load a previously-saved OpenAI key (set via the UI) into runtime.
        row = (
            db.query(models.SystemSetting)
            .filter(models.SystemSetting.key == "openai_api_key")
            .first()
        )
        if row and isinstance(row.value, dict) and row.value.get("value"):
            set_openai_api_key(row.value.get("value"))
