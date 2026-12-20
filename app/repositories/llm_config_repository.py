from sqlalchemy.orm import Session

from app.models.llm_config import LLMProviderConfig


class LLMConfigRepository:
    """The only class that reads and writes the llm_provider_configs table."""

    def __init__(self, db: Session):
        self.db = db

    def add(self, config: LLMProviderConfig) -> LLMProviderConfig:
        self.db.add(config)
        self.db.commit()
        self.db.refresh(config)
        return config

    def get_all(self) -> list[LLMProviderConfig]:
        return self.db.query(LLMProviderConfig).order_by(LLMProviderConfig.id).all()

    def get_by_id(self, config_id: int) -> LLMProviderConfig | None:
        return self.db.get(LLMProviderConfig, config_id)

    def get_by_name(self, name: str) -> LLMProviderConfig | None:
        return self.db.query(LLMProviderConfig).filter(LLMProviderConfig.name == name).first()

    def get_active(self) -> LLMProviderConfig | None:
        return (
            self.db.query(LLMProviderConfig)
            .filter(LLMProviderConfig.is_active.is_(True))
            .first()
        )

    def activate(self, config: LLMProviderConfig) -> LLMProviderConfig:
        """Make this one active and turn all others off, in one save."""
        self.db.query(LLMProviderConfig).update({LLMProviderConfig.is_active: False})
        config.is_active = True
        self.db.commit()
        self.db.refresh(config)
        return config

    def save(self, config: LLMProviderConfig) -> LLMProviderConfig:
        self.db.commit()
        self.db.refresh(config)
        return config

    def delete(self, config: LLMProviderConfig) -> None:
        self.db.delete(config)
        self.db.commit()
