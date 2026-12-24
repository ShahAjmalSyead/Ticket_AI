from fastapi import APIRouter, Depends, HTTPException, Query, Response, status

from app.api.access import require_staff
from sqlalchemy.orm import Session

from app.core.config import settings
from app.core.database import get_db
from app.integrations.factory import default_model
from app.repositories.llm_config_repository import LLMConfigRepository
from app.repositories.pricing_repository import PricingRepository
from app.schemas.pricing import CostPrediction, ModelPriceResponse, ModelPriceSave
from app.services.pricing import calculate_cost, find_price, load_pricing, parse_pricing

router = APIRouter(prefix="/api/llm/pricing", tags=["pricing"], dependencies=[Depends(require_staff)])


@router.get("", response_model=list[ModelPriceResponse])
def list_prices(db: Session = Depends(get_db)):
    """Every saved price, then the prices from LLM_PRICING_JSON, which only fill gaps."""
    from_env = parse_pricing(settings.llm_pricing_json)
    usable = {model: rates for model in from_env if (rates := find_price(from_env, None, model))}
    return PricingRepository(db).all() + [
        ModelPriceResponse(model=model, input_per_million=sent, output_per_million=received)
        for model, (sent, received) in usable.items()
    ]


@router.put("", response_model=ModelPriceResponse)
def save_price(data: ModelPriceSave, db: Session = Depends(get_db)):
    """Add or change the price of a model. Requests already recorded keep their cost."""
    if LLMConfigRepository(db).get_provider_by_slug(data.provider) is None:
        raise HTTPException(status_code=422, detail=f"Unknown provider: {data.provider}")
    return PricingRepository(db).save(
        data.provider, data.model, data.input_per_million, data.output_per_million
    )


@router.delete("/{price_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_price(price_id: int, db: Session = Depends(get_db)):
    """Remove a price. New requests to this model then show "Pricing unavailable"."""
    repo = PricingRepository(db)
    price = repo.get(price_id)
    if price is None:
        raise HTTPException(status_code=404, detail=f"Price {price_id} not found")
    repo.delete(price)
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.get("/predict", response_model=CostPrediction)
def predict_cost(
    input_tokens: int = Query(ge=0, le=100_000_000),
    output_tokens: int = Query(ge=0, le=100_000_000),
    requests: int = Query(1, ge=1, le=10_000_000),
    provider: str | None = None,
    model: str | None = None,
    db: Session = Depends(get_db),
):
    """The cost of future requests with this many tokens each. Uses the selected model unless one is given."""
    if bool(provider) != bool(model):
        raise HTTPException(status_code=422, detail="Give both provider and model, or neither")
    if not provider or not model:
        provider, model = _selected_model(db)
    cost = calculate_cost(
        load_pricing(db, settings.llm_pricing_json), provider, model, input_tokens * requests, output_tokens * requests
    )
    return CostPrediction(
        provider=provider,
        model=model,
        requests=requests,
        input_tokens=input_tokens,
        output_tokens=output_tokens,
        input_per_million=cost and cost.input_per_million,
        output_per_million=cost and cost.output_per_million,
        input_cost=cost and cost.input_cost,
        output_cost=cost and cost.output_cost,
        total_cost=cost and cost.total,
    )


def _selected_model(db: Session) -> tuple[str, str]:
    """The model in use on the AI providers page, else the one in .env."""
    active = LLMConfigRepository(db).get_active()
    if active is not None:
        return active.provider, active.model
    name = settings.llm_provider.strip().lower()
    model = default_model(name, settings)
    if model is None:
        raise HTTPException(status_code=422, detail=f"Unknown LLM provider: {settings.llm_provider}")
    return name, model
