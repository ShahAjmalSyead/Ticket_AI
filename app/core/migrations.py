from sqlalchemy import Engine, inspect, text

from app.core.database import Base
from app.models.knowledge import text_fingerprint
from app.models.llm_config import BUILTIN_PROVIDERS, LLMProvider

CONFIGS = "llm_provider_configs"


def init_database(engine: Engine) -> None:
    """Create missing tables, then upgrade older ones. Safe to run on every start."""
    Base.metadata.create_all(bind=engine)
    _upgrade_ticket_statuses(engine)
    _upgrade_llm_configs(engine)
    _upgrade_builtin_providers(engine)
    # Columns that older traces and tickets do not have stay empty for them.
    _add_columns(
        engine,
        "llm_traces",
        {
            "error_message": "TEXT",
            "scores": "JSON",
            "usage_estimated": "BOOLEAN",
            "input_cost": "FLOAT",
            "output_cost": "FLOAT",
        },
    )
    _add_columns(
        engine,
        "tickets",
        {
            "escalated_at": "TIMESTAMP WITH TIME ZONE",
            "escalation_reason": "VARCHAR(500)",
            "owner_id": "INTEGER",
            "assigned_to_id": "INTEGER REFERENCES users (id) ON DELETE SET NULL",
            "assigned_at": "TIMESTAMP WITH TIME ZONE",
            "accepted_at": "TIMESTAMP WITH TIME ZONE",
            "resolved_at": "TIMESTAMP WITH TIME ZONE",
        },
    )
    _add_columns(engine, "reply_drafts", {"sent_at": "TIMESTAMP WITH TIME ZONE"})
    _add_columns(
        engine,
        "workflow_runs",
        {
            "finished_at": "TIMESTAMP WITH TIME ZONE",
            "busy_until": "TIMESTAMP WITH TIME ZONE",
            "recovery_log": "JSON",
            "stats": "JSON",
        },
    )
    _add_columns(engine, "users", {"is_service": "BOOLEAN NOT NULL DEFAULT FALSE"})
    _add_columns(
        engine,
        "knowledge_documents",
        {"content_hash": "VARCHAR(64)", "updated_at": "TIMESTAMP WITH TIME ZONE"},
    )
    _fill_document_fingerprints(engine)
    with engine.begin() as connection:  # create_all makes these indexes only for a new table
        connection.execute(
            text("CREATE INDEX IF NOT EXISTS ix_knowledge_documents_content_hash ON knowledge_documents (content_hash)")
        )
        connection.execute(
            text("CREATE INDEX IF NOT EXISTS ix_tickets_assigned_to_id ON tickets (assigned_to_id)")
        )


def _fill_document_fingerprints(engine: Engine) -> None:
    """Older documents have no fingerprint yet. It is made from their saved chunks."""
    with engine.begin() as connection:
        missing = connection.scalars(text("SELECT id FROM knowledge_documents WHERE content_hash IS NULL")).all()
        for document_id in missing:
            chunks = connection.scalars(
                text("SELECT content FROM knowledge_chunks WHERE document_id = :id ORDER BY chunk_index"),
                {"id": document_id},
            ).all()
            connection.execute(
                text("UPDATE knowledge_documents SET content_hash = :hash WHERE id = :id"),
                {"hash": text_fingerprint(list(chunks)), "id": document_id},
            )


# Ticket statuses added after the first release, with the names the database stores them under.
NEW_TICKET_STATUSES = ["UNDER_REVIEW", "NEEDS_INFORMATION"]


def _upgrade_ticket_statuses(engine: Engine) -> None:
    """Add the new statuses to the database's status type. PostgreSQL only; SQLite stores plain text."""
    if engine.dialect.name != "postgresql":
        return
    with engine.begin() as connection:
        for name in NEW_TICKET_STATUSES:
            connection.execute(text(f"ALTER TYPE ticketstatus ADD VALUE IF NOT EXISTS '{name}'"))


def _upgrade_llm_configs(engine: Engine) -> None:
    """Let saved models belong to any provider (create_all never changes an existing table)."""
    inspector = inspect(engine)
    columns = {column["name"]: column for column in inspector.get_columns(CONFIGS)}
    changes = []
    if "base_url" not in columns:
        changes.append("ADD COLUMN base_url VARCHAR(300)")
    if "is_fallback" not in columns:
        changes.append("ADD COLUMN is_fallback BOOLEAN NOT NULL DEFAULT FALSE")
    if engine.dialect.name == "postgresql":  # SQLite cannot alter columns; it is only used for tests
        if columns["provider"]["type"].length < 30:
            changes.append("ALTER COLUMN provider TYPE VARCHAR(30)")
        if not columns["encrypted_api_key"]["nullable"]:
            changes.append("ALTER COLUMN encrypted_api_key DROP NOT NULL")
        if not inspector.get_foreign_keys(CONFIGS):
            changes.append(
                "ADD CONSTRAINT fk_llm_provider_configs_provider "
                "FOREIGN KEY (provider) REFERENCES llm_providers (slug)"
            )
    _alter(engine, CONFIGS, changes)


def _upgrade_builtin_providers(engine: Engine) -> None:
    """Add built-in providers that are newer than the database, and update the names of the others."""
    table = LLMProvider.__table__
    with engine.begin() as connection:
        saved = {row.slug: row for row in connection.execute(table.select())}
        for builtin in BUILTIN_PROVIDERS:
            row = saved.get(builtin["slug"])
            if any(r.name.lower() == builtin["name"].lower() and r is not row for r in saved.values()):
                continue  # the user gave this name to a provider of their own, which is left as it is
            if row is None:
                connection.execute(table.insert().values(**builtin, is_builtin=True))
            elif row.is_builtin or row.base_url == builtin["base_url"]:
                # A provider the user added at the same address becomes the built-in one, with its key and models.
                connection.execute(
                    table.update().where(table.c.id == row.id).values(name=builtin["name"], is_builtin=True)
                )


def _add_columns(engine: Engine, table: str, new: dict[str, str]) -> None:
    existing = {column["name"] for column in inspect(engine).get_columns(table)}
    _alter(engine, table, [f"ADD COLUMN {name} {kind}" for name, kind in new.items() if name not in existing])


def _alter(engine: Engine, table: str, changes: list[str]) -> None:
    with engine.begin() as connection:  # all changes succeed together or not at all
        for change in changes:
            connection.execute(text(f"ALTER TABLE {table} {change}"))
