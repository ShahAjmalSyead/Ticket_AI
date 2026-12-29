from collections.abc import Iterator
from contextlib import contextmanager

from fastapi import APIRouter, Depends, HTTPException, Response, status
from sqlalchemy.orm import Session

from app.api.access import require_admin
from app.api.dependencies import enforce_rate_limit
from app.core.config import settings
from app.core.database import get_db
from app.core.encryption import EncryptionError
from app.core.exceptions import (
    LLMConfigConflictError,
    LLMConfigInvalidError,
    LLMConfigNotFoundError,
    LLMProviderNotFoundError,
)
from app.integrations.factory import default_model
from app.repositories.llm_config_repository import LLMConfigRepository
from app.repositories.trace_repository import TraceRepository
from app.schemas.llm_config import (
    ConnectionTestRequest,
    ConnectionTestResponse,
    LLMConfigCreate,
    LLMConfigResponse,
    LLMConfigUpdate,
    LLMProviderCreate,
    LLMProviderResponse,
    LLMProviderUpdate,
)
from app.services.llm_config_service import LLMConfigService
from app.services.pricing import load_pricing
from app.services.tracing import Trace

router = APIRouter(prefix="/api/llm", tags=["llm"], dependencies=[Depends(require_admin)])


def get_llm_config_service(db: Session = Depends(get_db)) -> LLMConfigService:
    return LLMConfigService(LLMConfigRepository(db), settings.encryption_key)


@contextmanager
def _http_errors() -> Iterator[None]:
    """Turn the service's errors into HTTP responses."""
    try:
        yield
    except (LLMConfigNotFoundError, LLMProviderNotFoundError) as exc:
        raise HTTPException(status_code=404, detail=str(exc))
    except LLMConfigConflictError as exc:
        raise HTTPException(status_code=409, detail=str(exc))
    except LLMConfigInvalidError as exc:
        raise HTTPException(status_code=422, detail=str(exc))
    except EncryptionError as exc:
        raise HTTPException(status_code=500, detail=str(exc))


# ---- Providers ----

def _respond(service: LLMConfigService, provider) -> dict:
    return service.provider_to_response(provider, default_model(provider.slug, settings))


@router.get("/providers", response_model=list[LLMProviderResponse])
def list_providers(service: LLMConfigService = Depends(get_llm_config_service)):
    """Every provider, built-in and custom, with its saved models."""
    with _http_errors():
        return [_respond(service, provider) for provider in service.list_providers()]


@router.post("/providers", response_model=LLMProviderResponse, status_code=status.HTTP_201_CREATED)
def create_provider(data: LLMProviderCreate, service: LLMConfigService = Depends(get_llm_config_service)):
    """Add a provider, and its first model if one is given."""
    with _http_errors():
        return _respond(service, service.create_provider(data))


@router.put("/providers/{provider_id}", response_model=LLMProviderResponse)
def update_provider(
    provider_id: int,
    data: LLMProviderUpdate,
    service: LLMConfigService = Depends(get_llm_config_service),
):
    with _http_errors():
        return _respond(service, service.update_provider(provider_id, data))


@router.delete("/providers/{provider_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_provider(provider_id: int, service: LLMConfigService = Depends(get_llm_config_service)):
    with _http_errors():
        service.delete_provider(provider_id)
    return Response(status_code=status.HTTP_204_NO_CONTENT)


# ---- Models ----

@router.post(
    "/configurations",
    response_model=LLMConfigResponse,
    status_code=status.HTTP_201_CREATED,
)
def create_configuration(
    data: LLMConfigCreate,
    service: LLMConfigService = Depends(get_llm_config_service),
):
    with _http_errors():
        return service.to_response(service.create(data))


@router.get("/configurations", response_model=list[LLMConfigResponse])
def list_configurations(service: LLMConfigService = Depends(get_llm_config_service)):
    with _http_errors():
        return [service.to_response(config) for config in service.list()]


@router.post(
    "/configurations/test",
    response_model=ConnectionTestResponse,
    dependencies=[Depends(enforce_rate_limit)],
)
def test_connection(
    data: ConnectionTestRequest,
    db: Session = Depends(get_db),
    service: LLMConfigService = Depends(get_llm_config_service),
):
    """Send one short message to a saved or unsaved model. Saves no settings, only the tokens and cost.

    A failed connection is a normal result here: it returns 200 with ok=false and the reason.
    """
    with _http_errors():
        trace = Trace("connection_test", pricing=load_pricing(db, settings.llm_pricing_json))
        result = service.test_connection(data, settings.llm_timeout_seconds, trace)
        TraceRepository(db).add_safely(trace.to_record())
        return result


@router.get("/configurations/{config_id}", response_model=LLMConfigResponse)
def get_configuration(config_id: int, service: LLMConfigService = Depends(get_llm_config_service)):
    with _http_errors():
        return service.to_response(service.get(config_id))


@router.put("/configurations/{config_id}", response_model=LLMConfigResponse)
def update_configuration(
    config_id: int,
    data: LLMConfigUpdate,
    service: LLMConfigService = Depends(get_llm_config_service),
):
    with _http_errors():
        return service.to_response(service.update(config_id, data))


@router.delete("/configurations/{config_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_configuration(
    config_id: int,
    service: LLMConfigService = Depends(get_llm_config_service),
):
    with _http_errors():
        service.delete(config_id)
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.post("/configurations/{config_id}/activate", response_model=LLMConfigResponse)
def activate_configuration(
    config_id: int,
    service: LLMConfigService = Depends(get_llm_config_service),
):
    with _http_errors():
        return service.to_response(service.activate(config_id))


@router.post("/configurations/{config_id}/fallback", response_model=LLMConfigResponse)
def set_fallback(config_id: int, service: LLMConfigService = Depends(get_llm_config_service)):
    """Use this model when the active one keeps failing. Replaces the previous fallback."""
    with _http_errors():
        return service.to_response(service.set_fallback(config_id))


@router.delete("/fallback", status_code=status.HTTP_204_NO_CONTENT)
def clear_fallback(service: LLMConfigService = Depends(get_llm_config_service)):
    service.clear_fallback()
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.get("/active", response_model=LLMConfigResponse)
def get_active_configuration(service: LLMConfigService = Depends(get_llm_config_service)):
    config = service.get_active()
    if config is None:
        raise HTTPException(
            status_code=404,
            detail="No saved configuration is active. The .env settings are used instead.",
        )
    with _http_errors():
        return service.to_response(config)
