#!/usr/bin/env python3
"""Apply Alembic migrations (``alembic upgrade head``) using DATABASE_URL.

    python scripts/init_database.py
"""
import _common  # noqa: F401  (adds backend/ to sys.path)

from alembic import command
from alembic.config import Config

from app.config import get_settings


def main() -> None:
    cfg = Config(str(_common.BACKEND / "alembic.ini"))
    cfg.set_main_option("script_location", str(_common.BACKEND / "migrations"))
    cfg.set_main_option("sqlalchemy.url", get_settings().database_url.replace("%", "%%"))
    command.upgrade(cfg, "head")
    print("Database is up to date.")


if __name__ == "__main__":
    main()
