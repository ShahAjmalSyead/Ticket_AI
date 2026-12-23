from datetime import datetime, timezone

from sqlalchemy.orm import Session

from app.models.pricing import ModelPrice


class PricingRepository:
    """The only class that reads and writes model prices."""

    def __init__(self, db: Session):
        self.db = db

    def all(self) -> list[ModelPrice]:
        return self.db.query(ModelPrice).order_by(ModelPrice.provider, ModelPrice.model).all()

    def get(self, price_id: int) -> ModelPrice | None:
        return self.db.get(ModelPrice, price_id)

    def save(self, provider: str, model: str, input_per_million: float, output_per_million: float) -> ModelPrice:
        """Add a price, or replace the one saved for this provider and model."""
        price = self.db.query(ModelPrice).filter_by(provider=provider, model=model).first()
        if price is None:
            price = ModelPrice(provider=provider, model=model)
            self.db.add(price)
        price.input_per_million = input_per_million
        price.output_per_million = output_per_million
        price.updated_at = datetime.now(timezone.utc)  # also when the same price was confirmed again
        self.db.commit()
        self.db.refresh(price)
        return price

    def delete(self, price: ModelPrice) -> None:
        self.db.delete(price)
        self.db.commit()
