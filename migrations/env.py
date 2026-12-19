from alembic import context
from app.config import Settings
from app.models import metadata
from sqlalchemy import create_engine, pool


def include_name(name, type_, parent_names):
    return type_ != "schema" or name == metadata.schema


engine = create_engine(
    Settings().postgres_url(), poolclass=pool.NullPool, hide_parameters=True
)
with engine.begin() as connection:
    connection.exec_driver_sql("CREATE SCHEMA IF NOT EXISTS dealpilot")
    context.configure(
        connection=connection,
        target_metadata=metadata,
        include_schemas=True,
        include_name=include_name,
        version_table_schema=metadata.schema,
    )
    with context.begin_transaction():
        context.run_migrations()
