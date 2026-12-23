import json
from datetime import datetime, timezone
from pathlib import Path

from sqlalchemy import DateTime, Float, Integer, String, UniqueConstraint, event
from sqlalchemy.orm import Mapped, mapped_column

from app.core.database import Base

STARTER_PRICES = Path(__file__).resolve().parents[1] / "core" / "starter_prices.json"


class ModelPrice(Base):
    """The current price of one provider's model. Past requests keep the price they were recorded with."""

    __tablename__ = "model_prices"
    __table_args__ = (UniqueConstraint("provider", "model", name="uq_model_prices_provider_model"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    provider: Mapped[str] = mapped_column(String(30))  # the provider's slug, for example "openai"
    model: Mapped[str] = mapped_column(String(100))  # the exact model ID sent to the provider
    input_per_million: Mapped[float] = mapped_column(Float)
    output_per_million: Mapped[float] = mapped_column(Float)
    currency: Mapped[str] = mapped_column(String(3), default="USD")
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=lambda: datetime.now(timezone.utc)
    )


@event.listens_for(ModelPrice.__table__, "after_create")
def _add_starter_prices(table, connection, **_):
    """Runs once, for a new table, so prices the user changes or removes stay that way."""
    starter = json.loads(STARTER_PRICES.read_text(encoding="utf-8"))
    checked = datetime.fromisoformat(starter["checked_on"]).replace(tzinfo=timezone.utc)
    connection.execute(
        table.insert(), [{**price, "currency": "USD", "updated_at": checked} for price in starter["prices"]]
    )
