import re
import time

from app.core.encryption import EncryptionError, decrypt_secret, encrypt_secret, mask_secret
from app.core.exceptions import (
    AIProviderError,
    LLMConfigConflictError,
    LLMConfigInvalidError,
    LLMConfigNotFoundError,
    LLMProviderNotFoundError,
)
from app.integrations.base import AIProvider, ChatMessage
from app.integrations.factory import create_provider
from app.integrations.model_catalog import chat_models, starting_models
from app.models.llm_config import LLMProvider, LLMProviderConfig
from app.repositories.llm_config_repository import LLMConfigRepository
from app.schemas.llm_config import (
    ConnectionTestRequest,
    LLMConfigCreate,
    LLMConfigUpdate,
    LLMProviderCreate,
    LLMProviderUpdate,
)
from app.services.support_tools import LOOKUP_TICKET

SLUG_LENGTH = 30
KEY_AGAIN = "Enter the API key again when you change the provider or base URL"


class LLMConfigService:
    """Business rules for AI providers and their saved models.

    Rules: names are unique, API keys are encrypted, only one model is active,
    and the active model cannot be deleted.

    A saved key is only ever sent to the address it was saved for. The app has no login, so
    otherwise anyone who can open it could point a provider at their own server and collect keys.
    """

    def __init__(self, repo: LLMConfigRepository, encryption_key: str):
        self.repo = repo
        self.encryption_key = encryption_key

    # ---- Models ----

    def create(self, data: LLMConfigCreate) -> LLMProviderConfig:
        self._ensure_name_free(data.name)
        provider = self._provider_by_slug(data.provider)
        base_url = data.base_url or None
        self._check_model(provider, data.model, base_url, data.api_key)
        return self.repo.add(self._new_model(data.name, provider.slug, data.model, base_url, data.api_key))

    def list(self) -> list[LLMProviderConfig]:
        return self.repo.get_all()

    def get(self, config_id: int) -> LLMProviderConfig:
        config = self.repo.get_by_id(config_id)
        if config is None:
            raise LLMConfigNotFoundError(config_id)
        return config

    def update(self, config_id: int, data: LLMConfigUpdate) -> LLMProviderConfig:
        config = self.get(config_id)
        if data.name and data.name != config.name:
            self._ensure_name_free(data.name)
        provider, model, base_url, api_key = self._with_changes(config, data)
        self._check_model(provider, model, base_url, api_key, ignore_id=config.id)

        config.name = data.name or config.name
        config.provider = provider.slug
        config.model = model
        config.base_url = base_url
        if data.api_key:
            config.encrypted_api_key = self._encrypt(data.api_key)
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

    def get_fallback(self) -> LLMProviderConfig | None:
        return self.repo.get_fallback()

    def set_fallback(self, config_id: int) -> LLMProviderConfig:
        config = self.get(config_id)
        if config.is_active:
            raise LLMConfigConflictError("This model is in use. Choose a different one as the fallback")
        self.repo.set_fallback(config)
        return config

    def clear_fallback(self) -> None:
        self.repo.set_fallback(None)

    def to_response(self, config: LLMProviderConfig) -> dict:
        provider = self._provider_by_slug(config.provider)
        own_key = self._decrypt(config.encrypted_api_key)
        key, _ = self._connection(provider, config.base_url, own_key)
        return {
            "id": config.id,
            "name": config.name,
            "provider": config.provider,
            "provider_name": provider.name,
            "model": config.model,
            "base_url": config.base_url,
            "api_key_masked": mask_secret(key) if key else None,
            "key_source": "model" if own_key else "provider" if key else "none",
            "is_active": config.is_active,
            "is_fallback": config.is_fallback,
            "created_at": config.created_at,
            "updated_at": config.updated_at,
        }

    # ---- Providers ----

    def list_providers(self) -> "list[LLMProvider]":
        return self.repo.get_providers()

    def create_provider(self, data: LLMProviderCreate) -> LLMProvider:
        self._ensure_provider_name_free(data.name)
        self._ensure_address(data.api_format, data.base_url)
        provider = LLMProvider(
            slug=self._new_slug(data.name),
            name=data.name,
            api_format=data.api_format,
            base_url=data.base_url or None,
            encrypted_api_key=self._encrypt(data.api_key) if data.api_key else None,
            is_builtin=False,
        )
        first_model = None
        if data.model:
            name = data.model_name or f"{data.name} {data.model}"[:100]
            self._ensure_name_free(name)
            self._ensure_key(provider, None, None)
            first_model = self._new_model(name, provider.slug, data.model, None, None)
        return self.repo.add_provider(provider, first_model)

    def update_provider(self, provider_id: int, data: LLMProviderUpdate) -> LLMProvider:
        provider = self.get_provider(provider_id)
        name = data.name or provider.name
        base_url = provider.base_url if data.base_url is None else data.base_url or None

        if provider.is_builtin and (name != provider.name or base_url != provider.base_url):
            raise LLMConfigInvalidError("Only the API key of a built-in provider can be changed")
        if name.lower() != provider.name.lower():
            self._ensure_provider_name_free(name)
        if base_url != provider.base_url:
            self._ensure_address(provider.api_format, base_url)
            if provider.encrypted_api_key and not data.api_key:
                raise LLMConfigInvalidError(KEY_AGAIN)
            own_keys = [
                m.name for m in self.repo.get_by_provider(provider.slug) if m.encrypted_api_key and not m.base_url
            ]
            if own_keys:
                raise LLMConfigConflictError(
                    "These models have their own API key, which would be sent to the new address: "
                    f"{', '.join(own_keys)}. Delete them, or give them their own base URL, first"
                )
        provider.name = name
        provider.base_url = base_url
        if data.api_key:
            provider.encrypted_api_key = self._encrypt(data.api_key)
        return self.repo.save(provider)

    def delete_provider(self, provider_id: int) -> None:
        provider = self.get_provider(provider_id)
        if provider.is_builtin:
            raise LLMConfigConflictError("Built-in providers cannot be deleted")
        if self.repo.get_by_provider(provider.slug):
            raise LLMConfigConflictError("Delete this provider's models first")
        self.repo.delete(provider)

    def list_models(self, provider: LLMProvider, api_key: str | None, configured: str | None, timeout: float) -> dict:
        """The models the key can use, read from the provider. Without a working key, the starting list."""
        key = api_key or self._decrypt(provider.encrypted_api_key)
        message = None
        if key:
            client = self._build(provider, "", None, key, timeout)
            try:
                if models := chat_models(client.list_models()):
                    return {"models": models, "live": True}
                message = f"{provider.name} returned no chat models for this key."
            except AIProviderError as exc:
                message = str(exc)
        return {"models": starting_models(provider.slug, configured), "live": False, "message": message}

    def provider_to_response(self, provider: LLMProvider, configured_model: str | None = None) -> dict:
        key = self._decrypt(provider.encrypted_api_key)
        available = starting_models(provider.slug, configured_model)
        return {
            "id": provider.id,
            "slug": provider.slug,
            "name": provider.name,
            "api_format": provider.api_format,
            "base_url": provider.base_url,
            "api_key_masked": mask_secret(key) if key else None,
            "is_builtin": provider.is_builtin,
            "suggested_model": configured_model or next(iter(available), None),
            "available_models": available,
            "models": [self.to_response(m) for m in self.repo.get_by_provider(provider.slug)],
        }

    # ---- Using a model ----

    def build(self, config: LLMProviderConfig, timeout_seconds: float) -> AIProvider:
        """The client for a saved model, using its provider's format, address and key."""
        provider = self._provider_by_slug(config.provider)
        own_key = self._decrypt(config.encrypted_api_key)
        return self._build(provider, config.model, config.base_url, own_key, timeout_seconds)

    def test_connection(self, data: ConnectionTestRequest, timeout_seconds: float) -> dict:
        """Send one short message, with a tool attached because ticket analysis needs tools."""
        client = self._build(*self._to_test(data), timeout_seconds)
        started = time.perf_counter()
        try:
            client.chat([ChatMessage(role="user", content="Reply with the word OK.")], [LOOKUP_TICKET])
            ok, message = True, f"Connected. {client.label} answered with '{client.model}'."
        except AIProviderError as exc:
            ok, message = False, str(exc)
        return {"ok": ok, "message": message, "latency_ms": round((time.perf_counter() - started) * 1000)}

    def _to_test(self, data: ConnectionTestRequest) -> tuple[LLMProvider, str, str | None, str | None]:
        """The provider, model, base URL and own key to try."""
        if data.config_id is not None:
            return self._with_changes(self.get(data.config_id), data)
        if not data.model:
            raise LLMConfigInvalidError("Enter a model ID")
        if data.provider:
            return self._provider_by_slug(data.provider), data.model, data.base_url or None, data.api_key
        if not data.api_format:
            raise LLMConfigInvalidError("Choose a provider")
        self._ensure_address(data.api_format, data.base_url)
        unsaved = LLMProvider(
            slug="new",
            name=data.provider_name or "The provider",
            api_format=data.api_format,
            base_url=data.base_url or None,
        )
        return unsaved, data.model, None, data.api_key

    def _with_changes(
        self, config: LLMProviderConfig, data: LLMConfigUpdate | ConnectionTestRequest
    ) -> tuple[LLMProvider, str, str | None, str | None]:
        """A saved model's provider, model, base URL and own key, with the changes in `data` applied."""
        provider = self._provider_by_slug(data.provider or config.provider)
        base_url = config.base_url if data.base_url is None else data.base_url or None
        moved = provider.slug != config.provider or base_url != config.base_url
        if moved and config.encrypted_api_key and not data.api_key:
            raise LLMConfigInvalidError(KEY_AGAIN)
        return provider, data.model or config.model, base_url, data.api_key or self._decrypt(config.encrypted_api_key)

    def _build(
        self, provider: LLMProvider, model: str, base_url: str | None, own_key: str | None, timeout_seconds: float
    ) -> AIProvider:
        self._ensure_key(provider, base_url, own_key)
        key, url = self._connection(provider, base_url, own_key)
        return create_provider(
            provider.slug,
            key or "",
            model,
            timeout_seconds,
            base_url=url,
            api_format=provider.api_format,
            label=provider.name,
        )

    # ---- Rules ----

    def _connection(
        self, provider: LLMProvider, base_url: str | None, own_key: str | None
    ) -> tuple[str | None, str | None]:
        """The key and address a model uses. The shared key never goes to a model's own address."""
        if base_url:
            return own_key, base_url
        return own_key or self._decrypt(provider.encrypted_api_key), provider.base_url

    def _ensure_address(self, api_format: str, base_url: str | None) -> None:
        if api_format == "openai" and not base_url:
            raise LLMConfigInvalidError("Enter the provider's API base URL")

    def _ensure_key(self, provider: LLMProvider, base_url: str | None, own_key: str | None) -> None:
        if base_url and not own_key and provider.encrypted_api_key:
            raise LLMConfigInvalidError("A model with its own base URL needs its own API key")
        key, url = self._connection(provider, base_url, own_key)
        # Local servers such as Ollama speak the OpenAI format and need no key.
        if not key and not (provider.api_format == "openai" and url):
            raise LLMConfigInvalidError(f"Enter an API key for {provider.name}")

    def _check_model(
        self,
        provider: LLMProvider,
        model: str,
        base_url: str | None,
        own_key: str | None,
        ignore_id: int | None = None,
    ) -> None:
        """The model must have a key and must not repeat a saved one (same model, address and key)."""
        self._ensure_key(provider, base_url, own_key)
        wanted = self._connection(provider, base_url, own_key)
        for other in self.repo.get_by_provider(provider.slug):
            if other.id == ignore_id or other.model != model:
                continue
            try:
                same = self._connection(provider, other.base_url, self._decrypt(other.encrypted_api_key)) == wanted
            except EncryptionError:
                continue  # an unreadable old key must not block saving a new one
            if same:
                raise LLMConfigConflictError(f"This model is already saved as '{other.name}'")

    def _new_model(
        self, name: str, slug: str, model: str, base_url: str | None, api_key: str | None
    ) -> LLMProviderConfig:
        return LLMProviderConfig(
            name=name,
            provider=slug,
            model=model,
            base_url=base_url,
            encrypted_api_key=self._encrypt(api_key) if api_key else None,
            is_active=False,  # a new model is saved first, then the user activates it
        )

    def _new_slug(self, name: str) -> str:
        base = re.sub(r"[^a-z0-9]+", "-", name.lower()).strip("-")[:SLUG_LENGTH] or "provider"
        slug, number = base, 2
        while self.repo.get_provider_by_slug(slug) is not None:
            suffix = f"-{number}"
            slug, number = base[: SLUG_LENGTH - len(suffix)] + suffix, number + 1
        return slug

    def _provider_by_slug(self, slug: str) -> LLMProvider:
        provider = self.repo.get_provider_by_slug(slug)
        if provider is None:
            raise LLMConfigInvalidError(f"Unknown provider: {slug}")
        return provider

    def get_provider(self, provider_id: int) -> LLMProvider:
        provider = self.repo.get_provider(provider_id)
        if provider is None:
            raise LLMProviderNotFoundError(provider_id)
        return provider

    def _ensure_name_free(self, name: str) -> None:
        if self.repo.get_by_name(name) is not None:
            raise LLMConfigConflictError(f"A configuration named '{name}' already exists")

    def _ensure_provider_name_free(self, name: str) -> None:
        if any(p.name.lower() == name.lower() for p in self.repo.get_providers()):
            raise LLMConfigConflictError(f"A provider named '{name}' already exists")

    def _encrypt(self, plain: str) -> str:
        return encrypt_secret(plain, self.encryption_key)

    def _decrypt(self, token: str | None) -> str | None:
        """Used only to build a client or a masked value. The result is never sent to the browser."""
        return decrypt_secret(token, self.encryption_key) if token else None
