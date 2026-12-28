"""Schema migration entry point; databases are configured by environment."""
import os
from alembic import context
from app.store import make_engine, metadata

if context.is_offline_mode():
    raise RuntimeError("Use online schema migration against an explicitly configured database")
url = context.config.attributes.get("local_database") or os.environ["ACP_DATABASE_URL"]
engine=make_engine(url)
try:
    with engine.connect() as connection:
        context.configure(connection=connection,target_metadata=metadata,compare_type=True)
        with context.begin_transaction():
            context.run_migrations()
finally:
    engine.dispose()
