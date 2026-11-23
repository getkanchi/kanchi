import os
import sys

from alembic import context
from sqlalchemy import pool

# Add parent directory to path to import our models
sys.path.insert(0, os.path.dirname(os.path.dirname(__file__)))

# Import our models and config
from config import Config
from database import (
    Base,
    UTCDateTime,
    compare_server_default,
    create_database_engine,
    migration_lock,
)

# this is the Alembic Config object, which provides
# access to the values within the .ini file in use.
config = context.config

# The URL comes from DatabaseManager.run_migrations when the app migrates its own
# database, else (the alembic command line) from DATABASE_URL via Config. It is kept out
# of the ini options on purpose: those go through configparser interpolation, which
# rejects a "%" (a percent-encoded password) with a ValueError.
database_url = config.attributes.get("database_url") or Config.from_env().database_url

# Interpret the config file for Python logging.
# This line sets up loggers basically.
# if config.config_file_name is not None:
#     fileConfig(config.config_file_name)

# add your model's MetaData object here
# for 'autogenerate' support
# This enables Alembic to auto-detect model changes
target_metadata = Base.metadata

# other values from the config, defined by the needs of env.py,
# can be acquired:
# my_important_option = config.get_main_option("my_important_option")
# ... etc.


def render_item(type_, obj, autogen_context):
    """Render the models' UTCDateTime as the plain column type it stands for."""
    if type_ == "type" and isinstance(obj, UTCDateTime):
        return "sa.DateTime(timezone=True)"
    return False


def run_migrations_offline() -> None:
    """Run migrations in 'offline' mode.

    This configures the context with just a URL
    and not an Engine, though an Engine is acceptable
    here as well.  By skipping the Engine creation
    we don't even need a DBAPI to be available.

    Calls to context.execute() here emit the given string to the
    script output.

    """
    context.configure(
        url=database_url,
        target_metadata=target_metadata,
        literal_binds=True,
        dialect_opts={"paramstyle": "named"},
        render_item=render_item,
    )

    with context.begin_transaction():
        context.run_migrations()


def run_migrations_online() -> None:
    """Run migrations in 'online' mode.

    In this scenario we need to create an Engine
    and associate a connection with the context.

    """
    connectable = create_database_engine(database_url, poolclass=pool.NullPool)

    with connectable.connect() as connection, migration_lock(connection):
        context.configure(
            connection=connection,
            target_metadata=target_metadata,
            render_item=render_item,
            compare_server_default=compare_server_default,
        )

        with context.begin_transaction():
            context.run_migrations()


if context.is_offline_mode():
    run_migrations_offline()
else:
    run_migrations_online()
