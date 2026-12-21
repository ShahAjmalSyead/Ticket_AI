from sqlalchemy import Engine, inspect, text

from app.core.database import Base

CONFIGS = "llm_provider_configs"


def init_database(engine: Engine) -> None:
    """Create missing tables, then upgrade older ones. Safe to run on every start."""
    Base.metadata.create_all(bind=engine)
    _upgrade_llm_configs(engine)
    # Older traces have no error message or scores, and older tickets no escalation. They stay empty.
    _add_columns(engine, "llm_traces", {"error_message": "TEXT", "scores": "JSON"})
    _add_columns(
        engine, "tickets", {"escalated_at": "TIMESTAMP WITH TIME ZONE", "escalation_reason": "VARCHAR(500)"}
    )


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


def _add_columns(engine: Engine, table: str, new: dict[str, str]) -> None:
    existing = {column["name"] for column in inspect(engine).get_columns(table)}
    _alter(engine, table, [f"ADD COLUMN {name} {kind}" for name, kind in new.items() if name not in existing])


def _alter(engine: Engine, table: str, changes: list[str]) -> None:
    with engine.begin() as connection:  # all changes succeed together or not at all
        for change in changes:
            connection.execute(text(f"ALTER TABLE {table} {change}"))
