"""Database initialization utility: ensures target PostgreSQL database exists and seeds defaults."""

import logging

import psycopg
from sqlalchemy.engine import make_url

from app.core.config import get_settings
from app.db.seed import seed_default_locations
from app.db.session import SessionLocal

logger = logging.getLogger(__name__)


def ensure_database_exists() -> bool:
    """Create the configured PostgreSQL database if it does not already exist."""
    settings = get_settings()
    url = make_url(settings.sqlalchemy_database_url)
    if not url.drivername.startswith("postgresql"):
        return False

    db_name = url.database
    if not db_name:
        raise ValueError("DATABASE_URL must specify a database name.")

    admin_url = url.set(drivername="postgresql", database="postgres").render_as_string(
        hide_password=False
    )
    with psycopg.connect(admin_url, autocommit=True) as conn:
        with conn.cursor() as cur:
            cur.execute("SELECT 1 FROM pg_database WHERE datname = %s", (db_name,))
            exists = cur.fetchone() is not None
            if not exists:
                # Safe identifier quoting via psycopg.sql
                from psycopg import sql

                cur.execute(sql.SQL("CREATE DATABASE {}").format(sql.Identifier(db_name)))
                logger.info("Created PostgreSQL database '%s'", db_name)
                return True
    return False


def seed_database() -> int:
    """Seed initial monitored locations."""
    with SessionLocal() as db:
        inserted = seed_default_locations(db)
        logger.info("Seeded %d monitored locations", inserted)
        return inserted


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO)
    created = ensure_database_exists()
    print(f"Database ready (newly_created={created})")
