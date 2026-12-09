"""Alembic environment — async-aware. Reads DB URL from settings."""

from __future__ import annotations

import asyncio
import logging

from sqlalchemy import pool
from sqlalchemy.engine import Connection
from sqlalchemy.ext.asyncio import async_engine_from_config

from alembic import context
from nexus_api.config import get_settings
from nexus_api.db.base import Base
from nexus_api.db.models import *  # noqa: F403  -- registers metadata
from nexus_api.logging import configure_logging

config = context.config

# Spec 099 (2.1): la cadena común, como la app, y no la configuración de
# logging de ``alembic.ini``, que escribe texto plano. El motor de SQLAlchemy se queda en
# WARNING: con la raíz en INFO escribiría cada sentencia con sus parámetros.
configure_logging()
logging.getLogger("sqlalchemy.engine").setLevel(logging.WARNING)

# WP-15: las migraciones exigen una conexión de sesión (locks DDL, DO
# blocks) — jamás a través de un pooler en modo transaction. Con PgBouncer
# delante, ``NEXUS_DATABASE_URL_DIRECT`` apunta al Postgres real.
_settings = get_settings()
_url = _settings.database_url_direct or _settings.database_url
# ``%`` → ``%%``: set_main_option pasa por configparser, que trata ``%``
# como interpolación. Una password url-encodeada (p. ej. la gestionada por
# RDS en Aurora) contiene ``%xx`` y revienta sin este escape; configparser
# lo des-escapa al leer, así que la URL llega intacta al engine.
config.set_main_option("sqlalchemy.url", _url.replace("%", "%%"))

target_metadata = Base.metadata


def run_migrations_offline() -> None:
    url = config.get_main_option("sqlalchemy.url")
    context.configure(
        url=url,
        target_metadata=target_metadata,
        literal_binds=True,
        dialect_opts={"paramstyle": "named"},
        compare_type=True,
    )
    with context.begin_transaction():
        context.run_migrations()


def do_run_migrations(connection: Connection) -> None:
    context.configure(
        connection=connection,
        target_metadata=target_metadata,
        compare_type=True,
    )
    with context.begin_transaction():
        context.run_migrations()


async def run_async_migrations() -> None:
    connectable = async_engine_from_config(
        config.get_section(config.config_ini_section, {}),
        prefix="sqlalchemy.",
        poolclass=pool.NullPool,
    )

    async with connectable.connect() as connection:
        await connection.run_sync(do_run_migrations)

    await connectable.dispose()


def run_migrations_online() -> None:
    asyncio.run(run_async_migrations())


if context.is_offline_mode():
    run_migrations_offline()
else:
    run_migrations_online()
