from app.core.encryption import decrypt_secret, encrypt_secret, mask_secret
from app.core.exceptions import LLMConfigConflictError, LLMConfigNotFoundError
from app.models.llm_config import LLMProviderConfig
from app.repositories.llm_config_repository import LLMConfigRepository
from app.schemas.llm_config import LLMConfigCreate, LLMConfigUpdate


class LLMConfigService:
    """Business rules for saved AI model settings.

    Rules: names are unique, API keys are encrypted, only one config is active,
    and the active config cannot be deleted.
    """

    def __init__(self, repo: LLMConfigRepository, encryption_key: str):
        self.repo = repo
        self.encryption_key = encryption_key

    def create(self, data: LLMConfigCreate) -> LLMProviderConfig:
        self._ensure_name_free(data.name)
        config = LLMProviderConfig(
            name=data.name,
            provider=data.provider,
            model=data.model,
            encrypted_api_key=encrypt_secret(data.api_key, self.encryption_key),
            is_active=False,  # a new config is saved first, then the user activates it
        )
        return self.repo.add(config)

    def list(self) -> list[LLMProviderConfig]:
        return self.repo.get_all()

    def get(self, config_id: int) -> LLMProviderConfig:
        config = self.repo.get_by_id(config_id)
        if config is None:
            raise LLMConfigNotFoundError(config_id)
        return config

    def update(self, config_id: int, data: LLMConfigUpdate) -> LLMProviderConfig:
        config = self.get(config_id)
        changes = data.model_dump(exclude_unset=True, exclude_none=True)

        if "name" in changes and changes["name"] != config.name:
            self._ensure_name_free(changes["name"])
        if "api_key" in changes:
            config.encrypted_api_key = encrypt_secret(changes.pop("api_key"), self.encryption_key)
        for field, value in changes.items():
            setattr(config, field, value)

        return self.repo.save(config)

    def delete(self, config_id: int) -> None:
        config = self.get(config_id)
        if config.is_active:
            raise LLMConfigConflictError("Activate another model before deleting this one")
        self.repo.delete(config)

    def activate(self, config_id: int) -> LLMProviderConfig:
        config = self.get(config_id)
        return self.repo.activate(config)

    def get_active(self) -> LLMProviderConfig | None:
        return self.repo.get_active()

    def get_api_key(self, config: LLMProviderConfig) -> str:
        """Decrypt the key. Used only when building a provider, never sent to the client."""
        return decrypt_secret(config.encrypted_api_key, self.encryption_key)

    def to_response(self, config: LLMProviderConfig) -> dict:
        return {
            "id": config.id,
            "name": config.name,
            "provider": config.provider,
            "model": config.model,
            "api_key_masked": mask_secret(self.get_api_key(config)),
            "is_active": config.is_active,
            "created_at": config.created_at,
            "updated_at": config.updated_at,
        }

    def _ensure_name_free(self, name: str) -> None:
        if self.repo.get_by_name(name) is not None:
            raise LLMConfigConflictError(f"A configuration named '{name}' already exists")
