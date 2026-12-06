from __future__ import annotations

import os
import re
from logging.config import fileConfig

from alembic import context
from sqlalchemy import engine_from_config, pool, text

from app import models  # noqa: F401
from app.core.config import get_settings
from app.db.base import Base

_SCHEMA_NAME_RE = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*$")

config = context.config
settings = get_settings()
configured_database_url = config.get_main_option("sqlalchemy.url")
env_database_url = os.getenv("DATABASE_URL")
path_override_requested = os.getenv("TRISHUL_DB_PATH") or os.getenv("TRISHUL_DATA_DIR")
database_url = (
    env_database_url
    or (settings.database_url if path_override_requested else None)
    or configured_database_url
    or settings.database_url
)

raw_version_table = (os.getenv("TRISHUL_ALEMBIC_VERSION_TABLE") or "").strip()
if raw_version_table and not _SCHEMA_NAME_RE.fullmatch(raw_version_table):
    raise ValueError(
        f"Invalid TRISHUL_ALEMBIC_VERSION_TABLE identifier: {raw_version_table!r}"
    )
version_table = raw_version_table or "alembic_version"

raw_db_schema = (os.getenv("TRISHUL_DB_SCHEMA") or "").strip()
if raw_db_schema and not _SCHEMA_NAME_RE.fullmatch(raw_db_schema):
    raise ValueError(f"Invalid TRISHUL_DB_SCHEMA identifier: {raw_db_schema!r}")
db_schema: str | None = raw_db_schema or None

is_sqlite_url = database_url.strip().lower().startswith("sqlite")
is_postgres_url = database_url.strip().lower().startswith(("postgresql", "postgres://", "postgres+"))
effective_schema = db_schema if is_postgres_url else None

if config.config_file_name is not None and not config.attributes.get("use_existing_app_logging"):
    fileConfig(config.config_file_name)

config.set_main_option("sqlalchemy.url", database_url)
target_metadata = Base.metadata


def run_migrations_offline() -> None:
    configure_kwargs: dict[str, object] = {
        "url": database_url,
        "target_metadata": target_metadata,
        "literal_binds": True,
        "compare_type": True,
        "render_as_batch": is_sqlite_url,
        "dialect_opts": {"paramstyle": "named"},
        "version_table": version_table,
    }
    if effective_schema:
        configure_kwargs["version_table_schema"] = effective_schema
        configure_kwargs["include_schemas"] = True

    context.configure(**configure_kwargs)

    with context.begin_transaction():
        context.run_migrations()


def run_migrations_online() -> None:
    connect_args: dict[str, object] = {}
    if is_sqlite_url:
        connect_args["check_same_thread"] = False
    elif effective_schema:
        connect_args["options"] = f"-csearch_path={effective_schema},public"

    connectable = engine_from_config(
        config.get_section(config.config_ini_section, {}),
        prefix="sqlalchemy.",
        poolclass=pool.NullPool,
        future=True,
        connect_args=connect_args,
    )

    with connectable.connect() as connection:
        is_conn_sqlite = connection.dialect.name == "sqlite"
        is_conn_postgres = connection.dialect.name == "postgresql"
        conn_schema = db_schema if is_conn_postgres else None

        configure_kwargs: dict[str, object] = {
            "connection": connection,
            "target_metadata": target_metadata,
            "compare_type": True,
            "render_as_batch": is_conn_sqlite,
            "version_table": version_table,
        }
        if conn_schema:
            configure_kwargs["version_table_schema"] = conn_schema
            configure_kwargs["include_schemas"] = True

        context.configure(**configure_kwargs)

        with context.begin_transaction():
            if conn_schema:
                connection.execute(text(f'SET search_path TO "{conn_schema}", public'))
            context.run_migrations()


if context.is_offline_mode():
    run_migrations_offline()
else:
    run_migrations_online()
