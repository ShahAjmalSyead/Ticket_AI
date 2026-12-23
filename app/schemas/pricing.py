from datetime import datetime
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field

from app.schemas.llm_config import ModelId, Slug

Rate = Annotated[float, Field(ge=0, le=100_000, allow_inf_nan=False)]


class ModelPriceSave(BaseModel):
    """The price of one model in USD per 1 million tokens. Replaces the saved price, if there is one."""

    provider: Slug
    model: ModelId
    input_per_million: Rate
    output_per_million: Rate
    currency: Literal["USD"] = "USD"


class ModelPriceResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    # A price from LLM_PRICING_JSON has no id, provider or date, and applies to the model at any provider.
    id: int | None = None
    provider: str | None = None
    model: str
    input_per_million: float
    output_per_million: float
    currency: str = "USD"
    updated_at: datetime | None = None


class CostPrediction(BaseModel):
    """What requests would cost. The amounts are null when the model has no price."""

    provider: str
    model: str
    requests: int
    input_tokens: int  # per request
    output_tokens: int
    input_per_million: float | None
    output_per_million: float | None
    input_cost: float | None  # for all requests together
    output_cost: float | None
    total_cost: float | None
    currency: str = "USD"
