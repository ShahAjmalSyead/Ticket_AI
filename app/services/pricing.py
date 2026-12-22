"""Model prices and the cost of AI calls. Nothing here depends on how a provider is called."""

import json
import logging
import math
from dataclasses import dataclass

from sqlalchemy.orm import Session

from app.integrations.base import ChatMessage, ProviderTurn, ToolSpec
from app.repositories.pricing_repository import PricingRepository

logger = logging.getLogger(__name__)

MILLION = 1_000_000
CHARACTERS_PER_TOKEN = 4  # a common rule of thumb, only used when a provider reports no usage

# (provider, model) -> prices. A price from LLM_PRICING_JSON names no provider, so its key is the model alone.
Pricing = dict[tuple[str, str] | str, dict[str, float]]


@dataclass(frozen=True)
class Cost:
    """The cost of one call in USD, with the prices it was calculated from."""

    input_cost: float
    output_cost: float
    input_per_million: float
    output_per_million: float

    @property
    def total(self) -> float:
        return add(self.input_cost, self.output_cost)


def add(*amounts: float) -> float:
    """Sum money. Ten decimals keep even a single token of a cheap model."""
    return round(math.fsum(amounts), 10)


def parse_pricing(raw: str) -> Pricing:
    """Read LLM_PRICING_JSON. Returns {} if it is empty or invalid, so tracking never blocks a request."""
    if not raw.strip():
        return {}
    try:
        data = json.loads(raw)
    except json.JSONDecodeError:
        logger.warning("LLM_PRICING_JSON is not valid JSON, so its prices are not used.")
        return {}
    if not isinstance(data, dict):
        logger.warning("LLM_PRICING_JSON must be a JSON object, so its prices are not used.")
        return {}
    return data


def load_pricing(db: Session, raw_env_prices: str = "") -> Pricing:
    """Every known price at this moment. The table wins over LLM_PRICING_JSON."""
    saved = {
        (p.provider, p.model): {
            "input_per_million": p.input_per_million,
            "output_per_million": p.output_per_million,
        }
        for p in PricingRepository(db).all()
    }
    return {**parse_pricing(raw_env_prices), **saved}


def find_price(pricing: Pricing, provider: str | None, model: str | None) -> tuple[float, float] | None:
    """Input and output price per million tokens, or None when they are unknown or unusable. Never a guess."""
    price = pricing.get((provider, model)) or pricing.get(model)
    try:
        rates = float(price["input_per_million"]), float(price["output_per_million"])
    except (KeyError, TypeError, ValueError):
        return None
    return rates if all(math.isfinite(rate) and rate >= 0 for rate in rates) else None


def calculate_cost(
    pricing: Pricing,
    provider: str | None,
    model: str | None,
    input_tokens: int | None,
    output_tokens: int | None,
) -> Cost | None:
    """tokens / 1,000,000 x price per million. None when the price or a token count is unknown."""
    rates = find_price(pricing, provider, model)
    if rates is None or input_tokens is None or output_tokens is None:
        return None
    input_rate, output_rate = rates
    return Cost(
        input_cost=round(input_tokens / MILLION * input_rate, 10),
        output_cost=round(output_tokens / MILLION * output_rate, 10),
        input_per_million=input_rate,
        output_per_million=output_rate,
    )


def count_tokens(
    messages: list[ChatMessage], tools: list[ToolSpec], turn: ProviderTurn
) -> tuple[int, int, bool]:
    """Input tokens, output tokens, and whether any of them had to be estimated from the text length."""
    sent, received = turn.input_tokens, turn.output_tokens
    estimated = sent is None or received is None
    if sent is None:
        texts = [m.content + _calls_text(m.tool_calls) for m in messages]
        texts += [tool.name + tool.description + json.dumps(tool.parameters) for tool in tools]
        sent = _estimate("".join(texts))
    if received is None:
        received = _estimate((turn.text or "") + _calls_text(turn.tool_calls))
    return sent, received, estimated


def _calls_text(calls) -> str:
    return "".join(call.name + json.dumps(call.arguments, default=str) for call in calls)


def _estimate(text: str) -> int:
    return math.ceil(len(text) / CHARACTERS_PER_TOKEN)
