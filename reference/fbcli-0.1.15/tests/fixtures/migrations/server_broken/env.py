"""Alembic environment for server broken fixture migrations."""

from __future__ import annotations

from alembic import context
from sqlalchemy import engine_from_config, pool

config = context.config


def run_migrations_online() -> None:
    connectable = config.attributes.get("connection", None)
    if connectable is None:
        connectable = engine_from_config(
            config.get_section(config.config_ini_section, {}),
            prefix="sqlalchemy.",
            poolclass=pool.NullPool,
        )

    version_table = config.get_main_option("version_table", "alembic_version_broken_fixture")
    with connectable.connect() as connection:
        context.configure(
            connection=connection,
            version_table=version_table,
        )
        with context.begin_transaction():
            context.run_migrations()


run_migrations_online()
