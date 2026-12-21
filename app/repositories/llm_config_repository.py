from sqlalchemy.orm import Session

from app.models.llm_config import LLMProvider, LLMProviderConfig


class LLMConfigRepository:
    """The only class that reads and writes AI providers and their saved models."""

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
        config.is_fallback = False  # a model cannot stand in for itself
        self.db.commit()
        self.db.refresh(config)
        return config

    def get_fallback(self) -> LLMProviderConfig | None:
        return self.db.query(LLMProviderConfig).filter_by(is_fallback=True).first()

    def set_fallback(self, config: LLMProviderConfig | None) -> None:
        """Make this one the only fallback, or have none."""
        self.db.query(LLMProviderConfig).update({LLMProviderConfig.is_fallback: False})
        if config is not None:
            config.is_fallback = True
        self.db.commit()

    def get_by_provider(self, slug: str) -> list[LLMProviderConfig]:
        return self.db.query(LLMProviderConfig).filter_by(provider=slug).order_by(LLMProviderConfig.id).all()

    def get_providers(self) -> list[LLMProvider]:
        return self.db.query(LLMProvider).order_by(LLMProvider.id).all()

    def get_provider(self, provider_id: int) -> LLMProvider | None:
        return self.db.get(LLMProvider, provider_id)

    def get_provider_by_slug(self, slug: str) -> LLMProvider | None:
        return self.db.query(LLMProvider).filter_by(slug=slug).first()

    def add_provider(self, provider: LLMProvider, first_model: LLMProviderConfig | None) -> LLMProvider:
        """Save a provider and its first model together, so a failure leaves neither behind."""
        self.db.add(provider)
        self.db.flush()
        if first_model is not None:
            self.db.add(first_model)
        self.db.commit()
        self.db.refresh(provider)
        return provider

    def save[T: (LLMProvider, LLMProviderConfig)](self, item: T) -> T:
        self.db.commit()
        self.db.refresh(item)
        return item

    def delete(self, item: LLMProvider | LLMProviderConfig) -> None:
        self.db.delete(item)
        self.db.commit()
