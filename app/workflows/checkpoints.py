"""Where the workflow saves its progress. A paused or interrupted run can then resume from its last step."""

from functools import lru_cache

from langgraph.checkpoint.memory import InMemorySaver

from app.core.config import settings


@lru_cache(maxsize=1)
def get_checkpointer():
    """PostgreSQL in the app, so progress survives a restart. In-memory when the database is not PostgreSQL (tests)."""
    if not settings.database_url.startswith("postgresql"):
        return InMemorySaver()

    from langgraph.checkpoint.postgres import PostgresSaver
    from psycopg_pool import ConnectionPool

    # SQLAlchemy writes the URL as postgresql+psycopg://; the plain driver wants postgresql://
    conninfo = settings.database_url.replace("postgresql+psycopg://", "postgresql://", 1)
    pool = ConnectionPool(conninfo, kwargs={"autocommit": True, "prepare_threshold": 0}, open=True)
    saver = PostgresSaver(pool)
    saver.setup()  # creates the checkpoint tables if they do not exist yet
    return saver
