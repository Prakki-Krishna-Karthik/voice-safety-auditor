from __future__ import annotations

import os
from logging.config import fileConfig

from alembic import context
from sqlalchemy import engine_from_config, pool

config = context.config
if config.config_file_name is not None:
    fileConfig(config.config_file_name)


def run_migrations_offline() -> None:
    url = os.getenv("VOICEGUARD_DATABASE_URL", config.get_main_option("sqlalchemy.url"))
    url = url.replace("postgresql://", "postgresql+psycopg://", 1)
    context.configure(url=url, literal_binds=True, dialect_opts={"paramstyle": "named"})
    with context.begin_transaction():
        context.run_migrations()


def run_migrations_online() -> None:
    section = config.get_section(config.config_ini_section, {})
    section["sqlalchemy.url"] = os.getenv("VOICEGUARD_DATABASE_URL", section.get("sqlalchemy.url"))
    section["sqlalchemy.url"] = section["sqlalchemy.url"].replace("postgresql://", "postgresql+psycopg://", 1)
    connectable = engine_from_config(section, prefix="sqlalchemy.", poolclass=pool.NullPool)
    with connectable.connect() as connection:
        context.configure(connection=connection, target_metadata=None)
        with context.begin_transaction():
            context.run_migrations()


if context.is_offline_mode():
    run_migrations_offline()
else:
    run_migrations_online()
