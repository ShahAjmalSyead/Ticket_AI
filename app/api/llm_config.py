from fastapi import APIRouter, Depends, HTTPException, Response, status
from sqlalchemy.orm import Session

from app.core.config import settings
from app.core.database import get_db
from app.core.encryption import EncryptionError
from app.core.exceptions import LLMConfigConflictError, LLMConfigNotFoundError
from app.repositories.llm_config_repository import LLMConfigRepository
from app.schemas.llm_config import LLMConfigCreate, LLMConfigResponse, LLMConfigUpdate
from app.services.llm_config_service import LLMConfigService

router = APIRouter(prefix="/api/llm", tags=["llm"])


def get_llm_config_service(db: Session = Depends(get_db)) -> LLMConfigService:
    return LLMConfigService(LLMConfigRepository(db), settings.encryption_key)


def _respond(service: LLMConfigService, config) -> dict:
    return service.to_response(config)


@router.post(
    "/configurations",
    response_model=LLMConfigResponse,
    status_code=status.HTTP_201_CREATED,
)
def create_configuration(
    data: LLMConfigCreate,
    service: LLMConfigService = Depends(get_llm_config_service),
):
    try:
        config = service.create(data)
    except LLMConfigConflictError as exc:
        raise HTTPException(status_code=409, detail=str(exc))
    except EncryptionError as exc:
        raise HTTPException(status_code=500, detail=str(exc))
    return _respond(service, config)


@router.get("/configurations", response_model=list[LLMConfigResponse])
def list_configurations(service: LLMConfigService = Depends(get_llm_config_service)):
    try:
        return [_respond(service, config) for config in service.list()]
    except EncryptionError as exc:
        raise HTTPException(status_code=500, detail=str(exc))


@router.get("/configurations/{config_id}", response_model=LLMConfigResponse)
def get_configuration(config_id: int, service: LLMConfigService = Depends(get_llm_config_service)):
    try:
        return _respond(service, service.get(config_id))
    except LLMConfigNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc))
    except EncryptionError as exc:
        raise HTTPException(status_code=500, detail=str(exc))


@router.put("/configurations/{config_id}", response_model=LLMConfigResponse)
def update_configuration(
    config_id: int,
    data: LLMConfigUpdate,
    service: LLMConfigService = Depends(get_llm_config_service),
):
    try:
        config = service.update(config_id, data)
    except LLMConfigNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc))
    except LLMConfigConflictError as exc:
        raise HTTPException(status_code=409, detail=str(exc))
    except EncryptionError as exc:
        raise HTTPException(status_code=500, detail=str(exc))
    return _respond(service, config)


@router.delete("/configurations/{config_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_configuration(
    config_id: int,
    service: LLMConfigService = Depends(get_llm_config_service),
):
    try:
        service.delete(config_id)
    except LLMConfigNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc))
    except LLMConfigConflictError as exc:
        raise HTTPException(status_code=409, detail=str(exc))
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.post("/configurations/{config_id}/activate", response_model=LLMConfigResponse)
def activate_configuration(
    config_id: int,
    service: LLMConfigService = Depends(get_llm_config_service),
):
    try:
        config = service.activate(config_id)
    except LLMConfigNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc))
    except EncryptionError as exc:
        raise HTTPException(status_code=500, detail=str(exc))
    return _respond(service, config)


@router.get("/active", response_model=LLMConfigResponse)
def get_active_configuration(service: LLMConfigService = Depends(get_llm_config_service)):
    config = service.get_active()
    if config is None:
        raise HTTPException(
            status_code=404,
            detail="No saved configuration is active. The .env settings are used instead.",
        )
    try:
        return _respond(service, config)
    except EncryptionError as exc:
        raise HTTPException(status_code=500, detail=str(exc))
